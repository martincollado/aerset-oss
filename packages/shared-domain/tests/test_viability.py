# SPDX-License-Identifier: AGPL-3.0-or-later
"""The viability composition (#278): golden cases per state, the order, and failing closed.

Pure, like the permit engine's golden tests: every input is built by hand, no
provider is asked and no clock is read (`today` is a parameter). The cases are
the shapes a real shoot produces, one per state, plus the ones that must NEVER
come out clean.

The second half crosses the catalogue: every `ViabilityReason` has its sentence
in every language, with the same placeholders, and no sentence grants anything.
"""

from __future__ import annotations

import re
from dataclasses import fields, replace
from datetime import UTC, date, datetime
from string import Formatter

import pytest

from aerset_domain.buildings import AreaUse
from aerset_domain.flight_conditions import Factor
from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.messages import VIABILITY
from aerset_domain.no_promises import FORBIDDEN_BY_LOCALE
from aerset_domain.permits.engine import FACT_LABELS
from aerset_domain.viability import (
    LAYERS,
    SEVERITY,
    A3Facts,
    AirspaceFacts,
    GnssFacts,
    GnssOutcome,
    InfrastructureFacts,
    KpFacts,
    Layer,
    LayerVerdict,
    NotamFacts,
    PaperworkFacts,
    Procedure,
    ProcedureStatus,
    ProtectedFacts,
    ViabilityReason,
    ViabilityState,
    WeatherFacts,
    ZoneFact,
    assess_viability,
    compose,
    judge_a3,
    judge_airspace,
    judge_gnss,
    judge_infrastructure,
    judge_kp,
    judge_notam,
    judge_paperwork,
    judge_protected,
    judge_weather,
    worst,
)
from aerset_domain.viability_notes import field_of, reason_sentence

TODAY = date(2026, 9, 23)
SHOOT = date(2026, 9, 30)
NOW = datetime(2026, 9, 23, 8, 0, tzinfo=UTC)

S = ViabilityState
R = ViabilityReason


def _quiet(**overrides) -> dict:
    """Nine layers that say nothing against, on the shoot's own day.

    The Kp only speaks for the day of the shoot, so the clean baseline is a shoot
    TODAY; every other case changes one layer and keeps the rest quiet, so the
    overall state it produces is that layer's and nobody else's.
    """
    base = dict(
        paperwork=PaperworkFacts(checked_at=NOW),
        airspace=AirspaceFacts(located=True, available=True, checked_at=NOW),
        infrastructure=InfrastructureFacts(located=True, available=True, checked_at=NOW),
        protected=ProtectedFacts(located=True, available=True, checked_at=NOW),
        a3=A3Facts(located=True, reaches=True, consulted=True, settled=True, checked_at=NOW),
        notam=NotamFacts(located=True, available=True, checked_at=NOW),
        weather=WeatherFacts(located=True, available=True, window_judged=True, checked_at=NOW),
        kp=KpFacts(available=True, kp=2.33, checked_at=NOW, observed_at="2026-09-23T06:00:00"),
        gnss=GnssFacts(
            located=True,
            worst_pdop=0.9,
            worst_time="10:00",
            fewest=31,
            terrain_applied=True,
            checked_at=NOW,
            published="2026-09-22",
        ),
        shoot_date=TODAY,
        today=TODAY,
    )
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 1 · The order, pinned pair by pair
# ---------------------------------------------------------------------------


def test_the_severity_order_is_the_written_one() -> None:
    assert SEVERITY == (
        S.BLOCKED_BY_SOURCES,
        S.PAPERWORK_PENDING,
        S.CONDITIONS,
        S.UNKNOWN,
        S.NOTHING_FLAGGED,
    )
    assert set(SEVERITY) == set(ViabilityState)


@pytest.mark.parametrize("i", range(len(SEVERITY)))
@pytest.mark.parametrize("j", range(len(SEVERITY)))
def test_worst_of_any_pair_is_the_earlier_one(i: int, j: int) -> None:
    assert worst([SEVERITY[i], SEVERITY[j]]) is SEVERITY[min(i, j)]


def test_an_empty_list_is_unknown_and_never_clean() -> None:
    assert worst([]) is S.UNKNOWN


# ---------------------------------------------------------------------------
# 2 · One golden case per overall state
# ---------------------------------------------------------------------------


