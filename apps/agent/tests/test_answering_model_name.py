# SPDX-License-Identifier: AGPL-3.0-or-later
"""The model that goes on the usage row is the PRICED name, on both providers.

Measured on 2026-09-19 (#272): asking OpenAI for `gpt-5.4-mini` answers with
`model_name == "gpt-5.4-mini-2026-03-17"`, the dated snapshot. `record_usage`
prices a row by the name it is given, so that row would be priced at
`FALLBACK_PRICE` — the dearest Gemini — with no error anywhere, and `/analitica`
would split one model into a row per snapshot. `_model_that_answered` is the one
place the answering name is read, so it is folded there.
"""

from __future__ import annotations

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from aerset_agent.engine import _model_that_answered
from aerset_domain.costs import FALLBACK_PRICE, MODEL_PRICES, dated_snapshot_base, price_for


def _turn(*answered_by: str) -> list:
    messages: list = [ModelRequest(parts=[UserPromptPart("hola")])]
    for name in answered_by:
        messages.append(ModelResponse(parts=[TextPart("…")], model_name=name))
    return messages


def test_a_dated_snapshot_is_folded_to_its_priced_base():
    assert _model_that_answered(_turn("gpt-5.4-mini-2026-03-17"), "gpt-5.4-mini") == "gpt-5.4-mini"
    assert dated_snapshot_base("gpt-5.6-terra-2026-06-01") == "gpt-5.6-terra"
    assert price_for("gpt-5.4-mini-2026-03-17") == MODEL_PRICES["gpt-5.4-mini"]


def test_gemini_answers_as_asked_and_is_untouched_by_the_fold():
    assert _model_that_answered(_turn("gemini-3.6-flash"), "gemini-3.6-flash") == "gemini-3.6-flash"
    assert dated_snapshot_base("gemini-3.6-flash") == "gemini-3.6-flash"


def test_an_unknown_name_stays_unknown_and_at_the_fallback_price():
    """The fold is narrow on purpose: it must not invent a tariff."""
    assert dated_snapshot_base("gpt-inventado-2026-01-01") == "gpt-inventado-2026-01-01"
    assert price_for("gpt-inventado-2026-01-01") == FALLBACK_PRICE
    assert dated_snapshot_base("gpt-5.4-mini-2026-03-17-extra") == "gpt-5.4-mini-2026-03-17-extra"


def test_the_LAST_response_still_decides_when_a_fallback_substituted():
    messages = _turn("gpt-5.4-mini-2026-03-17", "gemini-3.6-flash")
    assert _model_that_answered(messages, "gpt-5.4-mini") == "gemini-3.6-flash"


def test_no_response_at_all_is_priced_against_what_was_asked_for():
    assert _model_that_answered(_turn(), "gpt-5.4-mini") == "gpt-5.4-mini"
