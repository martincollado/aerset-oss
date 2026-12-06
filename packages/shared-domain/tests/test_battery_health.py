# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the record says about the battery, and the thresholds it says it against.

Issue **#245**, phase 4. The pure half: `djilog._battery_health`,
`djilog.automatic_tags`, and the two constants the whole feature's judgement rests
on.

## THE MEASUREMENT IS IN THIS FILE, not only in a comment

The thirty-five real records of the owner's (`~/Desktop/dji-logs/`, 2022-10 to
2026-05, a Mini 3 Pro, five different battery packs) were decrypted against DJI on
**2026-09-09** with `dji-log` 0.5.7 and walked record by record. Those files are
deliberately **not copied into the repository** — a flight log says where somebody
was, second by second — so what is here is the DISTRIBUTION they produced, written
down as data and crossed against the constants.

That is the difference between a threshold and a number somebody liked: this file
fails the day either constant moves away from what the fleet measured, and it says
in the failure what the fleet measured.

## The two traps this file exists to pin

1. **The x256 fixed point.** `designed_capacity`, `full_voltage` and `loop_times`
   come out of `SmartBatteryStatic` multiplied by 256, while
   `SmartBatteryDynamic.full_capacity` in the same record is plain mAh. Publishing
   the raw number would put «2.048 ciclos» and «627 Ah» on a maintenance screen.
2. **A spread computed against a cell that is not reporting.** The pack writes
   zeros before it speaks; `max(live) - min(live)` over a zero is four volts of
   «deviation» that never happened, which would fire every alarm on every flight.
