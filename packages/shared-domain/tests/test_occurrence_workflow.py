# SPDX-License-Identifier: AGPL-3.0-or-later
"""The handler's three acts and the vocabulary a screen paints (#239, F2).

Two tables that a screen leans on and that nothing else was crossing:

1. **`TRANSITIONS`** — where each act starts, where it lands, who may take it
   and what it needs written down. `routes/occurrences.py` refuses from it and
   `available_acts` is painted from it, so a fourth act added here reaches both
   halves at once; what this file pins is that the table stays a state machine
   and not a list of buttons.
2. **the served vocabulary** — ten lists in two languages, keyed by the WIRE
   field name. `spots.py`'s shape (`VOCABULARIES` + `VOCABULARY_BY_LOCALE` +
   `vocabularies_in`) and `test_spot_vocabulary.py`'s discipline: every locale
   COMPLETE, the keys never moving, and the English not being the Spanish with a
   written list of legitimate coincidences.

## The three lists that are NOT translated are asserted as an ABSENCE

Annex VI's section headings and AESA's two dropdowns stay in the authority's
language, which is `test_i18n_frontier.py`'s rule reaching a served vocabulary:
a normative text translated by us has stopped being that text, and one of AESA's
own values translated is a value their form does not have. That absence is
pinned in both directions — no translated table for them, and no gap in the five
that ARE ours.
"""

from __future__ import annotations

from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.occurrences import (
    ANNEX_VI,
    PROBABLE_CAUSE_LABEL,
    SECTION_LABEL,
    TRANSITIONS,
    VOCABULARIES,
    VOCABULARY_BY_LOCALE,
    AircraftDamage,
    OccurrenceAct,
    OccurrenceClass,
    OccurrenceSection,
    OccurrenceStatus,
    acts_from,
    label_in,
    vocabularies_in,
)

#: The other languages: everything but the source one.
TRANSLATED = tuple(locale for locale in LOCALES if locale != DEFAULT_LOCALE)

#: The lists that belong to an authority and therefore have no translated table.
#: `routes/occurrences.py::UNTRANSLATED_VOCABULARIES` publishes the same three
#: names to the screen, and `test_occurrence_flow.py` crosses that half.
UNTRANSLATED = ("section", "probable_cause", "flight_area")

#: The one list that is OURS and has no translated table anyway: `VLOS`, `EVLOS`
#: and `BVLOS` are acronyms of the standard and read the same in every language,
#: so a translated table for them would be the Spanish copied across — which is
#: exactly the shape the coincidence check below exists to catch.
ACRONYMS = ("vlos",)

#: A label that reads the same in both languages and legitimately does. **It is
#: EMPTY and it is kept rather than deleted**: an empty set asserts «none of them
#: coincide» and a deleted one asserts nothing. It may only SHRINK, because a
#: coincidence is the only mechanical signal there is for «copied and not
#: translated», so an entry here is a decision and not a shortcut.
IDENTICAL_ON_PURPOSE: set[tuple[str, str]] = set()


# ---------------------------------------------------------------------------
# 1 · The three acts
# ---------------------------------------------------------------------------


def test_every_act_of_the_enum_is_in_the_table() -> None:
    """A member with no move is a button the screen cannot paint and a refusal
    the route cannot compose — and it would fail as a `KeyError` inside somebody
    pressing it."""
    assert set(TRANSITIONS) == set(OccurrenceAct)


def test_the_table_only_names_states_that_exist() -> None:
    """A status invented here would be written into the row and rejected by the
    `CHECK` of 0109 — in production, in front of whoever pressed the button."""
    known = set(OccurrenceStatus)
    for move in TRANSITIONS.values():
        assert set(move.origins) <= known, move.act
        assert move.destination in known, move.act


def test_the_machine_never_walks_backwards_and_CLOSED_is_final() -> None:
    """Reopening is not in the table and that is the decision, not an omission: a
    machine that walks backwards makes «cerrado» mean «cerrado por ahora», which
    is precisely the word an operator would show an inspector. What a reopening
    would be for is `follow_up`, and it is written without moving the state."""
    assert acts_from(OccurrenceStatus.CLOSED) == ()
    for move in TRANSITIONS.values():
        assert OccurrenceStatus.CLOSED not in move.origins, move.act


def test_only_SUBMIT_is_the_authors_and_only_CLOSE_demands_a_sentence() -> None:
    """The two flags of the table, asserted as the pair they are.

    An author who could close their own report is the one arrangement the
    independence of article 6(1) exists to prevent; a close with nothing written
    down cannot be told from a report somebody forgot about.
    """
    author_may = {act for act, move in TRANSITIONS.items() if move.author_may}
    needs_a_sentence = {act for act, move in TRANSITIONS.items() if move.needs_conclusion}
    assert author_may == {OccurrenceAct.SUBMIT}
    assert needs_a_sentence == {OccurrenceAct.CLOSE}


def test_a_draft_offers_exactly_one_move_and_an_unknown_status_offers_none() -> None:
    """`acts_from` never raises: a row written by a newer build paints no buttons
    rather than taking the screen down."""
    assert acts_from(OccurrenceStatus.DRAFT) == (OccurrenceAct.SUBMIT,)
    assert acts_from("A_STATUS_FROM_THE_FUTURE") == ()


# ---------------------------------------------------------------------------
# 2 · The vocabulary
# ---------------------------------------------------------------------------


