# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden tests for the flight-conditions assessment. These pin the semantics.

The property that matters most is the last one: an unknown factor must never
produce reassurance. A verdict built on missing data is worse than no verdict.

**The assertions below name `Factor` and never a word.** They used to say
«Rachas» and «Frío», because until 2026-08-24 those were the enum's own values
(#226) — the same string doing duty as the lookup key the browser joins a glyph
on and as the caption on screen. The words moved to the interface catalogue and
these moved with them, in the same commit: a golden test asserting on copy is a
golden test that goes red the day somebody rephrases a heading without changing a
verdict. `test_weather_factor_glyphs.py` is where the words are pinned.

**And since #236 the same is true of the REASON.** `Concern` carries a
`ConcernNote`, the measured figure and the ceiling; the sentence is composed at
the edge by `flight_condition_notes.concern_note`. Where this file still reads a
sentence it is to assert a FIGURE is in it — the property «a reason must cite its
number» — and the wording itself is pinned against the previous state of the tree
in `test_flight_condition_notes.py`.
"""

from aerset_domain.flight_condition_notes import concern_note
from aerset_domain.flight_conditions import (
    Aircraft,
    ConcernNote,
    Conditions,
    Factor,
    Severity,
    assess,
    worst,
)


def test_calm_conditions_raise_nothing() -> None:
    c = Conditions(
        wind_ms=3.0,
        gusts_ms=5.0,
        precipitation_probability=5,
        visibility_m=20000,
        temperature_c=20.0,
    )
    assert assess(c) == []
    assert worst(assess(c)) is None


def test_gusts_over_the_limit_stop() -> None:
    concerns = assess(Conditions(gusts_ms=14.0))
    assert worst(concerns) is Severity.STOP
    assert concerns[0].factor is Factor.GUSTS


def test_gusts_are_reported_before_sustained_wind() -> None:
    # Both trip, but the gust is the STOP and must lead: it is the delta that
    # upsets the aircraft, not the average.
    concerns = assess(Conditions(wind_ms=9.0, gusts_ms=13.0))
    assert concerns[0].severity is Severity.STOP
    assert concerns[0].factor is Factor.GUSTS


def test_visibility_below_the_sts_minimum_is_a_caution() -> None:
    concerns = assess(Conditions(visibility_m=4000))
    assert [c.severity for c in concerns] == [Severity.CAUTION]
    assert "5 km" in concern_note(concerns[0])


def test_visibility_that_defeats_vlos_stops() -> None:
    assert worst(assess(Conditions(visibility_m=800))) is Severity.STOP


def test_rain_probability_thresholds() -> None:
    assert assess(Conditions(precipitation_probability=20)) == []
    assert worst(assess(Conditions(precipitation_probability=50))) is Severity.CAUTION
    assert worst(assess(Conditions(precipitation_probability=90))) is Severity.STOP


def test_cold_and_heat_are_battery_cautions_not_stops() -> None:
    assert worst(assess(Conditions(temperature_c=-4.0))) is Severity.CAUTION
    assert worst(assess(Conditions(temperature_c=42.0))) is Severity.CAUTION


def test_every_concern_explains_itself() -> None:
    # A verdict the pilot cannot act on is the failure this module exists to fix.
    concerns = assess(
        Conditions(wind_ms=12.0, gusts_ms=15.0, precipitation_probability=80, visibility_m=900)
    )
    assert concerns
    for c in concerns:
        said = concern_note(c)
        assert said.strip()
        assert any(ch.isdigit() for ch in said), "a reason must cite its number"
        # The FACT and not the sentence: `measured` is what the dataclass froze,
        # and it is what a second composer (#229's checklist) would word.
        assert c.measured is not None


def test_unknown_factors_never_reassure() -> None:
    # Everything None: no concerns, because we know nothing — and callers must
    # not read an empty list as "safe to fly".
    assert assess(Conditions()) == []
    assert worst([]) is None


# --- Per-aircraft limits ------------------------------------------------------
#
# The generic thresholds approximate a typical consumer multirotor, which is a
# useful default and a poor answer for a specific machine: a 3.4 kg Inspire and a
# 135 g Neo do not share a wind limit. When the manufacturer publishes one, it
# wins — and the message names the aircraft, so the pilot can tell whose number
# they are reading.


def _heavy() -> Aircraft:
    """Published 12 m/s, well above the generic 11 m/s STOP."""
    return Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0, temp_min_c=-10, temp_max_c=40)


def _light() -> Aircraft:
    """Published 8 m/s, well BELOW the generic thresholds."""
    return Aircraft(name="Mini 4 Pro", max_wind_ms=8.0)


def test_a_tougher_aircraft_raises_the_bar_the_generic_threshold_set() -> None:
    # 11.5 m/s is over the generic 11 m/s STOP...
    generic = assess(Conditions(wind_ms=11.5))
    assert worst(generic) is Severity.STOP
    # ...but under the 12 m/s this aircraft is rated for, so it is not a STOP.
    own = assess(Conditions(wind_ms=11.5, aircraft=_heavy()))
    assert worst(own) is Severity.CAUTION


def test_a_lighter_aircraft_stops_where_the_generic_threshold_would_not() -> None:
    # 9 m/s is only a CAUTION generically...
    assert worst(assess(Conditions(wind_ms=9.0))) is Severity.CAUTION
    # ...and past the 8 m/s limit of this one. Reading the generic number here
    # would have told the operator to fly.
    concerns = assess(Conditions(wind_ms=9.0, aircraft=_light()))
    assert worst(concerns) is Severity.STOP
    assert concerns[0].aircraft == "Mini 4 Pro"
    assert "Mini 4 Pro" in concern_note(concerns[0])


def test_the_message_names_the_aircraft_and_its_number() -> None:
    c = assess(Conditions(wind_ms=10.0, aircraft=_heavy()))[0]
    assert c.aircraft == "Mavic 3 Pro"
    assert c.limit == 12.0  # its own limit, not the generic 11
    said = concern_note(c)
    assert "Mavic 3 Pro" in said
    assert "12" in said


def test_without_a_published_limit_it_falls_back_and_does_not_invent_one() -> None:
    """An aircraft with no wind figure must behave exactly like no aircraft: a
    missing limit means "not published", never "no limit"."""
    unknown = Aircraft(name="Dron sin ficha")  # every limit None
    assert assess(Conditions(wind_ms=9.0, aircraft=unknown)) == assess(Conditions(wind_ms=9.0))
    # And the generic concern must not claim to be the aircraft's own — neither in
    # the fact it freezes nor in the sentence the edge composes from it.
    only = assess(Conditions(wind_ms=9.0, aircraft=unknown))[0]
    assert only.note is ConcernNote.WIND_CAUTION_GENERIC
    assert only.aircraft is None
    assert "Dron sin ficha" not in concern_note(only)


def test_published_temperature_range_replaces_the_generic_one() -> None:
    cold = Aircraft(name="X", temp_min_c=5)  # refuses cold far earlier than 0 °C
    concerns = assess(Conditions(temperature_c=3.0, aircraft=cold))
    assert [c.factor for c in concerns] == [Factor.COLD]
    # 3 °C raises nothing on the generic 0 °C threshold.
    assert assess(Conditions(temperature_c=3.0)) == []


def test_a_limit_without_a_name_still_applies() -> None:
    """The regression this exists for.

    A shoot with two aircraft has a strictest limit but NO single name to print.
    The first version keyed the threshold off the name, so the 8 m/s ceiling was
    fetched from the database, passed in, and then silently ignored in favour of
    the generic 12 m/s — the operator was told to fly.
    """
    fleet = Aircraft(name=None, max_wind_ms=8.0)  # limit known, name is not
    concerns = assess(Conditions(gusts_ms=10.0, aircraft=fleet))
    assert worst(concerns) is Severity.STOP
    assert concerns[0].limit == 8.0
    said = concern_note(concerns[0])
    assert "8 m/s" in said
    # It must not invent a name it does not have.
    assert concerns[0].aircraft is None
    assert "None" not in said
