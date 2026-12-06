# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly currency sweep, and the two copies it is allowed to have.

Issue **#249**, phase 7. This file answers six questions and two of them are not
about the job at all — they are about the two fragments this module had to
REPRODUCE because `apps/worker` cannot import `apps/api` (the first hard rule).

**1. The two copies say the same thing, and it is CROSSED and not trusted.**
`_MINUTES` reproduces `flight_stats._BY_PILOT`'s window and `_folded` reproduces
`flight_papers._folded`. Both are read out of the API tree as TEXT — the
`test_brand.py` discipline against `global.css` — and run over the same rows and
the same names. Two answers to «how much has this person flown lately» on two
screens of one studio is exactly what this repository writes tests to prevent.

**2. Does the RLS context get set?** `flights` and `crew_members` are FORCE ROW
LEVEL SECURITY and this job connects as the OWNER, so a query with no
`app.tenant_id` returns zero rows and **no error** — the sweep would report that
everybody is current, for the whole platform, in green. Probed with an ordinary
(`NOSUPERUSER NOBYPASSRLS`) role, because on a laptop the connection role is a
superuser for which `FORCE` is not enforced at all.

**3. Does it fire on the right person and only on them?** Below the threshold,
above it, a crew record that never flew, and two records folding to one name.

**4. Does it reach BOTH bells, and only the right one?** A crew record with an
account gets a row in `user_notifications` through the door of migration 0099; one
without gets only the studio's.

**5. Does it stop?** The key is monthly, so a second run within the month creates
nothing on either bell.

**6. Does it stay inside a studio?** Two studios, one pilot each, each notice on
its own `tenant_id`. That is the requirement of the errand.

It skips —never silently passes— when Postgres is not reachable.
"""

import ast
import datetime
import unicodedata
import uuid
from pathlib import Path

import pytest
from aerset_worker.jobs.training_currency import (
    _MINUTES,
    CURRENCY_MINUTES_90D,
    CURRENCY_WINDOW_DAYS,
    KIND,
    _folded,
    check_training_currency,
    dedupe_key,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import URL, an_owner, owning_factory

ROOT = Path(__file__).resolve().parents[3]
FLIGHT_STATS = ROOT / "apps/api/src/aerset_api/routes/flight_stats.py"
FLIGHT_PAPERS = ROOT / "apps/api/src/aerset_api/routes/flight_papers.py"

PROBE_PASSWORD = "probe"


# ---------------------------------------------------------------------------
# 0 · Reading the API tree as TEXT
# ---------------------------------------------------------------------------


def _sql_literal(path: Path, name: str) -> str:
    """The SQL of `name = text(\"\"\"…\"\"\")`, out of another application's tree.

    Read with `ast` and never with a regex: that statement is several hundred
    characters of SQL with quotes and percent signs in it, and a regex over it is a
    guard that starts failing on formatting — which teaches whoever hits it to
    weaken the comparison, and a weakened comparison is how a copy starts drifting
    for real. Importing the module is refused for the reason the header gives:
    `apps/worker` may not import `apps/api`.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            continue
        value = node.value
        assert isinstance(value, ast.Call), f"{name} is no longer a text(...) call"
        return ast.literal_eval(value.args[0])
    raise AssertionError(f"{name} no longer exists in {path.name}")