def test_nothing_flagged_only_when_all_nine_layers_say_so() -> None:
    result = assess_viability(**_quiet())
    assert result.state is S.NOTHING_FLAGGED
    assert [v.layer for v in result.layers] == list(LAYERS)
    assert all(v.state is S.NOTHING_FLAGGED and v.available for v in result.layers)
    assert result.unknown_layers == ()
    # Every layer names its source and carries a date.
    assert all(v.checked_at == NOW for v in result.layers)


def test_a_prohibited_zone_at_the_height_is_blocked_by_sources() -> None:
    result = assess_viability(
        **_quiet(
            airspace=AirspaceFacts(
                located=True,
                available=True,
                zones=(ZoneFact("LED-99 Zona prohibida", "PROHIBITED", True),),
            )
        )
    )
    assert result.state is S.BLOCKED_BY_SOURCES
    assert result.layers[1].reason is R.AIRSPACE_PROHIBITED
    assert result.layers[1].names == ("LED-99 Zona prohibida",)


def test_a_blocking_rule_is_blocked_and_a_refusal_too() -> None:
    blocking = Procedure(
        "URBAN_CLASS_MARKING", "Marcado de clase", ProcedureStatus.MISSING, blocking=True
    )
    refused = Procedure("CTR_COORDINATION", "Coordinación CTR", ProcedureStatus.REFUSED)
    one = judge_paperwork(PaperworkFacts(procedures=(blocking,)), today=TODAY)
    two = judge_paperwork(PaperworkFacts(procedures=(refused,)), today=TODAY)
    assert (one.state, one.reason) == (S.BLOCKED_BY_SOURCES, R.PAPERWORK_IMPEDIMENT)
    assert (two.state, two.reason) == (S.BLOCKED_BY_SOURCES, R.PAPERWORK_REFUSED)


def test_paperwork_pending_names_the_first_deadline_while_it_is_reachable() -> None:
    procedures = (
        Procedure(
            "CTR_COORDINATION",
            "Coordinación CTR",
            ProcedureStatus.PENDING,
            deadline=date(2026, 9, 25),
        ),
        Procedure(
            "INTERIOR",
            "Comunicación a Interior",
            ProcedureStatus.MISSING,
            deadline=date(2026, 9, 24),
        ),
    )
    verdict = judge_paperwork(PaperworkFacts(procedures=procedures), today=TODAY)
    assert verdict.state is S.PAPERWORK_PENDING
    assert verdict.reason is R.PAPERWORK_PENDING
    assert verdict.on == date(2026, 9, 24)
    assert verdict.count == 2
    result = assess_viability(**_quiet(paperwork=PaperworkFacts(procedures=procedures)))
    assert result.state is S.PAPERWORK_PENDING


def test_a_lead_time_that_no_longer_fits_is_pending_and_says_so_not_blocked() -> None:
    late = Procedure(
        "CTR_COORDINATION", "Coordinación CTR", ProcedureStatus.PENDING, deadline=date(2026, 9, 1)
    )
    verdict = judge_paperwork(PaperworkFacts(procedures=(late,)), today=TODAY)
    assert (verdict.state, verdict.reason) == (S.PAPERWORK_PENDING, R.PAPERWORK_LATE)


def test_a_deadline_that_falls_today_is_still_reachable() -> None:
    today = Procedure("X", "X", ProcedureStatus.PENDING, deadline=TODAY)
    assert judge_paperwork(PaperworkFacts(procedures=(today,)), today=TODAY).reason is (
        R.PAPERWORK_PENDING
    )


def test_filed_and_unanswered_is_still_pending() -> None:
    filed = Procedure("X", "X", ProcedureStatus.SUBMITTED, deadline=date(2026, 9, 1))
    verdict = judge_paperwork(PaperworkFacts(procedures=(filed,)), today=TODAY)
    assert (verdict.state, verdict.reason) == (S.PAPERWORK_PENDING, R.PAPERWORK_AWAITING)


def test_approved_on_record_and_no_procedure_at_all_are_both_nothing_flagged() -> None:
    approved = Procedure("X", "X", ProcedureStatus.APPROVED)
    one = judge_paperwork(PaperworkFacts(procedures=(approved,)), today=TODAY)
    two = judge_paperwork(PaperworkFacts(), today=TODAY)
    assert (one.state, one.reason) == (S.NOTHING_FLAGGED, R.PAPERWORK_ON_RECORD)
    assert (two.state, two.reason) == (S.NOTHING_FLAGGED, R.PAPERWORK_NONE)


