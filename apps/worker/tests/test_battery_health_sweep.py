# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nightly battery warning: does it see anything, and does it shut up?

Issue **#245**, phase 4, migration **0108**. Four questions this file answers and
nothing else does:

**1. Does the RLS context actually get set?** `flights` and `equipment` are FORCE
ROW LEVEL SECURITY and this job connects as the OWNER, so a `SELECT` with no
`app.tenant_id` returns zero rows and **no error** — the job would report «all
clear» for every studio on the platform, every night, in green. That is the worst
possible failure for a warning system, so it is probed from BOTH sides: the job
finds the pack, and the same query without the context finds nothing.

**2. Does it warn on the right pack and only on it?** One pack over the spread
threshold, one under, one below the health floor, one retired. The counts are what
distinguish a working threshold from a job that warns about everything.

**3. Does it stop warning?** The `dedupe_key` is `battery:{id}:{reason}` with no
date in it, so a second run has to create NOTHING. A daily job that inserts a row
per run buries the real warning inside a week.

**4. Does it stay inside a studio?** Two studios, one pack each, both over the
threshold: each notification has to land on its own `tenant_id`.

It skips —never silently passes— when the database or migration 0108 is not there.
"""

import datetime
import uuid

import pytest
import structlog.testing
from aerset_worker.jobs.battery_health_sweep import (
    _LATEST_PER_BATTERY,
    KIND,
    REASON_DEVIATION,
    REASON_HEALTH,
    SEVERITY,
    check_battery_health,
    spanish_number,
)
from sqlalchemy import text

from aerset_domain.djilog import CELL_DEVIATION_ALERT_V, HEALTH_ALERT_PCT
from tests.conftest import an_owner, owning_factory


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (see `conftest.py`).

    Until 2026-09-12 an autouse fixture ran `DELETE FROM notifications WHERE kind =
    'BATTERY_HEALTH'` here — every studio's battery notice on the platform, measured
    that day against a canary planted in a studio of its own: it went. It bought
    nothing, because every assertion below reads `WHERE tenant_id = :t`, so a
    stranger's notice was already invisible to them; and it left the studios behind,
    1.396 `bat-…` of them in the local database by the time this was written, which is
    also why one test of this file took 71 s — the job walks EVERY tenant.
    """
    async with owning_factory(
        probes=("SELECT 1 FROM flight_tags LIMIT 0",),
        reason="Postgres o la migración 0108 no están disponibles",
    ) as owned:
        yield owned


async def _a_studio(factory, *, owner: bool = True) -> str:
    """A studio of its own per test, REMEMBERED so the teardown can name it.

    The job walks EVERY tenant, so a shared studio would make one test's packs
    another's warnings — and a studio nobody removes makes the next run slower for
    ever.

    Since wave 80 the sweep only opens studios somebody is INSIDE, so the member is
    not decoration: without it this studio is skipped and every assertion below would
    pass on an empty result. `an_owner` lives in `conftest.py` so the three suites
    that needed one do not each grow their own.
    """
    tenant = factory.studio(f"bat-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.commit()
    if owner:
        await an_owner(factory, tenant)
    return tenant


async def _kit(
    factory,
    tenant: str,
    *,
    category: str,
    model: str,
    serial: str | None = None,
    status="OPERATIONAL",
) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, status) "
                "VALUES (gen_random_uuid(), :t, :c, 'DJI', :m, :s, :st) RETURNING id"
            ),
            {"t": tenant, "c": category, "m": model, "s": serial, "st": status},
        )
        equipment_id = row.scalar_one()
        await session.commit()
    return str(equipment_id)