"""

from __future__ import annotations

import statistics

import pytest

from aerset_domain.djilog import (
    AUTOMATIC_TAGS,
    BATTERY_FIXED_POINT,
    CELL_DEVIATION_ALERT_V,
    HEALTH_ALERT_PCT,
    HIGH_SPEED_KMH,
    HIGH_SPEED_MS,
    MAX_TAGS_PER_FLIGHT,
    RTH_BATTERY_ACTION,
    TAG_HIGH_SPEED,
    TAG_PATTERN,
    TAG_RTH_BATTERY,
    BatteryHealth,
    _battery_health,
    automatic_tags,
)

# ---------------------------------------------------------------------------
# 0 · The measurement, as data
# ---------------------------------------------------------------------------

#: Worst spread between LIVE cells, per flight, in volts. One entry per record,
#: measured over the thirty-five on 2026-09-09. Five packs, three and a half
#: years, every one of them in normal service on the day it was flown.
CELL_SPREAD_PER_FLIGHT: tuple[float, ...] = (
    0.052, 0.022, 0.028, 0.043, 0.042, 0.034, 0.026, 0.030, 0.037,
    0.070, 0.053, 0.022, 0.042, 0.051, 0.043, 0.044, 0.040, 0.028,
    0.032, 0.048, 0.056, 0.039, 0.039, 0.036, 0.030, 0.031, 0.036,
    0.029, 0.042, 0.012, 0.050, 0.035, 0.049, 0.060, 0.053,
)  # fmt: skip

#: Health, in per cent, of the same thirty-five flights — `full_capacity` over
#: `designed_capacity ÷ 256`. The one record with no `SmartBatteryStatic` is absent
#: on purpose: it has no denominator, so it has no health, which is the whole
#: reason `health_pct` may answer `None`.
HEALTH_PER_FLIGHT: tuple[float, ...] = (
    99.7, 99.7, 99.7, 99.8, 99.8, 99.8, 99.8, 99.8, 99.4,
    94.0, 98.4, 98.9, 98.9, 98.9, 98.9, 99.8, 93.8, 96.1,
    95.9, 96.9, 97.7, 97.5, 97.2, 97.2, 96.8, 98.4, 97.8,
    97.8, 87.6, 89.2, 84.6, 84.4, 84.6, 96.1,
)  # fmt: skip

#: Maximum horizontal speed per flight, m/s. `details.maxHorizontalSpeed` and the
#: value computed off the frames agreed on all thirty-five, which is what makes the
#: figure worth a threshold.
MAX_SPEED_PER_FLIGHT: tuple[float, ...] = (
    6.34, 7.13, 6.14, 10.78, 15.88, 0.32, 0.32, 0.36, 10.29,
    15.14, 16.45, 0.00, 0.36, 1.00, 15.92, 15.13, 10.55, 6.17,
    6.04, 10.12, 10.54, 16.41, 10.46, 2.04, 9.32, 15.59, 16.62,
    11.64, 10.89, 2.91, 8.16, 13.66, 0.61, 16.01, 9.83,
)  # fmt: skip

#: How many of the thirty-five flights carried a `SmartPowerGoHome` — the aircraft
#: deciding to come home because of the battery. Four, which is what makes the tag
#: worth having: it is rare, and it is invisible in a logbook otherwise.
FLIGHTS_WITH_A_BATTERY_RTH = 4

#: `goHomeStatus` over every frame of every record: ONE value, 158.802 times. So the
#: `rth` event kind never fires on this fleet and the tag cannot be keyed off it.
GO_HOME_STATUS_VALUES = {"Standby": 158_802}


def q(values: tuple[float, ...], p: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * p
    low = int(k)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (k - low)


def test_the_sample_is_the_one_that_was_measured() -> None:
    """The probe of the file: a list somebody trimmed proves nothing about a fleet."""
    assert len(CELL_SPREAD_PER_FLIGHT) == 35
    assert len(MAX_SPEED_PER_FLIGHT) == 35
    assert len(HEALTH_PER_FLIGHT) == 34, "34 and not 35: one record carries no static row"


# ---------------------------------------------------------------------------
# 1 · The thresholds ARE the distribution
# ---------------------------------------------------------------------------


def test_the_cell_deviation_threshold_is_the_one_the_records_measured() -> None:
    """0,090 V = worst healthy flight + one interquartile range of the same set.

    And the two properties that make it a threshold rather than a preference: it
    fires on NOTHING in a healthy fleet, and it is close enough to be reachable.
    """
    worst = max(CELL_SPREAD_PER_FLIGHT)
    iqr = q(CELL_SPREAD_PER_FLIGHT, 0.75) - q(CELL_SPREAD_PER_FLIGHT, 0.25)
    assert round(worst, 3) == 0.070
    assert round(q(CELL_SPREAD_PER_FLIGHT, 0.50), 3) == 0.039
    assert round(q(CELL_SPREAD_PER_FLIGHT, 0.95), 3) == 0.057

    # The construction, rounded up to the millivolt the column stores.
    assert pytest.approx(0.090, abs=1e-9) == CELL_DEVIATION_ALERT_V
    assert worst + iqr <= CELL_DEVIATION_ALERT_V, (
        f"the threshold ({CELL_DEVIATION_ALERT_V}) is inside the healthy fleet's own "
        f"spread (worst {worst:.3f} + IQR {iqr:.3f}): it would warn about kit in service"
    )

    fires_on = [v for v in CELL_SPREAD_PER_FLIGHT if v > CELL_DEVIATION_ALERT_V]
    assert not fires_on, f"it fires on {len(fires_on)} of 35 healthy flights: {fires_on}"

    # And it is REACHABLE: a threshold five times the worst measured is a threshold
    # whose only property is that it never fires. 1,29x, so a pack noticeably worse
    # than anything two packs did in three and a half years trips it.
    assert worst * 2 > CELL_DEVIATION_ALERT_V


def test_the_health_floor_is_below_every_pack_measured_and_a_season_ahead() -> None:
    """80 %, and the arithmetic is the fleet's own fade rate.

    The oldest pack went 99,8 % → 84,6 % over 43,5 months = 0,35 points a month, so
    the floor is ~13 months of flying beyond where it is now. A floor at 85 % would
    fire on kit in normal service on the day it shipped, which is the failure mode of
    `document_expiry`'s three stages seen from the other side.
    """
    worst = min(HEALTH_PER_FLIGHT)
    assert round(worst, 1) == 84.4
    assert round(max(HEALTH_PER_FLIGHT), 1) == 99.8

    assert pytest.approx(80.0) == HEALTH_ALERT_PCT
    assert worst > HEALTH_ALERT_PCT, (
        f"the floor ({HEALTH_ALERT_PCT} %) is above the worst pack in service "
        f"({worst} %): every studio would be warned about kit that flies"
    )

    fade_per_month = (99.8 - 84.6) / 43.5
    months_of_notice = (worst - HEALTH_ALERT_PCT) / fade_per_month
    assert 10 <= months_of_notice <= 18, (
        f"the floor gives {months_of_notice:.0f} months of notice at the measured fade "
        f"of {fade_per_month:.2f} points a month — a warning has to arrive with a "
        "season of flying left in it, and not two years early either"
    )


def test_the_speed_threshold_is_a_fraction_of_what_the_airframe_demonstrated() -> None:
    """14 m/s = 84 % of the fastest speed measured, and it is also p75 of the book.

    Two readings that agree, which is why the number is kept. And the count matters:
    a tag on half the logbook says nothing.
    """
    fastest = max(MAX_SPEED_PER_FLIGHT)
    assert round(fastest, 2) == 16.62

    assert pytest.approx(14.0) == HIGH_SPEED_MS
    assert 0.80 <= HIGH_SPEED_MS / fastest <= 0.90
    assert pytest.approx(round(q(MAX_SPEED_PER_FLIGHT, 0.75)), abs=0.5) == HIGH_SPEED_MS

    tagged = [v for v in MAX_SPEED_PER_FLIGHT if v >= HIGH_SPEED_MS]
    assert len(tagged) == 9, f"it tags {len(tagged)} of 35"
    assert 0.15 <= len(tagged) / 35 <= 0.35, (
        "a tag on less than a sixth of the book is decoration and one on more than a third is noise"
    )
    # A 10 m/s threshold — the round number — would tag half the book.
    assert len([v for v in MAX_SPEED_PER_FLIGHT if v >= 10]) == 18

    #: The frontier in the unit the summary keeps, so the comparison is a whole
    #: kilometre wide and cannot flicker on a rounding.
    assert HIGH_SPEED_KMH == 50


def test_the_battery_rth_action_is_the_one_the_records_wrote() -> None:
    """`SmartPowerGoHome`, and NOT `goHomeStatus`, and that is a measurement.

    `goHomeStatus` came out `Standby` in 158.802 of 158.802 frames, so a tag keyed
    off the `rth` event would never appear — with no error anywhere. And it is not
    `AppAutoGoHome` either: that one is the PILOT pressing the button, which is a
    different fact about the same flight.
    """
    assert RTH_BATTERY_ACTION == "SmartPowerGoHome"
    assert set(GO_HOME_STATUS_VALUES) == {"Standby"}
    assert FLIGHTS_WITH_A_BATTERY_RTH == 4
    assert 0 < FLIGHTS_WITH_A_BATTERY_RTH < 35, (
        "a signal present in every flight or in none is not worth a tag"
    )


# ---------------------------------------------------------------------------
# 2 · The x256 fixed point
# ---------------------------------------------------------------------------


def _static(**content) -> list[dict]:
    return [{"type": "SmartBatteryGroup", "content": {"type": "SmartBatteryStatic", **content}}]


@pytest.mark.parametrize(
    ("raw", "mah"),
    [
        (627_200, 2450),  # the 2S Mini 3 Pro pack, 24 of the 35 records
        (985_600, 3850),  # the Plus pack, 10 of them
    ],
)
def test_the_designed_capacity_is_divided_by_the_fixed_point(raw: int, mah: int) -> None:
    """The measured pair, both ways round.

    `627.200` in this column would read as 627 Ah on a maintenance screen — a figure
    256 times what the instrument measured, the same family of failure as reading
    `details.videoTime` as seconds.
    """
    assert raw // BATTERY_FIXED_POINT == mah
    health = _battery_health(_static(designed_capacity=raw, loop_times=0), {}, 0)
    assert health.designed_capacity_mah == mah


def test_the_cycle_count_is_divided_too_and_the_evidence_is_the_multiples() -> None:
    """Every distinct `loop_times` the 35 records carried is a multiple of 256.

    That is the evidence, and it is here rather than in a comment: eight values from
    eight different reads of five packs cannot all be multiples of 256 by accident,
    and the sequence for the pack that appears fifteen times RISES with the calendar
    (0 in 2022-10 → 2.048 in 2026-05, i.e. 0 → 8 cycles). A bitfield does not do that.
    """
    measured = (0, 256, 512, 768, 1024, 1536, 2048)
    assert all(v % BATTERY_FIXED_POINT == 0 for v in measured)
    assert [v // BATTERY_FIXED_POINT for v in measured] == [0, 1, 2, 3, 4, 6, 8]

    health = _battery_health(_static(designed_capacity=627_200, loop_times=2048), {}, 0)
    assert health.cycles == 8


def test_a_record_with_no_static_row_answers_None_and_never_zero() -> None:
    """Measured in 1 of the owner's 35, and «0 ciclos» is the wrong answer.

    Zero cycles reads as «nueva», which is the opposite of what a pack whose count
    the record did not carry is telling you. The `unread` line of the summary says so
    out loud; here it is the `None`.
    """
    health = _battery_health([], {"batteryFullCapacity": [2073.0]}, 0)
    assert health.cycles is None
    assert health.designed_capacity_mah is None
    # And the half that comes from the FRAMES is still there: the two go missing
    # independently, which is why there are five columns and not one object.
    assert health.full_capacity_mah == 2073


# ---------------------------------------------------------------------------
# 3 · The spread, and the cell that is not reporting
# ---------------------------------------------------------------------------


def test_the_spread_is_the_worst_over_the_WHOLE_flight() -> None:
    """A property of the pack, not of when somebody looked.

    Three samples, and the worst one is not the last: taking the final frame would
    make the figure depend on where the pilot happened to land.
    """
    health = _battery_health(
        [],
        {
            "cellVoltage1": [4.078, 4.100, 3.950],
            "cellVoltage2": [4.055, 4.020, 3.930],
            "batteryTemp": [28.2, 31.5, 30.0],
        },
        2,
    )
    assert health.max_cell_deviation_v == 0.08
    assert health.max_temperature_c == 31.5


def test_a_cell_that_is_not_reporting_is_not_a_four_volt_deviation() -> None:
    """Trap 2, and it would have fired every alarm on every flight.

    The pack writes zeros before it speaks and on the frames after it stops. The
    first sample here is that, and it must contribute nothing; the second is real.
    """
    health = _battery_health([], {"cellVoltage1": [0.0, 4.078], "cellVoltage2": [0.0, 4.055]}, 2)
    assert health.max_cell_deviation_v == 0.023
    assert health.max_cell_deviation_v < CELL_DEVIATION_ALERT_V


def test_one_cell_alive_is_not_a_spread_either() -> None:
    """Half a pack reporting is not a deviation: a spread needs two readings.

    `None` and not `0.0`, because zero spread is a perfectly balanced pack — the
    most reassuring figure there is — and it is exactly what nobody measured here.
    """
    health = _battery_health([], {"cellVoltage1": [4.078, 4.100], "cellVoltage2": [0.0, 0.0]}, 2)
    assert health.max_cell_deviation_v is None


def test_the_full_capacity_ignores_the_frames_before_the_pack_spoke() -> None:
    """Zeros are not a capacity of zero, and the largest reading is the one taken.

    The pack reports its full capacity every frame and the reading drifts by a couple
    of mAh; the maximum is the one that does not understate the pack.
    """
    health = _battery_health([], {"batteryFullCapacity": [0.0, 2440.0, 2442.0, 0.0]}, 0)
    assert health.full_capacity_mah == 2442


# ---------------------------------------------------------------------------
# 4 · The health percentage, which is derived and never stored
# ---------------------------------------------------------------------------


def test_the_percentage_is_the_measured_one() -> None:
    """The owner's oldest pack in May 2026: 2.073 of 2.450 mAh."""
    assert BatteryHealth(full_capacity_mah=2073, designed_capacity_mah=2450).health_pct == 84.6