def test_no_aircraft_or_unverified_specs_are_conditions() -> None:
    one = judge_paperwork(PaperworkFacts(has_aircraft=False), today=TODAY)
    two = judge_paperwork(PaperworkFacts(unverified=("weight",)), today=TODAY)
    assert (one.state, one.reason) == (S.CONDITIONS, R.PAPERWORK_NO_AIRCRAFT)
    assert (two.state, two.reason) == (S.CONDITIONS, R.PAPERWORK_UNVERIFIED)


def test_a_zone_that_reaches_the_flight_is_conditions() -> None:
    result = assess_viability(
        **_quiet(
            airspace=AirspaceFacts(
                located=True,
                available=True,
                zones=(ZoneFact("CTR SANTANDER", "REQ_AUTHORIZATION", True),),
            )
        )
    )
    assert result.state is S.CONDITIONS
    assert result.layers[1].reason is R.AIRSPACE_ZONES


def test_an_undecidable_zone_counts_and_a_ruled_out_one_does_not() -> None:
    undecidable = judge_airspace(
        AirspaceFacts(located=True, available=True, zones=(ZoneFact("TMA", "INFORMATION", None),))
    )
    ruled_out = judge_airspace(
        AirspaceFacts(located=True, available=True, zones=(ZoneFact("TMA", "INFORMATION", False),))
    )
    assert undecidable.state is S.CONDITIONS
    assert (ruled_out.state, ruled_out.reason) == (S.NOTHING_FLAGGED, R.AIRSPACE_ABOVE_HEIGHT)
    assert ruled_out.count == 1


def test_an_unrecognised_zone_type_is_conditions_never_clear() -> None:
    verdict = judge_airspace(
        AirspaceFacts(located=True, available=True, zones=(ZoneFact("Z", "SOMETHING_NEW"),))
    )
    assert verdict.state is S.CONDITIONS


def test_a_prohibited_zone_over_the_AREAS_blocks_too() -> None:
    verdict = judge_airspace(
        AirspaceFacts(
            located=True,
            available=True,
            areas_available=True,
            area_zones=(ZoneFact("P-1", "prohibited"),),
        )
    )
    assert verdict.state is S.BLOCKED_BY_SOURCES


def test_protected_areas_notam_weather_and_kp_raise_conditions() -> None:
    assert (
        assess_viability(
            **_quiet(protected=ProtectedFacts(located=True, available=True, names=("ZEC X",)))
        ).state
        is S.CONDITIONS
    )
    assert (
        assess_viability(
            **_quiet(notam=NotamFacts(located=True, available=True, applying=1, total=3))
        ).state
        is S.CONDITIONS
    )
    assert (
        assess_viability(
            **_quiet(
                weather=WeatherFacts(
                    located=True, available=True, window_judged=True, concern_factors=("WIND",)
                )
            )
        ).state
        is S.CONDITIONS
    )
    assert (
        assess_viability(**_quiet(kp=KpFacts(available=True, kp=5.33, scale="G1"))).state
        is S.CONDITIONS
    )


def test_a_protected_space_is_conditions_and_never_an_impediment() -> None:
    """Asking the manager is a procedure somebody else decides, not a closed door."""
    verdict = judge_protected(
        ProtectedFacts(located=True, available=True, names=("ZEC Dunas", "ZEPA Costa"))
    )
    assert (verdict.state, verdict.reason) == (S.CONDITIONS, R.PROTECTED_INSIDE)
    assert verdict.names == ("ZEC Dunas", "ZEPA Costa")


def test_after_sunset_alone_is_conditions() -> None:
    verdict = judge_weather(
        WeatherFacts(
            located=True, available=True, window_judged=True, after_sunset=True, sunset="21:02"
        ),
        shoot_date=TODAY,
        today=TODAY,
    )
    assert (verdict.state, verdict.reason, verdict.figure) == (
        S.CONDITIONS,
        R.WEATHER_AFTER_SUNSET,
        "21:02",
    )


def test_notam_set_aside_is_nothing_flagged_with_the_count() -> None:
    verdict = judge_notam(NotamFacts(located=True, available=True, applying=0, total=4))
    assert (verdict.state, verdict.reason, verdict.total) == (
        S.NOTHING_FLAGGED,
        R.NOTAM_SET_ASIDE,
        4,
    )


