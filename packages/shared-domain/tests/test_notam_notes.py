# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why a NOTAM is on the list, in two languages — and the Spanish did not move.

Issue **#226**. `aerset_domain.notam` used to hand back finished Spanish
sentences, which made it the one place in the engine layer where a verdict and a
language were welded together. It now answers with FACTS —item D verbatim, item
F verbatim, the floor in metres, the shoot's ceiling— plus the KEY of each
reason, and `notam_notes.py` composes the words at the edge from the reader's
locale. One wording, two languages.

## What is asserted, and in which of the two ways

1. **The Spanish did not move a byte**, against a BASELINE transcribed from
   `notam.py` as it stood before the catalogue — never against the catalogue
   itself, which would pass whatever it said. That is the shape
   `test_quota_messages.py` set for the eight 402s and `test_equipment_warnings.py`
   repeated for the kit warnings.
2. **The seven reasons and the seven sentences are crossed BOTH WAYS.** A key
   with no sentence renders as nothing —`notam_notes` skips what it cannot say,
   because a `KeyError` while serving an airspace lookup is a screen that fails
   to load over a footnote— and a sentence no reason emits is a line somebody
   maintains and a reader trusts. Same two directions as
   `test_weather_factor_glyphs.py`, for the same reason.

## The probe, and why it is not optional here

The two languages have to actually DIFFER. Before this refactor the Spanish was
the only thing that existed, so an English baseline transcribed by a tired
reviewer out of the Spanish would pass every assertion in section 1 while the
product answered Spanish to everybody.

**Facts are not translated and that is checked too**: `{schedule}` is ENAIRE's
item D and `{floor}` its item F, so the same characters have to survive into both
languages — the frontier the mails draw around a document's title.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from aerset_domain.language import LOCALES
from aerset_domain.messages import NOTAM, notam_messages
from aerset_domain.notam import (
    FlightWindow,
    NotamReason,
    NotamRecord,
    Verdict,
    assess_notam,
)
from aerset_domain.notam_notes import notam_notes


