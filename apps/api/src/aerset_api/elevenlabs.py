# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE door to ElevenLabs: synthesise a phrase, transcribe a question (#341, wave D).

Nothing else in this repository talks to `api.elevenlabs.io`. Two calls, both read
from the documentation AND measured with one cheap real request on 2026-10-01
(`docs/decisiones/voz-premium-elevenlabs.md` has the whole table):

- **`POST /v1/text-to-speech/{voice_id}?output_format=mp3_44100_128`** with
  `{text, model_id, language_code, voice_settings}` — the SIMPLE synthesis endpoint
  (128 kbps since the voice intents: billed per CHARACTER, so the better audio costs
  the same; the text carries the intent's audio tags on a v4 model), and it serves
  all three models: `eleven_v4` (1,17 s to the whole clip), `eleven_v4_turbo`
  (0,57 s; 0,21 s to the first byte on `/stream`) and `eleven_flash_v2_5` (0,42 s).
  **The documentation lists v4 under the «Text to Dialogue API» and v4 Turbo under
  the «Text to Dialogue websocket» only; the live API accepts both here**, 200 with
  `audio/mpeg`. Text to Dialogue (`POST /v1/text-to-dialogue`) is the fallback if a
  future change closes this door — same body shape with `inputs: [{text, voice_id}]`.
  The `character-cost` response header is what the vendor billed: 34 for 34
  characters on v4, 17 on the other two.
- **`POST /v1/speech-to-text`**, multipart, `model_id=scribe_v2` — the batch
  endpoint. 3,44 s of Spanish audio → `character-cost: 4` and
  `fiat-cost-before-overages: 0.0004` (USD).

## What the key can do, and what this code uses of it

The key in `aerset-secrets` is an ADMIN key today. This module uses exactly two
permissions — **text_to_speech** and **speech_to_text** — and the README of the base
kustomize names the debt of narrowing it.

## It fails towards the SYSTEM voice, never towards a 500

No key → `VoiceUnavailable("not_configured")`, said ONCE per process at WARNING. A
non-200, a timeout or an empty body → `VoiceUnavailable` with the vendor's status,
logged at WARNING with no text and no key. The route turns any of them into 503
`voice.unavailable`, and the client says the phrase with `speechSynthesis`.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.ratelimit import hit_limit, note_excess
from aerset_domain.mp3 import duration_ms
from aerset_domain.rate_limits import ELEVENLABS_PER_TENANT

log = structlog.get_logger()

BASE_URL = "https://api.elevenlabs.io"
#: 128 kbps MP3 (the coordinator's decision with the voice intents, 2026-10-01):
#: ElevenLabs bills per CHARACTER, never per byte, so the clearer audio costs the
#: same. A 3,4 s alert is ~55 KB; a report of ~19 s ~300 KB, under the 1 MB ceiling
#: of `voice_clips` (0154). Any browser plays it without a codec question.
OUTPUT_FORMAT = "mp3_44100_128"
#: A synthesis of one alert takes ≤1,2 s measured; a transcription of ≤30 s of
#: speech a couple of seconds. Twelve is «the vendor is not answering».
TIMEOUT_SECONDS = 12.0
#: The longest text one synthesis may carry. An announcer phrase is under 300
#: characters; an assistant answer is cut to this before it is spoken (the text
#: arrives whole on screen).
MAX_TEXT_CHARS = 900

_warned_missing_key = False

#: A `[` with no `]` after it: what cutting a tagged text at `MAX_TEXT_CHARS` could
#: leave, and a half tag is read aloud. It goes with the cut.
_DANGLING_TAG = re.compile(r"\s*\[[^\]]*$")


def _cut(text: str) -> str:
    """At most `MAX_TEXT_CHARS`, never ending inside an audio tag."""
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return _DANGLING_TAG.sub("", text[:MAX_TEXT_CHARS])


class VoiceUnavailable(Exception):
    """ElevenLabs cannot speak now. `reason` is a wire code; the client falls back."""

    def __init__(self, reason: str, *, retry_after: int | None = None) -> None:
        self.reason = reason
        self.retry_after = retry_after
        super().__init__(reason)


@dataclass(frozen=True)
class Speech:
    audio: bytes
    mime: str
    audio_ms: int
    #: What the vendor billed, from `character-cost` (`len(text)` if absent).
    characters: int
    latency_ms: int


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None
    #: The end of the last recognised word, in ms — a floor for the audio length.
    spoken_ms: int


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here. A test substitutes this name."""
    return httpx2.AsyncClient(base_url=BASE_URL, timeout=TIMEOUT_SECONDS)


def key_or_raise(api_key: str) -> str:
    global _warned_missing_key
    if not api_key:
        if not _warned_missing_key:
            _warned_missing_key = True
            log.warning(
                "elevenlabs_not_configured",
                hint="sin ELEVENLABS_API_KEY la voz premium cae a la del sistema",
            )
        raise VoiceUnavailable("not_configured")
    return api_key


async def _brake(session: AsyncSession, tenant_id: str) -> None:
    """The studio's bucket of OUTGOING calls, counted before the call leaves."""
    mark = await hit_limit(session, ELEVENLABS_PER_TENANT, tenant_id)
    if mark.exceeded:
        note_excess(mark)
        raise VoiceUnavailable("rate_limited", retry_after=mark.reset_seconds)


async def synthesise(
    *,
    session: AsyncSession,
    tenant_id: str,
    api_key: str,
    model: str,
    voice_id: str,
    text: str,
    locale: str,
    voice_settings: dict[str, float] | None = None,
) -> Speech:
    """`text` is what the vendor reads — tagged for a v4 model by `voice_intents`."""
    key = key_or_raise(api_key)
    await _brake(session, tenant_id)
    sent = _cut(text)
    body: dict[str, object] = {"text": sent, "model_id": model, "language_code": locale}
    if voice_settings:
        body["voice_settings"] = voice_settings
    started = time.monotonic()
    try:
        async with _client() as client:
            response = await client.post(
                f"/v1/text-to-speech/{voice_id}",
                params={"output_format": OUTPUT_FORMAT},
                headers={"xi-api-key": key, "Accept": "audio/mpeg"},
                json=body,
            )
    except httpx2.HTTPError as exc:
        log.warning("elevenlabs_upstream", call="tts", model=model, error=type(exc).__name__)
        raise VoiceUnavailable("upstream_unavailable") from exc
    latency = round((time.monotonic() - started) * 1000)
    content_type = response.headers.get("content-type", "")
    if response.status_code != 200 or not content_type.startswith("audio/"):
        log.warning(
            "elevenlabs_upstream",
            call="tts",
            model=model,
            status=response.status_code,
            code=_vendor_code(response),
            ms=latency,
        )
        raise VoiceUnavailable(
            "upstream_refused" if response.status_code < 500 else "upstream_unavailable"
        )
    audio = response.content
    length = duration_ms(audio)
    if not audio or length <= 0:
        log.warning("elevenlabs_upstream", call="tts", model=model, status=200, bytes=len(audio))
        raise VoiceUnavailable("upstream_unreadable")
    characters = _int_header(response, "character-cost")
    log.info(
        "elevenlabs_upstream",
        call="tts",
        model=model,
        status=200,
        ms=latency,
        bytes=len(audio),
        audio_ms=length,
        billed=characters,
    )
    return Speech(
        audio=audio,
        mime="audio/mpeg",
        audio_ms=length,
        characters=characters if characters is not None else len(sent),
        latency_ms=latency,
    )


async def transcribe(
    *,
    session: AsyncSession,
    tenant_id: str,
    api_key: str,
    model: str,
    audio: bytes,
    mime: str,
    locale: str,
) -> Transcript:
    key = key_or_raise(api_key)
    await _brake(session, tenant_id)
    started = time.monotonic()
    try:
        async with _client() as client:
            response = await client.post(
                "/v1/speech-to-text",
                headers={"xi-api-key": key},
                data={"model_id": model, "language_code": locale, "tag_audio_events": "false"},
                files={"file": ("question", audio, mime)},
            )
    except httpx2.HTTPError as exc:
        log.warning("elevenlabs_upstream", call="stt", model=model, error=type(exc).__name__)
        raise VoiceUnavailable("upstream_unavailable") from exc
    latency = round((time.monotonic() - started) * 1000)
    if response.status_code != 200:
        log.warning(
            "elevenlabs_upstream",
            call="stt",
            model=model,
            status=response.status_code,
            code=_vendor_code(response),
            ms=latency,
        )
        raise VoiceUnavailable(
            "upstream_refused" if response.status_code < 500 else "upstream_unavailable"
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise VoiceUnavailable("upstream_unreadable") from exc
    words = [w for w in body.get("words") or [] if isinstance(w, dict) and w.get("type") == "word"]
    spoken_ms = round(float(words[-1].get("end") or 0) * 1000) if words else 0
    log.info(
        "elevenlabs_upstream", call="stt", model=model, status=200, ms=latency, spoken_ms=spoken_ms
    )
    return Transcript(
        text=str(body.get("text") or "").strip(),
        language=body.get("language_code"),
        spoken_ms=spoken_ms,
    )


def _int_header(response: httpx2.Response, name: str) -> int | None:
    try:
        return int(response.headers[name])
    except KeyError, ValueError:
        return None


def _vendor_code(response: httpx2.Response) -> str | None:
    """The vendor's error code (`paid_plan_required`…), never its message or our text."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        return None
    if isinstance(detail, dict):
        return str(detail.get("code") or detail.get("status") or "")[:60] or None
    return None
