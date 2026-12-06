# SPDX-License-Identifier: AGPL-3.0-or-later
"""The papers block's copy, in every language it claims to have. Issue **#244**.

`FlightPapersMessages` gives up the guarantee the rest of this package has — a
locale that forgets a field is a `TypeError` at import — because its two halves
are mappings of KEYS, which is the same trade `RefusalMessages` made and for the
same reason: what a block has to say grows with the block, and a dataclass field
per sentence would look like the guarantee without being it. This file is what
replaces it, and it has to be at least as strict in the direction that matters:

  - **completeness by key, not by field.** A sentence added in Spanish and
    forgotten in English is red HERE and would otherwise be a Spanish sentence
    served to an English studio with nothing going wrong anywhere;
  - **the same holes in both.** A translation that drops `{date}` reads perfectly
    and has lost the fact the sentence exists to carry — the failure
    `test_message_catalogue.py` describes for the mails, one registry over;
  - **and no coincidence.** Two identical strings in two languages are either a
    block that was copied and never translated or a coincidence somebody has to
    write down. There is no `IDENTICAL_ON_PURPOSE` here on purpose: not one of
    these sentences is a bare template or a proper name, so there is nothing that
    can honestly coincide.

The one thing it deliberately does NOT check is that a key is used: the sheet and
the route reach them by name at runtime and a sweep of the two modules would be a
third place to keep in step. What protects against a dead key is that both
readers answer with the KEY ITSELF when they cannot find a sentence, which is
visible on the screen and pinned by `apps/api/tests/test_flight_papers.py`.
"""

from __future__ import annotations

import re

import pytest

from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.messages import FLIGHT_PAPERS, papers_sentence, sheet_sentence

#: The two halves and the prefix each one's keys have to carry. The prefix is not
#: decoration: these keys are read out of two renderers, and a bare
#: `pilot.no_match` in a log line says nothing about which of them asked.
HALVES = {"papers": "flight_papers.", "sheet": "flight_sheet."}


def _placeholders(template: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", template))


def test_the_registry_covers_every_language_the_product_serves() -> None:
    """Complete over `LOCALES`, like `QUOTA` and unlike `CONSENT`.

    This is served inside a 200 to whoever is looking at their own flight, so a
    language the account screen offers and this registry does not carry is a
    studio reading in Spanish what its own papers said the day it flew.
    """
    assert set(FLIGHT_PAPERS) == set(LOCALES), (
        f"the block is written in {sorted(FLIGHT_PAPERS)} and the product serves {sorted(LOCALES)}"
    )


@pytest.mark.parametrize("half", sorted(HALVES))
def test_every_locale_carries_exactly_the_same_keys(half: str) -> None:
    reference = set(getattr(FLIGHT_PAPERS[DEFAULT_LOCALE], half))
    assert reference, f"the {half} half is empty: the sweep would prove nothing"
    for locale, catalogue in FLIGHT_PAPERS.items():
        mine = set(getattr(catalogue, half))
        missing = sorted(reference - mine)
        extra = sorted(mine - reference)
        assert not missing, f"{locale} is missing {missing} of the {half} half"
        assert not extra, f"{locale} carries {extra}, which {DEFAULT_LOCALE} does not"


@pytest.mark.parametrize("half", sorted(HALVES))
def test_every_key_says_which_surface_it_serves(half: str) -> None:
    prefix = HALVES[half]
    for locale, catalogue in FLIGHT_PAPERS.items():
        wrong = sorted(k for k in getattr(catalogue, half) if not k.startswith(prefix))
        assert not wrong, f"{locale} · {half}: {wrong} do not start with «{prefix}»"


@pytest.mark.parametrize("half", sorted(HALVES))
def test_no_sentence_is_empty(half: str) -> None:
    """A missing key answers with the key, which is visible. An EMPTY one is a
    blank space on a screen and a blank line on a PDF, and it passes every type
    check there is."""
    for locale, catalogue in FLIGHT_PAPERS.items():
        empty = sorted(k for k, v in getattr(catalogue, half).items() if not v.strip())
        assert not empty, f"{locale} · {half}: {empty} are empty"


@pytest.mark.parametrize("half", sorted(HALVES))
def test_every_translation_keeps_the_holes_of_the_original(half: str) -> None:
    reference = getattr(FLIGHT_PAPERS[DEFAULT_LOCALE], half)
    findings = []
    for locale, catalogue in FLIGHT_PAPERS.items():
        if locale == DEFAULT_LOCALE:
            continue
        for key, template in getattr(catalogue, half).items():
            expected = _placeholders(reference[key])
            got = _placeholders(template)
            if expected != got:
                findings.append(
                    f"{key}: {DEFAULT_LOCALE} has {sorted(expected)}, {locale} {sorted(got)}"
                )
    assert not findings, (
        "these sentences do not carry the same facts in every language:\n  - "
        + "\n  - ".join(findings)
    )


@pytest.mark.parametrize("half", sorted(HALVES))
def test_no_sentence_is_left_untranslated_by_accident(half: str) -> None:
    """The failure a review cannot see: a value present in every language and
    identical in all of them. Copy is pasted between locales while a translation
    is in flight, and a block copied and not edited shows a diff full of green."""
    if len(FLIGHT_PAPERS) < 2:
        pytest.skip("one language: nothing to cross")
    reference = getattr(FLIGHT_PAPERS[DEFAULT_LOCALE], half)
    findings = []
    for locale, catalogue in FLIGHT_PAPERS.items():
        if locale == DEFAULT_LOCALE:
            continue
        for key, template in getattr(catalogue, half).items():
            if template == reference[key]:
                findings.append(f"{locale} · {key}: «{template[:60]}»")
    assert not findings, (
        "these sentences are byte for byte the Spanish one — either they were "
        "copied and never translated, or they coincide and that has to be "
        "written down:\n  - " + "\n  - ".join(findings)
    )


def test_an_unknown_key_answers_with_the_key_and_never_raises() -> None:
    """The fallback that keeps a 200 a 200. A `KeyError` inside the composition of
    «what did my papers say that day» would be a 500 over a missing sentence."""
    assert papers_sentence("flight_papers.nope", DEFAULT_LOCALE) == "flight_papers.nope"
    assert sheet_sentence("flight_sheet.nope", DEFAULT_LOCALE) == "flight_sheet.nope"


def test_an_unserved_locale_falls_back_to_the_default_and_does_not_raise() -> None:
    said = papers_sentence("flight_papers.document.valid", "de", date="2026-05-14")  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    assert "2026-05-14" in said


def test_a_template_whose_holes_are_not_filled_comes_back_whole() -> None:
    """Unformatted and never an exception: a sentence with a visible `{date}` is a
    bug report; a 500 in front of somebody reading their own logbook is not."""
    said = papers_sentence("flight_papers.document.valid", DEFAULT_LOCALE)
    assert "{date}" in said


def test_the_tri_state_sentences_never_say_a_paper_lapsed_when_no_date_is_on_record() -> None:
    """The one semantic assertion of this file, and it is the sentence #244's
    checklist puts first: «no consta la fecha» is not «caducó», in either
    language. The wire calls that case `null`; the copy must not call it expired.
    """
    for locale, catalogue in FLIGHT_PAPERS.items():
        unverified = catalogue.papers["flight_papers.document.unverified"].lower()
        for forbidden in ("caducó", "expired on", "lapsed"):
            assert forbidden not in unverified, (
                f"{locale}: the «no date on record» sentence says «{forbidden}»"
            )
        assert catalogue.papers["flight_papers.insurance.unknown"].strip()
