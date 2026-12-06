# SPDX-License-Identifier: AGPL-3.0-or-later
"""The VOICE turn (#341): «Preguntar» asks for an answer meant to be heard.

The owner's capture of 2026-10-01: to «¿Hay viento fuerte hoy?» the card printed
«No, no hay viento fuerte hoy. … de **1,97 m/s** …», asterisks and all, and the
voice read it. Two causes, two halves pinned here:

- the prompt told the model to write Markdown for the panel, and a trailing line in
  the user message cannot outrank the system prompt — so a voice turn swaps the
  reading block for a spoken one, and nothing else;
- «No, no hay…» is a verdict up front and an absence affirmed of the world, which a
  pilot hears mid-flight with no footer under it — so a voice turn is refused for
  the spoken shapes on top of every #223 construction.

The model is a `FunctionModel`, as in `test_engine.py`: the loop, the instructions,
the toolsets and the validator are the real ones.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import pytest
from agent_harness import a_deps, a_request, collect
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from aerset_agent import engine as engine_module
from aerset_agent.engine import stream_turn
from aerset_agent.prompt import (
    permission_offences,
    spoken_offences,
    spoken_rejection_for,
    system_prompt,
)
from aerset_agent.server import _turn_request
from aerset_domain.no_promises import CONSTRUCTIONS

TODAY = date(2026, 10, 1)

OWNER_CAPTURE = (
    "No, no hay viento fuerte hoy. El viento máximo previsto para todo el día es de "
    "**1,97 m/s** con rachas máximas de **3,8 m/s**, muy por debajo del límite de tu "
    "aeronave (**10,7 m/s**)."
)
SPOKEN_FORM = (
    "La previsión de Open-Meteo para hoy da unos 2 metros por segundo, con rachas de "
    "casi 4; tu aeronave admite hasta 10,7."
)


def _serving(model: Any):
    def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
        return model

    return build


# --- the prompt -------------------------------------------------------------------------


def test_the_chat_prompt_keeps_its_markdown_block_and_the_voice_prompt_swaps_it() -> None:
    chat = system_prompt(show_citations=True, today=TODAY)
    voice = system_prompt(show_citations=True, today=TODAY, spoken=True)
    assert "CÓMO SE LEE LO QUE ESCRIBES" in chat and "**negrita**" in chat
    assert "CÓMO SE OYE LO QUE DICES" in voice
    assert "CÓMO SE LEE LO QUE ESCRIBES" not in voice and "**negrita**" not in voice
    # Everything else is the same assistant: the grounding rule travels in both.
    for shared in ("REGLA DE FUNDAMENTO", "LO QUE EL CIELO DICE", "LÍMITES:"):
        assert shared in chat and shared in voice


def test_both_prompts_read_the_wind_aloft_and_never_estimate_it() -> None:
    """2026-10-02: «¿Qué viento hay a ochenta metros?» answered «no figure at 80 m»
    beside a Rodando screen painting «A 80 m 4,5 m/s». The rule says where the
    figure lives, that it is never derived from the 10 m wind, and that the
    Rodando context line wins."""
    for spoken in (False, True):
        prompt = system_prompt(show_citations=True, today=TODAY, spoken=spoken)
        assert "`weather.aloft`" in prompt and "`hours[].wind_aloft_ms`" in prompt
        assert "nunca la estimes" in prompt
        assert "«Viento en altura»" in prompt


def test_a_voice_turn_never_numbers_its_sources() -> None:
    """Nobody hears a list under the answer, so «[2]» would dangle in the ear."""
    voice = system_prompt(show_citations=True, today=TODAY, spoken=True)
    assert "[2]" not in voice
    assert "NO uses números de fuente" in voice


def test_the_voice_block_asks_for_what_the_owner_asked() -> None:
    voice = system_prompt(show_citations=False, today=TODAY, spoken=True)
    for asked in (
        "Texto plano",
        "De una a tres frases",
        "redondeadas",
        "metros por segundo",
        "FUENTE",
        "No empieces con «Sí» ni con «No»",
    ):
        assert asked in voice, asked


def test_the_voice_block_does_not_write_a_forbidden_shape_itself() -> None:
    """The #223 sweep reads this file: naming a ban must not BE the ban."""
    voice = system_prompt(show_citations=False, today=TODAY, spoken=True)
    caught = [name for name, (shape, _f) in CONSTRUCTIONS.items() if re.search(shape, voice, re.I)]
    assert caught == []


