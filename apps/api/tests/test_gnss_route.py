# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/geo/gnss` through the real ASGI stack (issue #288).

The arithmetic is pinned by `packages/shared-domain/tests/test_gnss.py` against
published references. What is measured HERE is the wiring:

- **the terrain costs ONE metered call per cell, and then none**: it goes through
  `_open_meteo`, so a `terrain_elevation` row lands in `usage_events` for the
  tenant who caused it, and a second request in the same ~100 m cell is served
  from the cache without leaving the process;
- **a terrain that did not answer is SAID** (`status`) and the hours are still
  served as open sky — degraded, never refused, and never cached;
- **orbits that cannot speak are `available: false` with the reason** and no
  hour at all: none stored, too old, a date too far from them, or a point that
  cannot be placed in a civil time;
- **the sky plot is drawn at the worst hour**, the one worth looking at;
- **the loader reads the table the worker fills** — through a schema of this
  file's own, because `gnss_elements` is one platform-wide copy that a test may
  not fill or empty.

The orbits for the route tests are the four CSVs recorded on 2026-09-23
(`packages/shared-domain/tests/celestrak/`); the provider is a double that also
COUNTS what goes out. No test here touches the network.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_api import gnss_sky
from aerset_api.tenancy import TERRAIN_ELEVATION
from aerset_domain import gnss
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

pytestmark = pytest.mark.asyncio

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
FIXTURES = (
    Path(__file__).resolve().parents[3] / "packages" / "shared-domain" / "tests" / "celestrak"
)
#: The day the fixtures were downloaded: the orbits' epochs are around it, so the
#: horizon check (dates within `gnss.HORIZON_DAYS` of them) is anchored here.
DAY = date(2026, 9, 23)
#: When the elements were stored, for the loader test.
FETCHED = datetime(2026, 9, 23, 9, 58, tzinfo=UTC)


def _fresh() -> datetime:
    """Freshness is judged against the REAL clock (the route reads `now`), so a
    «fresh» download is always an hour ago, whatever day the suite runs."""
    return datetime.now(UTC) - timedelta(hours=1)


#: Poncebos, at the mouth of the Cares gorge — the valley the terrain was measured on.
VALLEY = (43.256, -4.833)
_RealClient = httpx2.AsyncClient


def _sets() -> list[gnss.ElementSet]:
    out: list[gnss.ElementSet] = []
    for constellation, group in gnss.CELESTRAK_GROUPS.items():
        out.extend(
            gnss.parse_celestrak_csv((FIXTURES / f"{group.lower()}.csv").read_text(), constellation)
        )
    return out


def _orbits(fetched_at: datetime | None = None) -> gnss_sky.Orbits:
    sets = _sets()
    fetched_at = fetched_at or _fresh()
    return gnss_sky.Orbits(
        element_sets=tuple(sets), satellites=gnss.Constellations.of(sets), fetched_at=fetched_at
    )


class Elevation:
    """Open-Meteo's elevation API as a double: a gorge 1.000 m deep at 1,5 km, all round."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[dict] = []
        self.fail = fail

    def client(self):
        outer = self

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                outer.calls.append({"url": str(url), **(params or {})})
                if outer.fail:
                    raise RuntimeError("open-meteo no contesta")
                n = len(str(params["latitude"]).split(","))
                per = len(gnss.HORIZON_DISTANCES_M)
                wall = gnss.HORIZON_DISTANCES_M.index(1500)
                values = [200.0] + [1200.0 if (i % per) == wall else 200.0 for i in range(n - 1)]
                return httpx2.Response(200, json={"elevation": values})

        return _Client


@pytest_asyncio.fixture
async def tenant():
    tid = f"t-gnss-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE 'meteo:%' || :id"), {"id": tid}
        )
    await engine.dispose()


@pytest_asyncio.fixture
async def session(tenant):
    """The request's session, rolled back at the end. It depends on `tenant` so the
    studio is torn down AFTER it: the other way round, the studio's `DELETE` waits
    for this open transaction (it wrote a usage row naming the studio) for ever."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    factory = build_session_factory(engine)
    async with factory() as live:
        yield live
        await live.rollback()
    await engine.dispose()


