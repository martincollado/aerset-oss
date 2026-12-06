# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every condition the engine evaluates has a SENTENCE on the public rule page.

Wave 83, the same cross `test_condition_labels_web.py` already does for
`/studio/normativa` — and it is a second cross and not a duplicate, because the two
tables cannot be one.

## Why the words are written twice, on purpose

`test_condition_labels_web.py::test_the_labels_live_in_ONE_screen` requires that
exactly ONE file of the web tree names conditions, and that file is
`/studio/normativa`. So the public page cannot hold a table, and it does not: the
sentence is composed server-side in `routes/public_rules.py::conditions_in_words`
and printed as it arrives, exactly like the rule's title and its deadline note.

And the two SHOULD differ. `/studio/normativa` labels a form field for a customer
who already knows what a trámite is («Entorno: Urbano»); this labels a row for
somebody who arrived from a search engine and may not («Aplica cuando el vuelo es
en entorno urbano»). Different audience, different register — which is the same
reason the flight manual does not reuse the studio's wording.

## What went wrong once, and what this stops

Wave 66: `KNOWN_CONDITION_KEYS` had seven entries and the screen's table had six,
so the global class-marking rule printed

    Entorno: URBAN · unmarked_drone_over_250g

on the one screen whose job is telling a customer what applies to them. Nothing
failed. Here the blast radius is bigger: that raw identifier would go into
`/llms.txt`, into `/llms-full.txt` and into the `Article` JSON-LD of a page built to
be quoted.

## The fallback STAYS, and that is deliberate