def test_the_weather_is_never_worse_than_conditions() -> None:
    """The thresholds are generic and operational: a windy day is not an impediment."""
    verdict = judge_weather(
        WeatherFacts(
            located=True,
            available=True,
            window_judged=True,
            concern_factors=tuple(f.value for f in Factor),
            after_sunset=True,
        ),
        shoot_date=TODAY,
        today=TODAY,
    )
    assert verdict.state is S.CONDITIONS


# ---------------------------------------------------------------------------
# 3 · Failing closed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "layer", "reason"),
    [
        (
            {"airspace": AirspaceFacts(located=True, available=False)},
            Layer.AIRSPACE,
            R.AIRSPACE_UNAVAILABLE,
        ),
        (
            {"airspace": AirspaceFacts(located=True, available=True, areas_available=False)},
            Layer.AIRSPACE,
            R.AIRSPACE_AREAS_UNAVAILABLE,
        ),
        (
            {"protected": ProtectedFacts(located=True, available=False)},
            Layer.PROTECTED_AREAS,
            R.PROTECTED_UNAVAILABLE,
        ),
        (
            {"notam": NotamFacts(located=True, available=False)},
            Layer.NOTAM,
            R.NOTAM_UNAVAILABLE,
        ),
        (
            {"weather": WeatherFacts(located=True, available=False)},
            Layer.WEATHER,
            R.WEATHER_UNAVAILABLE,
        ),
        (
            {"weather": WeatherFacts(located=True, available=False, rate_limited=True)},
            Layer.WEATHER,
            R.WEATHER_RATE_LIMITED,
        ),
        (
            {"weather": WeatherFacts(located=True, available=True, window_judged=False)},
            Layer.WEATHER,
            R.WEATHER_NOT_PUBLISHED,
        ),
        ({"kp": KpFacts(available=False)}, Layer.GEOMAGNETIC, R.KP_UNAVAILABLE),
        (
            {"infrastructure": InfrastructureFacts(located=True, available=False)},
            Layer.INFRASTRUCTURE,
            R.INFRASTRUCTURE_UNAVAILABLE,
        ),
        (
            {"a3": A3Facts(located=True, reaches=True, consulted=False)},
            Layer.A3_AREAS,
            R.A3_NOT_CONSULTED,
        ),
        (
            {"a3": A3Facts(located=True, reaches=True, consulted=True, covered=False)},
            Layer.A3_AREAS,
            R.A3_NO_COVERAGE,
        ),
        (
            {"a3": A3Facts(located=True, reaches=True, consulted=True, measured=False)},
            Layer.A3_AREAS,
            R.A3_UNAVAILABLE,
        ),
        (
            {"a3": A3Facts(located=True, reaches=True, consulted=True, settled=False)},
            Layer.A3_AREAS,
            R.A3_INCOMPLETE,
        ),
        (
            {"a3": A3Facts(located=True, reaches=None, consulted=True, settled=True)},
            Layer.A3_AREAS,
            R.A3_NO_AIRCRAFT,
        ),
        (
            {"kp": KpFacts(available=True, kp=None)},
            Layer.GEOMAGNETIC,
            R.KP_UNAVAILABLE,
        ),
    ],
)
def test_a_layer_that_could_not_speak_makes_nothing_flagged_impossible(
    overrides: dict, layer: Layer, reason: ViabilityReason
) -> None:
    result = assess_viability(**_quiet(**overrides))
    assert result.state is S.UNKNOWN
    assert result.unknown_layers == (layer,)
    row = next(v for v in result.layers if v.layer is layer)
    assert (row.state, row.reason) == (S.UNKNOWN, reason)


def test_no_coordinates_leaves_six_layers_unknown_and_says_why() -> None:
    result = assess_viability(
        **_quiet(
            airspace=AirspaceFacts(located=False, available=False),
            infrastructure=InfrastructureFacts(located=False, available=False),
            protected=ProtectedFacts(located=False, available=False),
            a3=A3Facts(located=False, reaches=True),
            notam=NotamFacts(located=False, available=False),
            weather=WeatherFacts(located=False, available=False),
        )
    )
    assert result.state is S.UNKNOWN
    assert result.unknown_layers == (
        Layer.AIRSPACE,
        Layer.INFRASTRUCTURE,
        Layer.PROTECTED_AREAS,
        Layer.A3_AREAS,
        Layer.NOTAM,
        Layer.WEATHER,
    )
    reasons = {v.layer: v.reason for v in result.layers}
    assert reasons[Layer.AIRSPACE] is R.AIRSPACE_NO_POINT
    assert reasons[Layer.WEATHER] is R.WEATHER_NO_POINT