@pytest.fixture(autouse=True)
def _empty_caches():
    gnss_sky.forget_everything()
    yield
    gnss_sky.forget_everything()


async def _ask(session, tenant_id: str, path: str, *, orbits, elevation: Elevation) -> dict:
    from aerset_api import deps
    from aerset_api.auth import Principal, current_principal
    from aerset_api.main import app
    from aerset_api.routes import geo

    async def _session():
        yield session

    async def _principal():
        return Principal("u-gnss", "u@example.com", tenant_id, MemberRole.OWNER)

    async def _stored(_session):
        return orbits

    # What `current_principal` would have set: without it the usage row is refused
    # by the RLS policy of `usage_events` (the override skips the real principal).
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    previous_client, previous_orbits = geo.httpx2.AsyncClient, gnss_sky.orbits
    geo.httpx2.AsyncClient = elevation.client()
    gnss_sky.orbits = _stored  # ty: ignore[invalid-assignment]
    try:
        async with _RealClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
        ) as client:
            answer = await client.get(path)
            assert answer.status_code == 200, answer.text
            return answer.json()
    finally:
        geo.httpx2.AsyncClient = previous_client
        gnss_sky.orbits = previous_orbits
        app.dependency_overrides.clear()


def _path(lat: float, lon: float, **query) -> str:
    extra = "".join(f"&{k}={v}" for k, v in query.items())
    return f"/v1/geo/gnss?lat={lat}&lon={lon}&date={DAY.isoformat()}{extra}"


async def _terrain_rows(session, tenant_id: str) -> int:
    return (
        await session.execute(
            text("SELECT count(*) FROM usage_events WHERE tenant_id = :t AND kind = :k"),
            {"t": tenant_id, "k": TERRAIN_ELEVATION},
        )
    ).scalar_one()


async def test_the_terrain_is_one_metered_call_per_cell_and_then_none(session, tenant):
    elevation = Elevation()
    body = await _ask(
        session,
        tenant,
        _path(*VALLEY, start="09:30", end="12:00"),
        orbits=_orbits(),
        elevation=elevation,
    )
    assert body["available"] is True and body["reason"] == "ok"
    assert body["terrain"]["status"] == "applied"
    assert len(body["terrain"]["horizon_deg"]) == 360 // gnss.HORIZON_AZIMUTH_STEP_DEG
    assert body["terrain"]["resolution_m"] == 90
    # The slot: its two ends and the full hours between.
    assert [h["time"] for h in body["hours"]] == ["09:30", "10:00", "11:00", "12:00"]
    # A gorge ~34° deep hides most of the sky and says how much.
    assert all(h["hidden_by_terrain"] > 0 for h in body["hours"])
    assert set(body["hours"][0]["counts"]) == {"GPS", "GALILEO", "GLONASS", "BEIDOU"}
    # ONE outgoing call, 97 points, counted for this tenant.
    assert len(elevation.calls) == 1
    assert len(elevation.calls[0]["latitude"].split(",")) == 1 + 24 * 4
    assert await _terrain_rows(session, tenant) == 1

    # A second request in the same ~100 m cell: served from memory.
    nearby = (VALLEY[0] + 0.0001, VALLEY[1] - 0.0001)
    again = await _ask(session, tenant, _path(*nearby), orbits=_orbits(), elevation=elevation)
    assert again["terrain"]["status"] == "applied"
    assert len(elevation.calls) == 1
    assert await _terrain_rows(session, tenant) == 1
    assert len(again["hours"]) == 24


async def test_without_terrain_there_is_no_call_and_it_says_off(session, tenant):
    elevation = Elevation()
    body = await _ask(
        session, tenant, _path(*VALLEY, terrain="false"), orbits=_orbits(), elevation=elevation
    )
    assert body["terrain"]["status"] == "off"
    assert elevation.calls == []
    assert all(h["hidden_by_terrain"] == 0 for h in body["hours"])


