# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spot vocabulary in two languages: same slugs, different words.

Issue **#226**, phase 3. The two spot forms and the awards table were the last
of the studio whose remaining Spanish was not the screen's to move: those labels
are SERVED, out of `aerset_domain.spots`, so `/studio/spots/nuevo` in English
painted an English heading over thirty-one Spanish checkboxes and nothing
anywhere went red.

## The shape, and why the translation sits BESIDE the source table

`VOCABULARIES` does not move a byte and the Spanish stays the source; the other
languages hang off it by KEY (`VOCABULARY_BY_LOCALE`, `vocabularies_in`). That
is the shape `apps/web/src/lib/forms.ts` already uses for the eleven
vocabularies that mirror `enums.py`, and it was taken here for the same measured
reason: `scripts/gen_docs_spots.py` renders `VOCABULARIES` and `AWARDS` field by
field into the panel's documentation and `test_docs_spots_generated.py` fails on
a moved character, while `routes/spots.py` splats `**vocabularies_in(...)` into a
response model. Nesting per locale would make every one of those read `en` as if
it were a field name — a guard that stops seeing, which is the failure this whole
wave exists to remove.

## What is asserted

1. **Every locale is COMPLETE**: same fields, same slugs, no term missing. A
   half-filled table is a form with two languages in one column, and
   `vocabularies_in` falls back per TERM, so the gap would be one checkbox —
   invisible in review and obvious to whoever is filling the form in.
2. **The slugs never move.** They are stored values; a translated key is a
   migration nobody wrote.
3. **No label is empty.** It passes every type check and is a checkbox with no
   words next to it.
4. **The English is not the Spanish**, with a list of legitimate coincidences
   that **may only shrink** — the shape `test_message_catalogue.py` uses, and the
   only mechanical signal there is for «copied and not translated».
5. **The Spanish did not move**, against a baseline transcribed here by hand.
   Comparing the table with itself would pass whatever it said, which is the
   argument `test_quota_messages.py` made for the eight 402s.
6. **The awards keep their POINTS in every language** and their `sobre_un_spot`,
   because a number is the same word everywhere and a second place to write one
   is what the `Award` dataclass exists to stop.
