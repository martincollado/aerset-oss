# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly «un sitio donde ya vuelas» sweep, against a real database.

Issue **#249**, phase 7, the community box. This file answers five questions and
one of them is not about the job at all — it is about the four statements this
module had to REPRODUCE because `apps/api` and `apps/worker` do not import each
other and `packages/shared-domain` holds no SQL.

**1. The two ends read the same rows, and it is CROSSED and not trusted.** The
four queries the route runs are read out of the API tree as TEXT — the
`test_brand.py` discipline against `global.css` — and compared statement by
statement. If they drifted, the strip on the screen and the notice on the bell
would offer two different sets of places to the same person, in green.

**2. Does the RLS context get set, TWICE?** `flights` is FORCE ROW LEVEL SECURITY
under `app.tenant_id` and `spots` is FORCE under `app.user_id`. This job connects
as the OWNER, so a query with no context returns zero rows and **no error** — the
sweep would report that nobody flies anywhere, for the whole platform. Probed with
an ordinary (`NOSUPERUSER NOBYPASSRLS`) role, because on a laptop the connection
role is a superuser for which `FORCE` is not enforced at all.

**3. Does it fire on the right field and only on it?** Three take-offs on two days
is a place; three on one afternoon is a shoot; and a field with a spot already
inside it is nothing at all — which is the property the whole feature rests on.

**4. Does it reach the right person?** The pilot who signed most of the take-offs
when their crew record points at an account, the studio's owner otherwise. The
LANGUAGE half is checked one section down and without a database, on purpose: the
account's language column has one writer and it is Node, and the list of Python
files allowed even to name it may only shrink — so this file neither writes it nor
spells it, and what it measures instead is that the sentences come out of the
catalogue rather than out of a literal.

**5. Does it stop?** The key carries no date, so a second run creates nothing —
told once and declined, told again is noise.

It skips —never silently passes— when Postgres is not reachable.
"""

import ast
import datetime
import uuid
from pathlib import Path

import pytest
from aerset_worker.jobs.spot_suggestions import (
    _CREW_WITH_ACCOUNT,
    _LOCATIONS,
    _NEARBY_SPOTS,
    _TAKEOFFS,
    _body,
    check_spot_suggestions,
    notice_href,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_domain.messages import spot_suggestion_notice
from aerset_domain.spot_suggestions import (
    NOTICE_KIND,
    WINDOW_DAYS,
    RepeatedSite,
    site_key,
)
from tests.conftest import URL, owning_factory

ROOT = Path(__file__).resolve().parents[3]
SPOTS_ROUTE = ROOT / "apps/api/src/aerset_api/routes/spots.py"

PROBE_PASSWORD = "probe"

#: A field far from every spot and every Location the development database seeds,
#: so the fixtures below measure this job and not somebody else's data.
FIELD_LAT, FIELD_LON = 42.62000, -5.11000
#: A second one, 900 m north: outside `KNOWN_SPOT_RADIUS_M` and outside the
#: cluster radius, so the two can never be read as one.
OTHER_LAT = 42.62810


# ---------------------------------------------------------------------------
# 0 · The four statements, read out of the API tree as TEXT
# ---------------------------------------------------------------------------


def _sql_literal(path: Path, name: str) -> str:
    """The SQL of `name = \"\"\"…\"\"\"`, out of another application's tree.

    Read with `ast` and never with a regex, for the reason `test_training_currency`
    writes down: a regex over SQL is a guard that starts failing on formatting,
    which teaches whoever hits it to weaken the comparison — and a weakened
    comparison is how a copy starts drifting for real. Importing the module is
    refused because `apps/worker` may not import `apps/api`.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            continue
        return ast.literal_eval(node.value)
    raise AssertionError(f"{name} no longer exists in {path.name}")


