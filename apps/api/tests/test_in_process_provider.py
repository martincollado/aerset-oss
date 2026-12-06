# SPDX-License-Identifier: AGPL-3.0-or-later
"""The in-process engines are Gemini-only, and an OpenAI choice must not reach them.

`GeminiChatEngine` and the briefing generator call `google-genai` directly. With
`AGENT_URL` empty — a laptop, `pytest`, the bench — a plan pointed at an OpenAI
model (#272) would hand Gemini an OpenAI name, get a 404, and `call_or_fall_back`
would report a RETIREMENT that never happened. `_in_process_gemini` is the one
seam those three call sites share, and it serves the reserve with a line that
says why.
"""

from __future__ import annotations

import structlog

from aerset_api.model_for_request import ChosenModel
from aerset_api.routes.agent import _in_process_gemini


def test_a_gemini_choice_passes_through_untouched():
    with structlog.testing.capture_logs() as lines:
        kwargs = _in_process_gemini(
            ChosenModel(served="gemini-3.7-flash", fallback="gemini-3.6-flash")
        )
    assert kwargs == {
        "gemini_model": "gemini-3.7-flash",
        "gemini_fallback_model": "gemini-3.6-flash",
    }
    assert not lines


def test_an_openai_choice_is_served_by_the_reserve_and_the_line_says_so():
    with structlog.testing.capture_logs() as lines:
        kwargs = _in_process_gemini(ChosenModel(served="gpt-5.4-mini", fallback="gemini-3.6-flash"))
    assert kwargs == {
        "gemini_model": "gemini-3.6-flash",
        "gemini_fallback_model": "gemini-3.6-flash",
    }
    shouted = [line for line in lines if line["event"] == "modelo_de_otro_proveedor_sin_agente"]
    assert shouted and shouted[0]["log_level"] == "error"
    assert shouted[0]["requested"] == "gpt-5.4-mini"


def test_the_three_in_process_call_sites_all_go_through_the_seam():
    """Textual, because the three sites are keyword arguments to two different
    factories and nothing else ties them: a fourth `gemini_model=model.served`
    would be a site that hands Gemini an OpenAI name again."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "src/aerset_api/routes/agent.py"
    text = source.read_text(encoding="utf-8")
    assert text.count("**_in_process_gemini(model),") == 3
    assert "gemini_model=model.served" not in text


def test_the_cross_provider_rung_becomes_the_codes_gemini_default_in_process():
    """Form 4 (#272): the rung behind a Gemini model is `gpt-5.6-terra`, which the
    in-process engine cannot call — handed to it, a retirement would retry
    Gemini with an OpenAI name and read a second 404 as «both rungs gone». So in
    process the rung is the plan's own Gemini default, the one the product had
    before form 4; the briefing runs in process everywhere and measured a 503
    without it."""
    with structlog.testing.capture_logs() as lines:
        kwargs = _in_process_gemini(
            ChosenModel(
                served="gemini-3.7-flash", fallback="gpt-5.6-terra", code_default="gemini-3.6-flash"
            )
        )
    assert kwargs == {
        "gemini_model": "gemini-3.7-flash",
        "gemini_fallback_model": "gemini-3.6-flash",
    }
    assert not lines


def test_with_no_gemini_rung_to_carry_there_is_none():
    """Served IS the code default and the reserve is OpenAI: a second call to the
    same name learns the same thing, so no rung — never the OpenAI one."""
    with structlog.testing.capture_logs() as lines:
        kwargs = _in_process_gemini(
            ChosenModel(
                served="gemini-3.6-flash", fallback="gpt-5.6-terra", code_default="gemini-3.6-flash"
            )
        )
    assert kwargs == {"gemini_model": "gemini-3.6-flash", "gemini_fallback_model": None}
    assert not lines
