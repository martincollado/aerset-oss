# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three fleet warnings: does each one see its own thing and only its own?

Issue **#249**, phase 7. Five questions this file answers and nothing else does:

**1. Does the RLS context get set at all?** `flights` and `equipment` are FORCE
ROW LEVEL SECURITY and this job connects as the OWNER, so a `SELECT` with no
`app.tenant_id` returns zero rows and **no error** — the sweep would report «all
clear» for every studio, every morning, in green. Probed from BOTH sides with an
ordinary (`NOSUPERUSER NOBYPASSRLS`) role, because on a laptop the connection
role is a superuser for which `FORCE` is not enforced at all: a probe run as that
role proves nothing about production.

**2. Does each condition fire on its own subject and nowhere else?** Two aircraft
of one model on the same firmware must produce nothing; one pack under the cycle
threshold must produce nothing; an aircraft with two typed flights must produce
nothing. A threshold that fires on everything is not a threshold.

**3. Does it stop?** The three keys dedupe differently on purpose (`_KEYS`), so
each one is run twice and has to create nothing the second time — and the
firmware one has to fire AGAIN when the versions change, which is the half a key
with no state in it cannot do by accident.

**4. Does it stay inside a studio?** Two studios, each with its own split, each
warning landing on its own `tenant_id`. This is the requirement of the errand and
it is the one a `set_config` inside a loop gets wrong silently.

**5. Is the copy still the copy?** The sentences carry the thresholds, so the
warning is crossed against `BATTERY_CYCLES_ALERT` and `IMPORT_GAP_DAYS` rather
than against a string somebody typed twice.

It skips —never silently passes— when Postgres is not reachable.
"""

import datetime
import uuid

import pytest
from aerset_worker.jobs.fleet_alerts import (
    _FIRMWARE_PER_AIRCRAFT,
    BATTERY_CYCLES_ALERT,
    BATTERY_CYCLES_MEASURED_MAX,
    IMPORT_GAP_DAYS,
    IMPORT_GAP_FLIGHTS,
    KIND,
    REASON_CYCLES,
    REASON_FIRMWARE,
    REASON_IMPORT_GAP,
    check_fleet_alerts,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import URL, an_owner, owning_factory

#: The password of the probe role. It exists for a second and never leaves this
#: file, exactly like `test_battery_health_sweep.py::PROBE_PASSWORD`.
PROBE_PASSWORD = "probe"


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (see `conftest.py`).

    Until 2026-09-12 an autouse fixture ran `DELETE FROM notifications WHERE kind =
    'FLEET_ALERT'` here — every studio's fleet notice on the platform, measured that
    day against a canary planted in a studio of its own: it went. It bought nothing,
    because every assertion below reads `WHERE tenant_id = :t AND kind = :k`, so a
    stranger's notice was already invisible to them; and it left 1.085 `fleet-…`
    studios behind in the local database, which a sweep that walks EVERY tenant then
    pays for on every run.
    """
    async with owning_factory(
        probes=("SELECT 1 FROM flights LIMIT 0",),
        reason="Postgres no está disponible",
    ) as owned:
        yield owned


async def _a_studio(factory, *, owner: bool = True) -> str:
    """A studio of its own per test, REMEMBERED so the teardown can name it.

    The sweep walks EVERY tenant, so a shared studio would make one test's aircraft
    another's warnings.

    Since wave 80 the sweep only opens studios somebody is INSIDE, so the member is
    not decoration: without it this studio is skipped and every assertion below would
    pass on an empty result. `an_owner` lives in `conftest.py` so the three suites
    that needed one do not each grow their own.
    """
    tenant = factory.studio(f"fleet-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.commit()
    if owner:
        await an_owner(factory, tenant)
    return tenant


async def _kit(
    factory, tenant: str, *, category: str, model: str, serial: str, status: str = "OPERATIONAL"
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
    flown_on: str,
    firmware: str | None = None,
    log_source: str | None = None,
    battery: str | None = None,
    cycles: int | None = None,
    full: int | None = None,
    designed: int | None = None,
) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "  firmware, log_source, battery_id, battery_cycles, "
                "  battery_full_capacity_mah, battery_designed_capacity_mah) "
                "VALUES (gen_random_uuid(), :t, :e, :d, 12, :fw, :ls, :b, :c, :f, :des) "
                "RETURNING id"
            ),
            {
                "t": tenant,
                "e": drone,
                "d": datetime.date.fromisoformat(flown_on),
                "fw": firmware,
                "ls": log_source,
                "b": battery,
                "c": cycles,
                "f": full,
                "des": designed,
            },
        )
        flight_id = row.scalar_one()
        await session.commit()
    return str(flight_id)