async def _a_flight(
    factory,
    tenant: str,
    *,
    drone: str,
    battery: str | None = None,
    flown_on: str = "2026-05-31",
    deviation: float | None = None,
    full: int | None = None,
    designed: int | None = None,
    cycles: int | None = None,
) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "  battery_id, battery_max_cell_deviation_v, battery_full_capacity_mah, "
                "  battery_designed_capacity_mah, battery_cycles) "
                "VALUES (gen_random_uuid(), :t, :e, :d, 12, :b, :dev, :f, :des, :c) "
                "RETURNING id"
            ),
            {
                "t": tenant,
                "e": drone,
                "d": datetime.date.fromisoformat(flown_on),
                "b": battery,
                "dev": deviation,
                "f": full,
                "des": designed,
                "c": cycles,
            },
        )
        flight_id = row.scalar_one()
        await session.commit()
    return str(flight_id)


#: The password of the probe role. It exists for a second and never leaves this
#: file, exactly like `test_dji_import.py::PROBE_PASSWORD`.
PROBE_PASSWORD = "probe"


@pytest.fixture
async def ordinary_reader(factory):
    """A `NOSUPERUSER NOBYPASSRLS` role that inherits the owner's tables.

    **Without it the RLS probe below cannot go red on this laptop**, and that is
    measured rather than assumed: in local development the connection role is
    `aerset`, which is `SUPERUSER` with `BYPASSRLS`, so `FORCE ROW LEVEL SECURITY`
    is not enforced against it at all — every policy is skipped and a query with no
    tenant context returns EVERY studio's rows. A probe run as that role would
    assert «it sees nothing» and fail for the right reason on a laptop while proving
    nothing about production, where the worker is the owner and not a superuser.

    So the probe borrows `test_dji_import.py::ordinary_owner`'s technique: a role
    with the owner GRANTed to it — so it reaches the tables — and without the two
    attributes that skip the frontier.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"bat_probe_{mark}"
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


async def _as_the_reader(factory, role: str, *, context: str | None, ask_for: str) -> list[dict]:
    """The job's OWN statement, run as a role the frontier applies to.

    **`context` and `ask_for` are two arguments on purpose, and separating them is
    what makes the probe able to go red.** The query filters `tenant_id` in its own
    `WHERE` — the code filters and the policy is the backstop — so passing the same
    value to both would make «no rows» the answer whether the frontier held or not:
    the `WHERE` alone would produce it. The probe therefore asks for a studio it
    names (`ask_for`) while setting a context that is somebody else's or nothing at
    all (`context`), which is the only arrangement in which the policy is the thing
    being measured.

    `SET LOCAL ROLE` inside the transaction, so the switch dies with it; the query is
    `_LATEST_PER_BATTERY` itself and not a copy, so this probe cannot drift from what
    the job runs.
    """
    async with factory() as session:
        await session.execute(text(f'SET LOCAL ROLE "{role}"'))
        if context is not None:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": context}
            )
        rows = (
            (await session.execute(text(_LATEST_PER_BATTERY), {"tenant": ask_for})).mappings().all()
        )
        out = [dict(r) for r in rows]
        await session.rollback()
    return out


async def _notices(factory, tenant: str) -> list[dict]:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        rows = (
            await session.execute(
                text(
                    "SELECT kind, severity, title, body, href, dedupe_key FROM notifications "
                    "WHERE tenant_id = :t ORDER BY dedupe_key"
                ),
                {"t": tenant},
            )
        ).mappings()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 1 · The RLS context, from both sides
# ---------------------------------------------------------------------------


async def test_without_the_tenant_context_the_query_sees_nothing(factory, ordinary_reader) -> None:
    """The silent failure this job's whole shape exists against.

    A `SELECT` with no `app.tenant_id` returns zero rows and NO error, so the job
    would run green and warn nobody, for ever.

    Both directions, because a probe that cannot go red proves nothing — the family
    of failure migrations 0021 and 0048 already cost this repository months of green.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack", serial="BAT-RLS")
    await _a_flight(
        factory, tenant, drone=drone, battery=pack, deviation=CELL_DEVIATION_ALERT_V + 0.01
    )

    blind = await _as_the_reader(factory, ordinary_reader, context=None, ask_for=tenant)
    assert blind == [], (
        "the query found rows with no tenant context: FORCE is not being enforced, and "
        "this job would report «all clear» for every studio on the platform"
    )

    seeing = await _as_the_reader(factory, ordinary_reader, context=tenant, ask_for=tenant)
    assert len(seeing) == 1
    assert str(seeing[0]["equipment_id"]) == pack