def test_the_kp_is_a_reading_of_now_and_only_speaks_on_the_day() -> None:
    kp = KpFacts(available=True, kp=2.0)
    ahead = judge_kp(kp, shoot_date=SHOOT, today=TODAY)
    on_the_day = judge_kp(kp, shoot_date=TODAY, today=TODAY)
    assert (ahead.state, ahead.reason, ahead.available) == (S.UNKNOWN, R.KP_NOT_THE_DAY, True)
    assert (on_the_day.state, on_the_day.reason) == (S.NOTHING_FLAGGED, R.KP_NO_STORM)


def test_a_past_shoot_has_no_forecast_to_speak_for_it() -> None:
    verdict = judge_weather(
        WeatherFacts(located=True, available=True, window_judged=False),
        shoot_date=date(2026, 9, 1),
        today=TODAY,
    )
    assert (verdict.state, verdict.reason) == (S.UNKNOWN, R.WEATHER_PAST)


def test_an_unknown_layer_does_not_hide_a_worse_one_nor_the_gap() -> None:
    """The overall state is the worst thing our sources DID say; the gap travels beside it."""
    pending = Procedure("X", "X", ProcedureStatus.PENDING, deadline=SHOOT)
    result = assess_viability(
        **_quiet(
            paperwork=PaperworkFacts(procedures=(pending,)),
            airspace=AirspaceFacts(located=True, available=False),
        )
    )
    assert result.state is S.PAPERWORK_PENDING
    assert result.unknown_layers == (Layer.AIRSPACE,)


def test_an_unavailable_verdict_cannot_be_built_with_a_clean_state() -> None:
    for state in ViabilityState:
        if state is S.UNKNOWN:
            continue
        with pytest.raises(ValueError, match="must be UNKNOWN"):
            LayerVerdict(Layer.AIRSPACE, state, R.AIRSPACE_NONE, available=False)


def test_a_composition_missing_a_layer_raises_instead_of_coming_out_clean() -> None:
    every = assess_viability(**_quiet()).layers
    with pytest.raises(ValueError, match="missing"):
        compose(every[:-1])


def test_a_prohibited_point_zone_wins_over_a_failed_area_crossing() -> None:
    """A known impediment is known: the gap does not soften it."""
    verdict = judge_airspace(
        AirspaceFacts(
            located=True,
            available=True,
            zones=(ZoneFact("P", "PROHIBITED"),),
            areas_available=False,
        )
    )
    assert verdict.state is S.BLOCKED_BY_SOURCES


def test_a_different_day_changes_nothing_but_the_kp() -> None:
    """Planning a week ahead: every other layer clean, only the Kp cannot speak yet."""
    result = assess_viability(**_quiet(shoot_date=SHOOT))
    assert result.state is S.UNKNOWN
    assert result.unknown_layers == (Layer.GEOMAGNETIC,)


# ---------------------------------------------------------------------------
# 4 · The catalogue: every reason sayable, in every language, and never a permission
# ---------------------------------------------------------------------------


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


def test_every_reason_has_its_sentence_and_every_sentence_its_reason() -> None:
    declared = {f.name for f in fields(VIABILITY[DEFAULT_LOCALE])}
    words = {"joiner", "decimal_mark"} | {
        name for name in declared if name.startswith(("fact_", "factor_", "use_"))
    }
    reasons = {field_of(reason) for reason in ViabilityReason}
    assert reasons <= declared, f"reasons without a sentence: {sorted(reasons - declared)}"
    assert declared - words == reasons, (
        f"sentences with no reason: {sorted(declared - words - reasons)}"
    )


def test_the_catalogue_is_complete_over_the_languages_we_serve() -> None:
    assert set(VIABILITY) == set(LOCALES)


def test_the_two_vocabularies_the_composer_looks_up_are_covered() -> None:
    names = {f.name for f in fields(VIABILITY[DEFAULT_LOCALE])}
    assert {f"fact_{fact}" for fact in FACT_LABELS} <= names
    assert {f"factor_{factor.value.lower()}" for factor in Factor} <= names
    assert {f"use_{use.value}" for use in AreaUse} <= names