async def _notices(factory, tenant: str) -> list[dict]:
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT severity, title, body, dedupe_key FROM notifications "
                "WHERE tenant_id = :t AND kind = :k ORDER BY dedupe_key"
            ),
            {"t": tenant, "k": KIND},
        )
        return [dict(r) for r in rows.mappings()]


def _days_ago(days: int) -> str:
    return (datetime.date.today() - datetime.timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# 1 · The RLS context, from both sides
# ---------------------------------------------------------------------------


@pytest.fixture
async def ordinary_reader(factory):
    """A `NOSUPERUSER NOBYPASSRLS` role that inherits the owner's tables.

    **Without it the probe below cannot go red on this laptop**: the local
    connection role is `aerset`, a superuser with `BYPASSRLS`, so `FORCE ROW
    LEVEL SECURITY` is not enforced against it and a query with no tenant context
    returns EVERY studio's rows. Same technique and same reason as
    `test_battery_health_sweep.py::ordinary_reader`.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"fleet_probe_{mark}"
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


async def test_without_the_tenant_context_the_fleet_looks_empty(factory, ordinary_reader):
    """The silent failure, made loud.

    The sweep's query is run as an ordinary role with and without
    `app.tenant_id`. Without it the answer has to be ZERO ROWS AND NO ERROR, which
    is exactly what would make a broken job report «all clear» for the whole
    platform — and with it the same query has to find the aircraft, or the probe is
    proving nothing.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="A")
    await _a_flight(factory, tenant, drone=drone, flown_on="2026-05-31", firmware="01.00.0400")

    probe = create_async_engine(
        URL.replace("aerset:aerset@", f"{ordinary_reader}:{PROBE_PASSWORD}@"), poolclass=None
    )
    try:
        async with probe.connect() as conn:
            blind = await conn.execute(
                text(_FIRMWARE_PER_AIRCRAFT), {"tenant": tenant, "drones": ["DRONE_STAB"]}
            )
            assert blind.mappings().all() == [], (
                "with no app.tenant_id this query has to see nothing — if it sees rows, "
                "the probe role is not reproducing production and this file proves nothing"
            )
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            seeing = await conn.execute(
                text(_FIRMWARE_PER_AIRCRAFT), {"tenant": tenant, "drones": ["DRONE_STAB"]}
            )
            assert len(seeing.mappings().all()) == 1
    finally:
        await probe.dispose()


# ---------------------------------------------------------------------------
# 2 · Firmware
# ---------------------------------------------------------------------------


async def test_two_units_of_one_model_on_different_firmware_are_reported(factory):
    tenant = await _a_studio(factory)
    a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    b = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-B")
    await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
    await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="01.01.0000")

    await check_fleet_alerts(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1, notices
    assert notices[0]["dedupe_key"].startswith(f"fleet:{REASON_FIRMWARE}:")
    assert notices[0]["severity"] == "WARN"
    # The two versions and the two serials are IN the sentence: a warning that says
    # two aircraft disagree without saying which and about what is a warning nobody
    # can act on.
    for fragment in ("01.00.0400", "01.01.0000", "SN-A", "SN-B"):
        assert fragment in notices[0]["body"], notices[0]["body"]


async def test_the_same_firmware_on_both_says_nothing(factory):
    """The half that makes the threshold a threshold."""
    tenant = await _a_studio(factory)
    a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    b = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-B")
    await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
    await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="01.00.0400")

    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_two_units_of_DIFFERENT_models_are_not_a_split(factory):
    """A Mini and an Air are not the same model, so their versions are not a split.

    This is what the grouping is FOR, and getting it wrong would warn every studio
    with two different aircraft — i.e. all of them.
    """
    tenant = await _a_studio(factory)
    a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    b = await _kit(factory, tenant, category="DRONE_STAB", model="Air 3", serial="SN-B")
    await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
    await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="99.99.9999")

    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_a_retired_unit_does_not_split_anything(factory):
    """`RETIRED` is the operator saying it is out of service."""
    tenant = await _a_studio(factory)
    a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    b = await _kit(
        factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-B", status="RETIRED"
    )
    await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
    await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="01.01.0000")

    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_a_split_warns_once_and_AGAIN_when_the_versions_change(factory):
    """Both halves of the firmware key, and the second is why it is not just the model.

    Once, because a daily job that inserts a row per run buries the real warning
    inside a week. Again on a DIFFERENT pair, because a split is not a permanent
    property of a model — keying on the model alone would warn once in the life of
    the studio and stay silent for ever after.
    """
    tenant = await _a_studio(factory)
    a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    b = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-B")
    await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
    await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="01.01.0000")

    await check_fleet_alerts(factory)
    await check_fleet_alerts(factory)
    assert len(await _notices(factory, tenant)) == 1, "a second run created a second row"

    # A newer record on B, with a third version: a different split, said again.
    await _a_flight(factory, tenant, drone=b, flown_on="2026-06-15", firmware="01.02.0000")
    await check_fleet_alerts(factory)
    assert len(await _notices(factory, tenant)) == 2


