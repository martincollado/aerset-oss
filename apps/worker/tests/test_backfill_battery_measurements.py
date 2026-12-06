# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one-off that gives a stored flight back the three figures a blob still knows.

Wave 77, issue #245. `aerset_worker.backfill_battery_measurements` is the half of
this wave that migration **0123** deliberately refused to do — decoding a compressed
blob per flight inside an ArgoCD PreSync hook is a hook that gets killed and retried
three times while a release waits, for numbers no request is blocked on.

Five questions this file answers and nothing else does:

**1 · Does it write anything at all without being told to?** No. The default is a
report. A one-off that does its irreversible half on the first invocation is a
one-off nobody can look at first (`ingest_corpus --purge-extra`'s rule), and how
many flights are even in this state is a question only the environment can answer.

**2 · Does it recover what it CAN and leave alone what it cannot?** The blob keeps
the frames, so the full capacity, the worst cell spread and the max temperature come
back. The cycles and the designed capacity came from the raw `SmartBatteryStatic`,
which is stored nowhere — the `.txt` is deleted at import and
`app_confirm_flight_import` sets `proposal = NULL` in the same statement that
confirms — so they stay `NULL`, **and with them the health percentage**. A test that
did not assert that would let somebody later "improve" this command into one that
invents a denominator.

**3 · Does it lose the race against a confirmation?** It must. The confirm has the
raw half and this has three fifths of it, so the `UPDATE` re-checks that the three
columns are still `NULL` and writes nothing over a row that filled in between the
read and the write.

**4 · RLS.** `flights` and `flight_telemetry` are FORCE ROW LEVEL SECURITY with a
tenant policy and no platform policy, so the owner role this worker connects as sees
**zero rows and no error** without `app.tenant_id`. A one-off that forgot it would
print «nada que hacer» and exit 0, which is the worst failure a one-off can have: it
looks finished. The probe is the one `test_dji_import.py` established — run the same
pass as a role the policy applies to and require that it finds nothing.

**5 · Does it cross a studio?** Two studios, each with a flight and a blob, and the
`--tenant` of one must leave the other's row exactly as it was.

It skips —never silently passes— when Postgres or the black box's tables are absent.

**And it OWNS its studios (wave 79).** It used to clean by prefix before each test —
`DELETE FROM flights WHERE tenant_id LIKE 'bfb-%'` and
`DELETE FROM organization WHERE id LIKE 'bfb-%'` — and a prefix is a convention, not an
owner: a canary studio called `bfb-canary79c` that this file never created lost its
flight AND itself to one run of one test, measured on 2026-09-12 with the `worker`
container up. Two processes running this same file share that prefix, so the second one
was deleting the first one's studio mid-test. It now remembers each studio as it writes
it and removes it by id on the way out (`owning_factory`), and the cascade takes the
aircraft, the flight and the telemetry row with it.
"""

from __future__ import annotations

import uuid

import pytest
from aerset_worker.backfill_battery_measurements import backfill
from sqlalchemy import text

from aerset_domain.djilog import battery_health_from_a_stored_replay, decode_replay, encode_replay
from tests.conftest import owning_factory

#: A replay of the shape a real record has, shrunk to what the arithmetic needs: two
#: cells that drift apart, a full capacity the pack reports every frame, and a
#: temperature. The numbers are the owner's fleet's order of magnitude (a 2S pack of
#: 2.450 mAh, cell spreads in the tens of millivolts) so the assertions below are
#: about a plausible battery and not about an arbitrary one.
SERIES = {
    "height": [0.0, 10.0, 20.0, 10.0],
    "battery": [100.0, 92.0, 84.0, 77.0],
    "batteryFullCapacity": [0.0, 2380.0, 2382.0, 2381.0],
    "batteryTemp": [21.4, 28.9, 31.2, 30.1],
    # The worst spread over the flight is 0,042 V, in the third sample.
    "cellVoltage1": [4.35, 4.10, 3.88, 3.70],
    "cellVoltage2": [4.34, 4.08, 3.838, 3.68],
}


@pytest.fixture
async def factory():
    """The session factory, and the register of what this test wrote.

    There is no cleaning BEFORE any more, and that is the point rather than a saving:
    every pass below is asked for ONE studio (`only=tenant`), so a flight another suite
    left behind was never a row this file would decode — what the old sweep before each
    test did reach was a studio of the same prefix belonging to somebody else. The two
    probes are what separate «no database» from a traceback about a missing column.
    """
    async with owning_factory(
        probes=(
            "SELECT 1 FROM flight_telemetry LIMIT 0",
            "SELECT 1 FROM flights WHERE battery_cycles IS NULL LIMIT 0",
        ),
        reason="Postgres, la 0105 o la 0108 no están disponibles",
    ) as owned:
        yield owned


async def _a_studio_with_a_stored_flight(
    factory, *, series: dict[str, list[float]] | None = None, blob: bytes | None = None
) -> tuple[str, str]:
    """A studio, an aircraft, a confirmed imported flight and its telemetry row.

    `log_source` is set because that is what makes the flight a CANDIDATE — a typed
    row has no telemetry and never will — and the five battery columns are left
    `NULL`, which is the state of every flight confirmed before 0108 landed.

    The studio is REGISTERED before it is written, so an exception between the two
    statements still leaves nothing behind.
    """
    tenant = factory.studio(f"bfb-{uuid.uuid4().hex[:10]}")
    stored = (
        blob
        if blob is not None
        else encode_replay(
            t_ms=[0, 1000, 2000, 3000],
            lat=[43.46, 43.461, 43.462, 43.463],
            lon=[-3.80, -3.801, -3.802, -3.803],
            series=series if series is not None else SERIES,
            sample_hz=1.0,
        )
    )
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        drone = (
            await session.execute(
                text(
                    "INSERT INTO equipment (id, tenant_id, category, brand, model, status, "
                    "specs_source) VALUES (gen_random_uuid(), :t, 'DRONE_STAB', 'DJI', "
                    "'Mini 3 Pro', 'OPERATIONAL', 'USER') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        flight = (
            await session.execute(
                text(
                    "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                    "log_source, battery_sn) VALUES (gen_random_uuid(), :t, :e, DATE '2026-05-31', "
                    "18, 'DJI', 'BFB-SN') RETURNING id"
                ),
                {"t": tenant, "e": drone},
            )
        ).scalar_one()
        await session.execute(
            text(
                "INSERT INTO flight_telemetry (tenant_id, flight_id, blob, point_count) "
                "VALUES (:t, :f, :b, 4)"
            ),
            {"t": tenant, "f": flight, "b": stored},
        )
        await session.commit()
    return tenant, str(flight)


async def _columns(factory, tenant: str, flight: str) -> dict:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "SELECT battery_full_capacity_mah AS full, battery_max_cell_deviation_v AS dev, "
                "battery_max_temperature_c AS temp, battery_cycles AS cycles, "
                "battery_designed_capacity_mah AS designed "
                "FROM flights WHERE tenant_id = :t AND id = :f"
            ),
            {"t": tenant, "f": flight},
        )
        return dict(row.mappings().one())


# ---------------------------------------------------------------------------
# 1 · It reports before it writes
# ---------------------------------------------------------------------------


async def test_the_default_run_writes_NOTHING_and_says_what_it_would_do(factory) -> None:
    """A one-off whose first invocation is the irreversible one cannot be looked at.

    The report still counts the row it would fill, because a dry run that said zero
    would be indistinguishable from a run with nothing to do — and telling those two
    apart is the entire purpose of the default.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(factory)

    report = await backfill(factory, apply=False, only=tenant)

    assert report.candidates == 1
    assert report.read == 1
    assert report.written == 1, "the dry run has to say what it WOULD fill"
    assert await _columns(factory, tenant, flight) == {
        "full": None,
        "dev": None,
        "temp": None,
        "cycles": None,
        "designed": None,
    }


# ---------------------------------------------------------------------------
# 2 · What comes back, and what cannot
# ---------------------------------------------------------------------------


async def test_it_gives_back_the_THREE_the_frames_know(factory) -> None:
    """The full capacity, the worst spread and the max temperature, off the blob.

    The maximum of the capacities and not the mode or the last: the pack reports it
    every frame and the reading drifts by a couple of mAh, so the largest is the one
    that does not understate the pack (`djilog._battery_health`). The zero-valued
    first sample is dropped, because the pack reports zero before it speaks.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(factory)

    report = await backfill(factory, apply=True, only=tenant)

    assert report.written == 1
    stored = await _columns(factory, tenant, flight)
    assert stored["full"] == 2382
    assert float(stored["dev"]) == 0.042
    assert float(stored["temp"]) == 31.2


async def test_the_CYCLES_and_the_designed_capacity_do_not_come_back_at_all(factory) -> None:
    """**And with the designed capacity goes the health percentage, which is the
    headline figure of the screen.**

    They came from the raw `SmartBatteryStatic`, and nothing stores it: the `.txt` is
    deleted at import and the proposal is `NULL`ed by the confirm. So a successful run
    leaves a pack whose `%` is still blank, and that is not a failed run.

    This assertion is the guard on the version of this command somebody would write
    next: any figure that appeared in these two columns after a backfill would be a
    number no instrument measured, which is the `details.videoTime` family of error.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(factory)

    await backfill(factory, apply=True, only=tenant)

    stored = await _columns(factory, tenant, flight)
    assert stored["cycles"] is None
    assert stored["designed"] is None
    # And the domain says the same thing from the other side, over the same blob.
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        blob = (
            await session.execute(
                text("SELECT blob FROM flight_telemetry WHERE tenant_id = :t AND flight_id = :f"),
                {"t": tenant, "f": flight},
            )
        ).scalar_one()
    health = battery_health_from_a_stored_replay(decode_replay(bytes(blob)))
    assert health.cycles is None
    assert health.designed_capacity_mah is None
    assert health.health_pct is None, "no denominator, no percentage — and never a zero"


async def test_a_blob_with_no_battery_series_is_counted_and_not_written_over(factory) -> None:
    """A flight whose pack never spoke is not a failure and not a row to fill.

    The owner's fleet has one of those in thirty-five, so this bucket is reported on
    its own (`nothing_to_say`) instead of being folded into the undecodable ones —
    «we could not read it» and «it said nothing» are different facts about somebody's
    battery.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(
        factory,
        # As many samples as `t_ms`, because a column shorter than `point_count` is
        # not «a flight whose pack said nothing», it is a CORRUPT blob — and the
        # first cut of this test wrote one by accident, which is how the pass came
        # to catch `struct.error` at all (see the test below).
        series={"height": [0.0, 5.0, 10.0, 4.0], "speed": [0.0, 3.0, 6.0, 2.0]},
    )

    report = await backfill(factory, apply=True, only=tenant)

    assert report.read == 1
    assert report.nothing_to_say == 1
    assert report.written == 0
    assert report.unreadable == []
    assert await _columns(factory, tenant, flight) == {
        "full": None,
        "dev": None,
        "temp": None,
        "cycles": None,
        "designed": None,
    }


async def test_a_TRUNCATED_blob_is_a_line_in_the_report_and_not_a_crashed_pass(factory) -> None:
    """The failure that is NOT «this is not a replay», and it found itself.

    A blob whose header declares four points and whose body carries two decodes past
    the magic and the contract and then dies inside `struct.unpack_from` — with
    `struct.error`, which is **not** a `ValueError` and was therefore not caught by
    the first version of this pass. One corrupt row would have taken down a one-off
    mid-way through a platform, after writing some studios and not others.

    It was written by accident by the test above and is kept on purpose: a blob that
    is half there is the shape a truncated upload or an interrupted write leaves, and
    the honest answer is the same as for an unknown format — name the flight, skip it,
    leave the row alone.
    """
    truncated = encode_replay(
        t_ms=[0, 1000, 2000, 3000],
        lat=[43.46, 43.461, 43.462, 43.463],
        lon=[-3.80, -3.801, -3.802, -3.803],
        # Two samples where the header will say four.
        series={"height": [0.0, 5.0], "batteryTemp": [20.0, 25.0]},
        sample_hz=1.0,
    )
    tenant, flight = await _a_studio_with_a_stored_flight(factory, blob=truncated)

    report = await backfill(factory, apply=True, only=tenant)

    assert report.read == 1
    assert report.written == 0
    assert len(report.unreadable) == 1
    assert (await _columns(factory, tenant, flight))["temp"] is None


async def test_a_blob_it_cannot_decode_is_NAMED_and_never_guessed_at(factory) -> None:
    """Three nulls written over the row would turn «unreadable» into «said nothing».

    `decode_replay` raises on an unknown contract, and the classification of what
    a future format looks like is not something this command should be deciding — so
    the flight becomes a line in the report and the row is left exactly as it was.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(factory, blob=b"this is not a replay")

    report = await backfill(factory, apply=True, only=tenant)

    assert report.read == 1
    assert report.written == 0
    assert len(report.unreadable) == 1
    assert flight in report.unreadable[0]
    assert (await _columns(factory, tenant, flight))["dev"] is None


# ---------------------------------------------------------------------------
# 3 · It loses the race against a confirmation, on purpose
# ---------------------------------------------------------------------------


async def test_a_flight_whose_columns_are_already_filled_is_left_ALONE(factory) -> None:
    """The confirm has the raw half; this has three fifths of it.

    So a row that filled in between the read and the write keeps its own figures —
    including the two this command cannot produce. Overwriting would trade five
    measured numbers for three.
    """
    tenant, flight = await _a_studio_with_a_stored_flight(factory)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "UPDATE flights SET battery_full_capacity_mah = 2450, "
                "battery_max_cell_deviation_v = 0.011, battery_max_temperature_c = 24.0, "
                "battery_cycles = 7, battery_designed_capacity_mah = 2450 "
                "WHERE tenant_id = :t AND id = :f"
            ),
            {"t": tenant, "f": flight},
        )
        await session.commit()

    report = await backfill(factory, apply=True, only=tenant)

    assert report.candidates == 0, "a filled row is not a candidate"
    assert report.written == 0
    stored = await _columns(factory, tenant, flight)
    assert stored["full"] == 2450
    assert stored["cycles"] == 7