def _their_folded():
    """`flight_papers._folded`, executed from its own source and nothing else.

    The function body is taken by position out of the API tree and evaluated in a
    namespace holding `unicodedata` and nothing more, so what is compared is THEIR
    implementation and not a description of it.
    """
    tree = ast.parse(FLIGHT_PAPERS.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_folded":
            namespace: dict = {"unicodedata": unicodedata}
            # Their source, on purpose: what is compared has to be their
            # implementation and not a description of it.
            exec(ast.unparse(node), namespace)
            return namespace["_folded"]
    raise AssertionError("flight_papers._folded no longer exists")


def test_the_fold_is_the_one_the_papers_use():
    """The bridge between a typed name and a person's record, character for character.

    A fold that drifts does not raise: it stops matching a crew record, and then the
    sweep silently says nothing about a pilot who has stopped flying — which is the
    finding it exists to produce. The names below are the ones that decide it: the
    accents, the double space, the case, and the ORDER of the surnames, which is
    data in Spanish and which neither implementation may rearrange.
    """
    theirs = _their_folded()
    for name in (
        "Lucía  Ortega",
        "LUCIA ORTEGA",
        "Ortega Lucía",
        "  ana  garcía  lópez ",
        "Ana Garcia Lopez",
        "",
        None,
    ):
        assert _folded(name) == theirs(name), name


# ---------------------------------------------------------------------------
# The database
# ---------------------------------------------------------------------------


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (see `conftest.py`).

    Until 2026-09-12 an autouse fixture ran `DELETE FROM notifications WHERE kind =
    'TRAINING_CURRENCY'` and the same statement over `user_notifications` — every
    studio's notice AND every PERSON's on the platform. Measured that day against a
    canary in a studio of its own with an account of its own: both went. Neither
    bought anything, because `_studio_notices` reads `WHERE tenant_id = :t` and
    `_pilot_notices` reads `WHERE user_id = :u`, so a stranger's bell was already
    invisible to them — and the accounts this file mints were never removed at all.
    """
    async with owning_factory(
        probes=("SELECT 1 FROM user_notifications LIMIT 0",),
        reason="Postgres o la migración 0099 no están disponibles",
    ) as owned:
        yield owned


async def _a_studio(factory, name: str = "Estudio", *, owner: bool = True) -> str:
    """A studio of its own per test, REMEMBERED so the teardown can name it.

    Since wave 80 the sweep only opens studios somebody is INSIDE, so the member is
    not decoration: without it this studio is skipped and every assertion below would
    pass on an empty result. `an_owner` lives in `conftest.py` so the three suites
    that needed one do not each grow their own.
    """
    tenant = factory.studio(f"crew-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :n, :t)"),
            {"t": tenant, "n": name},
        )
        await session.commit()
    if owner:
        await an_owner(factory, tenant)
    return tenant


async def _an_account(factory, *, language: str | None = None) -> str:
    """An account, REMEMBERED: `DELETE FROM "user"` is what removes its `user_notifications`."""
    user_id = factory.account(f"u-{uuid.uuid4().hex[:12]}")
    async with factory() as session:
        await session.execute(
            text(
                'INSERT INTO "user" (id, name, email, "emailVerified", "createdAt", '
                '  "updatedAt", "preferredLanguage") '
                "VALUES (:id, 'Piloto', :mail, true, now(), now(), :lang)"
            ),
            {"id": user_id, "mail": f"{user_id}@example.test", "lang": language},
        )
        await session.commit()
    return user_id


async def _a_pilot(
    factory, tenant: str, *, first: str, surname: str | None = None, user_id: str | None = None
) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, first_surname, user_id) "
                "VALUES (gen_random_uuid(), :t, :f, :s, :u) RETURNING id"
            ),
            {"t": tenant, "f": first, "s": surname, "u": user_id},
        )
        crew_id = row.scalar_one()
        await session.commit()
    return str(crew_id)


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


async def _a_flight(
    factory, tenant: str, *, drone: str, pilot: str, minutes: int, days_ago: int
) -> None:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "  pilot_name) VALUES (gen_random_uuid(), :t, :e, :d, :m, :p)"
            ),
            {
                "t": tenant,
                "e": drone,
                "d": datetime.date.today() - datetime.timedelta(days=days_ago),
                "m": minutes,
                "p": pilot,
            },
        )
        await session.commit()


async def _studio_notices(factory, tenant: str) -> list[dict]:
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT title, body, dedupe_key FROM notifications "
                "WHERE tenant_id = :t AND kind = :k ORDER BY dedupe_key"
            ),
            {"t": tenant, "k": KIND},
        )
        return [dict(r) for r in rows.mappings()]


async def _pilot_notices(factory, user_id: str) -> list[dict]:
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT title, body, dedupe_key FROM user_notifications "
                "WHERE user_id = :u AND kind = :k ORDER BY dedupe_key"
            ),
            {"u": user_id, "k": KIND},
        )
        return [dict(r) for r in rows.mappings()]


# ---------------------------------------------------------------------------
# 1 · The copy of the panel's figure
# ---------------------------------------------------------------------------


async def test_the_minutes_are_the_SAME_the_fleet_panel_publishes(factory):
    """The cross that makes reproducing `_BY_PILOT` acceptable.

    Both statements are run over the same rows, in the same window, and have to
    agree to the minute. What each one is FOR differs — the panel publishes three
    windows and a top, this needs one and everybody — so the two are not textually
    equal and never will be; what may not differ is the answer.

    The API's statement is read as TEXT out of its own tree, so the day somebody
    changes the panel's window or its `btrim`, this file goes red instead of the
    two screens quietly disagreeing about the same pilot.
    """
    theirs = _sql_literal(FLIGHT_STATS, "_BY_PILOT")
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    # Inside the window, on its far edge, and outside it — plus the two shapes the
    # panel's conditions exist for: a blank name and a flight with no duration.
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=20, days_ago=1)
    await _a_flight(
        factory, tenant, drone=drone, pilot="ANA  GARCÍA", minutes=15, days_ago=CURRENCY_WINDOW_DAYS
    )
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        pilot="Ana García",
        minutes=99,
        days_ago=CURRENCY_WINDOW_DAYS + 1,
    )
    await _a_flight(factory, tenant, drone=drone, pilot="   ", minutes=30, days_ago=2)
    await _a_flight(factory, tenant, drone=drone, pilot="Bruno Ruiz", minutes=0, days_ago=3)

    today = datetime.date.today()
    since = today - datetime.timedelta(days=CURRENCY_WINDOW_DAYS)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        mine = {
            r["pilot_name"]: (int(r["flights"]), int(r["minutes"]))
            for r in (
                await session.execute(
                    text(_MINUTES), {"tenant": tenant, "since": since, "until": today}
                )
            ).mappings()
        }
        panel = {
            r["pilot_name"]: (int(r["flights_365"]), int(r["minutes_365"]))
            for r in (
                await session.execute(
                    text(theirs),
                    {
                        "tenant": tenant,
                        "d30": today,
                        "d90": today,
                        # The panel's widest window is the parameter this one uses
                        # as its only one — that is the whole of what is being
                        # crossed, so it is bound to the same date.
                        "d365": since,
                        "to": today,
                        "cap": 100,
                    },
                )
            ).mappings()
        }
    assert mine == panel, f"the sweep and the panel disagree\nsweep: {mine}\npanel: {panel}"
    # And the substance, so the cross cannot pass by both being empty.
    assert mine, "neither statement returned anything: the probe is measuring nothing"
    assert "   " not in mine
    assert mine["Ana García"] == (1, 20) and mine["ANA  GARCÍA"] == (1, 15)


# ---------------------------------------------------------------------------
# 2 · The RLS context
# ---------------------------------------------------------------------------


@pytest.fixture
async def ordinary_reader(factory):
    """A `NOSUPERUSER NOBYPASSRLS` role that inherits the owner's tables.

    Without it the probe below cannot go red on this laptop: the local connection
    role is a superuser with `BYPASSRLS`, so `FORCE ROW LEVEL SECURITY` is not
    enforced against it at all. Same technique and same reason as
    `test_battery_health_sweep.py::ordinary_reader`.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"crew_probe_{mark}"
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


async def test_without_the_tenant_context_everybody_looks_current(factory, ordinary_reader):
    """The silent failure, made loud, from both sides."""
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=20, days_ago=1)

    today = datetime.date.today()
    params = {
        "tenant": tenant,
        "since": today - datetime.timedelta(days=CURRENCY_WINDOW_DAYS),
        "until": today,
    }
    probe = create_async_engine(
        URL.replace("aerset:aerset@", f"{ordinary_reader}:{PROBE_PASSWORD}@"), poolclass=None
    )
    try:
        async with probe.connect() as conn:
            blind = await conn.execute(text(_MINUTES), params)
            assert blind.mappings().all() == [], (
                "with no app.tenant_id this query has to see nothing — if it sees rows, "
                "the probe role is not reproducing production and this file proves nothing"
            )
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            seeing = await conn.execute(text(_MINUTES), params)
            assert len(seeing.mappings().all()) == 1
    finally:
        await probe.dispose()