#: Same list-that-may-only-shrink discipline as `test_message_catalogue.py`.
IDENTICAL_ON_PURPOSE = {
    "joiner": "a comma and a space, the same punctuation in both",
    "use_industrial": "«industrial» is the same word in Spanish and in English (#286)",
}


@pytest.mark.parametrize("code", sorted(set(VIABILITY) - {DEFAULT_LOCALE}))
def test_no_sentence_is_empty_untranslated_or_missing_a_placeholder(code: str) -> None:
    reference = VIABILITY[DEFAULT_LOCALE]
    other = VIABILITY[code]
    for f in fields(reference):
        mine, theirs = getattr(reference, f.name), getattr(other, f.name)
        assert str(theirs).strip(), f"{code}.{f.name} is empty"
        assert _placeholders(mine) == _placeholders(theirs), f"{code}.{f.name}"
        if f.name not in IDENTICAL_ON_PURPOSE:
            assert mine != theirs, f"{code}.{f.name} is the Spanish text copied across"


def _every_composed_sentence(locale: str) -> list[str]:
    """One verdict per reason, with every fact filled, composed in `locale`."""
    out = []
    for reason in ViabilityReason:
        verdict = LayerVerdict(
            layer=Layer.PAPERWORK,
            state=S.UNKNOWN,
            reason=reason,
            available=False,
            names=("Nombre A", "Nombre B"),
            count=2,
            total=5,
            figure="G1",
            value=5.33,
            on=SHOOT,
        )
        out.append(reason_sentence(verdict, locale))
    return out


@pytest.mark.parametrize("locale", sorted(VIABILITY))
def test_no_composed_sentence_grants_a_permission_or_claims_completeness(locale: str) -> None:
    forbidden = FORBIDDEN_BY_LOCALE[locale]
    for sentence in _every_composed_sentence(locale):
        assert "{" not in sentence and "}" not in sentence, sentence
        for name, (pattern, _destination) in forbidden.items():
            assert not re.search(pattern, sentence, re.IGNORECASE), f"{name}: {sentence}"


def test_the_composer_translates_its_own_words_and_not_the_data() -> None:
    unverified = LayerVerdict(
        Layer.PAPERWORK, S.CONDITIONS, R.PAPERWORK_UNVERIFIED, True, names=("weight",)
    )
    concerns = replace(
        unverified, layer=Layer.WEATHER, reason=R.WEATHER_CONCERNS, names=("WIND", "GUSTS")
    )
    zones = replace(
        unverified, layer=Layer.AIRSPACE, reason=R.AIRSPACE_ZONES, names=("CTR SANTANDER",)
    )
    assert "el peso de la aeronave" in reason_sentence(unverified, "es")
    assert "the weight of the aircraft" in reason_sentence(unverified, "en")
    assert "viento, rachas" in reason_sentence(concerns, "es")
    assert "wind, gusts" in reason_sentence(concerns, "en")
    # A zone name is ENAIRE's and is never translated.
    assert "CTR SANTANDER" in reason_sentence(zones, "en")


def test_the_kp_keeps_noaas_digits_with_the_readers_decimal_mark() -> None:
    kp = LayerVerdict(Layer.GEOMAGNETIC, S.NOTHING_FLAGGED, R.KP_NO_STORM, True, value=2.33)
    assert "Kp 2,33" in reason_sentence(kp, "es")
    assert "Kp 2.33" in reason_sentence(kp, "en")
    assert "Kp 5)" in reason_sentence(replace(kp, value=5.0), "es")


def test_the_pending_deadline_is_printed_as_a_date() -> None:
    pending = LayerVerdict(
        Layer.PAPERWORK,
        S.PAPERWORK_PENDING,
        R.PAPERWORK_PENDING,
        True,
        names=("Coordinación CTR",),
        on=date(2026, 9, 24),
    )
    assert "24/09/2026" in reason_sentence(pending, "es")


# ---------------------------------------------------------------------------
# 5 · The two layers of #286: ENAIRE's infrastructure zones and A3's 150 m
# ---------------------------------------------------------------------------


def test_a_published_infrastructure_zone_over_the_point_is_conditions_and_names_it() -> None:
    result = assess_viability(
        **_quiet(
            infrastructure=InfrastructureFacts(
                located=True, available=True, containing=("ADIF", "ADIF"), nearby=3
            )
        )
    )
    row = next(v for v in result.layers if v.layer is Layer.INFRASTRUCTURE)
    assert (result.state, row.state, row.reason) == (
        S.CONDITIONS,
        S.CONDITIONS,
        R.INFRASTRUCTURE_INSIDE,
    )
    assert row.names == ("ADIF",)
    assert row.source.value == "enaire_infrastructure"


