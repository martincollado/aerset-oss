# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant answers in the account's language (#522, owner decision 5).

Three things are pinned here and each one is the way this goes wrong without a
sound:

* **Spanish accounts are unchanged, byte for byte.** The hashes below were taken
  from the commit BEFORE the language hole existed (main at bb3f5441). The system
  prompt is the legal half of the product and the bench measured it in that
  wording; «unchanged» is a measurement, not a promise. If you edit the Spanish
  prompt ON PURPOSE, refresh the hashes in the same commit and say so: this test
  failing is the prompt of every Spanish account changing.
* **English accounts get the English instruction**, and with it the frontier that
  keeps citations in their source language.
* **What the model really receives**, through the real loop: the instructions the
  `FunctionModel` sees, not the string the helper would have built.
"""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any

import pytest
from agent_harness import a_deps, a_request, collect
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from aerset_agent import engine as engine_module
from aerset_agent.engine import notice_for_an_empty_turn, stream_turn
from aerset_agent.prompt import rejection_for, spoken_rejection_for, system_prompt
from aerset_domain import assistant_language as L

TODAY = date(2026, 10, 31)

#: sha256 of the Spanish prompt, taken BEFORE the change, per (show_citations, spoken).
SPANISH_BEFORE = {
    (True, False): "bcfefd7127060c41f71a02309a8fdd8a9ef5f28b73158c96d69fb4f6aa5f2964",
    (True, True): "54358c4c812f07c6067080cf16b4077b3e5a6784b8138fa43c7fd2ec97e0d59f",
    (False, False): "ada539a01943709f025f9040530db7738ba53c9c944ca6f9b6dcbcc739eb5e53",
    (False, True): "54358c4c812f07c6067080cf16b4077b3e5a6784b8138fa43c7fd2ec97e0d59f",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize(("show", "spoken"), sorted(SPANISH_BEFORE))
def test_the_spanish_prompt_is_byte_identical_to_the_one_before(show: bool, spoken: bool) -> None:
    expected = SPANISH_BEFORE[(show, spoken)]
    # With no locale at all (every caller that predates the parameter)...
    assert _sha(system_prompt(show_citations=show, today=TODAY, spoken=spoken)) == expected
    # ...and with the locale spelled out.
    assert (
        _sha(system_prompt(show_citations=show, today=TODAY, spoken=spoken, locale="es"))
        == expected
    )


@pytest.mark.parametrize("spoken", [False, True])
def test_the_english_prompt_differs_from_the_spanish_one_only_in_the_language_rule(
    spoken: bool,
) -> None:
    es = system_prompt(show_citations=True, today=TODAY, spoken=spoken, locale="es")
    en = system_prompt(show_citations=True, today=TODAY, spoken=spoken, locale="en")
    assert es != en
    # Put the Spanish sentence back where the English block is: nothing else moved.
    block = L.language_rule("en", buttons=not spoken)
    assert block in en
    assert en.replace(block, L.SPANISH_LANGUAGE_RULE) == es


def test_the_spanish_prompt_still_carries_the_sentence_it_always_did() -> None:
    assert L.SPANISH_LANGUAGE_RULE in system_prompt(show_citations=True, today=TODAY)
    assert "Respondes en español" in system_prompt(show_citations=True, today=TODAY)


def test_the_english_prompt_says_answer_in_english_and_keeps_the_citations_as_published() -> None:
    en = system_prompt(show_citations=True, today=TODAY, locale="en")
    assert "Respondes en español" not in en
    assert "ENGLISH" in en
    # The frontier of #226, in the model's instructions.
    assert "never translate a quotation" in en
    assert "Quotations stay in the language their authority published them in" in en
    # The Spanish fixed sentences the rules quote are said in English.
    assert "I don't have information to answer that." in en
    # The retrieval query stays Spanish: the tool's own description says so.
    assert "written in Spanish" in en


def test_the_english_buttons_clause_is_only_in_a_prompt_that_has_the_buttons_tool() -> None:
    chat = system_prompt(show_citations=True, today=TODAY, locale="en")
    voice = system_prompt(show_citations=True, today=TODAY, spoken=True, locale="en")
    assert "`ask_user` are English too" in chat
    assert "`ask_user` are English too" not in voice


def test_an_unknown_locale_gets_the_spanish_rule() -> None:
    assert L.language_rule("klingon") == L.SPANISH_LANGUAGE_RULE  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_a_refused_answer_is_asked_again_in_the_account_language() -> None:
    assert rejection_for(["x"]) == rejection_for(["x"], "es")
    assert rejection_for(["x"], "en").endswith("Write the new answer in English.")
    assert spoken_rejection_for(["x"], "en").endswith("Write the new answer in English.")
    assert "English" not in rejection_for(["x"], "es")


# --- what the model receives, through the real loop -----------------------------------


def _serving(model: Any):
    def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
        return model

    return build


async def _instructions_seen(locale: str, **request: Any) -> str:
    seen: list[AgentInfo] = []

    async def answers(messages: list[ModelMessage], info: AgentInfo):
        seen.append(info)
        yield "The regime that applies is A3; AESA requires it."

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            engine_module, "build_model", _serving(FunctionModel(stream_function=answers))
        )
        await collect(
            stream_turn(a_request(locale=locale, **request), a_deps(locale=locale, **request))
        )
    return seen[0].instructions or ""


async def test_an_english_account_turn_reaches_the_model_with_the_english_instruction() -> None:
    instructions = await _instructions_seen("en")
    assert "You answer in ENGLISH" in instructions
    assert "Respondes en español" not in instructions
    assert "never translate a quotation" in instructions


async def test_a_spanish_account_turn_reaches_the_model_with_the_spanish_instruction() -> None:
    instructions = await _instructions_seen("es")
    assert "Respondes en español, con frases cortas y sin adornos." in instructions
    assert "ENGLISH" not in instructions


async def test_an_english_voice_turn_gets_the_english_instruction_and_no_buttons_clause() -> None:
    instructions = await _instructions_seen("en", mode="voice")
    assert "You answer in ENGLISH" in instructions
    assert "CÓMO SE OYE LO QUE DICES" in instructions
    assert "`ask_user` are English too" not in instructions


async def test_the_refusal_retry_of_an_english_turn_asks_for_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gave: list[str] = []
    retries: list[str] = []

    async def grants_then_corrects(messages: list[ModelMessage], info: AgentInfo):
        if not gave:
            gave.append("first")
            yield "Puedes volar aquí sin problema."
        else:
            retries.append(str(messages[-1]))
            yield "The catalogue requires a notice to AESA; AESA decides."

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=grants_then_corrects))
    )
    events = await collect(stream_turn(a_request(locale="en"), a_deps(locale="en")))
    assert events[-1]["answer"].startswith("The catalogue requires")
    assert retries and "Write the new answer in English." in retries[0]


# --- the sentences the server writes ---------------------------------------------------


def test_the_spanish_empty_turn_notice_is_the_one_the_module_always_had() -> None:
    assert notice_for_an_empty_turn("") == engine_module.EMPTY_TURN_NOTICE
    assert notice_for_an_empty_turn("r1") == (
        engine_module.EMPTY_TURN_NOTICE + engine_module.EMPTY_TURN_REFERENCE.format(request_id="r1")
    )
    assert notice_for_an_empty_turn("r1", "es") == notice_for_an_empty_turn("r1")


def test_the_english_empty_turn_notice_names_the_reference() -> None:
    notice = notice_for_an_empty_turn("r1", "en")
    assert notice.startswith("We could not put together an answer")
    assert notice.endswith("Reference for support: `r1`.")
    assert "Referencia" not in notice


def test_the_english_notice_does_not_read_like_a_refusal() -> None:
    """Same property the Spanish one has (test_engine): a broken turn must not
    claim our sources say nothing."""
    from aerset_api.evals.bench import REFUSAL_FORMS, fold

    folded = fold(L.EMPTY_TURN["en"])
    assert [form for form in REFUSAL_FORMS if form in folded] == []


async def test_an_english_empty_turn_is_served_in_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def says_nothing(messages: list[ModelMessage], info: AgentInfo):
        yield ""

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=says_nothing))
    )
    events = await collect(stream_turn(a_request(locale="en"), a_deps(locale="en")))
    assert events[0]["text"].startswith(L.EMPTY_TURN["en"])
    assert events[-1]["empty"] is True


async def test_an_english_failure_mid_turn_is_said_in_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def explodes(messages: list[ModelMessage], info: AgentInfo):
        raise RuntimeError("boom")
        yield ""

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=explodes))
    )
    en = await collect(stream_turn(a_request(locale="en"), a_deps(locale="en")))
    es = await collect(stream_turn(a_request(locale="es"), a_deps(locale="es")))
    assert [e["type"] for e in en] == ["error"]
    assert en[0]["message"] == L.TURN_FAILED["en"]
    # And the Spanish one is the sentence the engine always wrote.
    assert es[0]["message"] == (
        "El asistente no ha podido terminar la respuesta. Vuelve a intentarlo "
        "y, si se repite, escríbenos a soporte."
    )
