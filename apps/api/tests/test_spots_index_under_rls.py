# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spot map and `near=` reach `ix_spots_lat_lon` UNDER RLS, and stay exact (#302, 0144).

`spots` is under `FORCE ROW LEVEL SECURITY`, and PostgreSQL only turns a user
predicate into an index condition below the policies when its operator is
LEAKPROOF. `ST_DWithin`/`&&` over `geography` are not, so `ix_spots_geog` has
never served `aerset_app`; the `float8` comparisons of `lat BETWEEN … AND lon
BETWEEN …` are, and migration 0144 gives them a B-tree. Measured in its header.

What is pinned here, and why each half needs the database:

1. **The plans, at volume, AS THE APPLICATION ROLE.** The statements are the ones
   the ROUTES really execute — captured off the engine while the map, the list
   (box and `near=`) and the «¿dónde vuelo?» search answer, never re-typed here — and they are EXPLAINed inside a transaction that
   seeds fifty thousand spots and rolls them back, with `SET LOCAL ROLE
   aerset_app` so the policies apply. The control runs first (the index scans
   switched off must give a Seq Scan, or this bench is not reproducing the
   «before»), the pattern of `test_import_window_index.py`.
2. **The premise, pinned in the other direction**: the old `ST_DWithin`-only
   statement does NOT reach `ix_spots_geog` from `aerset_app` even with the
   sequential scan off. The day PostGIS marks it leakproof this goes red, and the
   rectangle becomes a question worth asking again.
3. **Exactness.** The rectangle may only be too WIDE: every point PostGIS's own
   geodesic (`ST_Project`, WGS84 spheroid) puts inside the circle has to fall
   inside `radius_box`, and through the route a spot just inside the rim comes
   back while one just outside does not.

It skips —never silently passes— when the owner cannot `SET ROLE` (the ephemeral
database and the laptop's are superusers, which is what makes this bench
possible at all).
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import event, text

from aerset_domain.persistence.database import build_engine
from aerset_domain.spots import radius_box

pytestmark = pytest.mark.asyncio

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

INDEX = "ix_spots_lat_lon"
MADRID = (40.4168, -3.7038)
CITY_BOX = {"north": 40.55, "south": 40.30, "east": -3.55, "west": -3.85}

#: The shape 0144 was measured with: 60 % in clusters around twelve cities, 40 %
#: uniform over the peninsula. `setseed` so a red run can be replayed.
ROWS = 50_000
SEED = f"""
INSERT INTO spots (slug, name, lat, lon, status, difficulty, rating_count)
SELECT 'idx302-' || :mark || '-' || g, 'Spot sintético ' || g,
       CASE WHEN g % 10 < 6
            THEN c.lat + 0.45 * sqrt(-2 * ln(greatest(random(), 1e-9))) * cos(2 * pi() * random())
            ELSE 36.0 + random() * 7.8 END,
       CASE WHEN g % 10 < 6
            THEN c.lon + 0.55 * sqrt(-2 * ln(greatest(random(), 1e-9))) * cos(2 * pi() * random())
            ELSE -9.3 + random() * 12.6 END,
       'published', 'desconocido', (random() * 40)::int
FROM generate_series(1, {ROWS}) AS g
JOIN (VALUES (0, 40.4168, -3.7038), (1, 41.3874, 2.1686), (2, 39.4699, -0.3763),
             (3, 37.3891, -5.9845), (4, 43.2630, -2.9350), (5, 43.4623, -3.8100),
             (6, 42.8782, -8.5448), (7, 36.7213, -4.4214), (8, 41.6488, -0.8891),
             (9, 43.3619, -5.8494), (10, 38.3452, -0.4810), (11, 39.5696, 2.6502))
     AS c(i, lat, lon) ON c.i = g % 12
"""


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _captured(app_engine, calls: list[tuple[str, dict]]) -> list[tuple[str, tuple]]:
    """The `FROM spots` statements the routes execute, as the driver received them."""
    seen: list[tuple[str, tuple]] = []

    def grab(_conn, _cursor, statement, parameters, _context, _many):
        if "FROM spots" in statement:
            seen.append((statement, tuple(parameters or ())))

    event.listen(app_engine.sync_engine, "before_cursor_execute", grab)
    try:
        async with as_(app_engine, "unused", "unused") as client:
            for path, params in calls:
                answer = await client.get(path, params=params)
                assert answer.status_code == 200, answer.text
    finally:
        event.remove(app_engine.sync_engine, "before_cursor_execute", grab)
    return seen


@pytest_asyncio.fixture
async def route_statements(wave70_app_engine):
    near = {"near": f"{MADRID[0]},{MADRID[1]}", "radius_km": 10}
    statements = await _captured(
        wave70_app_engine,
        [
            ("/public/spots/map", CITY_BOX),
            ("/public/spots", CITY_BOX),
            ("/public/spots", near),
            ("/public/spots/search", {"lat": MADRID[0], "lon": MADRID[1], "radius_km": 10}),
        ],
    )
    assert len(statements) == 4, statements
    return dict(zip(("map", "list", "near", "search"), statements, strict=True))


@pytest_asyncio.fixture
async def fifty_thousand_as_the_app(owner):
    """A connection inside ONE transaction: the seed, `ANALYZE`, `SET LOCAL ROLE
    aerset_app` and the plans — and every one of them rolled back."""
    conn = await owner.connect()
    try:
        can = (
            await conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))
        ).scalar_one()
        if not can:
            pytest.skip("the owner here cannot SET ROLE aerset_app")
        present = (
            await conn.execute(
                text("SELECT count(*) FROM pg_class WHERE relname = :n"), {"n": INDEX}
            )
        ).scalar_one()
        if not present:
            pytest.skip(f"`{INDEX}` does not exist: apply migration 0144")
        await conn.execute(text("SELECT setseed(0.302)"))
        await conn.execute(text(SEED), {"mark": uuid.uuid4().hex[:6]})
        await conn.execute(text("ANALYZE spots"))
        await conn.execute(text("SET LOCAL ROLE aerset_app"))
        await conn.execute(text("SELECT set_config('app.user_id', '', true)"))
        await conn.execute(text("SET LOCAL jit = off"))
        yield conn
    finally:
        await conn.rollback()
        await conn.close()