# ---------------------------------------------------------------------------
# 3 · Who is told and who is not
# ---------------------------------------------------------------------------


async def test_a_pilot_below_the_reference_is_reported_to_the_studio(factory):
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    crew = await _a_pilot(factory, tenant, first="Ana", surname="García")
    await _a_flight(factory, tenant, drone=drone, pilot="ana  garcía", minutes=12, days_ago=5)

    await check_training_currency(factory)

    notices = await _studio_notices(factory, tenant)
    assert len(notices) == 1, notices
    assert notices[0]["dedupe_key"].startswith(f"currency:{crew}:")
    body = notices[0]["body"]
    assert "Ana García" in body
    assert "12" in body and str(CURRENCY_MINUTES_90D) in body
    # The destination form of #223, in the sentence and not in a footnote.
    assert "Según los vuelos anotados" in body
    assert "1 vuelo" in body


async def test_a_pilot_above_the_reference_is_not_reported(factory):
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    await _a_pilot(factory, tenant, first="Ana", surname="García")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        pilot="Ana García",
        minutes=CURRENCY_MINUTES_90D,
        days_ago=5,
    )

    await check_training_currency(factory)
    assert await _studio_notices(factory, tenant) == []


async def test_a_crew_record_that_never_flew_is_not_a_currency_finding(factory):
    """An observer ficha has zero minutes for a reason that is not recency, and
    telling them so is how a warning system teaches people to close the panel."""
    tenant = await _a_studio(factory)
    await _a_pilot(factory, tenant, first="Observador", surname="Sin Vuelos")

    await check_training_currency(factory)
    assert await _studio_notices(factory, tenant) == []