def utc(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 1 · The baseline: what the module said before there was a catalogue
# ---------------------------------------------------------------------------

#: Transcribed by hand from `aerset_domain/notam.py` as of 2026-08-24, BEFORE
#: the copy moved — the three `_*_verdict` functions, seven f-strings between
#: them. Written out RENDERED, with the concrete values the cases below produce,
#: because a template compared with a template hides exactly the mistake this is
#: here for: a lost space, a lost full stop, a `«»` that became a `""`.
SPANISH_BASELINE = {
    "period_incomplete": "Periodo de validez incompleto: se mantiene.",
    "period_before": "El rodaje termina antes de que el NOTAM entre en vigor.",
    "period_after": "El NOTAM deja de estar en vigor antes del rodaje.",
    "schedule_unreadable": ("Horario diario «SR-SS»: no se pudo acotar el horario, se mantiene."),
    "schedule_outside": "Activo solo 0800-2100 UTC; las horas del rodaje quedan fuera.",
    "floor_unreferenced": (
        "Suelo del NOTAM «FL100»: no está referido al terreno, depende de la elevación "
        "del punto. Se mantiene."
    ),
    "floor_absent": (
        "Suelo del NOTAM sin dato: no está referido al terreno, depende de la elevación "
        "del punto. Se mantiene."
    ),
    "floor_above_flight": ("Su suelo está en 150 m AGL, por encima de los 120 m del rodaje."),
}

#: The same eight renderings in English. They are here for the same reason the
#: Spanish are: so that the day somebody edits `en.py` the diff of this file says
#: what moved.
ENGLISH_BASELINE = {
    "period_incomplete": "Validity period incomplete: kept.",
    "period_before": "The shoot ends before this NOTAM comes into force.",
    "period_after": "This NOTAM lapses before the shoot begins.",
    "schedule_unreadable": ("Daily schedule «SR-SS»: we could not bound the hours, so it is kept."),
    "schedule_outside": "Active only 0800-2100 UTC; the shoot's hours fall outside it.",
    "floor_unreferenced": (
        "The NOTAM's floor «FL100» cannot be compared with a height above ground: it "
        "depends on the elevation of the point. Kept."
    ),
    "floor_absent": (
        "The NOTAM's floor — not published — cannot be compared with a height above "
        "ground: it depends on the elevation of the point. Kept."
    ),
    "floor_above_flight": "Its floor is at 150 m AGL, above the shoot's 120 m.",
}


#: The real Santander NOTAM the golden tests use: V25702/26, 04/06 08:00 ->
#: 31/08 21:00, D) 0800-2100, F) GND, G) 00120M AGL.
SANTANDER = NotamRecord(
    notam_id="V25702/26",
    valid_from=utc(2026, 6, 4, 8, 0),
    valid_to=utc(2026, 8, 31, 21, 0),
    schedule="0800-2100",
    lower_text="GND",
    upper_text="00120M AGL",
)

#: One case per rendering above, built out of REAL records and real windows and
#: run through `assess_notam`. Nothing here fabricates a `NotamRelevance`: what
#: is being pinned is the whole path from ENAIRE's fields to the sentence, and a
#: hand-made relevance would pin the sentence and not the path.
CASES: dict[str, tuple[NotamRecord, FlightWindow]] = {
    "period_incomplete": (
        NotamRecord(valid_from=None, valid_to=None, lower_text="GND"),
        FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120),
    ),
    "period_before": (
        SANTANDER,
        FlightWindow(utc(2026, 5, 1, 12), utc(2026, 5, 1, 13), max_height_m_agl=120),
    ),
    "period_after": (
        SANTANDER,
        FlightWindow(utc(2026, 9, 30, 12), utc(2026, 9, 30, 13), max_height_m_agl=120),
    ),
    "schedule_unreadable": (
        # Candasnos V35409/26, whose item D is anchored to sunrise and sunset.
        NotamRecord(
            valid_from=utc(2026, 7, 19, 4, 37),
            valid_to=utc(2026, 8, 14, 19, 1),
            schedule="SR-SS",
            lower_text="SFC",
        ),
        FlightWindow(utc(2026, 8, 14, 2), utc(2026, 8, 14, 3), max_height_m_agl=120),
    ),
    "schedule_outside": (
        SANTANDER,
        FlightWindow(utc(2026, 8, 14, 21, 30), utc(2026, 8, 14, 22, 30), max_height_m_agl=120),
    ),
    "floor_unreferenced": (
        NotamRecord(valid_from=utc(2026, 8, 1), valid_to=utc(2026, 8, 31), lower_text="FL100"),
        FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120),
    ),
    "floor_absent": (
        # No item F at all. A different fact from an item F we could not read,
        # and the only one of the two the sentence has to NAME rather than quote.
        NotamRecord(valid_from=utc(2026, 8, 1), valid_to=utc(2026, 8, 31), lower_text=None),
        FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120),
    ),
    "floor_above_flight": (
        NotamRecord(
            valid_from=utc(2026, 8, 1),
            valid_to=utc(2026, 8, 31),
            lower_text="00150M AGL",
            upper_text="00300M AGL",
        ),
        FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 13), max_height_m_agl=120),
    ),
}


def _notes(case: str, locale: str) -> tuple[str, ...]:
    record, flight = CASES[case]
    return notam_notes(assess_notam(record, flight), locale)


class TestTheSpanishDidNotMove:
    @pytest.mark.parametrize("case", sorted(CASES))
    def test_each_sentence_is_the_one_that_was_there(self, case: str) -> None:
        assert _notes(case, "es") == (SPANISH_BASELINE[case],)

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_english_is_the_one_that_was_signed_off(self, case: str) -> None:
        assert _notes(case, "en") == (ENGLISH_BASELINE[case],)

    def test_the_baseline_is_not_comparing_the_catalogue_with_itself(self) -> None:
        """The probe: the two languages have to actually differ.

        Without it, a catalogue that answered Spanish for every locale would pass
        the English half above as soon as somebody transcribed the Spanish into
        `ENGLISH_BASELINE` — a mistake a tired reviewer makes, and one that has
        no other symptom.
        """
        for case in CASES:
            assert SPANISH_BASELINE[case] != ENGLISH_BASELINE[case], case

    def test_a_notam_that_applies_says_nothing_in_either_language(self) -> None:
        """The absence is the product, and it is the common case.

        A line repeated identically on every row is a caption for the list, not
        an annotation on a row.
        """
        flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 14), max_height_m_agl=120)
        relevance = assess_notam(SANTANDER, flight)
        assert relevance.applies and relevance.reasons == ()
        for locale in LOCALES:
            assert notam_notes(relevance, locale) == ()

    def test_no_planned_height_annotates_nothing(self) -> None:
        """`UNKNOWN` with no reason: the caller had nothing to compare against.

        The verdict is undecided and the row carries no note, because what is
        missing is the SHOOT's ceiling and not anything about this NOTAM. The
        screen says that once, above the list.
        """
        flight = FlightWindow(utc(2026, 8, 14, 12), utc(2026, 8, 14, 14), max_height_m_agl=None)
        relevance = assess_notam(SANTANDER, flight)
        assert relevance.height is Verdict.UNKNOWN and relevance.reasons == ()
        for locale in LOCALES:
            assert notam_notes(relevance, locale) == ()