async def test_a_terrain_that_did_not_answer_is_said_and_never_kept(session, tenant):
    failing = Elevation(fail=True)
    body = await _ask(session, tenant, _path(*VALLEY), orbits=_orbits(), elevation=failing)
    assert body["available"] is True
    assert body["terrain"]["status"] == "unavailable"
    assert body["terrain"]["horizon_deg"] == []
    assert body["hours"] and all(h["hidden_by_terrain"] == 0 for h in body["hours"])
    # Not cached: the next request tries again.
    await _ask(session, tenant, _path(*VALLEY), orbits=_orbits(), elevation=failing)
    assert len(failing.calls) == 2


@pytest.mark.parametrize(
    ("orbits", "day", "point", "reason"),
    [
        (None, DAY, VALLEY, "no_elements"),
        (_orbits(_fresh() - timedelta(days=4)), DAY, VALLEY, "stale"),
        (_orbits(), DAY + timedelta(days=40), VALLEY, "beyond_horizon"),
        (_orbits(), DAY, (38.7223, -9.1393), "no_zone"),  # Lisbon: not a Spanish clock
    ],
)
async def test_orbits_that_cannot_speak_answer_why_and_no_hour(
    session, tenant, orbits, day, point, reason
):
    elevation = Elevation()
    path = f"/v1/geo/gnss?lat={point[0]}&lon={point[1]}&date={day.isoformat()}"
    body = await _ask(session, tenant, path, orbits=orbits, elevation=elevation)
    assert (body["available"], body["reason"]) == (False, reason)
    assert body["hours"] == [] and body["sky"] is None
    assert elevation.calls == []


async def test_the_sky_plot_is_drawn_at_the_worst_hour(session, tenant):
    body = await _ask(session, tenant, _path(*VALLEY), orbits=_orbits(), elevation=Elevation())
    assert body["sky"]["time"] == body["worst_time"]
    worst = max(h["pdop"] for h in body["hours"] if h["pdop"] is not None)
    assert body["worst_pdop"] == worst
    plotted = body["sky"]["satellites"]
    visible = [s for s in plotted if not s["hidden_by_terrain"]]
    at_worst = next(h for h in body["hours"] if h["time"] == body["worst_time"])
    assert len(visible) == at_worst["total"]
    assert all(s["elevation_deg"] >= body["mask_deg"] for s in plotted)
    assert body["fewest"] == min(h["total"] for h in body["hours"])


async def test_the_loader_reads_what_the_worker_writes():
    """`gnss_sky.orbits` over a table shaped like `gnss_elements`, in a schema of ours."""
    schema = f"gnss_{uuid.uuid4().hex[:10]}"
    admin = build_engine(ADMIN_URL)
    try:
        async with admin.begin() as conn:
            await conn.execute(text("SELECT 1 FROM gnss_elements LIMIT 0"))
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.execute(
                text(
                    f'CREATE TABLE "{schema}".gnss_elements '
                    "(LIKE public.gnss_elements INCLUDING ALL)"
                )
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await admin.dispose()
        pytest.skip(f"database without migration 0143: {exc}")
    reader = create_async_engine(
        ADMIN_URL, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        sets = _sets()
        async with reader.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO gnss_elements (norad_id, constellation, name, epoch, omm, "
                    "fetched_at) VALUES (:n, :c, :name, :e, CAST(:omm AS jsonb), :f)"
                ),
                [
                    {
                        "n": s.norad_id,
                        "c": s.constellation.value,
                        "name": s.name,
                        "e": s.epoch,
                        "omm": json.dumps(s.fields),
                        "f": FETCHED,
                    }
                    for s in sets
                ],
            )
        factory = build_session_factory(reader)
        async with factory() as live:
            first = await gnss_sky.orbits(live)
            second = await gnss_sky.orbits(live)
        assert first is not None and second is first  # rebuilt only when the table moves
        assert first.fetched_at == FETCHED
        assert len(first.element_sets) == len(sets)
        sky = gnss.sky_at(
            datetime(2026, 9, 23, 10, 0, tzinfo=UTC), 40.4168, -3.7038, first.satellites
        )
        assert sky.total > 20
    finally:
        await reader.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()