`conditions_in_words` answers the raw key for something it does not know, because
that is louder than a blank and it is the string somebody transcribes when they
come to ask about it (the argument `labelIn` already carries). What this file
removes is the possibility of that fallback being reached by a key the engine ships
with.
"""

from __future__ import annotations

import pytest

from aerset_api.routes.public_rules import (
    _CONDITION_PHRASES,
    _ENVIRONMENT_WORDS,
    conditions_in_words,
)
from aerset_domain.enums import Environment
from aerset_domain.permits.engine import KNOWN_CONDITION_KEYS


def test_every_condition_the_engine_knows_has_a_sentence() -> None:
    missing = KNOWN_CONDITION_KEYS - _CONDITION_PHRASES.keys()
    assert not missing, (
        f"{sorted(missing)} would be printed as raw identifiers on /normativa, in "
        f"/llms.txt and inside the JSON-LD of a page built to be quoted. Add the "
        f"phrase to `_CONDITION_PHRASES` in `routes/public_rules.py`."
    )


def test_no_phrase_names_a_condition_the_engine_dropped() -> None:
    """The other direction, which is cheap and catches a rename.

    A phrase left behind after a key is renamed is dead copy that reads as
    supported, and the page would quietly go back to printing the raw new key.
    """
    extra = _CONDITION_PHRASES.keys() - KNOWN_CONDITION_KEYS
    assert not extra, f"{sorted(extra)} is not a condition the engine evaluates any more"


def test_every_stored_environment_has_a_WORD() -> None:
    """`URBAN` is a VALUE and not a word, which is what wave 66 found the hard way."""
    missing = {e.value for e in Environment} - _ENVIRONMENT_WORDS.keys()
    assert not missing, (
        f"{sorted(missing)} would be printed raw inside a sentence a stranger reads. "
        f"`enums.Environment` has {len(Environment)} members."
    )
    extra = _ENVIRONMENT_WORDS.keys() - {e.value for e in Environment}
    assert not extra, f"{sorted(extra)} is not an Environment any more"


def test_no_sentence_leaves_an_unfilled_placeholder() -> None:
    """A phrase with a hole nobody fills prints the hole.

    Only three keys carry one, and each carries exactly one: `environment` and
    `subcategory` take a list and `min_weight_g` takes a number. A third hole, or the wrong name, comes
    out as `{values}` on the page — `str.format` does not complain about a spare
    key, only about a missing one.
    """
    for key, phrase in _CONDITION_PHRASES.items():
        holes = [h for h in ("{value}", "{values}") if h in phrase]
        assert len(holes) <= 1, f"{key} carries {holes}; a phrase fills one hole or none"
        assert "{" not in phrase.replace("{value}", "").replace("{values}", ""), (
            f"{key} carries a placeholder this module does not fill: {phrase!r}"
        )


def test_an_unconditional_rule_says_ALWAYS_and_not_none() -> None:
    """«Sin condiciones» would read as «nothing is known about when it applies».

    An empty dict is what `rule_applies` treats as «always», so that is what it
    says. Six of the ten seeded rules are in this state.
    """
    sentence = conditions_in_words({})
    assert sentence.startswith("Siempre")
    assert "no depende" in sentence


@pytest.mark.parametrize(
    ("conditions", "expected_fragment"),
    [
        ({"environment": ["URBAN"]}, "en entorno urbano"),
        ({"environment": ["URBAN", "RURAL"]}, "entorno urbano o entorno rural"),
        ({"min_weight_g": 250}, "pesa 250 g o más"),
        ({"in_ctr": True}, "dentro de un CTR"),
        ({"is_night": True}, "nocturno"),
        ({"unmarked_drone_over_250g": True}, "no lleva marcado de clase EASA"),
        ({"in_protected_area": True}, "espacio natural protegido"),
        ({"near_aerodrome": True}, "entorno de un aeródromo"),
        (
            {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]},
            "la subcategoría A2 o la categoría específica o la categoría certificada",
        ),
    ],
)
def test_each_condition_reads_as_a_clause(conditions: dict, expected_fragment: str) -> None:
    sentence = conditions_in_words(conditions)
    assert sentence.startswith("Aplica cuando "), sentence
    assert sentence.endswith("."), sentence
    assert expected_fragment in sentence, sentence


def test_several_conditions_are_joined_as_a_spanish_enumeration() -> None:
    """Commas and a final «y», never a raw list — this is read, not parsed.

    The raw predicates travel in `conditions` for whoever wants to compute with
    them; this is the half for whoever wants to read them.
    """
    sentence = conditions_in_words({"environment": ["URBAN"], "unmarked_drone_over_250g": True})
    assert " y " in sentence
    assert "," not in sentence, "two clauses take «y» and no comma"

    three = conditions_in_words({"environment": ["URBAN"], "min_weight_g": 250, "is_night": True})
    assert three.count(",") == 1 and " y " in three, three


def test_an_UNKNOWN_key_falls_back_to_the_key_and_does_not_raise() -> None:
    """Louder than a blank, and it is the string somebody transcribes to ask about it.

    The tests above are what make this branch unreachable for a key the engine
    ships with; it exists for a row written by hand into the database.
    """
    sentence = conditions_in_words({"una_condicion_inventada": True})
    assert "una_condicion_inventada" in sentence


def test_the_environment_words_are_FULLER_than_the_studio_dropdown() -> None:
    """They have to survive inside a sentence, and that is why they are not shared.

    `forms.ts::ENVIRONMENTS` says «Urbano» — a label under a field heading, where the
    heading carries the noun. Here there is no heading: «Aplica cuando el vuelo es en
    Urbano» is not a sentence. This asserts the DIFFERENCE so nobody «unifies» the
    two tables and breaks the prose, which is the shape of change that reads like
    tidying up.
    """
    for value, words in _ENVIRONMENT_WORDS.items():
        assert len(words) > len(value.split("_")[0]), (
            f"{value} → {words!r} is as bare as the dropdown's label; it has to carry "
            f"its noun to work inside «Aplica cuando el vuelo es en …»"
        )
        assert words == words.lower() or words[0].islower(), (
            f"{words!r} is capitalised, so it reads as a heading inside a sentence"
        )


def test_every_subcategory_value_the_seed_uses_has_a_WORD() -> None:
    """`SPECIFIC` is a VALUE the engine matches on and not a word a stranger reads."""
    from aerset_api.routes.public_rules import _SUBCATEGORY_WORDS
    from aerset_api.scripts.seed import GLOBAL_RULES

    used = {v for r in GLOBAL_RULES for v in r["conditions"].get("subcategory", [])}
    assert used, "no seeded rule keys on the subcategory any more; drop this test with it"
    assert used <= _SUBCATEGORY_WORDS.keys(), used - _SUBCATEGORY_WORDS.keys()
