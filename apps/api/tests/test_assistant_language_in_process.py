# SPDX-License-Identifier: AGPL-3.0-or-later
"""The in-process engine's copy of the language rule (#522).

`aerset_api.agent.chat` is the loop a laptop, `pytest` and the evaluation bench's
`--engine api` run (an empty `AGENT_URL`). Its prompt is the older, shorter copy
of the agent's, with the same hole in the same place.

The Spanish hashes were taken from main at bb3f5441, BEFORE the hole existed:
«Spanish accounts are unchanged» is measured here. If the Spanish prompt is edited
on purpose, refresh them in the same commit.
"""

from __future__ import annotations

import hashlib

import pytest

from aerset_api.agent.chat import (
    EMPTY_TURN_NOTICE,
    GeminiChatEngine,
    get_chat_engine,
    notice_for_an_empty_turn,
    system_prompt,
)
from aerset_domain import assistant_language as L

SPANISH_BEFORE = {
    True: "b05929bdc75bf30c62d53347ebd73b2bbfed50b5123e628231a6d04f45dd9cd3",
    False: "46cbeadd031185f7b6da3c8007500371a224606509c4f2c15a25487b06a18d5e",
}


@pytest.mark.parametrize("show", [True, False])
def test_the_spanish_chat_prompt_is_byte_identical_to_the_one_before(show: bool) -> None:
    assert (
        hashlib.sha256(system_prompt(show_citations=show).encode()).hexdigest()
        == SPANISH_BEFORE[show]
    )
    assert (
        hashlib.sha256(system_prompt(show_citations=show, locale="es").encode()).hexdigest()
        == SPANISH_BEFORE[show]
    )


def test_the_english_chat_prompt_differs_only_in_the_language_rule() -> None:
    es = system_prompt(show_citations=True, locale="es")
    en = system_prompt(show_citations=True, locale="en")
    block = L.language_rule("en")
    assert block in en and "ENGLISH" in en
    assert en.replace(block, L.SPANISH_LANGUAGE_RULE) == es
    # This engine has no `ask_user`: the English rule says nothing about buttons.
    assert "ask_user" not in en


def test_the_engine_is_built_with_the_prompt_of_the_account_language() -> None:
    # A fake key is enough: the client is built, nothing is sent.
    en = get_chat_engine("gemini", gemini_api_key="k", gemini_model="m", locale="en")
    es = get_chat_engine("gemini", gemini_api_key="k", gemini_model="m")
    assert isinstance(en, GeminiChatEngine)
    assert "ENGLISH" in en._system
    assert "Respondes en español" in es._system
    assert "ENGLISH" not in es._system


def test_the_empty_turn_notice_follows_the_language() -> None:
    assert notice_for_an_empty_turn("") == EMPTY_TURN_NOTICE
    assert notice_for_an_empty_turn("r1", "en").endswith("Reference for support: `r1`.")
    assert notice_for_an_empty_turn("", "en") == L.EMPTY_TURN["en"]