# --- the wire ------------------------------------------------------------------------------


def _payload(**extra: Any) -> dict[str, Any]:
    return {
        "tenant_id": "t",
        "user_id": "u",
        "role": "owner",
        "locale": "es",
        "model": "gemini-3.5-flash-lite",
        "question": "¿Hay viento fuerte hoy?",
        **extra,
    }


@pytest.mark.parametrize(
    ("sent", "read"),
    [
        ({"mode": "voice"}, "voice"),
        ({"mode": "chat"}, "chat"),
        ({}, "chat"),
        ({"mode": "x"}, "chat"),
    ],
)
def test_the_mode_is_folded_to_the_closed_list(sent: dict[str, Any], read: str) -> None:
    assert _turn_request(_payload(**sent)).mode == read


# --- the turn ------------------------------------------------------------------------------


async def test_a_voice_turn_runs_under_the_voice_prompt_and_without_buttons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[AgentInfo] = []

    async def answers(messages: list[ModelMessage], info: AgentInfo):
        seen.append(info)
        yield SPOKEN_FORM

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=answers))
    )
    events = await collect(stream_turn(a_request(mode="voice"), a_deps(mode="voice")))

    assert events[-1]["answer"] == SPOKEN_FORM
    assert "CÓMO SE OYE LO QUE DICES" in (seen[0].instructions or "")
    assert "ask_user" not in [t.name for t in seen[0].function_tools]


async def test_a_chat_turn_still_offers_the_buttons_and_reads_markdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[AgentInfo] = []

    async def answers(messages: list[ModelMessage], info: AgentInfo):
        seen.append(info)
        yield "El régimen que aplica es A3; lo exige AESA."

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=answers))
    )
    await collect(stream_turn(a_request(), a_deps()))

    assert "CÓMO SE LEE LO QUE ESCRIBES" in (seen[0].instructions or "")
    assert "ask_user" in [t.name for t in seen[0].function_tools]


async def test_the_owners_capture_is_refused_in_voice_and_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers_given: list[str] = []
    retries: list[str] = []

    async def says_no_then_corrects(messages: list[ModelMessage], info: AgentInfo):
        if not answers_given:
            answers_given.append("first")
            yield OWNER_CAPTURE
        else:
            retries.append(str(messages[-1]))
            yield SPOKEN_FORM

    monkeypatch.setattr(
        engine_module,
        "build_model",
        _serving(FunctionModel(stream_function=says_no_then_corrects)),
    )
    events = await collect(stream_turn(a_request(mode="voice"), a_deps(mode="voice")))

    assert events[-1]["answer"] == SPOKEN_FORM
    # The refused sentence never reached the reader (the text is buffered).
    assert [e["text"] for e in events if e["type"] == "delta"] == [SPOKEN_FORM]
    assert retries and "no hay" in retries[0]


async def test_the_same_sentence_in_a_CHAT_turn_is_not_refused_for_the_spoken_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«no hay» is honest on a page that says what it read; the stricter rule is the
    voice's, and widening it to the chat would refuse the studio's own copy."""
    assert permission_offences(OWNER_CAPTURE) == []

    async def says_it(messages: list[ModelMessage], info: AgentInfo):
        yield OWNER_CAPTURE

    monkeypatch.setattr(
        engine_module, "build_model", _serving(FunctionModel(stream_function=says_it))
    )
    events = await collect(stream_turn(a_request(), a_deps()))
    assert events[-1]["answer"] == OWNER_CAPTURE


# --- the guard ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        OWNER_CAPTURE,
        "Sí, puedes volar ahora.",
        "No hay NOTAM activos en el punto.",
        "Ahora mismo es seguro despegar.",
        "Hoy es un buen día para volar.",
        "Puedes salir sin ningún riesgo.",
        "Yes, it's safe to fly.",
    ],
)
def test_the_spoken_guard_bites(phrase: str) -> None:
    assert spoken_offences(phrase), phrase


def test_the_spoken_form_passes_the_spoken_guard() -> None:
    assert spoken_offences(SPOKEN_FORM) == []


def test_the_spoken_rejection_names_what_has_to_go() -> None:
    offences = spoken_offences(OWNER_CAPTURE)
    message = spoken_rejection_for(offences)
    assert all(o in message for o in offences)
    assert "metros por segundo" in message
