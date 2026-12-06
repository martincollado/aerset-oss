# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weather concerns, crossed against the sentences they used to be.

Issue **#236**, the last bite. Until 2026-09-11 `flight_conditions.assess()`
returned finished Spanish: the figures were already interpolated and the words
were welded to the engine. It now answers with facts and a `ConcernNote`, and
`flight_condition_notes.concern_note` composes them for whoever is looking.

## The baseline is TRANSCRIBED BY HAND, and that is the whole point

`SPANISH_BASELINE` below is the sentence the product answered with BEFORE the
catalogue existed, typed out with concrete values. Comparing the catalogue with
itself would pass whatever it said; this compares the catalogue with the product
of yesterday. Same discipline as `test_quota_messages.py` for the eight 402s and
`test_refusal_catalogue.py` for the hundred and fifty-eight refusals.

It was ALSO crossed by an independent path on the day of the move: the previous
tree was read with `git show`, its `assess()` run over the same `Conditions`, and
its `message` compared byte for byte with what this composer says — **170
sentences over 161 conditions, all 21 notes exercised, zero differences**. That
pass cannot live here (it needs the git object of a commit that moves), so what
stays is the transcription.

## What is NOT asserted here, and where it lives instead

That no route leans on the default locale is the sweep of
`test_refusal_catalogue.py`; that the two languages carry the same placeholders
and that neither is empty is the registry walk of `test_message_catalogue.py`,
which discovers this block rather than being told about it; and that neither
language grants permission is `test_no_promises.py`, which sweeps both catalogue
files with both languages' forbidden shapes.
"""

from __future__ import annotations

import pytest

from aerset_domain.flight_condition_notes import SHARE_OF_THE_LIMIT, concern_note
from aerset_domain.flight_conditions import (
    Aircraft,
    ConcernNote,
    Conditions,
    Factor,
    assess,
)
from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.messages import FLIGHT_CONDITIONS

#: `(conditions, the Spanish sentence the engine used to compose)`, keyed by the
#: note each one produces. Every value was typed out from the previous state of
#: `assess()` with these exact figures — never rendered and pasted back.
SPANISH_BASELINE: dict[ConcernNote, tuple[Conditions, str]] = {
    ConcernNote.GUSTS_STOP_NAMED: (
        Conditions(gusts_ms=10.0, aircraft=Aircraft(name="Mini 4 Pro", max_wind_ms=8.0)),
        "Rachas de 10 m/s, por encima de los 8 m/s que aguanta tu Mini 4 Pro.",
    ),
    ConcernNote.GUSTS_STOP_OWN: (
        Conditions(gusts_ms=10.0, aircraft=Aircraft(name=None, max_wind_ms=8.0)),
        "Rachas de 10 m/s, por encima de los 8 m/s que aguanta tu aeronave.",
    ),
    ConcernNote.GUSTS_STOP_GENERIC: (
        Conditions(gusts_ms=14.0),
        "Rachas de 14 m/s, por encima de los 12 m/s que aguanta un multirrotor típico.",
    ),
    ConcernNote.GUSTS_CAUTION_OWN: (
        Conditions(gusts_ms=10.0, aircraft=Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0)),
        "Rachas de 10 m/s (83% de su límite). Son el factor que descoloca el gimbal, "
        "más que el viento sostenido.",
    ),
    ConcernNote.GUSTS_CAUTION_GENERIC: (
        Conditions(gusts_ms=11.0),
        "Rachas de 11 m/s. Son el factor que descoloca el gimbal, más que el viento sostenido.",
    ),
    ConcernNote.WIND_STOP_NAMED: (
        Conditions(wind_ms=9.0, aircraft=Aircraft(name="Mini 4 Pro", max_wind_ms=8.0)),
        "Viento sostenido de 9 m/s, por encima de los 8 m/s que resiste tu Mini 4 Pro.",
    ),
    ConcernNote.WIND_STOP_OWN: (
        Conditions(wind_ms=9.0, aircraft=Aircraft(name=None, max_wind_ms=8.0)),
        "Viento sostenido de 9 m/s, por encima de los 8 m/s que resiste tu aeronave.",
    ),
    ConcernNote.WIND_STOP_GENERIC: (
        Conditions(wind_ms=11.5),
        "Viento sostenido de 12 m/s, por encima del límite habitual de 11 m/s.",
    ),
    ConcernNote.WIND_CAUTION_NAMED: (
        Conditions(wind_ms=10.0, aircraft=Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0)),
        "Viento de 10 m/s, el 83% de los 12 m/s de tu Mavic 3 Pro: vuela, pero sin "
        "margen para una racha.",
    ),
    ConcernNote.WIND_CAUTION_OWN: (
        Conditions(wind_ms=11.5, aircraft=Aircraft(name=None, max_wind_ms=12.0)),
        "Viento de 12 m/s, el 96% de los 12 m/s de tu aeronave: vuela, pero sin "
        "margen para una racha.",
    ),
    ConcernNote.WIND_CAUTION_GENERIC: (
        Conditions(wind_ms=9.0),
        "Viento de 9 m/s: vuela, pero gasta batería y se nota en los planos.",
    ),
    ConcernNote.RAIN_STOP: (
        Conditions(precipitation_probability=90),
        "90% de probabilidad de lluvia. Casi ningún dron de cámara está protegido contra el agua.",
    ),
    ConcernNote.RAIN_CAUTION: (
        Conditions(precipitation_probability=50),
        "50% de probabilidad de lluvia. Ten plan B.",
    ),
    ConcernNote.VISIBILITY_STOP: (
        Conditions(visibility_m=900),
        "Visibilidad de 0.9 km. Mantener la aeronave a la vista, que es lo que exige "
        "el vuelo VLOS, deja de ser realista.",
    ),
    ConcernNote.VISIBILITY_CAUTION: (
        Conditions(visibility_m=4000),
        "Visibilidad de 4.0 km, por debajo de los 5 km que el escenario STS-02 exige como mínimo.",
    ),
    ConcernNote.COLD_NAMED: (
        Conditions(temperature_c=3.0, aircraft=Aircraft(name="X", max_wind_ms=12.0, temp_min_c=5)),
        "3 °C, por debajo del mínimo de 5 °C de tu X: las baterías pierden capacidad. "
        "Llévalas atemperadas.",
    ),
    ConcernNote.COLD_OWN: (
        Conditions(temperature_c=3.0, aircraft=Aircraft(name=None, max_wind_ms=12.0, temp_min_c=5)),
        "3 °C, por debajo del mínimo de 5 °C de tu aeronave: las baterías pierden "
        "capacidad. Llévalas atemperadas.",
    ),
    ConcernNote.COLD_GENERIC: (
        Conditions(temperature_c=-4.0),
        "-4 °C: las baterías pierden capacidad. Llévalas atemperadas.",
    ),
    ConcernNote.HEAT_NAMED: (
        Conditions(
            temperature_c=41.0,
            aircraft=Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0, temp_max_c=40),
        ),
        "41 °C, por encima del máximo de 40 °C de tu Mavic 3 Pro: vigila baterías y motores.",
    ),
    ConcernNote.HEAT_OWN: (
        Conditions(
            temperature_c=41.0, aircraft=Aircraft(name=None, max_wind_ms=12.0, temp_max_c=40)
        ),
        "41 °C, por encima del máximo de 40 °C de tu aeronave: vigila baterías y motores.",
    ),
    ConcernNote.HEAT_GENERIC: (
        Conditions(temperature_c=42.0),
        "42 °C: vigila la temperatura de baterías y motores.",
    ),
    # --- #287: these seven are NEW, so their baseline is the sentence as it was
    # written the day it was born, typed out here by hand with these figures.
    ConcernNote.WIND_ALOFT_STOP_NAMED: (
        Conditions(
            wind_ms=4.0,
            wind_aloft_ms=9.0,
            aloft_height_m=120,
            aircraft=Aircraft(name="Mini 4 Pro", max_wind_ms=8.0),
        ),
        "Viento de 9 m/s a 120 m, por encima de los 8 m/s que resiste tu Mini 4 Pro.",
    ),
    ConcernNote.WIND_ALOFT_STOP_OWN: (
        Conditions(
            wind_ms=4.0,
            wind_aloft_ms=9.0,
            aloft_height_m=120,
            aircraft=Aircraft(name=None, max_wind_ms=8.0),
        ),
        "Viento de 9 m/s a 120 m, por encima de los 8 m/s que resiste tu aeronave.",
    ),
    ConcernNote.WIND_ALOFT_STOP_GENERIC: (
        Conditions(wind_ms=7.0, wind_aloft_ms=11.5, aloft_height_m=100),
        "Viento de 12 m/s a 100 m, por encima del límite habitual de 11 m/s.",
    ),
    ConcernNote.WIND_ALOFT_CAUTION_NAMED: (
        Conditions(
            wind_ms=8.0,
            wind_aloft_ms=10.0,
            aloft_height_m=120,
            aircraft=Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0),
        ),
        "Viento de 10 m/s a 120 m, cerca de los 12 m/s de tu Mavic 3 Pro: arriba sopla "
        "más que donde despegas.",
    ),
    ConcernNote.WIND_ALOFT_CAUTION_OWN: (
        Conditions(
            wind_ms=8.0,
            wind_aloft_ms=10.0,
            aloft_height_m=120,
            aircraft=Aircraft(name=None, max_wind_ms=12.0),
        ),
        "Viento de 10 m/s a 120 m, cerca de los 12 m/s de tu aeronave: arriba sopla más "
        "que donde despegas.",
    ),
    ConcernNote.WIND_ALOFT_CAUTION_GENERIC: (
        Conditions(wind_ms=5.0, wind_aloft_ms=9.0, aloft_height_m=80),
        "Viento de 9 m/s a 80 m: arriba sopla más que donde despegas, y la vuelta se "
        "hace contra él.",
    ),
    ConcernNote.SHEAR_CAUTION: (
        Conditions(wind_ms=2.0, wind_aloft_ms=7.5, aloft_height_m=120),
        "A 120 m el viento sopla 6 m/s más que a 10 m: desde el suelo no se nota. "
        "Umbral nuestro, medido, no normativo.",
    ),
}


def _only_concern(conditions: Conditions, note: ConcernNote):
    """The concern carrying `note`, or a failure naming what came out instead."""
    concerns = [c for c in assess(conditions) if c.note is note]
    assert concerns, (
        f"{note.value} was not raised by {conditions}; what came out was "
        f"{[c.note.value for c in assess(conditions)]}"
    )
    return concerns[0]


# ---------------------------------------------------------------------------
# 1 · The Spanish did not move a byte
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("note", sorted(SPANISH_BASELINE, key=lambda n: n.value))
def test_the_spanish_sentence_is_the_one_that_was_there(note: ConcernNote) -> None:
    conditions, expected = SPANISH_BASELINE[note]
    assert concern_note(_only_concern(conditions, note), DEFAULT_LOCALE) == expected


def test_the_baseline_covers_every_note() -> None:
    """A note with no baseline is a sentence nobody checked against the product."""
    missing = sorted(n.value for n in ConcernNote if n not in SPANISH_BASELINE)
    assert not missing, f"these notes have no transcribed Spanish: {missing}"


@pytest.mark.parametrize("note", sorted(SPANISH_BASELINE, key=lambda n: n.value))
def test_the_english_is_not_the_spanish(note: ConcernNote) -> None:
    """The only mechanical signal a translation was forgotten is that it matches.

    Every one of these twenty-one carries words, so there is no `IDENTICAL_ON_PURPOSE`
    list here — unlike the spot vocabulary, where «Freestyle» is the same in both.
    """
    conditions, _ = SPANISH_BASELINE[note]
    concern = _only_concern(conditions, note)
    assert concern_note(concern, "en") != concern_note(concern, DEFAULT_LOCALE)


# ---------------------------------------------------------------------------
# 2 · The vocabulary and the catalogue, crossed in BOTH directions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_every_note_has_words_in_every_language(locale: str) -> None:
    """A key with no sentence renders as the key itself, at ERROR, in one language.

    `FLIGHT_CONDITIONS` is complete over `LOCALES` for the reason `QUOTA` is: this
    is answered inside a 200 to whoever is looking at the screen right now.
    """
    missing = sorted(n.value for n in ConcernNote if n.value not in FLIGHT_CONDITIONS[locale].notes)
    assert not missing, f"{locale} has no sentence for {missing}"


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_the_catalogue_carries_nothing_the_engine_cannot_raise(locale: str) -> None:
    """The other direction: a sentence nobody can reach is copy nobody reads."""
    known = {n.value for n in ConcernNote}
    extra = sorted(key for key in FLIGHT_CONDITIONS[locale].notes if key not in known)
    assert not extra, f"{locale} words concerns that `ConcernNote` does not declare: {extra}"


def test_every_note_is_reachable_from_assess() -> None:
    """An enum member no `Conditions` can produce is a branch that was deleted.

    The baseline is what proves it: each entry names the conditions that raise it,
    and `_only_concern` fails when they do not.
    """
    for note, (conditions, _) in SPANISH_BASELINE.items():
        _only_concern(conditions, note)


# ---------------------------------------------------------------------------
# 3 · The figures are shaped by the composer, exactly as the engine shaped them
# ---------------------------------------------------------------------------


def test_visibility_is_measured_in_metres_and_printed_in_kilometres() -> None:
    """The unit conversion belongs to the composer, and the fact to the dataclass."""
    concern = _only_concern(Conditions(visibility_m=4000), ConcernNote.VISIBILITY_CAUTION)
    assert concern.measured == 4000
    assert "4.0 km" in concern_note(concern, DEFAULT_LOCALE)
    assert "4.0 km" in concern_note(concern, "en")


def test_the_share_is_of_the_aircrafts_own_ceiling_and_not_of_the_caution_line() -> None:
    """A caution about wind says how close you are to the CEILING.

    Against `gust_caution` the same conditions would read «133% of its limit»,
    which is a number that contradicts the word CAUTION beside it.
    """
    concern = _only_concern(
        Conditions(gusts_ms=10.0, aircraft=Aircraft(name="Mavic 3 Pro", max_wind_ms=12.0)),
        ConcernNote.GUSTS_CAUTION_OWN,
    )
    assert concern.limit == 12.0
    assert "83%" in concern_note(concern, DEFAULT_LOCALE)


def test_only_the_three_notes_that_quote_a_share_are_in_the_set() -> None:
    """Printing «83% of the usual limit» would give the generic envelope the
    authority of a datasheet."""
    quote_a_share = {
        ConcernNote.GUSTS_CAUTION_OWN,
        ConcernNote.WIND_CAUTION_NAMED,
        ConcernNote.WIND_CAUTION_OWN,
    }
    assert quote_a_share == SHARE_OF_THE_LIMIT


def test_rain_and_visibility_carry_no_ceiling_and_that_is_their_shape() -> None:
    """Their two rungs are two different constants of the module, neither an
    aircraft's, and their sentences name them literally."""
    for conditions in (Conditions(precipitation_probability=90), Conditions(visibility_m=900)):
        for concern in assess(conditions):
            assert concern.limit is None, f"{concern.note.value} should quote no ceiling"