async def test_a_studios_pack_is_invisible_to_ANOTHER_studios_context(
    factory, ordinary_reader
) -> None:
    """The frontier itself, and not just its absence.

    The probe above shows «no context, no rows». This one shows «somebody else's
    context, no rows», which is the property the per-tenant loop actually depends on:
    the two are different failures and only the second is a leak.
    """
    first, second = await _a_studio(factory), await _a_studio(factory)
    drone = await _kit(factory, first, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, first, category="BATTERY", model="Pack", serial="BAT-MINE")
    await _a_flight(
        factory, first, drone=drone, battery=pack, deviation=CELL_DEVIATION_ALERT_V + 0.01
    )

    # The second studio's context, asking for the first studio's rows: this is the
    # leak, and it is the one the per-tenant loop depends on not existing.
    assert await _as_the_reader(factory, ordinary_reader, context=second, ask_for=first) == []
    assert len(await _as_the_reader(factory, ordinary_reader, context=first, ask_for=first)) == 1


# ---------------------------------------------------------------------------
# 2 · The right pack, and only it
# ---------------------------------------------------------------------------


async def test_it_warns_about_the_pack_over_the_threshold_and_not_the_one_under(
    factory,
) -> None:
    """Two packs, one warning. A job that warned about both would pass a test with
    one pack in it."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    bad = await _kit(factory, tenant, category="BATTERY", model="Pack malo", serial="BAT-BAD")
    good = await _kit(factory, tenant, category="BATTERY", model="Pack bueno", serial="BAT-OK")
    await _a_flight(
        factory, tenant, drone=drone, battery=bad, deviation=CELL_DEVIATION_ALERT_V + 0.005
    )
    # 0,070 V is the WORST of the owner's thirty-five real flights, so this is the
    # hardest «do not warn» there is: the healthiest fleet's worst day.
    await _a_flight(factory, tenant, drone=drone, battery=good, deviation=0.070)

    await check_battery_health(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1, [n["dedupe_key"] for n in notices]
    assert notices[0]["dedupe_key"] == f"battery:{bad}:{REASON_DEVIATION}"
    assert notices[0]["kind"] == KIND
    assert notices[0]["severity"] == SEVERITY[REASON_DEVIATION] == "WARN"
    assert notices[0]["href"] == "/studio/equipo"
    assert "Pack malo" in notices[0]["title"]
    # The figures ARE the message: without them there is nothing to act on. The
    # comma is Spanish because this row is text by the time anybody reads it.
    assert spanish_number(CELL_DEVIATION_ALERT_V + 0.005, 3) in notices[0]["body"]
    assert spanish_number(CELL_DEVIATION_ALERT_V, 3) in notices[0]["body"]
    assert "31/05/2026" in notices[0]["body"]


async def test_it_warns_below_the_health_floor_with_the_capacities_in_the_sentence(
    factory,
) -> None:
    """The other reason, and the one whose figures a person acts on.

    1.900 of 2.450 mAh is 77,6 %, below the 80 % floor. The measured pack in service
    is at 84,4 %, so this is a pack that has gone further than anything the fleet
    has shown.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack viejo", serial="BAT-OLD")
    await _a_flight(factory, tenant, drone=drone, battery=pack, full=1900, designed=2450, cycles=42)

    await check_battery_health(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1
    assert notices[0]["dedupe_key"] == f"battery:{pack}:{REASON_HEALTH}"
    assert notices[0]["severity"] == SEVERITY[REASON_HEALTH] == "INFO"
    assert "77,6" in notices[0]["body"]
    assert "1900" in notices[0]["body"] and "2450" in notices[0]["body"]
    assert "42" in notices[0]["body"]


async def test_a_pack_at_the_measured_floor_of_the_real_fleet_is_NOT_warned_about(
    factory,
) -> None:
    """84,6 % is the owner's oldest pack in May 2026, and it still flies.

    This is the assertion that makes the floor a decision rather than a number: a
    threshold at 85 % would have warned about kit in normal service on the day it
    shipped.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack real", serial="BAT-REAL")
    await _a_flight(factory, tenant, drone=drone, battery=pack, full=2073, designed=2450)

    await check_battery_health(factory)
    assert await _notices(factory, tenant) == []


async def test_a_pack_with_no_designed_capacity_is_not_warned_about_at_zero_per_cent(
    factory,
) -> None:
    """Measured in 1 of the owner's 35 records: no `SmartBatteryStatic`, no
    denominator. A `health_pct` that answered 0 would warn about every such pack,
    which is the failure the derived property exists to prevent."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack sin diseño", serial="BAT-ND")
    await _a_flight(factory, tenant, drone=drone, battery=pack, full=3744, designed=None)

    await check_battery_health(factory)
    assert await _notices(factory, tenant) == []


