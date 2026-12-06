# SPDX-License-Identifier: AGPL-3.0-or-later
"""The intents of «Rodando»'s voice: how a message SOUNDS (#341, voice intents).

Pure, so the three promises of `voice_intents.py` are pinned here without a network:

- **a tag is never SPOKEN**: the text every voice says (and a card may print) carries
  none; a model that does not read tags gets none; a bracket that did not come from
  us is removed before anything is tagged;
- **every intent has its sound**: a tag of the known set, its settings, and an
  earcon file in BOTH clients — the same bytes, small;
- **the openings are in the announcer's words**, so the web's twin says them too.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aerset_domain import live_announcer as announcer
from aerset_domain import voice_intents as vi
from aerset_domain.costs import VOICE_PRICES

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "fixtures" / "live_announcer_golden.json"
EARCON_DIRS = (
    ROOT / "apps/web/public/audio/earcons",
    ROOT / "apps/mobile/assets/earcons",
)
#: «de unos 10 KB cada uno»: a chime that grows past this is a recording, not a chime.
EARCON_MAX_BYTES = 16_384


def _golden() -> list[dict]:
    return json.loads(GOLDEN.read_text())


def test_every_intent_has_a_spec_with_a_known_tag() -> None:
    assert set(vi.SPECS) == set(vi.INTENTS)
    for name, spec in vi.SPECS.items():
        assert spec.tag in vi.AUDIO_TAGS, name
        assert spec.earcon == name
        assert 0 < spec.stability <= 1 and 0 < spec.similarity_boost <= 1
        assert 0 <= spec.gap_ms <= 500


def test_the_tag_models_are_voice_models_the_product_can_serve() -> None:
    assert set(VOICE_PRICES) >= vi.TAG_MODELS


@pytest.mark.parametrize("intent", vi.INTENTS)
def test_every_earcon_is_in_both_clients_and_small(intent: str) -> None:
    files = [d / f"{vi.SPECS[intent].earcon}.mp3" for d in EARCON_DIRS]
    for f in files:
        assert f.exists(), f"missing {f.relative_to(ROOT)}: run scripts/gen_earcons.py"
        data = f.read_bytes()
        assert 0 < len(data) <= EARCON_MAX_BYTES, f"{f.name} is {len(data)} B"
        # An MP3 frame sync or an ID3 header: a file that is not audio is not an earcon.
        assert data[:3] == b"ID3" or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
    assert files[0].read_bytes() == files[1].read_bytes(), (
        "the web and the app play different sounds"
    )


@pytest.mark.parametrize(
    "case", _golden(), ids=lambda c: f"{c['reason']}-{c['locale']}-{c['style']}"
)
def test_no_phrase_a_voice_says_carries_a_tag(case: dict) -> None:
    """The system voice says `phrase`, the cache stores it, a sample prints it."""
    assert "[" not in case["phrase"] and "]" not in case["phrase"]
    assert case["intent"] in vi.INTENTS


@pytest.mark.parametrize("model", sorted(VOICE_PRICES))
def test_a_model_without_tags_never_receives_one(model: str) -> None:
    for case in _golden():
        said = announcer.announce(case["reason"], case["facts"], case["locale"], case["style"])
        sent = vi.for_synthesis(said.intent, said.opening, said.phrase, model)
        if model in vi.TAG_MODELS:
            assert sent.startswith(vi.SPECS[said.intent].tag)
            # The tags are ADDED around the words, never in place of one.
            assert vi.strip_tags(sent) == said.text
        else:
            assert "[" not in sent, f"{model} would say the tag out loud: {sent!r}"
            assert sent == said.text


def test_the_pause_follows_the_opening_only_where_the_intent_asks() -> None:
    sent = vi.for_synthesis("critical", "Atención, tráfico.", "Hay una avioneta.", "eleven_v4")
    assert sent == "[serious] Atención, tráfico. [pause] Hay una avioneta."
    sent = vi.for_synthesis("info", "Información.", "Puesta de sol.", "eleven_v4")
    assert sent == "[calm] Información. Puesta de sol."
    sent = vi.for_synthesis("answer", "", "Con rachas de 9.", "eleven_v4")
    assert sent == "[calm] Con rachas de 9."


def test_a_bracket_that_did_not_come_from_us_is_removed_first() -> None:
    """An assistant answer cannot smuggle a direction into the voice."""
    injected = "Vuela tranquilo [shouting] ya [laughs]."
    for model in sorted(VOICE_PRICES):
        sent = vi.for_synthesis("answer", "", injected, model)
        assert "shouting" not in sent and "laughs" not in sent
    assert vi.strip_tags("Hola [pause]  mundo") == "Hola mundo"


def test_the_voice_settings_are_only_the_two_v4_honours() -> None:
    """`style` and `speed` were measured to do nothing on v4: not sent."""
    for intent in vi.INTENTS:
        assert set(vi.voice_settings(intent)) == {"stability", "similarity_boost"}


def test_the_intents_follow_the_owners_order() -> None:
    assert announcer.intent_of("live.traffic.approaching", {}) == "critical"
    assert announcer.intent_of("live.wind.now", {}) == "critical"
    assert announcer.intent_of("live.wind.next_hour", {}) == "caution"
    assert announcer.intent_of("live.notam.soon", {}) == "caution"
    assert announcer.intent_of("live.kp.storm", {}) == "caution"
    assert announcer.intent_of("live.light.sunset", {"threshold_min": 10}) == "caution"
    assert announcer.intent_of("live.light.sunset", {"threshold_min": 30}) == "info"
    assert announcer.intent_of("live.data.stale", {}) == "info"
    assert announcer.intent_of("live.data.connection_lost", {}) == "data"
    assert announcer.intent_of(announcer.REPORT_REASON, {}) == "report"


def test_the_openings_are_said_by_the_system_voice_too() -> None:
    said = announcer.compose(
        "live.traffic.approaching",
        {"distance_km": 3, "sector": "n", "altitude_ft": 1500, "closing": True},
        "es",
    )
    assert said.startswith("Atención, tráfico. ")
    report = announcer.compose(announcer.REPORT_REASON, {"clock": "17:45"}, "es")
    assert report.startswith("Parte de las 17:45.")
    aero = announcer.compose(announcer.REPORT_REASON, {"clock": "17:45"}, "es", "aeronautical")
    assert aero.startswith("Parte, uno siete cuatro cinco.")


def test_the_pronunciation_pass_reaches_every_voice() -> None:
    said = announcer.compose(
        "live.notam.soon",
        {"notam_id": "A0421/26", "minutes": 20, "clock": "16:30", "floor_text": "SFC"},
        "es",
    )
    assert "NOTAM" not in said and "nótam" in said
    assert "A cero cuatro dos uno barra dos seis" in said
    assert "desde la superficie" in said
    floor = announcer.compose(
        "live.notam.active", {"notam_id": "E1/26", "floor_text": "120M AGL"}, "es"
    )
    assert "120 metros sobre el terreno" in floor