def test_a_zone_within_the_radius_is_conditions_with_the_nearest_distance() -> None:
    verdict = judge_infrastructure(
        InfrastructureFacts(located=True, available=True, nearby=2, nearest_m=37)
    )
    assert (verdict.state, verdict.reason, verdict.count, verdict.figure) == (
        S.CONDITIONS,
        R.INFRASTRUCTURE_NEARBY,
        2,
        "37",
    )
    assert "37 m" in reason_sentence(verdict, "es")


def test_nothing_published_is_nothing_flagged_and_its_sentence_names_the_gap() -> None:
    """ENAIRE is the source the norm designates; its silence is said WITH what it lacks."""
    verdict = judge_infrastructure(InfrastructureFacts(located=True, available=True))
    assert (verdict.state, verdict.reason) == (S.NOTHING_FLAGGED, R.INFRASTRUCTURE_NONE_PUBLISHED)
    es = reason_sentence(verdict, "es")
    assert "no consta" in es and "críticas no son públicas" in es and "carreteras" in es
    en = reason_sentence(verdict, "en")
    assert "not public" in en and "roads" in en


def test_the_infrastructure_layer_is_never_worse_than_conditions() -> None:
    for facts in (
        InfrastructureFacts(located=True, available=True, containing=("A",), nearby=9),
        InfrastructureFacts(located=True, available=True, nearby=1),
        InfrastructureFacts(located=False, available=False),
    ):
        state = judge_infrastructure(facts).state
        assert SEVERITY.index(state) >= SEVERITY.index(S.CONDITIONS), facts


def test_a3_is_not_this_shoots_regime_whatever_is_built_around() -> None:
    """A confirmed C1, or an urban C2 that can only fly A2: the 150 m is not theirs."""
    verdict = judge_a3(A3Facts(located=False, reaches=False))
    assert (verdict.state, verdict.reason, verdict.available) == (
        S.NOTHING_FLAGGED,
        R.A3_NOT_A3,
        True,
    )


def test_a3_areas_found_are_conditions_with_the_uses_as_words() -> None:
    verdict = judge_a3(
        A3Facts(
            located=True,
            reaches=True,
            consulted=True,
            settled=True,
            counted_uses=("residential", "commercial"),
            nearest_m=42,
        )
    )
    assert (verdict.state, verdict.reason, verdict.figure) == (S.CONDITIONS, R.A3_AREAS, "42")
    assert "residencial, comercial" in reason_sentence(verdict, "es")
    assert "42 m" in reason_sentence(verdict, "es")
    assert "residential, commercial" in reason_sentence(verdict, "en")
    assert "Estimación" in reason_sentence(verdict, "es")


def test_a3_buildings_of_unpublished_use_are_conditions_not_clean() -> None:
    verdict = judge_a3(
        A3Facts(located=True, reaches=True, consulted=True, settled=True, unpublished=2)
    )
    assert (verdict.state, verdict.reason, verdict.count) == (
        S.CONDITIONS,
        R.A3_UNPUBLISHED_USE,
        2,
    )


def test_a3_none_settled_is_nothing_flagged_and_says_parks_are_not_in_the_layer() -> None:
    verdict = judge_a3(A3Facts(located=True, reaches=True, consulted=True, settled=True))
    assert (verdict.state, verdict.reason) == (S.NOTHING_FLAGGED, R.A3_NONE)
    assert "áreas recreativas no" in reason_sentence(verdict, "es")
    assert "recreational areas are not" in reason_sentence(verdict, "en")


def test_the_a3_layer_is_at_most_conditions_over_every_input() -> None:
    """An estimate from use codes is never an impediment nor paperwork (#286)."""
    for reaches in (True, False, None):
        for consulted in (True, False):
            for covered in (True, False):
                for settled in (True, False):
                    for uses in ((), ("industrial",)):
                        facts = A3Facts(
                            located=True,
                            reaches=reaches,
                            consulted=consulted,
                            covered=covered,
                            settled=settled,
                            counted_uses=uses,
                            unpublished=1,
                        )
                        state = judge_a3(facts).state
                        assert SEVERITY.index(state) >= SEVERITY.index(S.CONDITIONS), facts