@pytest.mark.parametrize(
    "pair",
    [
        {"full_capacity_mah": 2073, "designed_capacity_mah": None},
        {"full_capacity_mah": None, "designed_capacity_mah": 2450},
        {"full_capacity_mah": 2073, "designed_capacity_mah": 0},
        {},
    ],
)
def test_a_missing_or_zero_denominator_is_None_and_never_zero_and_never_raises(pair) -> None:
    """The one figure on this screen that would send somebody shopping for nothing.

    A zero denominator is included because that is what an `int()` of an absent JSON
    field produces, and it is also the input that turns this property into a
    `ZeroDivisionError` inside a 200 if the guard is a plain `is not None`.
    """
    assert BatteryHealth(**pair).health_pct is None


# ---------------------------------------------------------------------------
# 5 · The automatic tags
# ---------------------------------------------------------------------------


def test_the_tags_fire_on_the_two_facts_and_on_nothing_else() -> None:
    assert automatic_tags(max_speed_kmh=HIGH_SPEED_KMH, action_codes=[]) == (TAG_HIGH_SPEED,)
    assert automatic_tags(max_speed_kmh=HIGH_SPEED_KMH - 1, action_codes=[]) == ()
    assert automatic_tags(max_speed_kmh=None, action_codes=[RTH_BATTERY_ACTION]) == (
        TAG_RTH_BATTERY,
    )
    assert automatic_tags(max_speed_kmh=None, action_codes=[]) == ()