async def test_two_crew_records_with_one_name_match_NOTHING(factory):
    """`flight_papers.py`'s rule, applied where it decides who gets told.

    Attributing hours by picking one of two identically-named people is worse than
    saying nothing, and the failure would be invisible: the notice would be correct
    in every visible detail and be about somebody else.
    """
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    await _a_pilot(factory, tenant, first="Ana", surname="García")
    await _a_pilot(factory, tenant, first="ANA", surname="garcia")
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=10, days_ago=5)

    await check_training_currency(factory)
    assert await _studio_notices(factory, tenant) == []


async def test_flights_outside_the_window_do_not_count(factory):
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    await _a_pilot(factory, tenant, first="Ana", surname="García")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        pilot="Ana García",
        minutes=CURRENCY_MINUTES_90D * 3,
        days_ago=CURRENCY_WINDOW_DAYS + 1,
    )
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=5, days_ago=1)

    await check_training_currency(factory)

    notices = await _studio_notices(factory, tenant)
    assert len(notices) == 1
    # Five minutes, not the two hundred and seventy-five of the flight outside it.
    assert " 5 minutos" in notices[0]["body"], notices[0]["body"]


# ---------------------------------------------------------------------------
# 4 · The two bells
# ---------------------------------------------------------------------------


async def test_the_pilots_own_bell_gets_it_in_the_PILOTS_language(factory):
    """`user_notifications` through the one door of migration 0099, in the person's
    own language — while the studio's row is written in the default, because a
    studio's panel is Spanish. That asymmetry is why there are four sentences."""
    tenant = await _a_studio(factory, name="Estudio Bruno")
    drone = await _an_aircraft(factory, tenant)
    account = await _an_account(factory, language="en")
    await _a_pilot(factory, tenant, first="Ana", surname="García", user_id=account)
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=8, days_ago=2)

    detail = await check_training_currency(factory)

    studio = await _studio_notices(factory, tenant)
    mine = await _pilot_notices(factory, account)
    assert len(studio) == 1 and len(mine) == 1
    assert detail["pilot_notices"] >= 1
    assert "Según los vuelos anotados" in studio[0]["body"]
    assert "Per the flights on record" in mine[0]["body"], mine[0]["body"]
    # The studio's NAME and never its identifier: a tenant id in somebody's inbox
    # says nothing and travels.
    assert "Estudio Bruno" in mine[0]["body"]
    assert tenant not in mine[0]["body"]


async def test_a_pilot_with_no_account_gets_only_the_studios_bell(factory):
    """The normal case: a freelance written down for one afternoon has no account
    and is not going to have one (`models.CrewMember`)."""
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    await _a_pilot(factory, tenant, first="Ana", surname="García")
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=8, days_ago=2)

    detail = await check_training_currency(factory)
    assert len(await _studio_notices(factory, tenant)) == 1
    assert detail["without_account"] >= 1


# ---------------------------------------------------------------------------
# 5 · It stops
# ---------------------------------------------------------------------------