# ---------------------------------------------------------------------------
# 4 · The frontier
# ---------------------------------------------------------------------------


async def test_ONE_studio_leaves_the_others_row_untouched(factory) -> None:
    """`--tenant` is a filter on the pass and the `UPDATE` names the studio too.

    Two studios with the same shape of flight is the only arrangement in which the
    crossing could be seen to go wrong, and it is worth the second fixture: the pass
    sets `app.tenant_id` per studio, so a bug that leaked would leak on the very
    first iteration and nowhere else.
    """
    mine, my_flight = await _a_studio_with_a_stored_flight(factory)
    theirs, their_flight = await _a_studio_with_a_stored_flight(factory)

    await backfill(factory, apply=True, only=mine)

    assert (await _columns(factory, mine, my_flight))["full"] == 2382
    assert (await _columns(factory, theirs, their_flight))["full"] is None


async def test_with_no_tenant_context_the_pass_finds_NOTHING(factory) -> None:
    """The probe that has to answer nothing, from `test_dji_import.py`'s discipline.

    `flights` and `flight_telemetry` are FORCE RLS with a tenant policy and no
    platform policy, so a version of this pass that dropped the per-studio
    `set_config` would read zero rows and no error — it would print «nada que hacer»
    and exit 0, which is a one-off that looks finished. This clones the pass's own
    read WITHOUT the context and requires it to see nothing, and then requires that
    the same read WITH the context DOES see the row: a probe that cannot go red
    proves nothing, which is the failure family the tests of 0021 and 0048 had.

    On a laptop the migration role is a superuser and FORCE steps aside for it, so
    the first half is asserted through an ordinary role. When there is none to
    borrow it says so and skips rather than passing on a technicality.
    """
    tenant, _ = await _a_studio_with_a_stored_flight(factory)
    reading = (
        "SELECT count(*) FROM flights f JOIN flight_telemetry t "
        "ON t.flight_id = f.id AND t.tenant_id = f.tenant_id WHERE f.tenant_id = :t"
    )
    async with factory() as session:
        try:
            await session.execute(text("SET LOCAL ROLE aerset_app"))
        except Exception:
            pytest.skip("no hay rol de aplicación al que cambiarse en esta base")
        blind = (await session.execute(text(reading), {"t": tenant})).scalar_one()
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        seeing = (await session.execute(text(reading), {"t": tenant})).scalar_one()

    assert blind == 0, (
        "without `app.tenant_id` the pass's own read has to see NOTHING. If it sees a "
        "row here, FORCE RLS is not applying and the one-off's silent-success failure "
        "mode is live."
    )
    assert seeing == 1, (
        "WITH the context the same read has to find the row, or this probe is green "
        "for the wrong reason and proves nothing at all."
    )