def test_the_pilots_own_go_home_is_not_the_batterys() -> None:
    """`AppAutoGoHome` is 1.896 frames of the 35 records and is the BUTTON.

    Folding it in would put two causes under one word, and the word is what somebody
    would act on: «la batería me mandó a casa» and «pulsé volver» are not the same
    thing about the same flight.
    """
    for pressed in ("AppAutoGoHome", "PGoHomeFinish", "AppAutoLanding", "VertLowLimitLanding"):
        assert automatic_tags(max_speed_kmh=None, action_codes=[pressed]) == ()


def test_every_automatic_tag_fits_the_shape_the_database_enforces() -> None:
    """The vocabulary is closed, and the `CHECK` of 0108 is what it has to satisfy.

    A key added to `AUTOMATIC_TAGS` that the pattern rejects would make the confirm
    of an import fail on an `IntegrityError` — inside somebody's transaction, over a
    tag that is otherwise exactly right.
    """
    import re

    assert AUTOMATIC_TAGS
    for tag in AUTOMATIC_TAGS:
        assert re.match(TAG_PATTERN, tag), f"{tag!r} would not pass the CHECK of 0108"
        assert len(tag) <= 40


def test_the_pattern_refuses_what_a_filter_could_never_find() -> None:
    """The shape is about `?tag=`: a tag with a capital or a space enters and is
    then unfindable, which is the most silent failure a filter can have."""
    import re

    for bad in ("Mayúscula", "dos palabras", "_guion", "-guion", "", "ñ", "x" * 41):
        assert not re.match(TAG_PATTERN, bad), f"{bad!r} would be stored and never found"
    for good in ("boda", "rodaje-nocturno", "cliente.acme", "a", "high_speed", "2026"):
        assert re.match(TAG_PATTERN, good)


def test_the_cap_leaves_room_for_a_persons_words_after_the_automatic_ones() -> None:
    """A flight with two hundred labels has none, and the cap has to be a cap for a
    PERSON: the automatic ones are written by the importer and do not count against
    what somebody can type."""
    assert len(AUTOMATIC_TAGS) * 4 <= MAX_TAGS_PER_FLIGHT
    assert MAX_TAGS_PER_FLIGHT == 20


def test_the_mean_of_the_measured_spread_is_nowhere_near_the_threshold() -> None:
    """The summary of the whole file in one line: an ordinary flight of this fleet is
    at less than half the threshold, so the warning is about a pack that changed and
    not about a pack that exists."""
    assert statistics.fmean(CELL_SPREAD_PER_FLIGHT) < CELL_DEVIATION_ALERT_V / 2