async def test_a_second_run_within_the_month_creates_nothing_on_either_bell(factory):
    """The key is monthly on purpose: the sweep is weekly, and four copies of one
    sentence about a fact that moves on the scale of a season is noise."""
    tenant = await _a_studio(factory)
    drone = await _an_aircraft(factory, tenant)
    account = await _an_account(factory)
    await _a_pilot(factory, tenant, first="Ana", surname="García", user_id=account)
    await _a_flight(factory, tenant, drone=drone, pilot="Ana García", minutes=8, days_ago=2)

    await check_training_currency(factory)
    await check_training_currency(factory)

    assert len(await _studio_notices(factory, tenant)) == 1
    assert len(await _pilot_notices(factory, account)) == 1


def test_the_key_carries_the_month_and_not_the_week():
    """The property that makes the paragraph above true, without a database.

    A key with the week in it would produce four rows a month; one with no date at
    all would say it once in the life of the studio. This pins the middle.
    """
    from aerset_worker.jobs.training_currency import CurrencyFinding

    finding = CurrencyFinding(
        tenant_id="t", crew_member_id="c", user_id=None, display_name="Ana", minutes=0, flights=0
    )
    first = dedupe_key(finding, datetime.date(2026, 3, 2))
    same_month = dedupe_key(finding, datetime.date(2026, 3, 30))
    next_month = dedupe_key(finding, datetime.date(2026, 4, 1))
    assert first == same_month
    assert first != next_month


# ---------------------------------------------------------------------------
# 6 · Two studios
# ---------------------------------------------------------------------------


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory):
    """The wave-80 `WHERE`, and the one of the six where skipping had to be argued.

    This job writes TWO bells and the second one —the pilot's own— is the only one
    of the six sweeps that can reach somebody who is not a member of the studio: a
    `crew_members` row pointing at an account. So the twin below carries exactly
    that shape, a crew record with a linked account, in the studio nobody is inside:
    **neither** bell may be written.

    It is still correct, and the reason is structural rather than hopeful (the
    argument is in `aerset_worker.tenants`): a crew record can only be written
    from inside the studio, and no door of this product empties a studio that ever
    had a member — the last owner cannot be removed, the only member cannot leave,
    and `app_delete_account` takes the organization WITH the person when she is
    alone in it. A studio with no member never had one, so it has no crew either.

    The inhabited twin is what stops this from being a test that «zero happened»,
    and `skipped_without_members` is asserted against the database's own count
    because it is platform-wide.
    """
    alone = await _a_studio(factory, owner=False)
    inhabited = await _a_studio(factory)
    pilots = {}
    for tenant in (alone, inhabited):
        drone = await _an_aircraft(factory, tenant)
        account = await _an_account(factory)
        pilots[tenant] = account
        await _a_pilot(factory, tenant, first="Ana", surname="García", user_id=account)
        await _a_flight(factory, tenant, drone=drone, pilot="ana  garcía", minutes=12, days_ago=5)

    detail = await check_training_currency(factory)

    assert await _studio_notices(factory, alone) == []
    assert await _pilot_notices(factory, pilots[alone]) == []
    assert len(await _studio_notices(factory, inhabited)) == 1
    assert len(await _pilot_notices(factory, pilots[inhabited])) == 1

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


async def test_each_studios_notice_lands_on_its_own_tenant(factory):
    """The requirement of the errand. `notifications` is FORCE with a tenant policy
    in both directions, so a row written under the wrong context lands in the wrong
    studio's panel with no error anywhere."""
    first = await _a_studio(factory, name="Estudio Uno")
    second = await _a_studio(factory, name="Estudio Dos")
    for tenant, name in ((first, "Ana"), (second, "Bruno")):
        drone = await _an_aircraft(factory, tenant)
        await _a_pilot(factory, tenant, first=name, surname="Piloto")
        await _a_flight(factory, tenant, drone=drone, pilot=f"{name} Piloto", minutes=7, days_ago=4)

    detail = await check_training_currency(factory)

    ours = await _studio_notices(factory, first)
    theirs = await _studio_notices(factory, second)
    assert len(ours) == 1 and len(theirs) == 1
    assert "Ana Piloto" in ours[0]["body"] and "Bruno" not in ours[0]["body"]
    assert "Bruno Piloto" in theirs[0]["body"] and "Ana" not in theirs[0]["body"]
    # `crew` is what was LOOKED at: a zero there with tenants above it is the silent
    # failure of the RLS context.
    assert detail["crew"] >= 2
    assert detail["window_days"] == CURRENCY_WINDOW_DAYS