def test_a3_not_consulted_is_unknown_and_never_clean() -> None:
    """The viability never asks the Catastro: a cache miss is said, not read as «none»."""
    result = assess_viability(**_quiet(a3=A3Facts(located=True, reaches=True)))
    assert result.state is S.UNKNOWN
    assert result.unknown_layers == (Layer.A3_AREAS,)


# ---------------------------------------------------------------------------
# 6 · The GNSS layer (issue #288): our threshold, never past CONDITIONS
# ---------------------------------------------------------------------------


def _gnss(**overrides) -> GnssFacts:
    return replace(_quiet()["gnss"], **overrides)


def test_a_pdop_above_our_threshold_is_conditions_and_never_an_impediment() -> None:
    verdict = judge_gnss(_gnss(worst_pdop=7.4, worst_time="18:00"), shoot_date=TODAY, today=TODAY)
    assert (verdict.state, verdict.reason) == (S.CONDITIONS, R.GNSS_HIGH_PDOP)
    assert (verdict.figure, verdict.value) == ("18:00", 7.4)
    result = assess_viability(**_quiet(gnss=_gnss(worst_pdop=40.0)))
    assert result.state is S.CONDITIONS


def test_the_threshold_itself_is_not_crossed() -> None:
    from aerset_domain.gnss import PDOP_CONDITIONS_ABOVE

    at = judge_gnss(_gnss(worst_pdop=PDOP_CONDITIONS_ABOVE), shoot_date=TODAY, today=TODAY)
    assert at.state is S.NOTHING_FLAGGED


def test_no_fix_is_conditions_and_outranks_a_pdop() -> None:
    verdict = judge_gnss(_gnss(no_fix_time="07:00", worst_pdop=9.0), shoot_date=TODAY, today=TODAY)
    assert (verdict.state, verdict.reason, verdict.figure) == (S.CONDITIONS, R.GNSS_NO_FIX, "07:00")


@pytest.mark.parametrize(
    ("outcome", "reason", "available"),
    [
        (GnssOutcome.NO_ELEMENTS, R.GNSS_NO_ELEMENTS, False),
        (GnssOutcome.STALE, R.GNSS_STALE, False),
        (GnssOutcome.NO_ZONE, R.GNSS_NO_ZONE, False),
        (GnssOutcome.BEYOND_HORIZON, R.GNSS_NOT_YET, True),
    ],
)
def test_orbits_that_cannot_speak_are_unknown_never_open_sky(
    outcome: GnssOutcome, reason: ViabilityReason, available: bool
) -> None:
    result = assess_viability(**_quiet(gnss=_gnss(outcome=outcome, horizon_days=14)))
    assert result.state is S.UNKNOWN
    assert result.unknown_layers == (Layer.GNSS,)
    row = result.layers[-1]
    assert (row.layer, row.reason, row.available) == (Layer.GNSS, reason, available)


def test_no_point_and_a_past_date_are_unknown() -> None:
    no_point = judge_gnss(GnssFacts(located=False), shoot_date=TODAY, today=TODAY)
    past = judge_gnss(_gnss(), shoot_date=date(2026, 9, 1), today=TODAY)
    assert (no_point.state, no_point.reason) == (S.UNKNOWN, R.GNSS_NO_POINT)
    assert (past.state, past.reason, past.available) == (S.UNKNOWN, R.GNSS_PAST, True)


def test_without_the_terrain_the_reason_says_open_sky() -> None:
    masked = judge_gnss(_gnss(), shoot_date=TODAY, today=TODAY)
    open_sky = judge_gnss(_gnss(terrain_applied=False), shoot_date=TODAY, today=TODAY)
    assert masked.reason is R.GNSS_NONE
    assert open_sky.reason is R.GNSS_NONE_OPEN_SKY
    assert "relieve" in reason_sentence(open_sky, "es")
    assert "terrain" in reason_sentence(open_sky, "en")


def test_the_pdop_and_our_threshold_are_printed_with_the_readers_mark() -> None:
    high = judge_gnss(_gnss(worst_pdop=7.44, worst_time="18:00"), shoot_date=TODAY, today=TODAY)
    assert "PDOP 7,4 a las 18:00" in reason_sentence(high, "es")
    assert "umbral 6,0" in reason_sentence(high, "es")
    assert "PDOP 7.4 at 18:00" in reason_sentence(high, "en")
    assert "not a rule" in reason_sentence(high, "en")