async def test_a_retired_pack_is_not_warned_about(factory) -> None:
    """`status = 'RETIRED'` is the operator saying it is out of service. Telling them
    their retired battery has lost capacity is how a warning system teaches people to
    close the panel."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(
        factory,
        tenant,
        category="BATTERY",
        model="Pack retirado",
        serial="BAT-RET",
        status="RETIRED",
    )
    await _a_flight(
        factory, tenant, drone=drone, battery=pack, deviation=CELL_DEVIATION_ALERT_V + 0.05
    )

    await check_battery_health(factory)
    assert await _notices(factory, tenant) == []


async def test_a_flight_with_no_battery_linked_warns_about_nothing(factory) -> None:
    """The probe of the join: a pack the record named but nobody catalogued has no
    row to warn about, and the job must not invent one."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    await _a_flight(
        factory, tenant, drone=drone, battery=None, deviation=CELL_DEVIATION_ALERT_V + 0.05
    )

    await check_battery_health(factory)
    assert await _notices(factory, tenant) == []


async def test_the_last_flight_decides_and_not_the_worst_ever(factory) -> None:
    """A pack that had one bad flight in 2022 and has been fine since is fine.

    The API's `battery_health` route asks the same question of the same rows, which
    is what stops the panel and the notification disagreeing about one pack.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack curado", serial="BAT-CUR")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        battery=pack,
        flown_on="2022-10-12",
        deviation=CELL_DEVIATION_ALERT_V + 0.05,
    )
    await _a_flight(
        factory, tenant, drone=drone, battery=pack, flown_on="2026-05-31", deviation=0.030
    )

    await check_battery_health(factory)
    assert await _notices(factory, tenant) == []


async def test_a_newer_flight_that_reported_nothing_does_not_erase_the_cycle_count(
    factory,
) -> None:
    """`array_agg … FILTER … [1]` and not `DISTINCT ON`, which is the point of that
    query: the newest flight that ANSWERED each figure, not the newest flight."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack hueco", serial="BAT-GAP")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        battery=pack,
        flown_on="2026-05-01",
        full=1900,
        designed=2450,
        cycles=42,
    )
    await _a_flight(factory, tenant, drone=drone, battery=pack, flown_on="2026-05-31")

    await check_battery_health(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1
    assert "77,6" in notices[0]["body"], "the health of the flight before was lost"
    assert "42" in notices[0]["body"], "the cycle count of the flight before was lost"


# ---------------------------------------------------------------------------
# 3 · It stops warning
# ---------------------------------------------------------------------------


async def test_a_second_run_creates_nothing(factory) -> None:
    """Once per pack and per reason, for as long as the row is there.

    A capacity does not come back, so «se acerca» and «ya está» are not two stages of
    one fact — which is why the key carries no date and no stage, unlike
    `document_expiry`'s.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack ruido", serial="BAT-NOISE")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        battery=pack,
        deviation=CELL_DEVIATION_ALERT_V + 0.01,
        full=1900,
        designed=2450,
    )

    await check_battery_health(factory)
    first = await _notices(factory, tenant)
    # BOTH reasons on one pack, which is also the assertion that they are two rows
    # and not one: the two have different severities and different ways out.
    assert {n["dedupe_key"] for n in first} == {
        f"battery:{pack}:{REASON_DEVIATION}",
        f"battery:{pack}:{REASON_HEALTH}",
    }

    for _ in range(3):
        await check_battery_health(factory)
    assert await _notices(factory, tenant) == first


# ---------------------------------------------------------------------------
# 4 · It stays inside a studio
# ---------------------------------------------------------------------------


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory) -> None:
    """The wave-80 `WHERE`, both halves, against the same pack in two studios.

    The twin is the whole test: an assertion that an empty studio produced nothing
    is worth nothing on its own —zero is what a broken job produces too— so the
    identical pack is put in a studio somebody is inside, and that one has to warn.

    And the COUNT is asserted against the database rather than against a literal:
    `skipped_without_members` is platform-wide, so the honest assertion is «it
    equals how many member-less studios there really are», which is also the shape
    that would catch `member` gaining `FORCE` (every studio would be reported as
    empty). See `aerset_worker.tenants`.
    """
    alone = await _a_studio(factory, owner=False)
    inhabited = await _a_studio(factory)
    for tenant in (alone, inhabited):
        drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
        pack = await _kit(factory, tenant, category="BATTERY", model="Pack malo", serial="BAT-BAD")
        await _a_flight(
            factory, tenant, drone=drone, battery=pack, deviation=CELL_DEVIATION_ALERT_V + 0.005
        )

    with structlog.testing.capture_logs() as lines:
        await check_battery_health(factory)

    assert await _notices(factory, alone) == []
    assert len(await _notices(factory, inhabited)) == 1

    async with factory() as session:
        really_empty = (
            await session.execute(
                text(
                    'SELECT count(*) FROM "organization" o WHERE NOT EXISTS '
                    '(SELECT 1 FROM member m WHERE m."organizationId" = o.id)'
                )
            )
        ).scalar_one()
    report = next(line for line in lines if line["event"] == "battery_health_checked")
    assert report["skipped_without_members"] == really_empty >= 1


async def test_two_studios_each_get_their_own_warning(factory) -> None:
    """Both over the threshold, both with the SAME serial: a crossing here would not
    look like a bug in one studio's data."""
    first, second = await _a_studio(factory), await _a_studio(factory)
    packs = {}
    for tenant in (first, second):
        drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro")
        packs[tenant] = await _kit(
            factory, tenant, category="BATTERY", model="Pack", serial="BAT-SAME"
        )
        await _a_flight(
            factory,
            tenant,
            drone=drone,
            battery=packs[tenant],
            deviation=CELL_DEVIATION_ALERT_V + 0.02,
        )

    await check_battery_health(factory)

    for tenant in (first, second):
        notices = await _notices(factory, tenant)
        assert [n["dedupe_key"] for n in notices] == [f"battery:{packs[tenant]}:{REASON_DEVIATION}"]


# ---------------------------------------------------------------------------
# 5 · The formatting that reaches a person
# ---------------------------------------------------------------------------


def test_the_figures_are_written_the_way_a_spanish_reader_writes_them() -> None:
    """The comma, and it is done HERE and not by `packages/numbers`.

    That one governs what a browser draws; a `notifications` row is text by the time
    anybody reads it, so a `0.09 V` inside a Spanish sentence would ship as that.
    """
    assert spanish_number(0.09, 3) == "0,090"
    assert spanish_number(84.6, 1) == "84,6"
    assert spanish_number(HEALTH_ALERT_PCT, 0) == "80"


@pytest.mark.parametrize("bad", [None, "no", object()])
def test_the_formatting_never_raises_inside_a_nightly_job(bad) -> None:
    """A missing or odd figure has to give an ugly sentence, never an exception:
    there is nobody here to catch one."""
    assert spanish_number(bad, 3) == "—"