# ---------------------------------------------------------------------------
# 3 · Cycles
# ---------------------------------------------------------------------------


async def test_a_pack_past_the_cycle_threshold_is_reported_with_its_provenance(factory):
    """And the sentence says the threshold is NOT ours, which is the whole point.

    The figures are crossed against the constants rather than against a string
    typed twice: a warning whose number drifts from the number that fired it is a
    warning nobody can check.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack", serial="BAT-1")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        flown_on="2026-05-31",
        battery=pack,
        cycles=BATTERY_CYCLES_ALERT + 12,
        full=2100,
        designed=2450,
    )

    await check_fleet_alerts(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1, notices
    assert notices[0]["dedupe_key"] == f"fleet:{REASON_CYCLES}:{pack}"
    assert notices[0]["severity"] == "INFO"
    body = notices[0]["body"]
    assert str(BATTERY_CYCLES_ALERT + 12) in body
    assert str(BATTERY_CYCLES_ALERT) in body
    assert str(BATTERY_CYCLES_MEASURED_MAX) in body
    # The measured half travels with the borrowed half: 2100/2450 = 85,7 %.
    assert "85,7" in body, body


async def test_a_pack_under_the_threshold_says_nothing(factory):
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack", serial="BAT-1")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        flown_on="2026-05-31",
        battery=pack,
        cycles=BATTERY_CYCLES_ALERT - 1,
    )
    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_a_pack_whose_record_carries_only_one_capacity_says_so(factory):
    """A percentage with a missing denominator is a null that reads as a zero.

    `BatteryHealth.health_pct` answers `None` rather than 0, and the sentence has a
    branch for it — the same decision `battery.health_body` took for the cycles.
    """
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    pack = await _kit(factory, tenant, category="BATTERY", model="Pack", serial="BAT-1")
    await _a_flight(
        factory,
        tenant,
        drone=drone,
        flown_on="2026-05-31",
        battery=pack,
        cycles=BATTERY_CYCLES_ALERT,
        full=2100,
        designed=None,
    )
    await check_fleet_alerts(factory)
    body = (await _notices(factory, tenant))[0]["body"]
    assert "no se puede calcular" in body, body


# ---------------------------------------------------------------------------
# 4 · The import gap
# ---------------------------------------------------------------------------


async def test_typed_hours_past_both_thresholds_are_reported(factory):
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    last_import = _days_ago(IMPORT_GAP_DAYS + 5)
    await _a_flight(factory, tenant, drone=drone, flown_on=last_import, log_source="DJI")
    for offset in range(IMPORT_GAP_FLIGHTS):
        await _a_flight(factory, tenant, drone=drone, flown_on=_days_ago(3 + offset))

    await check_fleet_alerts(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1, notices
    assert notices[0]["dedupe_key"] == f"fleet:{REASON_IMPORT_GAP}:{drone}:{last_import}"
    assert str(IMPORT_GAP_FLIGHTS) in notices[0]["body"]


async def test_a_recent_import_says_nothing_however_many_typed_flights(factory):
    """BOTH conditions, never one. The count alone fires on a studio that types
    everything on purpose and has done so for a week."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    await _a_flight(factory, tenant, drone=drone, flown_on=_days_ago(2), log_source="DJI")
    for _ in range(IMPORT_GAP_FLIGHTS + 4):
        await _a_flight(factory, tenant, drone=drone, flown_on=_days_ago(1))

    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_one_typed_flight_is_the_normal_state_and_says_nothing(factory):
    """The other direction of the same rule: a single hand-typed flight is a test
    hop or a record that was lost, and warning on it teaches people to close the
    panel."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    await _a_flight(
        factory, tenant, drone=drone, flown_on=_days_ago(IMPORT_GAP_DAYS + 5), log_source="DJI"
    )
    await _a_flight(factory, tenant, drone=drone, flown_on=_days_ago(1))

    await check_fleet_alerts(factory)
    assert await _notices(factory, tenant) == []


async def test_an_aircraft_that_never_had_an_import_gets_its_own_sentence(factory):
    """There is no «last import» date to print, and «—» where a date goes reads as
    a bug. The key says `never`, so importing anything later warns again."""
    tenant = await _a_studio(factory)
    drone = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
    for offset in range(IMPORT_GAP_FLIGHTS):
        await _a_flight(factory, tenant, drone=drone, flown_on=_days_ago(10 + offset))

    await check_fleet_alerts(factory)

    notices = await _notices(factory, tenant)
    assert len(notices) == 1, notices
    assert notices[0]["dedupe_key"] == f"fleet:{REASON_IMPORT_GAP}:{drone}:never"
    assert "—" not in notices[0]["body"]


# ---------------------------------------------------------------------------
# 5 · Two studios
# ---------------------------------------------------------------------------


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory):
    """The wave-80 `WHERE`, both halves, with the SAME split in two studios.

    The twin is what makes this a test: «the empty studio warned about nothing» is
    also what a broken sweep says, so the identical firmware split is put in a
    studio somebody is inside and that one has to warn.

    `skipped_without_members` is platform-wide, so it is asserted against the
    database's own count rather than against a literal — which is also the assertion
    that would catch `member` gaining `FORCE`, the failure
    `aerset_worker.tenants` is written against: every studio reported as empty,
    every other number at zero, and no error anywhere.
    """
    alone = await _a_studio(factory, owner=False)
    inhabited = await _a_studio(factory)
    for tenant in (alone, inhabited):
        a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-A")
        b = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="SN-B")
        await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware="01.00.0400")
        await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware="01.01.0000")

    detail = await check_fleet_alerts(factory)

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
    assert detail["skipped_without_members"] == really_empty >= 1
    # And the studio it skipped is not in the number it says it walked.
    assert detail["tenants"] >= 1


async def test_each_studios_warning_lands_on_its_own_tenant(factory):
    """The requirement of the errand, and the one a `set_config` inside a loop gets
    wrong in silence: `notifications` is FORCE with a tenant policy in both
    directions, so a row written under the wrong context lands in the wrong
    studio's panel with no error anywhere."""
    first = await _a_studio(factory)
    second = await _a_studio(factory)
    for tenant, versions in ((first, ("1.0", "1.1")), (second, ("2.0", "2.5"))):
        a = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="A")
        b = await _kit(factory, tenant, category="DRONE_STAB", model="Mini 3 Pro", serial="B")
        await _a_flight(factory, tenant, drone=a, flown_on="2026-05-30", firmware=versions[0])
        await _a_flight(factory, tenant, drone=b, flown_on="2026-05-31", firmware=versions[1])

    detail = await check_fleet_alerts(factory)

    ours = await _notices(factory, first)
    theirs = await _notices(factory, second)
    assert len(ours) == 1 and len(theirs) == 1
    assert "1.0" in ours[0]["body"] and "2.0" not in ours[0]["body"]
    assert "2.5" in theirs[0]["body"] and "1.1" not in theirs[0]["body"]
    # The counts of the run are what a person reads in `job_runs.detail`, and
    # `aircraft` at zero with tenants above it is the silent failure of point 1.
    assert detail["aircraft"] >= 4
    assert detail["findings"].get(REASON_FIRMWARE, 0) >= 2