class TestTheFactsAreNotTranslated:
    """Items D and F are ENAIRE's characters, in every language."""

    def test_item_d_survives_verbatim_into_both(self) -> None:
        for locale in LOCALES:
            assert "SR-SS" in _notes("schedule_unreadable", locale)[0], locale
            assert "0800-2100" in _notes("schedule_outside", locale)[0], locale

    def test_item_f_survives_verbatim_into_both(self) -> None:
        for locale in LOCALES:
            assert "FL100" in _notes("floor_unreferenced", locale)[0], locale

    def test_the_two_metre_figures_are_whole_and_unseparated(self) -> None:
        """`150` and `120`, never `150,0` and never a thousands separator.

        It is byte for byte what the module printed before this catalogue
        existed, and it is deliberate: a NOTAM floor is an altitude in the low
        hundreds, and a separator moved into it would be a number changing shape
        between two people reading the same shoot.
        """
        for locale in LOCALES:
            line = _notes("floor_above_flight", locale)[0]
            assert "150" in line and "120" in line, locale
            assert "150,0" not in line and "150.0" not in line, locale


class TestEveryReasonCanBeSaidInEveryLanguage:
    """The two directions, and the second one rots rather than breaks."""

    @pytest.mark.parametrize("locale", sorted(LOCALES))
    def test_the_registry_carries_every_language_the_product_offers(self, locale: str) -> None:
        """A locale the account screen offers and this registry does not carry
        would be an English studio reading in Spanish why a NOTAM was set aside —
        on the one screen where being unable to disagree with us is the cost."""
        assert locale in NOTAM

    @pytest.mark.parametrize("locale", sorted(LOCALES))
    def test_every_reason_the_engine_emits_renders_as_a_sentence(self, locale: str) -> None:
        """The direction that goes silently wrong.

        `notam_notes` skips a reason it cannot say, on purpose: a `KeyError`
        while serving an airspace lookup is a screen failing to load over a
        footnote. This is what stops that mercy from becoming a hole.
        """
        missing = [r for r in NotamReason if not getattr(notam_messages(locale), r.value, "")]
        assert not missing, (
            f"{locale}: these reasons have no sentence: {[r.value for r in missing]}. "
            "The engine emits them, so the list on Operaciones would be one line short "
            "with nothing anywhere going red"
        )

    @pytest.mark.parametrize("locale", sorted(LOCALES))
    def test_the_catalogue_carries_no_sentence_for_a_reason_nothing_emits(
        self, locale: str
    ) -> None:
        """The other direction. A sentence nothing sends is a line somebody
        maintains and a reader trusts, and it is how a stale spelling survives a
        rename: the old entry sits there looking like it works."""
        emitted = {r.value for r in NotamReason}
        # The two fragments are halves of ONE sentence's hole, not sentences.
        fragments = {"floor_quoted", "floor_absent"}
        declared = {f for f in notam_messages(locale).__dataclass_fields__} - fragments
        assert declared == emitted, f"{locale}: {sorted(declared ^ emitted)}"

    def test_every_reason_is_actually_exercised_by_a_case_above(self) -> None:
        """A baseline that skips a reason is a baseline that pins six of seven.

        `floor_unreferenced` is covered by two cases —item F unreadable and item
        F absent— which is why this counts reasons and not cases.
        """
        exercised = {assess_notam(record, flight).reasons[0] for record, flight in CASES.values()}
        assert exercised == set(NotamReason)