"""

from __future__ import annotations

import pytest

from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.spots import (
    AWARD_COPY_BY_LOCALE,
    AWARDS,
    VOCABULARIES,
    VOCABULARY_BY_LOCALE,
    award_copy_in,
    label_in,
    vocabularies_in,
)

#: The other languages: everything but the source one.
TRANSLATED = tuple(locale for locale in LOCALES if locale != DEFAULT_LOCALE)

#: Terms whose English is the Spanish word, on purpose. **It may only shrink.**
#:
#: Three of the five drone types are what the hobby calls them in every language,
#: Spanish included — they entered Spanish from English and were never
#: translated. A coincidence is the only mechanical trace a forgotten
#: translation leaves, so each one is written down instead of the signal being
#: switched off.
IDENTICAL_ON_PURPOSE: dict[tuple[str, str], str] = {
    ("drone_types", "micro_fpv"): "«Micro FPV» is the class name in both languages",
    ("drone_types", "long_range"): "«Long range» is English inside Spanish already",
    ("drone_types", "freestyle"): "«Freestyle» is the discipline's name, untranslated",
}


# ---------------------------------------------------------------------------
# 1-3 · Complete, keyed by the stored slug, and never blank
# ---------------------------------------------------------------------------


def test_the_sweep_is_not_looking_at_nothing() -> None:
    """A vocabulary that lost its fields would pass everything below (#196)."""
    assert len(VOCABULARIES) >= 7, f"only {len(VOCABULARIES)} vocabularies were found"
    assert sum(len(terms) for terms in VOCABULARIES.values()) >= 70


@pytest.mark.parametrize("locale", TRANSLATED)
def test_every_vocabulary_is_complete_in_every_language(locale: str) -> None:
    table = VOCABULARY_BY_LOCALE[locale]
    missing_fields = sorted(set(VOCABULARIES) - set(table))
    assert not missing_fields, (
        f"{locale}: these vocabularies have no translation at all: {missing_fields}. "
        "`vocabularies_in` falls back per term, so the whole group would come out "
        "in Spanish under an English heading"
    )
    for field, terms in VOCABULARIES.items():
        missing = sorted(set(terms) - set(table[field]))
        assert not missing, (
            f"{locale}/{field}: these terms have no words: {missing}. The gap is ONE "
            "checkbox, which is exactly the kind nobody sees in a review"
        )


@pytest.mark.parametrize("locale", TRANSLATED)
def test_no_translated_table_invents_a_slug(locale: str) -> None:
    """The other direction: a slug that is not a stored value cannot be selected,
    so its words are dead copy — and a translator spends a morning on those."""
    for field, terms in VOCABULARY_BY_LOCALE[locale].items():
        assert field in VOCABULARIES, f"{locale}: `{field}` is not a vocabulary"
        invented = sorted(set(terms) - set(VOCABULARIES[field]))
        assert not invented, (
            f"{locale}/{field}: these slugs exist nowhere: {invented}. The keys are "
            "STORED values — renaming one is a migration, translating one is a "
            "migration nobody wrote"
        )


@pytest.mark.parametrize("locale", LOCALES)
def test_no_label_is_empty(locale: str) -> None:
    blank = [
        f"{field}/{value}"
        for field, terms in vocabularies_in(locale).items()
        for value, label in terms.items()
        if not label.strip()
    ]
    assert not blank, f"{locale}: labels with no words {sorted(blank)}"


# ---------------------------------------------------------------------------
# 4 · The English is not the Spanish
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("locale", TRANSLATED)
def test_the_translation_is_not_a_copy(locale: str) -> None:
    """The probe of the whole file: a table that answered Spanish for every
    locale would pass everything above."""
    copied = [
        (field, value)
        for field, terms in VOCABULARIES.items()
        for value in terms
        if label_in(field, value, locale) == terms[value]
        and (field, value) not in IDENTICAL_ON_PURPOSE
    ]
    assert not copied, (
        f"{locale}: these terms read the same in both languages: {sorted(copied)}. "
        "Either translate them, or write them into IDENTICAL_ON_PURPOSE with the "
        "reason — a coincidence is the only mechanical trace a forgotten "
        "translation leaves"
    )


def test_an_identical_entry_that_protects_nothing_must_be_deleted() -> None:
    """The half that rots, same discipline as every other list of this shape."""
    stale: list[str] = []
    for (field, value), reason in IDENTICAL_ON_PURPOSE.items():
        assert reason.strip(), f"{field}/{value} is excused with no reason"
        if field not in VOCABULARIES or value not in VOCABULARIES[field]:
            stale.append(f"{field}/{value} (no such term)")
            continue
        if all(
            label_in(field, value, locale) != VOCABULARIES[field][value] for locale in TRANSLATED
        ):
            stale.append(f"{field}/{value} (now translated everywhere)")
    assert not stale, f"these entries no longer protect anything: {stale}"


# ---------------------------------------------------------------------------
# 5 · The Spanish did not move
# ---------------------------------------------------------------------------

#: Transcribed by hand from `aerset_domain.spots` as it stood on 2026-08-24,
#: BEFORE the second language. Not the whole table — one term per vocabulary,
#: chosen for the ones a translation is most likely to «tidy up»: the two
#: negative options (`ninguno`, `ninguna`), the accented ones, and the two that
#: carry a parenthetical.
SPANISH_BASELINE: dict[tuple[str, str], str] = {
    ("environment", "canon"): "Cañón / desfiladero",
    ("environment", "penas"): "Peñas / formaciones geológicas",
    ("environment", "paisaje"): "Paisaje singular y campos",
    ("drone_types", "estabilizado"): "Dron estabilizado",
    ("obstacles", "ninguno"): "No hay grandes obstáculos",
    ("obstacles", "arbustos_despegue"): "Arbustos en zona de despegue",
    ("cautions", "ninguna"): "No hay precauciones reseñables",
    ("cautions", "interferencias_magneticas"): "Posibles interferencias magnéticas (brújula, IMU)",
    ("cautions", "sin_satelites"): "Sin señal de satélites (modo Attitude)",
    ("best_time", "cualquiera"): "Cualquier época",
    ("best_time", "otono"): "Ideal en otoño",
    ("takeoff_flags", "desde_la_mano"): "Despegue desde la mano (arbustos, arena, nieve)",
    ("access_modes", "pista_4x4"): "Pista que pide 4x4 o altura libre",
    ("access_modes", "transporte_publico"): "Llega el transporte público",
}


@pytest.mark.parametrize(("field", "value"), sorted(SPANISH_BASELINE))
def test_the_spanish_label_is_the_one_that_was_there(field: str, value: str) -> None:
    assert label_in(field, value, DEFAULT_LOCALE) == SPANISH_BASELINE[(field, value)]


def test_an_unknown_term_answers_with_its_slug_and_does_not_raise() -> None:
    """`spot_panel` already did this: a value written by an older version of this
    code still has to paint as something, and `puesta sol` is louder than a
    blank. A `KeyError` here is a 500 on a public map pin."""
    assert label_in("best_time", "no_such_term", "en") == "no such term"
    assert label_in("no_such_field", "whatever", "es") == "whatever"


def test_an_unserved_locale_falls_back_to_spanish_and_does_not_raise() -> None:
    """The direction the whole product falls: a label in the wrong language is
    recoverable —the slug underneath is the same— and half a form in each
    language is not."""
    assert vocabularies_in("de") == VOCABULARIES  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


# ---------------------------------------------------------------------------
# 6 · The awards: words move, points do not
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("locale", LOCALES)
def test_every_award_has_words_in_every_language(locale: str) -> None:
    for kind, award in AWARDS.items():
        label, note = award_copy_in(kind, locale)
        assert label.strip(), f"{locale}/{kind}: award with no label"
        if award.note is not None:
            assert note and note.strip(), (
                f"{locale}/{kind}: the Spanish carries a note and this locale lost it. "
                "The note is what says a review needs a photo AND a comment"
            )
        else:
            assert note is None, f"{locale}/{kind}: a note the source table does not have"


@pytest.mark.parametrize("locale", TRANSLATED)
def test_the_award_copy_is_translated(locale: str) -> None:
    copied = [
        kind for kind, award in AWARDS.items() if award_copy_in(kind, locale)[0] == award.label
    ]
    assert not copied, f"{locale}: these award labels were not translated: {sorted(copied)}"


@pytest.mark.parametrize("locale", TRANSLATED)
def test_no_translated_award_invents_a_milestone(locale: str) -> None:
    invented = sorted(set(AWARD_COPY_BY_LOCALE[locale]) - set(AWARDS))
    assert not invented, (
        f"{locale}: copy for milestones nothing pays: {invented}. A `kind` is a "
        "ledger value and translating one would orphan somebody's history"
    )


def test_an_unknown_kind_goes_through_award_label() -> None:
    """A ledger row written by a version of this code that knew a milestone this
    one does not still has to read as something — the ledger is what explains a
    balance, so a row it cannot describe makes the balance unexplainable."""
    label, note = award_copy_in("some_old_kind", "en")
    assert label == "Some old kind" and note is None
