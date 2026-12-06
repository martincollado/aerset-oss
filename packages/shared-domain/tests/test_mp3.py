# SPDX-License-Identifier: AGPL-3.0-or-later
"""The duration of an MP3, read from its frames (#341, wave D).

The two clips are REAL ElevenLabs answers recorded on 2026-10-01 (`mp3_44100_64`):
one from the plain endpoint, with the encoder's «Info» frame and its delay/padding
tag, and one from `/stream`, without. `ffprobe` says 3.018594 s and 1.410500 s.
"""

from __future__ import annotations

from pathlib import Path

from aerset_domain.costs import (
    MEASURED_VOICE_CHARS_PER_SECOND,
    MEASURED_VOICE_CHARS_PER_SECOND_SAMPLE,
    VOICE_PRICES,
    transcription_cost_nanoeuros,
    voice_cost_nanoeuros,
    voice_minute_nanoeuros,
)
from aerset_domain.mp3 import duration_ms

HERE = Path(__file__).parent / "fixtures" / "elevenlabs"


def test_a_clip_with_an_info_frame_matches_ffprobe() -> None:
    assert duration_ms((HERE / "flash_v2_5_es.mp3").read_bytes()) == 3019


def test_a_streamed_clip_matches_ffprobe() -> None:
    assert duration_ms((HERE / "v4_turbo_stream_es.mp3").read_bytes()) == 1411


def test_what_is_not_an_mp3_lasts_nothing() -> None:
    assert duration_ms(b"") == 0
    assert duration_ms(b'{"detail": "paid_plan_required"}') == 0


def test_the_voice_prices_are_the_measured_ratio() -> None:
    """v4 bills one credit per character, Flash and v4 Turbo half (measured 34/17/17)."""
    assert VOICE_PRICES["eleven_v4"].usd_per_1k_characters == 2 * (
        VOICE_PRICES["eleven_v4_turbo"].usd_per_1k_characters
    )
    assert VOICE_PRICES["eleven_flash_v2_5"].usd_per_1k_characters == (
        VOICE_PRICES["eleven_v4_turbo"].usd_per_1k_characters
    )


def test_an_unknown_voice_model_is_priced_as_the_dearest() -> None:
    assert voice_cost_nanoeuros("eleven_v9", 1000) == voice_cost_nanoeuros("eleven_v4", 1000)


def test_the_minute_is_sized_with_the_slowest_measured_speech() -> None:
    assert min(MEASURED_VOICE_CHARS_PER_SECOND_SAMPLE) >= MEASURED_VOICE_CHARS_PER_SECOND - 0.1
    assert voice_minute_nanoeuros("eleven_v4") > voice_minute_nanoeuros("eleven_flash_v2_5")


def test_a_transcription_costs_by_the_hour() -> None:
    # 3,44 s measured at 0,0004 $ in the response header; 0,22 $/h gives 0,00021 $.
    assert 150_000 < transcription_cost_nanoeuros("scribe_v2", 3440) < 250_000