async def _plan(conn, statement: tuple[str, tuple], *, indexes: bool) -> str:
    switch = "on" if indexes else "off"
    await conn.execute(text(f"SET LOCAL enable_indexscan = {switch}"))
    await conn.execute(text(f"SET LOCAL enable_bitmapscan = {switch}"))
    sql, params = statement
    rows = (await conn.exec_driver_sql(f"EXPLAIN (COSTS OFF) {sql}", params)).all()
    return "\n".join(row[0] for row in rows)


async def test_the_bench_reproduces_the_before(route_statements, fifty_thousand_as_the_app) -> None:
    """The control: with the index scans off, every one of the four is a Seq Scan."""
    for name, statement in route_statements.items():
        plan = await _plan(fifty_thousand_as_the_app, statement, indexes=False)
        assert "Seq Scan on spots" in plan, f"{name}: the control is not a seq scan.\n{plan}"


async def test_the_four_statements_reach_the_index_as_the_application_role(
    route_statements, fifty_thousand_as_the_app
) -> None:
    """The «after», with the planner free to choose, the policies applied."""
    conn = fifty_thousand_as_the_app
    assert (await conn.execute(text("SELECT current_user"))).scalar_one() == "aerset_app"
    for name, statement in route_statements.items():
        plan = await _plan(conn, statement, indexes=True)
        assert INDEX in plan, f"{name} still reads every spot at {ROWS} rows.\n{plan}"
        assert "Seq Scan on spots" not in plan, plan


async def test_st_dwithin_alone_still_cannot_reach_the_spatial_index(
    fifty_thousand_as_the_app,
) -> None:
    """The premise of 0144, pinned: if this goes red, PostGIS made the operator
    leakproof and `ix_spots_geog` became reachable — re-measure the rectangle."""
    conn = fifty_thousand_as_the_app
    await conn.execute(text("SET LOCAL enable_seqscan = off"))
    rows = (
        await conn.execute(
            text(
                "EXPLAIN (COSTS OFF) SELECT id FROM spots "
                "WHERE ST_DWithin(geog, ST_MakePoint(:lon, :lat)::geography, 10000)"
            ),
            {"lat": MADRID[0], "lon": MADRID[1]},
        )
    ).all()
    plan = "\n".join(r[0] for r in rows)
    assert "ix_spots_geog" not in plan, plan


async def test_every_point_postgis_puts_inside_the_circle_is_inside_the_rectangle(owner) -> None:
    """Against the WGS84 geodesic itself: `ST_Project` on `geography`."""
    async with owner.connect() as conn:
        for lat in (-60.0, 0.0, 28.1, 36.0, 40.4, 43.46, 65.0):
            for km in (1.0, 10.0, 150.0):
                box = radius_box(lat, -3.7, km)
                assert box is not None
                points = (
                    await conn.execute(
                        text(
                            "SELECT ST_Y(p::geometry), ST_X(p::geometry) FROM ("
                            "  SELECT ST_Project(ST_MakePoint(-3.7, :lat)::geography, "
                            "                    :m * 0.9999, radians(b)) AS p "
                            "  FROM generate_series(0, 359, 3) AS b) q"
                        ),
                        {"lat": lat, "m": km * 1000},
                    )
                ).all()
                for p_lat, p_lon in points:
                    assert box.south <= p_lat <= box.north, (lat, km, p_lat)
                    assert box.west <= p_lon <= box.east, (lat, km, p_lon)


@pytest_asyncio.fixture
async def a_rim(owner, wave70_studio):
    """Spots just inside (0,99 r) and just outside (1,01 r) a 20 km circle, on
    eight bearings — the diagonals are where a rectangle too narrow would bite."""
    mark = uuid.uuid4().hex[:8]
    async with owner.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, status, difficulty, created_by) "
                "SELECT 'rim302-' || :mark || '-' || side || '-' || b, 'Borde ' || b, "
                "       ST_Y(p::geometry), ST_X(p::geometry), 'published', 'desconocido', :u "
                "FROM (SELECT b, side, ST_Project(ST_MakePoint(:lon, :lat)::geography, "
                "             CASE side WHEN 'in' THEN 19800 ELSE 20200 END, radians(b)) AS p "
                "      FROM generate_series(0, 315, 45) AS b, "
                "           (VALUES ('in'), ('out')) AS s(side)) q"
            ),
            {"mark": mark, "lat": MADRID[0], "lon": MADRID[1], "u": wave70_studio["ana"]},
        )
    yield mark
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM spots WHERE created_by = :u"), {"u": wave70_studio["ana"]}
        )


async def test_near_through_the_route_is_the_exact_circle(wave70_app_engine, a_rim) -> None:
    async with as_(wave70_app_engine, "unused", "unused") as client:
        answer = await client.get(
            "/public/spots", params={"near": f"{MADRID[0]},{MADRID[1]}", "radius_km": 20}
        )
    assert answer.status_code == 200, answer.text
    ours = {pin["slug"] for pin in answer.json() if pin["slug"].startswith(f"rim302-{a_rim}")}
    assert ours == {f"rim302-{a_rim}-in-{b}" for b in range(0, 360, 45)}