def test_every_list_is_keyed_by_its_WIRE_field_name() -> None:
    """The screen looks a value up by the column it arrived in. A second name
    here would be a second name to keep in step, which is the drift this whole
    vocabulary exists without."""
    assert set(VOCABULARIES) == {
        "section",
        "occurrence_class",
        "flight_phase",
        "status",
        "aircraft_damage",
        "vlos",
        "operation_category",
        "reported_to_authority",
        "probable_cause",
        "flight_area",
    }


def test_the_lists_cover_their_enums_whole() -> None:
    """A value stored and not listed paints RAW on screen — honest, and ugly, and
    a gap somebody has to notice. These four are the ones a form offers."""
    assert set(VOCABULARIES["section"]) == {s.value for s in OccurrenceSection}
    assert set(VOCABULARIES["occurrence_class"]) == {c.value for c in OccurrenceClass}
    assert set(VOCABULARIES["status"]) == {s.value for s in OccurrenceStatus}
    assert set(VOCABULARIES["aircraft_damage"]) == {d.value for d in AircraftDamage}


def test_the_section_labels_are_the_ANNEXS_and_cover_every_section_it_uses() -> None:
    """A section the annex numbers and this table does not name would paint as
    `AIR_OPS` on a form — our value where the authority's heading belongs."""
    assert set(SECTION_LABEL) == set(OccurrenceSection)
    assert {entry.section for entry in ANNEX_VI} <= set(SECTION_LABEL)


def test_no_label_is_empty_in_any_language() -> None:
    """It passes every type check and it is a dropdown entry with no words in it."""
    for locale in LOCALES:
        for field, terms in vocabularies_in(locale).items():
            for value, label in terms.items():
                assert label.strip(), f"{locale}/{field}/{value}"


def test_every_translated_language_is_COMPLETE_over_the_five_that_are_ours() -> None:
    """`vocabularies_in` falls back per TERM, so a half-filled table is one entry
    in the wrong language rather than a whole list — invisible in review and
    obvious to whoever is filling the form in."""
    ours = [field for field in VOCABULARIES if field not in UNTRANSLATED and field not in ACRONYMS]
    for locale in TRANSLATED:
        table = VOCABULARY_BY_LOCALE.get(locale)
        assert table is not None, locale
        for field in ours:
            assert field in table, f"{locale} has no {field}"
            assert set(table[field]) == set(VOCABULARIES[field]), f"{locale}/{field}"


def test_the_acronyms_have_no_translated_table_either() -> None:
    """Asserted so it stays a decision: a table for them could only hold the same
    three words, and then the coincidence check would have to grant it three
    exemptions for nothing."""
    for locale in TRANSLATED:
        for field in ACRONYMS:
            assert field not in VOCABULARY_BY_LOCALE.get(locale, {}), f"{locale}/{field}"


def test_the_three_lists_of_an_AUTHORITY_have_no_translated_table_at_all() -> None:
    """The absence IS the decision, so it is asserted rather than left to be
    noticed. Annex VI's headings are a normative text and AESA's two dropdowns
    are values their own form expects pasted in verbatim."""
    for locale in TRANSLATED:
        for field in UNTRANSLATED:
            assert field not in VOCABULARY_BY_LOCALE.get(locale, {}), f"{locale}/{field}"
    # And they fall through whole, which is what makes the absence usable.
    for locale in LOCALES:
        assert vocabularies_in(locale)["probable_cause"] == {
            cause.value: label for cause, label in PROBABLE_CAUSE_LABEL.items()
        }


def test_the_keys_never_move_and_the_english_is_not_the_spanish() -> None:
    """The keys are STORED values: a translated one is a migration nobody wrote.
    And a label that is identical in both languages is the only mechanical signal
    there is for a translation somebody forgot."""
    for locale in TRANSLATED:
        translated = vocabularies_in(locale)
        for field, terms in VOCABULARIES.items():
            assert set(translated[field]) == set(terms), f"{locale}/{field}"
            if field in UNTRANSLATED or field in ACRONYMS:
                continue
            for value, spanish in terms.items():
                if translated[field][value] == spanish:
                    assert (field, value) in IDENTICAL_ON_PURPOSE, f"{locale}/{field}/{value}"


def test_an_unknown_value_comes_back_AS_STORED_and_a_missing_one_stays_missing() -> None:
    """A value written by a newer build has to paint as something, and the raw
    word is louder than a blank — the rule the event timeline already follows."""
    assert label_in("status", "FROM_THE_FUTURE", DEFAULT_LOCALE) == "FROM_THE_FUTURE"
    assert label_in("status", None, DEFAULT_LOCALE) is None
    assert label_in("a_field_that_is_not_there", "X", DEFAULT_LOCALE) == "X"


def test_an_entry_of_the_coincidence_list_that_stopped_coinciding_is_removed() -> None:
    """The shape `test_message_catalogue.py` already uses: a list that may only
    shrink empties itself as the translation is finished, instead of sitting
    there for ever granting an exemption nobody re-reads."""
    still_identical = {
        (field, value)
        for locale in TRANSLATED
        for field, terms in VOCABULARIES.items()
        if field not in UNTRANSLATED and field not in ACRONYMS
        for value in terms
        if vocabularies_in(locale)[field][value] == terms[value]
    }
    assert still_identical >= IDENTICAL_ON_PURPOSE, (
        f"these no longer coincide and may be dropped: {IDENTICAL_ON_PURPOSE - still_identical}"
    )