def test_a_generic_message_never_claims_to_be_a_named_aircrafts() -> None:
    """The property `test_flight_conditions.py` has pinned since the beginning,
    re-stated where the words are now composed."""
    unknown = Aircraft(name="Dron sin ficha")  # every limit None
    for concern in assess(Conditions(wind_ms=9.0, aircraft=unknown)):
        for locale in LOCALES:
            assert "Dron sin ficha" not in concern_note(concern, locale)
            assert "None" not in concern_note(concern, locale)


# ---------------------------------------------------------------------------
# 4 · It cannot raise, because the caller is the product's safety function
# ---------------------------------------------------------------------------


def test_an_unknown_locale_falls_back_and_does_not_raise() -> None:
    concern = _only_concern(Conditions(gusts_ms=14.0), ConcernNote.GUSTS_STOP_GENERIC)
    assert concern_note(concern, "kl") == concern_note(concern, DEFAULT_LOCALE)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_an_unknown_note_answers_with_its_key_and_does_not_raise() -> None:
    """A `KeyError` here would take down «is today a day to go out» over a footnote."""
    from aerset_domain.messages import condition_note

    assert condition_note("flight_conditions.nope", DEFAULT_LOCALE) == "flight_conditions.nope"


def test_a_template_missing_its_figures_answers_unformatted() -> None:
    from aerset_domain.messages import condition_note

    said = condition_note("flight_conditions.gusts.stop_named", DEFAULT_LOCALE)
    assert said == FLIGHT_CONDITIONS[DEFAULT_LOCALE].notes["flight_conditions.gusts.stop_named"]


