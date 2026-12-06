# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant's language module (#522): every table has every locale, and the
Spanish text is the text the product always wrote.

The behavioural tests (what the model receives, byte-identical Spanish prompts)
live beside the code they drive: `apps/agent/tests/test_assistant_language.py` and
`apps/api/tests/test_assistant_language_in_process.py`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from aerset_domain import assistant_language as L
from aerset_domain.language import LOCALES

TABLES = {
    "UNREACHABLE": L.UNREACHABLE,
    "TURN_FAILED": L.TURN_FAILED,
    "EMPTY_TURN": L.EMPTY_TURN,
    "EMPTY_TURN_REFERENCE": L.EMPTY_TURN_REFERENCE,
}


@pytest.mark.parametrize("name", sorted(TABLES))
def test_every_table_has_every_locale_we_serve(name: str) -> None:
    assert set(TABLES[name]) == set(LOCALES), name


@pytest.mark.parametrize("name", sorted(TABLES))
def test_no_english_sentence_is_the_spanish_one(name: str) -> None:
    assert TABLES[name]["en"] != TABLES[name]["es"]
    # No accented Spanish punctuation or letters leaked into the English copy.
    assert not any(ch in TABLES[name]["en"] for ch in "áéíóúñ¿¡«»"), name


def test_the_reference_template_carries_the_request_id_in_both_languages() -> None:
    for locale in LOCALES:
        assert "{request_id}" in L.EMPTY_TURN_REFERENCE[locale]


def test_the_spanish_sentences_are_the_ones_the_product_always_wrote() -> None:
    assert L.UNREACHABLE["es"] == "El asistente no pudo terminar la respuesta. Vuelve a intentarlo."
    assert L.TURN_FAILED["es"] == (
        "El asistente no ha podido terminar la respuesta. Vuelve a intentarlo "
        "y, si se repite, escríbenos a soporte."
    )
    assert L.EMPTY_TURN["es"] == (
        "No hemos podido componer una respuesta esta vez. La consulta no se ha "
        "perdido: vuelve a enviarla y, si se repite, escríbenos a soporte."
    )
    assert L.EMPTY_TURN_REFERENCE["es"] == " Referencia para soporte: `{request_id}`."
    assert L.SPANISH_LANGUAGE_RULE == "Respondes en español, con frases cortas y sin adornos."


def test_the_empty_turn_notice_only_quotes_a_reference_when_there_is_one() -> None:
    for locale in LOCALES:
        assert L.empty_turn_notice("", locale) == L.EMPTY_TURN[locale]
        assert L.empty_turn_notice("abc", locale).endswith("`abc`.")


def test_an_unknown_locale_falls_back_to_spanish() -> None:
    assert L.sentence(L.UNREACHABLE, "klingon") == L.UNREACHABLE["es"]  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    assert L.rejection_suffix() == "" and L.rejection_suffix("es") == ""


def test_the_english_rule_keeps_citations_in_their_source_language() -> None:
    """The frontier of #226 (test_i18n_frontier.py), as an instruction to a model."""
    rule = L.language_rule("en")
    assert "ENGLISH" in rule
    assert "never translate a quotation" in rule
    assert "EXACTLY" in rule and "Spanish, for Spanish regulation" in rule
    assert L.language_rule("es") == L.SPANISH_LANGUAGE_RULE


def test_the_module_imports_nothing_but_the_language() -> None:
    """It is read by the API and by the agent, and by nothing that would drag the
    permit engine or a catalogue of rules into a prompt."""
    tree = ast.parse(Path(L.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imported <= {"__future__", "aerset_domain.language"}