def test_the_two_ends_read_the_SAME_rows():
    """The cross that makes writing these four queries twice acceptable.

    They cannot be shared: `apps/api` and `apps/worker` do not import each other
    and `packages/shared-domain` holds no SQL. What they can be is CHECKED, and the
    check is textual equality rather than «they both mention flights», because the
    thing that hurts is a condition drifting — a window, an `IS NOT NULL`, a
    `WHERE status` added to one side — and every one of those keeps the query
    perfectly valid.
    """
    for ours, theirs in (
        (_TAKEOFFS, "_TAKEOFFS"),
        (_LOCATIONS, "_STUDIO_LOCATIONS"),
        (_NEARBY_SPOTS, "_NEARBY_SPOTS"),
    ):
        assert ours == _sql_literal(SPOTS_ROUTE, theirs), (
            f"the sweep and the route no longer read the same rows for {theirs}: the strip on "
            "the screen and the notice on the bell would offer two different sets of places"
        )


def test_neither_end_filters_the_spots_by_status():
    """The frontier is `spots_lectura` and never a `WHERE`.

    «Published, plus this studio's own» is drawn by the policy of migration 0029,
    and a `WHERE status` here would be a second and weaker copy of it — one that a
    future policy change would silently contradict.
    """
    for statement in (_NEARBY_SPOTS, _sql_literal(SPOTS_ROUTE, "_NEARBY_SPOTS")):
        assert "status" not in statement.lower()


