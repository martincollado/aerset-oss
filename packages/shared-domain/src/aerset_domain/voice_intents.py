# SPDX-License-Identifier: AGPL-3.0-or-later
"""The INTENTS of «Rodando»'s voice: HOW each kind of message is said, apart from WHAT.

Issue #341, after wave D. The announcer (`live_announcer.py`) decides the words; this
module decides how they SOUND. Six intents, in the owner's order of priority
(traffic and wind first):

| intent     | when                                                     | earcon   |
|------------|----------------------------------------------------------|----------|
| `critical` | traffic approaching or of unknown track, wind over limit NOW | three double pulses |
| `caution`  | NOTAM active or soon, light at ≤10 min, wind next hour, Kp storm | descending ding-dong |
| `info`     | light at 30 min, stale data                              | one soft bell |
| `report`   | the periodic report (every N minutes of flight)          | two rising notes |
| `answer`   | the answer to «Preguntar»                                | press-to-talk click |
| `data`     | the connection lost, a source unavailable                | two falling «system» tones |

Each intent carries what the PREMIUM voice needs — an `eleven_v4` audio tag
(`[serious]` / `[calm]`), whether a `[pause]` follows the opening words, and the
`stability` / `similarity_boost` of its `voice_settings` — and what EVERY voice needs:
its earcon and the gap between the earcon and the first word. The openings
themselves («Atención, tráfico.», «Parte de las 17:45.») are WORDS, so they live in
`live_announcer.Words` and travel to the web's twin with the rest.

## Measured, not assumed (prototype of 2026-10-01, `docs/decisiones/voz-premium-elevenlabs.md`)

- v4 accepts `stability` and `similarity_boost` with any decimal; `style` and `speed`
  are accepted and do NOTHING (same phrase 4,96 s at 0,8 and 4,88 s at 1,2), so they
  are not sent.
- The tags are not read aloud (each sample transcribed back with `scribe_v2`):
  `[pause]` doubles the gap after the opening (0,49 → 0,92 s), `[serious]` and
  `[calm]` change the tone without changing the text. `[urgent]` was tried and
  dropped: it speeds the phrase up and eats the pauses (3,68 → 3,12 s); a controller
  does not hurry when something matters.
- SSML `<break>` is ignored silently by v4: nothing here uses it.

## A tag must NEVER be spoken, and three things make sure

1. **Only the text sent to ElevenLabs carries tags** (`for_synthesis`). The phrase
   the system voice says, the one a card prints, the one the cache stores — all are
   `Announcement.text`, which has none.
2. **Only a model that UNDERSTANDS tags gets them** (`TAG_MODELS`). Flash v2.5 — the
   Piloto plan's model — would read «serious» out loud, so it gets the plain text.
3. **Any bracket that did not come from here is removed first** (`strip_tags`): an
   assistant's answer cannot smuggle `[shouting]` into the voice.

`test_voice_intents.py` pins the three.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Intent = Literal["critical", "caution", "info", "report", "answer", "data"]

#: The order of the owner's table (`docs/decisiones/voz-premium-elevenlabs.md`).
INTENTS: tuple[str, ...] = ("critical", "caution", "info", "report", "answer", "data")

#: Bump it when anything that shapes the SOUND of a phrase changes — an opening, a
#: tag, a setting, the pronunciation pass — so `voice_clips` stops serving the old
#: audio. It is part of the cache fingerprint (`live_voice.fingerprint`); the old
#: rows age out with the sweep (`voice_clip_sweep`, 30 days unserved).
VOICE_RENDER_VERSION = "2026-10-01.1"

#: The only tags this product sends. A test asserts every spec uses one of these.
AUDIO_TAGS: tuple[str, ...] = ("[serious]", "[calm]", "[pause]")

#: The models that read the tags as DIRECTIONS (measured on 2026-10-01 for v4; v4
#: Turbo is the same family). Any other model gets the plain text: Flash v2.5 has no
#: audio tags and would say the word.
TAG_MODELS: frozenset[str] = frozenset({"eleven_v4", "eleven_v4_turbo"})


@dataclass(frozen=True)
class IntentSpec:
    tag: str
    #: Whether a `[pause]` goes between the opening and the phrase.
    pause_after_opening: bool
    stability: float
    similarity_boost: float
    #: The earcon's file name (`apps/web/public/audio/earcons/<name>.mp3`, the app's
    #: `assets/earcons/<name>.mp3`). It is the intent's own name, kept explicit so a
    #: test can cross it with the files.
    earcon: str
    #: Silence between the earcon's end and the first word, in milliseconds.
    gap_ms: int


SPECS: dict[str, IntentSpec] = {
    "critical": IntentSpec("[serious]", True, 0.7, 0.85, "critical", 120),
    "caution": IntentSpec("[serious]", True, 0.65, 0.85, "caution", 150),
    "info": IntentSpec("[calm]", False, 0.55, 0.8, "info", 150),
    "report": IntentSpec("[calm]", True, 0.6, 0.8, "report", 150),
    "answer": IntentSpec("[calm]", False, 0.45, 0.8, "answer", 80),
    "data": IntentSpec("[serious]", True, 0.7, 0.85, "data", 150),
}

#: Anything between square brackets: an audio tag, ours or anybody's.
_BRACKETED = re.compile(r"\s*\[[^\[\]\n]{0,40}\]\s*")


def strip_tags(text: str) -> str:
    """The text with every `[…]` removed and the spaces it leaves folded."""
    return re.sub(r"\s{2,}", " ", _BRACKETED.sub(" ", text)).strip()


def voice_settings(intent: str) -> dict[str, float]:
    spec = SPECS[intent]
    return {"stability": spec.stability, "similarity_boost": spec.similarity_boost}


def for_synthesis(intent: str, opening: str, phrase: str, model: str) -> str:
    """The text sent to ElevenLabs: tagged for a model that reads tags, plain otherwise.

    `opening` and `phrase` are what the announcer composed (already through the
    pronunciation pass). Whatever brackets they carry are removed first.
    """
    spec = SPECS[intent]
    opening = strip_tags(opening)
    phrase = strip_tags(phrase)
    if model not in TAG_MODELS:
        return f"{opening} {phrase}".strip()
    if not opening:
        return f"{spec.tag} {phrase}".strip()
    joint = " [pause] " if spec.pause_after_opening else " "
    return f"{spec.tag} {opening}{joint}{phrase}".strip()