# ---------------------------------------------------------------------------
# 5 · The probe
# ---------------------------------------------------------------------------


def test_the_baseline_would_notice_a_moved_byte() -> None:
    """A check that cannot go red proves nothing (#196).

    The comparison is over the COMPOSED sentence, so a byte moved in the
    catalogue, a figure formatted differently or a branch choosing another note
    all surface as the same failure.
    """
    conditions, expected = SPANISH_BASELINE[ConcernNote.RAIN_CAUTION]
    concern = _only_concern(conditions, ConcernNote.RAIN_CAUTION)
    assert concern_note(concern, DEFAULT_LOCALE) == expected
    assert concern_note(concern, DEFAULT_LOCALE) != expected.replace("plan B", "plan b")


def test_the_factor_of_each_note_is_the_one_its_prefix_names() -> None:
    """The prefix is a promise about which glyph the browser joins on."""
    factor_of = {
        "gusts": Factor.GUSTS,
        "wind": Factor.WIND,
        "rain": Factor.RAIN,
        "visibility": Factor.VISIBILITY,
        "cold": Factor.COLD,
        "heat": Factor.HEAT,
        "wind_aloft": Factor.WIND_ALOFT,
        "shear": Factor.SHEAR,
    }
    for note, (conditions, _) in SPANISH_BASELINE.items():
        prefix = note.value.split(".")[1]
        assert _only_concern(conditions, note).factor is factor_of[prefix]