# ---------------------------------------------------------------------------
# The database
# ---------------------------------------------------------------------------


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (see `conftest.py`).

    Until 2026-09-12 an autouse fixture cleaned by PREFIX — `field-%`, `uf-%` and,
    worst, `DELETE FROM spots WHERE slug LIKE 'probe-%'`. A prefix is a convention and
    not an owner, which the canary of that day showed twice over: a published spot
    named `probe-canary` in a studio of its own went, and so did a notice belonging to
    an account named `uf-canary-user`. `spots` is COMMUNITY data — it has no
    `tenant_id` at all — so nothing but the slug this test itself minted can name it,
    which is what `factory.spot(slug, author)` now records.

    The reason the old fixture existed is still true and is now paid for properly: a
    spot left behind by an earlier test COVERS this file's field for every test that
    follows, so the sweep correctly announces nothing and six unrelated assertions
    fail. Removing exactly the spots this test wrote is what stops that, and it also
    stops it for the developer's own spots, which the prefix never did.
    """
    async with owning_factory(
        probes=(
            "SELECT home_lat FROM flights LIMIT 0",
            "SELECT 1 FROM user_notifications LIMIT 0",
        ),
        reason="Postgres, la migración 0109 o la 0099 no están disponibles",
    ) as owned:
        yield owned


async def _an_account(factory) -> str:
    """An account, and NOT its language.

    The account's language column (migration 0096) has exactly one writer in this
    repository and it is Node; the list of Python files allowed even to NAME it may
    only shrink, and its guard is textual, so this docstring does not spell it
    either. What this file can measure is who gets told; what a notice reads like
    in each language is measured without a database, one section down.
    """
    user_id = factory.account(f"uf-{uuid.uuid4().hex[:12]}")
    async with factory() as session:
        await session.execute(
            text(
                'INSERT INTO "user" (id, name, email, "emailVerified", "createdAt", '
                '  "updatedAt") '
                "VALUES (:id, 'Piloto', :mail, true, now(), now())"
            ),
            {"id": user_id, "mail": f"{user_id}@example.test"},
        )
        await session.commit()
    return user_id


async def _a_studio(factory, owner: str, *, member: bool = True) -> str:
    """A studio and its owner, written the way `createPersonalOrganization` does.

    In ONE transaction, because the fallback recipient is read off `member` with
    `role = 'owner'` and a studio with no such row produces no suggestion at all —
    a state this product cannot reach and which the fixtures must not invent.

    `member=False` builds exactly that state on purpose, and it has ONE reader:
    `test_a_studio_with_no_member_is_skipped_and_COUNTED`, which is about the studios
    the local database is full of and the product cannot make.
    """
    tenant = factory.studio(f"field-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        if member:
            await session.execute(
                text(
                    'INSERT INTO member (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (gen_random_uuid()::text, :t, :u, 'owner', now())"
                ),
                {"t": tenant, "u": owner},
            )
        await session.commit()
    return tenant


async def _an_aircraft(factory, tenant: str) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (gen_random_uuid(), :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', "
                "'OPERATIONAL') RETURNING id"
            ),
            {"t": tenant},
        )
        equipment_id = row.scalar_one()
        await session.commit()
    return str(equipment_id)


async def _a_takeoff(
    factory,
    tenant: str,
    *,
    drone: str,
    days_ago: int,
    lat: float = FIELD_LAT,
    lon: float = FIELD_LON,
    pilot: str | None = None,
    height: int | None = None,
) -> None:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "  pilot_name, home_lat, home_lon, max_altitude_m) "
                "VALUES (gen_random_uuid(), :t, :e, :d, 12, :p, :lat, :lon, :h)"
            ),
            {
                "t": tenant,
                "e": drone,
                "d": datetime.date.today() - datetime.timedelta(days=days_ago),
                "p": pilot,
                "lat": lat,
                "lon": lon,
                "h": height,
            },
        )
        await session.commit()


async def _a_crew_record(factory, tenant: str, *, first: str, surname: str, account: str) -> None:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, first_surname, user_id) "
                "VALUES (gen_random_uuid(), :t, :f, :s, :u)"
            ),
            {"t": tenant, "f": first, "s": surname, "u": account},
        )
        await session.commit()


async def _a_saved_location(factory, tenant: str, *, lat: float, lon: float) -> None:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (gen_random_uuid(), :t, 'El campo', :lat, :lon, 'RURAL')"
            ),
            {"t": tenant, "lat": lat, "lon": lon},
        )
        await session.commit()


async def _a_published_spot(factory, author: str, *, lat: float, lon: float) -> None:
    """A community spot, written as the OWNER because `spots` is FORCE.

    It is `published`, so what makes it visible to the sweep is the policy and not
    the author — which is the half the «público o del estudio» frontier rests on.
    """
    slug = factory.spot(f"probe-{uuid.uuid4().hex[:10]}", author)
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO spots (id, slug, name, lat, lon, created_by, status) "
                "VALUES (gen_random_uuid(), :slug, 'Un sitio', :lat, :lon, :u, 'published')"
            ),
            {"slug": slug, "lat": lat, "lon": lon, "u": author},
        )
        await session.commit()


async def _notices(factory, user_id: str) -> list[dict]:
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT title, body, href, dedupe_key FROM user_notifications "
                "WHERE user_id = :u AND kind = :k ORDER BY dedupe_key"
            ),
            {"u": user_id, "k": NOTICE_KIND},
        )
        return [dict(r) for r in rows.mappings()]


# ---------------------------------------------------------------------------
# 1 · What is a place and what is not
# ---------------------------------------------------------------------------


async def test_three_take_offs_on_two_days_reach_the_owners_bell(factory):
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago, height in ((3, 95), (3, None), (40, 118)):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago, height=height)

    await check_spot_suggestions(factory)

    found = await _notices(factory, owner)
    assert len(found) == 1
    notice = found[0]
    assert "3" in notice["title"]
    # The count, the dates and the height: the whole claim, and nothing about the
    # place. `test_no_promises.py` sweeps the catalogue for the other half.
    assert "118" in notice["body"]
    assert notice["href"].startswith("/studio/spots/nuevo?desde=")
    assert "&vuelos=3" in notice["href"]


async def test_three_take_offs_on_ONE_afternoon_are_a_shoot_and_reach_nobody(factory):
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for _ in range(3):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=3)

    await check_spot_suggestions(factory)

    assert await _notices(factory, owner) == []


async def test_a_take_off_outside_the_window_does_not_count(factory):
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 40, WINDOW_DAYS + 1):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)

    await check_spot_suggestions(factory)

    assert await _notices(factory, owner) == []


async def test_a_field_that_already_has_a_SPOT_is_not_suggested(factory):
    """The property the whole feature rests on, and the one that closes the loop.

    Somebody creates the spot from the suggestion, and the suggestion is gone —
    without anybody dismissing anything and without a column saying so.
    """
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)
    await _a_published_spot(factory, owner, lat=FIELD_LAT + 0.0005, lon=FIELD_LON)

    await check_spot_suggestions(factory)

    assert await _notices(factory, owner) == []


async def test_a_field_that_already_has_a_saved_LOCATION_is_not_suggested(factory):
    """At 400 m: inside a Location's radius and outside a spot's, so the KIND decides.

    The two numbers are not the same and must not become the same — `nearest_location`
    already answers «is this the same place as that Location» at 500 m, and a second
    answer here would let the logbook name a flight «La Magdalena» while this strip
    offered to create a spot on the same field.
    """
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)
    await _a_saved_location(factory, tenant, lat=FIELD_LAT + 0.0036, lon=FIELD_LON)

    await check_spot_suggestions(factory)

    assert await _notices(factory, owner) == []


# ---------------------------------------------------------------------------
# 2 · Who is told, and in what language
# ---------------------------------------------------------------------------


async def test_the_pilot_who_signed_most_of_them_is_the_one_told(factory):
    owner = await _an_account(factory)
    pilot = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    await _a_crew_record(factory, tenant, first="Ana", surname="Ruiz", account=pilot)
    drone = await _an_aircraft(factory, tenant)
    for days_ago, name in ((3, "ana  RUIZ"), (20, "Ana Ruiz"), (40, "Luis Soto")):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago, pilot=name)

    await check_spot_suggestions(factory)

    assert len(await _notices(factory, pilot)) == 1
    assert await _notices(factory, owner) == []


async def test_a_pilot_with_no_account_falls_back_to_the_owner(factory):
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago, pilot="Nadie Conocido")

    await check_spot_suggestions(factory)

    assert len(await _notices(factory, owner)) == 1


def test_the_notice_reads_in_the_language_the_recipient_chose():
    """The two sentences, in both languages, WITHOUT a database.

    The end-to-end path is `user_recipient`, which is the single reader of the
    account's language (migration 0096) and is tested where it lives; what belongs
    here is that this job composes through the catalogue rather than through a
    literal, so a second language is a translation and not a code change.
    """
    site = RepeatedSite(
        lat=42.62,
        lon=-5.11,
        flights=4,
        days=3,
        first_flown_on=datetime.date(2026, 6, 3),
        last_flown_on=datetime.date(2026, 8, 22),
        max_altitude_m=118,
        top_pilot_name=None,
    )
    spanish, english = _body(site, "es"), _body(site, "en")
    assert "despegues" in spanish and "118" in spanish
    assert "take-offs" in english and "118" in english
    assert spanish != english
    # And with no height on record the clause is a SENTENCE about the records —
    # «ninguno de esos vuelos trae altura anotada» — because a zero there is the
    # one figure of this notice that reads as a broken counter. Compared against
    # the catalogue and never against a literal, so rewording it does not fail
    # this; and never as «"0 m" not in body», which the 300 m radius satisfies by
    # accident. That second version was written first and passed for the wrong
    # reason until it was run.
    without_height = _body(
        RepeatedSite(
            lat=42.62,
            lon=-5.11,
            flights=3,
            days=2,
            first_flown_on=datetime.date(2026, 6, 3),
            last_flown_on=datetime.date(2026, 8, 22),
            max_altitude_m=None,
            top_pilot_name=None,
        ),
        "es",
    )
    assert spot_suggestion_notice("spot_suggestion.height_unknown", "es") in without_height


async def test_nothing_reaches_the_STUDIOS_bell(factory):
    """A spot is community data, so the notice is a person's and only a person's.

    Putting it on `notifications` would show one member's possible contribution to
    everybody in the organisation, which is not what a contribution is.
    """
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)

    await check_spot_suggestions(factory)

    async with factory() as session:
        rows = await session.execute(
            text("SELECT count(*) FROM notifications WHERE tenant_id = :t"), {"t": tenant}
        )
        assert rows.scalar_one() == 0


# ---------------------------------------------------------------------------
# 3 · It stops
# ---------------------------------------------------------------------------


async def test_a_second_run_announces_nothing(factory):
    """The key carries no date on purpose: told once and declined, told again is noise."""
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)

    first = await check_spot_suggestions(factory)
    second = await check_spot_suggestions(factory)

    assert first["notices"] >= 1
    assert second["already_told"] >= 1
    assert len(await _notices(factory, owner)) == 1


async def test_one_more_flight_does_not_announce_the_field_twice(factory):
    """The centroid moves a few metres and the key does not. That is the ~50 m grid."""
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)
    await check_spot_suggestions(factory)

    await _a_takeoff(
        factory, tenant, drone=drone, days_ago=1, lat=FIELD_LAT + 0.00012, lon=FIELD_LON
    )
    await check_spot_suggestions(factory)

    assert len(await _notices(factory, owner)) == 1


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory):
    """The wave-80 `WHERE`, both halves, over the same three take-offs.

    This is the sweep where the skip changes the LEAST —its fallback recipient is
    already read off `member` with `role = 'owner'`, so a studio with none produced
    nothing before either— and that is exactly why the count matters more here than
    the silence: the work was always wasted, and until now nothing said how much.

    The twin with a member has to reach a bell, or «the empty one said nothing»
    means nothing. And `skipped_without_members` is asserted against the database's
    own count rather than a literal, because it is platform-wide — the assertion
    that would also catch `member` gaining `FORCE`
    (`aerset_worker.tenants`).
    """
    owner = await _an_account(factory)
    alone = await _a_studio(factory, owner, member=False)
    inhabited = await _a_studio(factory, owner)
    for tenant in (alone, inhabited):
        drone = await _an_aircraft(factory, tenant)
        for days_ago, height in ((3, 95), (3, None), (40, 118)):
            await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago, height=height)

    detail = await check_spot_suggestions(factory)

    # ONE notice and not two: the empty studio's identical field reached nobody.
    assert len(await _notices(factory, owner)) == 1

    async with factory() as session:
        really_empty = (
            await session.execute(
                text(
                    'SELECT count(*) FROM "organization" o WHERE NOT EXISTS '
                    '(SELECT 1 FROM member m WHERE m."organizationId" = o.id)'
                )
            )
        ).scalar_one()
    assert detail["skipped_without_members"] == really_empty >= 1


async def test_two_fields_are_two_notices(factory):
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    for days_ago in (3, 20, 40):
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago)
        await _a_takeoff(factory, tenant, drone=drone, days_ago=days_ago + 1, lat=OTHER_LAT)

    await check_spot_suggestions(factory)

    assert len(await _notices(factory, owner)) == 2


# ---------------------------------------------------------------------------
# 4 · The trap: FORCE RLS, and it is silent
# ---------------------------------------------------------------------------


@pytest.fixture
async def ordinary_reader(factory):
    """A `NOSUPERUSER NOBYPASSRLS` member of the owner: production's shape.

    On a laptop the connection role is a superuser, for which `FORCE` is not
    enforced at all, so a probe run as it would pass while the production path is
    blind. Attributes are not inherited through membership but policy targeting is,
    which is what makes this the closest reproduction available here.
    """
    role = f"probe_{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        owner = (await session.execute(text("SELECT current_user"))).scalar_one()
        await session.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await session.execute(text(f'GRANT "{owner}" TO "{role}"'))
        await session.commit()
    yield role
    async with factory() as session:
        await session.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        await session.commit()


async def test_without_the_tenant_context_nobody_flies_anywhere(factory, ordinary_reader):
    """The silent failure, made loud, from both sides."""
    owner = await _an_account(factory)
    tenant = await _a_studio(factory, owner)
    drone = await _an_aircraft(factory, tenant)
    await _a_takeoff(factory, tenant, drone=drone, days_ago=3)

    today = datetime.date.today()
    params = {
        "tenant": tenant,
        "since": today - datetime.timedelta(days=WINDOW_DAYS),
        "until": today,
    }
    probe = create_async_engine(
        URL.replace("aerset:aerset@", f"{ordinary_reader}:{PROBE_PASSWORD}@"), poolclass=None
    )
    try:
        async with probe.connect() as conn:
            blind = await conn.execute(text(_TAKEOFFS), params)
            assert blind.mappings().all() == [], (
                "with no app.tenant_id this query has to see nothing — if it sees rows, "
                "the probe role is not reproducing production and this file proves nothing"
            )
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            seeing = await conn.execute(text(_TAKEOFFS), params)
            assert len(seeing.mappings().all()) == 1
    finally:
        await probe.dispose()


async def test_without_the_AUTHOR_context_the_spots_are_invisible(factory, ordinary_reader):
    """The second context, and the one nothing else in this job needs.

    `spots_lectura` is `published OR created_by = app_current_user()`, and with no
    `app.user_id` set the second half is `NULL = NULL`. A published spot is still
    visible — which is why this probe asserts the DRAFT one and not the published
    one: forgetting `set_user_context` would silently narrow «público o del
    estudio» to «público», and only a studio's own unpublished spot can show it.
    """
    owner = await _an_account(factory)
    slug = factory.spot(f"probe-{uuid.uuid4().hex[:10]}", owner)
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO spots (id, slug, name, lat, lon, created_by, status) "
                "VALUES (gen_random_uuid(), :slug, 'Borrador', :lat, :lon, :u, 'draft')"
            ),
            {"slug": slug, "lat": FIELD_LAT, "lon": FIELD_LON, "u": owner},
        )
        await session.commit()

    params = {
        "south": FIELD_LAT - 0.01,
        "north": FIELD_LAT + 0.01,
        "west": FIELD_LON - 0.01,
        "east": FIELD_LON + 0.01,
    }
    probe = create_async_engine(
        URL.replace("aerset:aerset@", f"{ordinary_reader}:{PROBE_PASSWORD}@"), poolclass=None
    )
    try:
        async with probe.connect() as conn:
            blind = await conn.execute(text(_NEARBY_SPOTS), params)
            assert blind.mappings().all() == [], (
                "with no app.user_id an unpublished spot has to be invisible — if it is not, "
                "the probe role is not reproducing production"
            )
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": owner})
            seeing = await conn.execute(text(_NEARBY_SPOTS), params)
            assert len(seeing.mappings().all()) == 1
    finally:
        # The draft is removed by the factory's teardown, by the slug this test
        # registered — not here by `created_by`, which would also take a spot the
        # account happened to own for some other reason.
        await probe.dispose()


async def test_the_crew_query_only_asks_for_records_with_an_account(factory):
    """A freelance written down for one afternoon has no account and never will.

    Reading them all and filtering in Python would work and would carry every crew
    record of every studio through the sweep for nothing.
    """
    assert "user_id IS NOT NULL" in _CREW_WITH_ACCOUNT


# ---------------------------------------------------------------------------
# 5 · The link, which is the only thing a person actually presses
# ---------------------------------------------------------------------------


def test_the_link_carries_the_point_with_a_DOT_and_the_count():
    """A coordinate is a code to transcribe, not a quantity to read.

    It is written with a dot in every language — the written exception of
    `packages/numbers` — and the count rides along so the form can say what it was
    prefilled from. Neither is ever stored on the spot.
    """
    site = RepeatedSite(
        lat=43.39008,
        lon=-3.65015,
        flights=4,
        days=3,
        first_flown_on=datetime.date(2026, 6, 3),
        last_flown_on=datetime.date(2026, 8, 22),
        max_altitude_m=118,
        top_pilot_name=None,
    )
    assert notice_href(site) == "/studio/spots/nuevo?desde=43.39008,-3.65015&vuelos=4"
    assert site.key == site_key(site.lat, site.lon)
