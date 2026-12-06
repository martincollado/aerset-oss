# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden tests for NOTAM relevance. These pin the semantics.

The properties that matter most are the fail-open ones: every shape the parser
does not fully understand must leave the NOTAM on the list. A NOTAM wrongly
hidden is the only outcome here that can hurt somebody, so most of this file is
about the cases where we decline to decide.

The payloads are shapes observed live in ENAIRE's servAIS NOTAM_UAS_APP_V3
service (Santander LEXJ, Santiago LEST, Candasnos/Huesca), not invented ones.

**Nothing here asserts on a SENTENCE, and since issue #226 it cannot**: this
module answers with facts and the key of each reason, and the words live at the
edge (`notam_notes.py`, pinned by `test_notam_notes.py`). That split is what this
file gained from the refactor — an assertion on «no se pudo acotar el horario»
was an assertion about copy sitting in the golden tests of an engine, and it
would have gone red the day somebody rephrased a note without changing a verdict.
"""

from datetime import UTC, datetime

import pytest

from aerset_domain.notam import (
    FlightWindow,
    NotamReason,
    NotamRecord,
    Verdict,
    assess_notam,
    parse_daily_windows,
    parse_level_m_agl,
)


def utc(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


# A real one: V25702/26 over Santander, 04/06 08:00 -> 31/08 21:00, D) 0800-2100,
# F) GND, G) 00120M AGL.
SANTANDER = NotamRecord(
    notam_id="V25702/26",
    valid_from=utc(2026, 6, 4, 8, 0),
    valid_to=utc(2026, 8, 31, 21, 0),
    schedule="0800-2100",
    lower_text="GND",
    upper_text="00120M AGL",
)


# --- item D parsing ----------------------------------------------------------


def test_simple_daily_window_is_read() -> None:
    assert parse_daily_windows("0800-2100") == ((480, 1260),)


def test_several_windows_in_one_item_d() -> None:
    assert parse_daily_windows("0800-1200 1400-1800") == ((480, 720), (840, 1080))


def test_window_crossing_midnight_becomes_two_ranges() -> None:
    assert parse_daily_windows("2200-0600") == ((1320, 1440), (0, 360))


def test_2400_is_accepted_as_end_of_day() -> None:
    assert parse_daily_windows("0800-2400") == ((480, 1440),)


@pytest.mark.parametrize(
    "item_d",
    [
        "SR-SS",  # observed live at Candasnos (V35409/26): sunrise to sunset
        "SR MINUS30-SS PLUS30",
        "MON-FRI 0800-1600",
        "JUL 01-15 0800-1600",
        "H24",
        "DAILY 0800-1600",
        "0800-1200 AND MON",
        "0800",
        "2500-2600",
        "0800-0800",
        "",
    ],
)
def test_anything_not_fully_understood_is_not_parsed(item_d: str) -> None:
    """None means "we do not read this", and the caller must keep the NOTAM."""
    assert parse_daily_windows(item_d) is None


def test_no_item_d_is_not_the_same_as_an_unreadable_one() -> None:
    assert parse_daily_windows(None) is None


# --- item F/G parsing --------------------------------------------------------


@pytest.mark.parametrize(("text", "metres"), [("GND", 0.0), ("SFC", 0.0), ("00120M AGL", 120.0)])
def test_ground_referenced_levels_are_read(text: str, metres: float) -> None:
    assert parse_level_m_agl(text) == metres


def test_feet_agl_are_converted() -> None:
    assert parse_level_m_agl("00500FT AGL") == pytest.approx(152.4)


@pytest.mark.parametrize(
    "text",
    [
        "FL065",  # pressure altitude: needs terrain elevation and QNH
        "FL100",
        "1500FT AMSL",
        "00450M AMSL",
        "1000FT MSL",
        "UNL",
        "400",  # no unit: assuming one is how 400 ft becomes 400 m
        "",
        None,
    ],
)
def test_levels_we_cannot_compare_return_none(text: str | None) -> None:
    assert parse_level_m_agl(text) is None


def test_q_line_numbers_are_not_metres() -> None:
    """The regression this module exists to prevent.

    ENAIRE publishes UPPER_VAL 400 for a NOTAM whose item G is `00100M AGL`:
    the Q line is hundreds of feet, rounded outward. Reading item G is the only
    way to get 100 m instead of 400 m.
    """
    assert parse_level_m_agl("00100M AGL") == 100.0


# --- the whole assessment ----------------------------------------------------


def test_shoot_inside_the_daily_window_keeps_the_notam() -> None:
    # 12:00-14:00 UTC on 14 Aug, inside 0800-2100.
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 14), max_height_m_agl=120)
    r = assess_notam(SANTANDER, flight)
    assert r.applies
    assert (r.period, r.schedule, r.height) == (
        Verdict.APPLIES,
        Verdict.APPLIES,
        Verdict.APPLIES,
    )
    assert r.reasons == ()


def test_shoot_after_the_daily_window_rules_it_out() -> None:
    # 21:30-22:30 UTC: the date is inside the period, the hours are not.
    flight = FlightWindow(utc(2026, 8, 14, 21, 30), utc(2026, 8, 14, 22, 30), max_height_m_agl=120)
    r = assess_notam(SANTANDER, flight)
    assert not r.applies
    assert r.schedule is Verdict.OUTSIDE
    assert r.reasons == (NotamReason.SCHEDULE_OUTSIDE,)
    # The fact the sentence quotes: item D verbatim, stripped and nothing else.
    assert r.schedule_text == "0800-2100"


def test_touching_the_edge_of_the_window_counts_as_inside() -> None:
    flight = FlightWindow(utc(2026, 8, 14, 21, 0), utc(2026, 8, 14, 22, 0), max_height_m_agl=120)
    assert assess_notam(SANTANDER, flight).schedule is Verdict.APPLIES


def test_a_local_evening_shoot_is_still_inside_a_utc_window() -> None:
    """The two-hour trap, spelled out.

    19:00-21:00 local Madrid in August is 17:00-19:00 UTC — comfortably inside
    `0800-2100`. Comparing the local clock against the NOTAM's UTC schedule
    would have said 21:00 was the edge and 22:30 was clear, when 22:30 local is
    20:30 UTC and very much inside.
    """
    flight = FlightWindow(utc(2026, 8, 14, 17), utc(2026, 8, 14, 19), max_height_m_agl=120)
    assert assess_notam(SANTANDER, flight).applies

    late = FlightWindow(utc(2026, 8, 14, 20, 30), utc(2026, 8, 14, 21, 30), max_height_m_agl=120)
    assert assess_notam(SANTANDER, late).applies


def test_shoot_spanning_two_utc_days_uses_both() -> None:
    # 23:00 on the 14th to 01:00 on the 15th UTC: the first hour is outside
    # 0800-2100, the check must still find the overlap on neither day.
    flight = FlightWindow(utc(2026, 8, 14, 22), utc(2026, 8, 15, 1), max_height_m_agl=120)
    assert assess_notam(SANTANDER, flight).schedule is Verdict.OUTSIDE

    overnight = NotamRecord(
        valid_from=utc(2026, 8, 1),
        valid_to=utc(2026, 8, 31),
        schedule="2200-0600",
        lower_text="GND",
    )
    assert assess_notam(overnight, flight).schedule is Verdict.APPLIES


def test_unreadable_schedule_keeps_the_notam_and_says_so() -> None:
    record = NotamRecord(
        notam_id="V35409/26",
        valid_from=utc(2026, 7, 19, 4, 37),
        valid_to=utc(2026, 8, 14, 19, 1),
        schedule="SR-SS",
        lower_text="SFC",
    )
    flight = FlightWindow(utc(2026, 8, 14, 2), utc(2026, 8, 14, 3), max_height_m_agl=120)
    r = assess_notam(record, flight)
    assert r.applies
    assert r.schedule is Verdict.UNKNOWN
    assert r.reasons == (NotamReason.SCHEDULE_UNREADABLE,)
    assert r.schedule_text == "SR-SS"


def test_no_item_d_means_the_whole_period() -> None:
    record = NotamRecord(
        valid_from=utc(2026, 5, 1),
        valid_to=utc(2026, 9, 30),
        schedule=None,
        lower_text="GND",
    )
    flight = FlightWindow(utc(2026, 8, 14, 3), utc(2026, 8, 14, 4), max_height_m_agl=120)
    r = assess_notam(record, flight)
    assert r.applies and r.schedule is Verdict.APPLIES


# --- period ------------------------------------------------------------------


def test_period_is_compared_as_instants_not_dates() -> None:
    """A NOTAM ending 31/08 21:00 does not cover a flight that lands at 22:00."""
    flight = FlightWindow(utc(2026, 8, 31, 21, 30), utc(2026, 8, 31, 22, 30), max_height_m_agl=120)
    r = assess_notam(SANTANDER, flight)
    assert not r.applies
    assert r.period is Verdict.OUTSIDE


def test_missing_period_bounds_keep_the_notam() -> None:
    record = NotamRecord(valid_from=None, valid_to=None, schedule="0800-2100", lower_text="GND")
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120)
    r = assess_notam(record, flight)
    assert r.applies and r.period is Verdict.UNKNOWN


# --- height ------------------------------------------------------------------


def test_a_floor_above_the_shoot_ceiling_rules_it_out() -> None:
    record = NotamRecord(
        valid_from=utc(2026, 8, 1),
        valid_to=utc(2026, 8, 31),
        lower_text="00150M AGL",
        upper_text="00300M AGL",
    )
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120)
    r = assess_notam(record, flight)
    assert not r.applies
    assert r.height is Verdict.OUTSIDE
    assert r.reasons == (NotamReason.FLOOR_ABOVE_FLIGHT,)
    # Both numbers the sentence compares, in metres AGL: item F parsed, and the
    # shoot's own ceiling. `00150M AGL` is metres already, so no conversion.
    assert (r.floor_m, r.flight_m) == (150.0, 120)


def test_a_ceiling_below_the_shoot_never_rules_it_out() -> None:
    """The aircraft climbs from the ground, so it crosses every band beneath it."""
    record = NotamRecord(
        valid_from=utc(2026, 8, 1),
        valid_to=utc(2026, 8, 31),
        lower_text="GND",
        upper_text="00050M AGL",
    )
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120)
    assert assess_notam(record, flight).applies


def test_an_amsl_or_flight_level_floor_is_undecidable_not_clear() -> None:
    for floor in ("FL100", "01500FT AMSL"):
        record = NotamRecord(
            valid_from=utc(2026, 8, 1), valid_to=utc(2026, 8, 31), lower_text=floor
        )
        flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120)
        r = assess_notam(record, flight)
        assert r.applies, floor
        assert r.height is Verdict.UNKNOWN
        assert r.reasons == (NotamReason.FLOOR_UNREFERENCED,), floor
        # The floor did not parse, and item F is still carried verbatim so the
        # edge can quote what could not be read.
        assert r.floor_m is None and r.floor_text == floor


def test_no_planned_height_cannot_rule_anything_out() -> None:
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=None)
    r = assess_notam(SANTANDER, flight)
    assert r.applies and r.height is Verdict.UNKNOWN


def test_a_shoot_exactly_at_the_floor_is_inside() -> None:
    record = NotamRecord(
        valid_from=utc(2026, 8, 1), valid_to=utc(2026, 8, 31), lower_text="00120M AGL"
    )
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120)
    assert assess_notam(record, flight).height is Verdict.APPLIES


# --- the invariant -----------------------------------------------------------


def test_unknown_never_hides_anything() -> None:
    """The whole contract in one assertion: only OUTSIDE removes a NOTAM."""
    blank = NotamRecord(notam_id="V00000/26")
    flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13))
    r = assess_notam(blank, flight)
    assert r.applies
    assert r.period is Verdict.UNKNOWN
    assert r.schedule is Verdict.APPLIES  # no item D at all: in force all period
    assert r.height is Verdict.UNKNOWN


def test_naive_datetimes_are_refused() -> None:
    """Assuming a naive time is UTC is the two-hour mistake; refuse instead."""
    with pytest.raises(ValueError, match="timezone-aware"):
        FlightWindow(datetime(2026, 8, 14, 12), datetime(2026, 8, 14, 13))
