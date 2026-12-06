# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» speaks: the premium voice of the live view, and the push-to-talk (#341, wave D).

## Who can (issue #186 audit)

**Any member of the studio whose ACCOUNT has «Rodando» switched on**, on every plan —
the same frontier as `routes/live.py`. No money moves, no identity, no credential:
what is spent is the studio's voice minutes and assistant questions, which the plan
already caps (402). The preference is the PERSON's own row (`voice_preferences`,
author policy), so nobody writes another's.

Five routes, all behind the per-ACCOUNT switch of «Rodando» (403 `live.not_enabled`,
`live_mode.require_live_mode`), all for any member of the studio — the same frontier
as the live view itself (#186 audit: no money moves, no identity, no credential; what
is spent is the studio's voice quota, which the plan already caps):

- `GET  /v1/live/voice` — what this person can hear: premium or system, the minutes
  of the month, the models, and their preference.
- `PUT  /v1/live/voice/preferences` — style (`natural` | `aeronautical`), the periodic
  report's cadence (0 / 10 / 15 / 30 min), whether to use the premium voice at all, and
  the GENDER of the voice (`m` | `f`). The pilot chooses the gender and the language
  (from the request) and nothing else: which voice is ours, one per language and
  gender (`ELEVENLABS_VOICE_{ES,EN}_{M,F}`).
- `POST /v1/live/voice/speak` — `{reason, facts, locale, style, gender?}` →
  `audio/mpeg`. **It synthesises ONLY a phrase the announcer composes**
  (`live_announcer.announce`), said with its INTENT (`voice_intents.py`: the audio
  tags of v4 and the voice settings; the earcon is the client's),
  from a reason of its closed list and TYPED facts (`VoiceFactsIn`, `extra="forbid"`,
  every string a closed vocabulary or a short uppercase identifier). There is no
  text field: the endpoint cannot be a free text-to-speech service for anybody with a
  session. Phrases are cached by (model, voice, intent, render version, text) in
  `voice_clips`; one served from the cache spends none of the studio's minutes.
  `gender` is optional and only picks among OUR four voices («Probar la voz» says
  the sample with the gender just chosen); without it, the preference.
- `POST /v1/live/voice/ask` — the push-to-talk: a recorded question (transcribed with
  `scribe_v2`) OR the text the browser already transcribed, passed to the studio's
  assistant (`routes/agent.py::run_chat_turn`, the same turn, quota and billing)
  with the live context of the shoot, answered in text and — when the plan and the
  minutes allow — in the voice of `voice_answers`. The assistant ADVISES and never
  grants: its own output guard (#223) runs on this turn like on any other, and the
  turn goes in VOICE mode: the agent answers in plain spoken prose with each
  datum's source, and its guard also refuses the spoken shapes («no hay», «es
  seguro», a «sí»/«no» up front). Whatever Markdown still slips through is taken
  out here (`spoken_answer.plain_text`) before the text is returned AND before it
  is synthesised, with the units spelled out for the voice (`speakable`). The
  owner's capture of 2026-10-01 — «de **1,97 m/s**», asterisks on the card and in
  the ear — is what this closes.
- `POST /v1/live/voice/ask/stream` — the SAME question through the same steps, told
  as it happens (Server-Sent Events, `aerset_domain/voice_ask_events.py`):
  `transcribing` → `heard` → the assistant's own `call` frames (running, then done) →
  `answer` (plain text) → `synthesising` → `done` (everything `AskOut` carries), or an
  `error` with the refusal's code as the last frame. Same frontier, same rate (one
  QUESTION, whichever route asks it), same quota and the same plain-text defence:
  the steps live once and `ask` keeps answering one JSON for the published phone.

Every failure of the premium voice falls back, never breaks: 402 (plan or minutes),
429 (rate), 503 (`voice.unavailable`: no key, vendor down) — and the client says the
same phrase with `speechSynthesis`. The voice is never what decides whether an alert
reaches the pilot.
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, File, Form, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from aerset_api import elevenlabs
from aerset_api import live_voice as voice
from aerset_api.agent_link import AgentUnreachable
from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.live_mode import require_live_mode
from aerset_api.model_for_request import served_model_for
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.refusals import InvalidVoiceRequest, RateCapped, VoiceNotAvailable
from aerset_api.routes import agent as agent_routes
from aerset_api.routes import live as live_routes
from aerset_api.tenancy import AGENT_QUERY, enforce_agent_query, monthly_usage
from aerset_domain import aloft, shared_answer, voice_intents
from aerset_domain import live_announcer as announcer
from aerset_domain.costs import DEFAULT_TRANSCRIPTION_MODEL
from aerset_domain.entitlements import PLAN_INFO, limits_for, plan_above
from aerset_domain.enums import Plan
from aerset_domain.errors import DomainError
from aerset_domain.messages import refusal
from aerset_domain.rate_limits import VOICE_PHRASES_PER_USER, VOICE_QUESTIONS_PER_USER
from aerset_domain.spoken_answer import plain_text, speakable

router = APIRouter(prefix="/live/voice", tags=["live"])
log = structlog.get_logger()

#: The two voice surfaces of `model_eligibility.SURFACES`.
ALERTS_SURFACE = "voice_alerts"
ANSWERS_SURFACE = "voice_answers"

#: The longest question the push-to-talk takes. Thirty seconds is a long question
#: asked over the wind; a minute would be a recording, not a question.
MAX_QUESTION_MS = 30_000
#: The heaviest recording accepted: 30 s of Opus is ~120 KB, of AAC ~250 KB.
MAX_QUESTION_BYTES = 2_000_000
#: What a browser's `MediaRecorder` produces (Chrome/Firefox WebM-Opus, Safari MP4-AAC)
#: plus the obvious others. The parameters (`;codecs=opus`) are stripped first.
AUDIO_TYPES = frozenset(
    {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-m4a", "audio/aac"}
)
#: An announcer phrase is under 300 characters; this is the ceiling of what is spoken.
MAX_PHRASE_CHARS = 400

_UPPER_ID = r"^[A-Z0-9][A-Z0-9 ./-]{0,23}$"
_CLOCK = r"^\d{2}:\d{2}$"


# --- the shapes -----------------------------------------------------------------------


class VoiceFactsIn(BaseModel):
    """The facts an announcer phrase may carry — and NOTHING else (`extra="forbid"`).

    It is the union of the live engine's `LiveAlertFactsOut` and the periodic report.
    Every string is a closed vocabulary or a short UPPERCASE identifier (a NOTAM's id,
    ENAIRE's item F, NOAA's G rung): nothing here can smuggle a sentence into the
    synthesis. `aircraft` is ACCEPTED (the client forwards the facts as served) and
    never spoken: the announcer does not read it.
    """

    model_config = ConfigDict(extra="forbid")

    # traffic
    distance_km: float | None = Field(default=None, ge=0, le=1000)
    bearing_deg: int | None = Field(default=None, ge=0, le=360)
    sector: Literal["n", "ne", "e", "se", "s", "sw", "w", "nw"] | None = None
    closing: bool | None = None
    track_deg: int | None = Field(default=None, ge=0, le=360)
    ground_speed_kt: int | None = Field(default=None, ge=0, le=2000)
    altitude_ft: int | None = Field(default=None, ge=-2000, le=100_000)
    altitude_kind: Literal["pressure", "geometric"] | None = None
    category: str | None = Field(default=None, pattern=r"^[A-D][0-9]$")
    count: int | None = Field(default=None, ge=0, le=999)
    band_from_ground: bool | None = None
    # wind
    factor: Literal["WIND", "GUSTS", "WIND_ALOFT"] | None = None
    factors: list[Literal["WIND", "GUSTS", "WIND_ALOFT"]] | None = Field(default=None, max_length=3)
    measured_ms: float | None = Field(default=None, ge=0, le=200)
    limit_ms: float | None = Field(default=None, ge=0, le=200)
    hour: str | None = Field(default=None, pattern=_CLOCK)
    own_limit: bool | None = None
    aircraft: str | None = Field(default=None, max_length=120)
    height_m: float | None = Field(default=None, ge=0, le=10_000)
    # NOTAM
    notam_id: str | None = Field(default=None, pattern=r"^[A-Z][0-9]{1,5}/[0-9]{2}$")
    floor_text: str | None = Field(default=None, pattern=_UPPER_ID)
    schedule_known: bool | None = None
    activates_at: datetime | None = None
    # light
    event: Literal["sunset", "civil_dusk"] | None = None
    threshold_min: int | None = Field(default=None, ge=0, le=1440)
    minutes: int | None = Field(default=None, ge=0, le=1440)
    clock: str | None = Field(default=None, pattern=_CLOCK)
    # Kp
    kp: float | None = Field(default=None, ge=0, le=9)
    scale: str | None = Field(default=None, pattern=r"^G[1-5]$")
    # data
    source: Literal["traffic", "weather", "notam", "kp"] | None = None
    age_s: int | None = Field(default=None, ge=0, le=10_000_000)
    # the periodic report
    light_event: Literal["sunset", "civil_dusk", "dark"] | None = None
    light_minutes: int | None = Field(default=None, ge=0, le=1440)
    wind_ms: float | None = Field(default=None, ge=0, le=200)
    gusts_ms: float | None = Field(default=None, ge=0, le=200)
    traffic_count: int | None = Field(default=None, ge=0, le=999)
    nearest_km: float | None = Field(default=None, ge=0, le=1000)
    frequency_mhz: float | None = Field(default=None, ge=100, le=1000)
    # a crew call from Rodando's tower (#372): WHO by role, never a name, never text
    crew_role: Literal["pilot", "observer", "crew"] | None = None
    # The served crew facts carry `text` (the custom call's words). It may travel as
    # NULL —clients forward the facts as served— and as nothing else: a string here is
    # a 422, so no sentence of the crew's reaches the premium voice.
    text: None = None


class SpeakIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=60)
    facts: VoiceFactsIn = Field(default_factory=VoiceFactsIn)
    locale: Literal["es", "en"]
    style: Literal["natural", "aeronautical"] = "natural"
    #: One of OUR voices by gender; absent = the person's preference.
    gender: Literal["m", "f"] | None = None


class VoicePreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: Literal["natural", "aeronautical"]
    report_every_min: Literal[0, 10, 15, 30]
    premium: bool = True
    #: Optional on the wire so a client that predates it keeps its saved gender.
    voice_gender: Literal["m", "f"] | None = None


class VoicePreferencesOut(BaseModel):
    style: str
    report_every_min: int
    premium: bool
    voice_gender: str


class VoiceStatusOut(BaseModel):
    """What this person hears now. The client reads `premium` and nothing else to decide."""

    #: `True` = speak through `/speak`; `False` = the system voice, with `reason`.
    premium: bool
    #: `not_configured` | `not_in_plan` | `quota_exhausted` | `declined` | `None`.
    reason: str | None = None
    plan: str
    minutes_limit: int
    minutes_used: int
    seconds_remaining: int
    alerts_model: str
    answers_model: str
    transcription_model: str
    preferences: VoicePreferencesOut
    styles: list[str] = list(announcer.STYLES)
    report_every_options: list[int] = list(voice.REPORT_EVERY_MIN)
    #: The genders the pilot can choose; the voice behind each is ours.
    genders: list[str] = list(voice.GENDERS)
    #: The reasons `/speak` accepts: the client sends anything else to the system voice.
    reasons: list[str] = list(announcer.REASONS)
    #: The monthly minutes of every plan, in the ladder's order (0 / 15 / 60 / 240):
    #: the settings sheet prints the ladder beside this plan's counter.
    plan_minutes: list[int]
    #: When the minutes start again: the first day of next month (UTC).
    renews_on: date
    #: «Preguntar» is limited by the ASSISTANT's quota, not by the voice's: how many
    #: questions are left this month (`None` = no ceiling), and whether a plan above
    #: lifts it (the button explains and links to the plans when it is 0).
    assistant_left: int | None
    assistant_upgradable: bool


class AskOut(BaseModel):
    question: str
    answer: str
    #: The assistant conversation this turn went into; send it back to keep the thread.
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    truncated: bool = False
    #: The spoken answer, base64 MP3, or `None` — then the client reads `answer` aloud
    #: with the system voice and says why from `voice_reason`.
    audio_b64: str | None = None
    audio_mime: str | None = None
    voice_reason: str | None = None
    seconds_remaining: int


# --- helpers ----------------------------------------------------------------------------


def _voice_id(locale: str, gender: str) -> str:
    """OUR voice for this language and gender — the pilot never names a voice."""
    settings = get_settings()
    female = gender == "f"
    if locale == "en":
        return settings.elevenlabs_voice_en_f if female else settings.elevenlabs_voice_en_m
    return settings.elevenlabs_voice_es_f if female else settings.elevenlabs_voice_es_m


async def _per_person(session, limit, principal) -> None:
    mark = await hit_limit(session, limit, principal.user_id)
    if mark.exceeded:
        note_excess(mark)
        raise RateCapped(
            refusal("rate.live_voice", principal.locale),
            code="rate.live_voice",
            retry_after=mark.reset_seconds,
            limit=limit.limit,
        )


def _vendor_refused(exc: elevenlabs.VoiceUnavailable) -> None:
    log.warning("live_voice_unavailable", reason=exc.reason)


def _premium_reason(status: voice.VoiceBudget, prefs: voice.Preferences) -> str | None:
    if not get_settings().elevenlabs_api_key:
        return "not_configured"
    if status.limit_ms == 0:
        return "not_in_plan"
    if status.remaining_ms <= 0:
        return "quota_exhausted"
    if not prefs.premium:
        return "declined"
    return None


# --- routes ---------------------------------------------------------------------------------


@router.get("", response_model=VoiceStatusOut)
async def voice_status(session: DbSession, principal: CurrentPrincipal) -> VoiceStatusOut:
    """What this person hears now, and with what."""
    await require_live_mode(session, principal)
    await set_user_context(session, principal.user_id)
    prefs = await voice.read_preferences(session, principal.user_id)
    found = await voice.budget(session, principal.tenant_id, datetime.now(UTC))
    alerts_model = await served_model_for(session, ALERTS_SURFACE, found.plan)
    answers_model = await served_model_for(session, ANSWERS_SURFACE, found.plan)
    reason = _premium_reason(found, prefs)
    now = datetime.now(UTC)
    agent_cap = limits_for(found.plan).agent_queries_per_month
    agent_left = (
        None
        if agent_cap is None
        else max(0, agent_cap - await monthly_usage(session, principal.tenant_id, AGENT_QUERY, now))
    )
    return VoiceStatusOut(
        premium=reason is None,
        reason=reason,
        plan=found.plan.value,
        minutes_limit=found.minutes,
        minutes_used=voice.minutes_used(found.used_ms),
        seconds_remaining=found.remaining_ms // 1000,
        alerts_model=alerts_model.served,
        answers_model=answers_model.served,
        transcription_model=DEFAULT_TRANSCRIPTION_MODEL,
        preferences=VoicePreferencesOut(**prefs.__dict__),
        plan_minutes=[
            limits_for(p).premium_voice_minutes_per_month
            for p in sorted(Plan, key=lambda p: int(PLAN_INFO[p]["order"]))
        ],
        renews_on=date(now.year + (now.month == 12), now.month % 12 + 1, 1),
        assistant_left=agent_left,
        assistant_upgradable=plan_above(found.plan) is not None,
    )


@router.put("/preferences", response_model=VoicePreferencesOut)
async def save_preferences(
    body: VoicePreferencesIn, session: DbSession, principal: CurrentPrincipal
) -> VoicePreferencesOut:
    """The pilot's own choice; a person's, not the studio's (RLS by author, 0151)."""
    await require_live_mode(session, principal)
    await set_user_context(session, principal.user_id)
    gender = body.voice_gender
    if gender is None:
        gender = (await voice.read_preferences(session, principal.user_id)).voice_gender
    prefs = voice.Preferences(
        style=body.style,
        report_every_min=body.report_every_min,
        premium=body.premium,
        voice_gender=gender,
    )
    await voice.save_preferences(session, principal.user_id, prefs)
    return VoicePreferencesOut(**prefs.__dict__)


@router.post("/speak", response_class=Response)
async def speak(body: SpeakIn, session: DbSession, principal: CurrentPrincipal) -> Response:
    """One announcer phrase in the premium voice, as `audio/mpeg`."""
    await require_live_mode(session, principal)
    await _per_person(session, VOICE_PHRASES_PER_USER, principal)
    if body.reason not in announcer.REASONS:
        raise InvalidVoiceRequest(
            refusal("voice.invalid_phrase", principal.locale), code="voice.invalid_phrase"
        )
    said = announcer.announce(
        body.reason, body.facts.model_dump(exclude_none=True), body.locale, body.style
    )
    phrase = said.text[:MAX_PHRASE_CHARS]

    now = datetime.now(UTC)
    found = await voice.budget(session, principal.tenant_id, now)
    voice.refuse_if_spent(found, principal.locale)
    gender = body.gender
    if gender is None:
        await set_user_context(session, principal.user_id)
        gender = (await voice.read_preferences(session, principal.user_id)).voice_gender
    model = (await served_model_for(session, ALERTS_SURFACE, found.plan)).served
    voice_id = _voice_id(body.locale, gender)
    key = voice.fingerprint(model, voice_id, said.intent, phrase)

    clip = await voice.cached_clip(session, key)
    cached = clip is not None
    if clip is None:
        try:
            speech = await elevenlabs.synthesise(
                session=session,
                tenant_id=principal.tenant_id,
                api_key=get_settings().elevenlabs_api_key,
                model=model,
                voice_id=voice_id,
                # The tags of the intent go to a model that reads them, and to nothing
                # else: the cache below keeps the PLAIN phrase.
                text=voice_intents.for_synthesis(said.intent, said.opening, said.phrase, model),
                locale=body.locale,
                voice_settings=voice_intents.voice_settings(said.intent),
            )
        except elevenlabs.VoiceUnavailable as exc:
            _vendor_refused(exc)
            raise VoiceNotAvailable(
                refusal("voice.unavailable", principal.locale), code="voice.unavailable"
            ) from None
        clip = voice.Clip(audio=speech.audio, mime=speech.mime, audio_ms=speech.audio_ms)
        await voice.record_synthesis(
            session,
            principal.tenant_id,
            model=model,
            characters=speech.characters,
            audio_ms=speech.audio_ms,
            cached=False,
        )
        await voice.remember_clip(
            session,
            key=key,
            model=model,
            voice_id=voice_id,
            locale=body.locale,
            phrase=phrase,
            clip=clip,
            characters=speech.characters,
        )
    else:
        await voice.record_synthesis(
            session,
            principal.tenant_id,
            model=model,
            characters=0,
            audio_ms=clip.audio_ms,
            cached=True,
        )
    # A phrase from the cache spends no minutes (`live_voice.QUOTA_KINDS`).
    remaining = max(0, found.remaining_ms - (0 if cached else clip.audio_ms)) // 1000
    # The phrase is not logged: the reason and the numbers are enough to read volume.
    log.info(
        "live_voice_spoken",
        reason=body.reason,
        intent=said.intent,
        style=body.style,
        gender=gender,
        model=model,
        cached=cached,
        audio_ms=clip.audio_ms,
    )
    return Response(
        content=clip.audio,
        media_type=clip.mime,
        headers={
            "Cache-Control": "private, no-store",
            "X-Voice-Model": model,
            "X-Voice-Intent": said.intent,
            "X-Voice-Cached": "1" if cached else "0",
            "X-Voice-Audio-Ms": str(clip.audio_ms),
            "X-Voice-Remaining-S": str(remaining),
        },
    )


def _figure(value: float | None) -> str:
    """A wind figure as the screen rounds it (one decimal), or a dash."""
    return "—" if value is None else f"{value:.1f}"


def _wind_lines(live: Any, es: bool) -> list[str]:
    """The wind the Rodando screen shows NOW, at 10 m and aloft, with its source and hour.

    The wind aloft is the line that was missing (build 7 against pro, 2026-10-02):
    the screen read «A 80 m 4,5 m/s» from `wind.now.wind_aloft_ms` and
    `wind.aloft_height_m`, and «Preguntar» answered there was no figure at 80 m,
    because this context carried only the 10 m wind. Same row, same level, same
    model (the traffic light's, `model=None` in `routes/live.py`), so the spoken
    figure and the painted one cannot drift. The shear is derived here from the
    same two numbers by `aloft.shear_ms`, exactly as the weather route derives it.

    An ABSENT figure is said as absent — never left out — so the model has
    something to repeat that is not an invented number (#223: «no consta», never
    a figure nobody published).
    """
    wind = live.wind
    now_hour = wind.now if wind.available else None
    if now_hour is None:
        reason = wind.reason or "unknown"
        return [
            f"Viento: la previsión de Open-Meteo no está disponible ahora (motivo: {reason}); "
            "no consta ninguna cifra de viento, ni a 10 m ni en altura. No des cifras de viento."
            if es
            else f"Wind: the Open-Meteo forecast is not available right now (reason: {reason}); "
            "no wind figure is on record, neither at 10 m nor aloft. Give no wind figures."
        ]
    minutes = None if wind.age_s is None else max(0, round(wind.age_s / 60))
    if minutes is None:
        fresh = ""
    elif wind.stale:
        fresh = (
            f", la última previsión buena, de hace {minutes} min"
            if es
            else f", the last good forecast, {minutes} min old"
        )
    else:
        fresh = f", consultada hace {minutes} min" if es else f", fetched {minutes} min ago"
    limit = wind.wind_limit_ms
    # The SOURCE travels in the line, because the spoken answer has to name it:
    # «la previsión de Open-Meteo da…» is the destination form (#223, #341).
    lines = [
        (
            f"Previsión de Open-Meteo para ahora (fila de las {now_hour.hour}{fresh}): "
            f"viento a 10 m {_figure(now_hour.wind_ms)} m/s, "
            f"rachas {_figure(now_hour.gusts_ms)} m/s"
            if es
            else f"Open-Meteo forecast for now (the {now_hour.hour} row{fresh}): "
            f"wind at 10 m {_figure(now_hour.wind_ms)} m/s, "
            f"gusts {_figure(now_hour.gusts_ms)} m/s"
        )
        + (
            (
                f" (límite de la aeronave {limit} m/s)"
                if es
                else f" (the aircraft's limit {limit} m/s)"
            )
            if limit
            else ""
        )
        + "."
    ]
    ceiling = live.max_height_m
    level = wind.aloft_height_m
    high = now_hour.wind_aloft_ms
    if level is not None and high is not None:
        shear = aloft.shear_ms(high, now_hour.wind_ms)
        below = ceiling is not None and level < ceiling
        if es:
            said = (
                f"Viento en altura, misma previsión de Open-Meteo y misma fila de las "
                f"{now_hour.hour} (la cifra que enseña la pantalla): a {level} m, "
                f"{_figure(high)} m/s"
            )
            if shear is not None:
                said += f"; cizalladura respecto a 10 m {shear:+.1f} m/s"
                if shear >= aloft.SHEAR_CAUTION_MS:
                    said += " (el producto la marca como precaución desde 5 m/s)"
            said += ". " + (
                f"{level} m es el nivel más alto que publica el modelo, por DEBAJO de la "
                f"altura máxima planificada ({ceiling} m): a {ceiling} m no consta cifra."
                if below
                else f"{level} m es el nivel publicado inmediatamente por encima de la "
                f"altura máxima planificada ({ceiling} m)."
            )
            said += " Open-Meteo publica las rachas solo a 10 m."
        else:
            said = (
                f"Wind aloft, same Open-Meteo forecast and same {now_hour.hour} row "
                f"(the figure the screen shows): at {level} m, {_figure(high)} m/s"
            )
            if shear is not None:
                said += f"; shear against 10 m {shear:+.1f} m/s"
                if shear >= aloft.SHEAR_CAUTION_MS:
                    said += " (the product flags it as a caution from 5 m/s)"
            said += ". " + (
                f"{level} m is the highest level the model publishes, BELOW the planned "
                f"ceiling ({ceiling} m): no figure is on record at {ceiling} m."
                if below
                else f"{level} m is the published level immediately above the planned "
                f"ceiling ({ceiling} m)."
            )
            said += " Open-Meteo publishes gusts at 10 m only."
        lines.append(said)
    elif ceiling is None or ceiling <= aloft.SURFACE_LEVEL_M:
        lines.append(
            "Viento en altura: el rodaje no tiene altura máxima planificada por encima de "
            "10 m, así que la previsión no lo trae; solo consta el viento a 10 m. "
            "No lo calcules ni lo estimes."
            if es
            else "Wind aloft: the shoot has no planned ceiling above 10 m, so the forecast "
            "does not carry it; only the wind at 10 m is on record. Do not compute or "
            "estimate it."
        )
    else:
        at = level or ceiling
        lines.append(
            f"Viento en altura: la previsión de Open-Meteo no trae cifra a {at} m para la "
            f"fila de las {now_hour.hour}; solo consta el viento a 10 m. "
            "No lo calcules ni lo estimes."
            if es
            else f"Wind aloft: the Open-Meteo forecast carries no figure at {at} m for the "
            f"{now_hour.hour} row; only the wind at 10 m is on record. "
            "Do not compute or estimate it."
        )
    return lines


async def _live_context(
    session, principal, shoot_id: uuid.UUID, session_id: uuid.UUID | None
) -> str:
    """The shoot's live state, as a few lines the assistant reads with the question.

    Read through the live view's own route (`routes/live.py::shoot_live`), so the
    assistant hears exactly what the screen shows — the same caches, the same alerts —
    and nothing is composed twice. Labels in the reader's language; the alert
    sentences are the product's own.
    """
    live = await live_routes.shoot_live(shoot_id, Response(), session, principal)
    es = principal.locale != "en"
    # The header is `shared_answer.CONTEXT_HEADERS`: sharing an answer with the crew
    # (`live_channel.share_answer`) cuts the question at it, and recognises a Rodando
    # turn by it — one string, two readers.
    lines = [shared_answer.CONTEXT_HEADERS["es" if es else "en"]]
    if live.located:
        lines.append(
            (
                f"Punto: {live.lat:.5f}, {live.lon:.5f}"
                if es
                else f"Point: {live.lat:.5f}, {live.lon:.5f}"
            )
            + (
                (
                    f"; altura máxima planificada {live.max_height_m} m"
                    if es
                    else f"; planned ceiling {live.max_height_m} m"
                )
                if live.max_height_m
                else ""
            )
            + "."
        )
    lines.extend(_wind_lines(live, es))
    if live.light.available and live.light.sunset is not None:
        lines.append(
            f"Puesta de sol a las {live.light.sunset.clock} (calculadora solar de NOAA)."
            if es
            else f"Sunset at {live.light.sunset.clock} (NOAA solar calculator)."
        )
    if live.notams.available and live.notams.active:
        ids = ", ".join(n.notam_id or n.key for n in live.notams.active[:5])
        lines.append(
            f"NOTAM activos en el punto según ENAIRE: {ids}."
            if es
            else f"NOTAM active at the point according to ENAIRE: {ids}."
        )
    if live.alerts:
        said = " ".join(a.message for a in live.alerts[:5])
        lines.append(("Avisos activos: " if es else "Active alerts: ") + said)
    if session_id is not None:
        started = (
            await session.execute(
                text(
                    "SELECT started_at FROM shoot_sessions WHERE id = :id AND shoot_id = :shoot "
                    "AND tenant_id = :t"
                ),
                {"id": str(session_id), "shoot": str(shoot_id), "t": principal.tenant_id},
            )
        ).scalar_one_or_none()
        if started is not None:
            lines.append(
                f"Sesión de rodaje abierta desde {started:%H:%M} UTC."
                if es
                else f"Shoot session open since {started:%H:%M} UTC."
            )
    # The wind is the datum a pilot asks for most in flight, and the one the model
    # was tempted to fetch again with a tool (which, without the shoot's ceiling,
    # brings only the 10 m wind) — so the context says which line answers it.
    lines.append(
        "Estos son los datos que la pantalla de Rodando enseña ahora. Para el viento a "
        "una altura usa la línea «Viento en altura» tal cual: nombra su nivel, su fuente "
        "y su hora; si la altura preguntada no es la de ese nivel, dilo."
        if es
        else "These are the data the Rodando screen shows now. For the wind at a height "
        "use the «Wind aloft» line as it is: name its level, its source and its hour; if "
        "the height asked for is not that level's, say so."
    )
    # The agent already runs this turn under its SPOKEN prompt; this line is for
    # the in-process engine (no agent service: laptops, pytest), which has none,
    # and it costs nothing to say twice.
    lines.append(
        "Responde para ser OÍDO durante el vuelo: texto plano sin Markdown, de una a "
        "tres frases, cifras redondeadas como las diría una persona, unidades con "
        "todas sus letras y la fuente de cada dato. Da el dato y su fuente, sin "
        "veredicto."
        if es
        else "Answer to be HEARD during the flight: plain text with no Markdown, one "
        "to three sentences, figures rounded the way a person says them, units "
        "spelled out and the source of each datum. Give the datum and its source, "
        "with no verdict."
    )
    return "\n".join(lines)


# --- «Preguntar»: the JSON answer and the streamed one, over ONE set of steps ------------
#
# The two routes are the same question asked through the same doors in the same
# order; what the stream adds is SAYING each step as it happens (the owner,
# 2026-10-01: «cuando se pone en pensando e igual no da respuesta en segundos es una
# ux horrible»). So every step lives once, here, and each route only decides how it
# tells it: `ask` at the end, in one `AskOut`; `ask_stream` frame by frame, in the
# vocabulary of `aerset_domain/voice_ask_events.py`.


@dataclass
class _Asking:
    """What the guards established before anything was paid for."""

    locale: str
    found: voice.VoiceBudget
    prefs: voice.Preferences


@dataclass
class _Recording:
    data: bytes
    mime: str
    duration_ms: int | None


async def _open_question(session, principal) -> _Asking:
    """The switch, the per-person rate and the ASSISTANT's quota — all before a cent.

    The assistant's quota is checked BEFORE paying for a transcription that would
    only lead to a 402. `chat` checks it again — the same function, the same count.
    """
    await require_live_mode(session, principal)
    await _per_person(session, VOICE_QUESTIONS_PER_USER, principal)
    now = datetime.now(UTC)
    await enforce_agent_query(session, principal.tenant_id, now, locale=principal.locale)
    found = await voice.budget(session, principal.tenant_id, now)
    await set_user_context(session, principal.user_id)
    prefs = await voice.read_preferences(session, principal.user_id)
    return _Asking(locale=principal.locale, found=found, prefs=prefs)


async def _recording_of(
    audio: UploadFile | None, duration_ms: int | None, asking: _Asking
) -> _Recording | None:
    """The recording, checked as a question can be (422) and as a plan can pay (402)."""
    if audio is None:
        return None
    locale = asking.locale
    mime = (audio.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO_TYPES:
        raise InvalidVoiceRequest(refusal("voice.audio_format", locale), code="voice.audio_format")
    data = await audio.read(MAX_QUESTION_BYTES + 1)
    if not data:
        raise InvalidVoiceRequest(refusal("voice.audio_empty", locale), code="voice.audio_empty")
    if len(data) > MAX_QUESTION_BYTES or (duration_ms or 0) > MAX_QUESTION_MS:
        raise InvalidVoiceRequest(
            refusal("voice.audio_too_long", locale, seconds=MAX_QUESTION_MS // 1000),
            code="voice.audio_too_long",
        )
    voice.refuse_if_spent(asking.found, locale)
    return _Recording(data=data, mime=mime, duration_ms=duration_ms)


async def _transcribe(session, principal, recording: _Recording, asking: _Asking) -> str:
    """`scribe_v2`, billed by the length of the AUDIO; the budget moves with it."""
    try:
        heard = await elevenlabs.transcribe(
            session=session,
            tenant_id=principal.tenant_id,
            api_key=get_settings().elevenlabs_api_key,
            model=DEFAULT_TRANSCRIPTION_MODEL,
            audio=recording.data,
            mime=recording.mime,
            locale=asking.locale,
        )
    except elevenlabs.VoiceUnavailable as exc:
        _vendor_refused(exc)
        raise VoiceNotAvailable(
            refusal("voice.transcription_unavailable", asking.locale),
            code="voice.transcription_unavailable",
        ) from None
    # Billed by the length of the AUDIO: the device's own count, bounded by the
    # ceiling and never below the end of the last word the vendor heard.
    audio_ms = max(min(recording.duration_ms or 0, MAX_QUESTION_MS), heard.spoken_ms)
    await voice.record_transcription(
        session, principal.tenant_id, model=DEFAULT_TRANSCRIPTION_MODEL, audio_ms=audio_ms
    )
    found = asking.found
    asking.found = voice.VoiceBudget(found.plan, found.limit_ms, found.used_ms + audio_ms)
    return heard.text


def _require_words(asked: str, locale: str) -> None:
    if not asked:
        raise InvalidVoiceRequest(
            refusal("voice.nothing_heard", locale), code="voice.nothing_heard"
        )


async def _answer_turn(
    session,
    principal,
    *,
    asked: str,
    shoot_id: uuid.UUID,
    session_id: uuid.UUID | None,
    conversation_id: uuid.UUID | None,
    on_call: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
):
    """The studio assistant's own turn, in VOICE mode, with the shoot's live context.

    A refusal of the turn (its quota, a conversation that is not this person's, the
    cable down, a withdrawn model) travels as it is: each carries its own key. What
    is NOT a refusal — a bug, a vendor answering nonsense — is said in words
    (`voice.answer_failed`) instead of a bare 500, because a pilot in the field reads
    this card and an «Internal Server Error» tells them nothing.
    """
    context = await _live_context(session, principal, shoot_id, session_id)
    extra: dict[str, Any] = {} if on_call is None else {"on_call": on_call}
    try:
        return await agent_routes.run_chat_turn(
            agent_routes.ChatRequest(message=f"{asked}\n\n{context}", session_id=conversation_id),
            session,
            principal,
            mode="voice",
            **extra,
        )
    except DomainError:
        raise
    except Exception as exc:
        log.exception("live_voice_turn_failed", tenant=principal.tenant_id)
        raise VoiceNotAvailable(
            refusal("voice.answer_failed", principal.locale), code="voice.answer_failed"
        ) from exc


def _will_speak(asking: _Asking, answer: str) -> bool:
    return bool(answer) and _premium_reason(asking.found, asking.prefs) is None


async def _speak_answer(
    session, principal, answer: str, asking: _Asking
) -> tuple[str | None, str | None, str | None]:
    """The answer in the premium voice, or why not: `(audio_b64, mime, voice_reason)`."""
    reason = _premium_reason(asking.found, asking.prefs)
    if reason is not None or not answer:
        return None, None, reason
    locale = asking.locale
    model = (await served_model_for(session, ANSWERS_SURFACE, asking.found.plan)).served
    try:
        # NOT cached: an answer is a person's conversation (#197), never platform data.
        # Said with the `answer` intent: the units spelled out (`speakable`), the
        # announcer's pronunciation pass, and v4's [calm] — never a tag the model
        # wrote (`for_synthesis` strips any bracket first).
        spoken = announcer.normalise(
            speakable(answer, locale), announcer.WORDS.get(locale, announcer.ES), False
        )
        speech = await elevenlabs.synthesise(
            session=session,
            tenant_id=principal.tenant_id,
            api_key=get_settings().elevenlabs_api_key,
            model=model,
            voice_id=_voice_id(locale, asking.prefs.voice_gender),
            text=voice_intents.for_synthesis("answer", "", spoken, model),
            locale=locale,
            voice_settings=voice_intents.voice_settings("answer"),
        )
    except elevenlabs.VoiceUnavailable as exc:
        return None, None, exc.reason
    await voice.record_synthesis(
        session,
        principal.tenant_id,
        model=model,
        characters=speech.characters,
        audio_ms=speech.audio_ms,
        cached=False,
    )
    found = asking.found
    asking.found = voice.VoiceBudget(found.plan, found.limit_ms, found.used_ms + speech.audio_ms)
    return base64.b64encode(speech.audio).decode("ascii"), speech.mime, None


def _answered(
    *,
    asked: str,
    answer: str,
    turn,
    spoken: tuple[str | None, str | None, str | None],
    asking: _Asking,
    transcribed: bool,
    streamed: bool,
) -> AskOut:
    audio_b64, mime_out, reason = spoken
    log.info(
        "live_voice_answered",
        transcribed=transcribed,
        spoken=audio_b64 is not None,
        voice_reason=reason,
        streamed=streamed,
    )
    return AskOut(
        question=asked,
        answer=answer,
        conversation_id=turn.session_id,
        message_id=turn.message_id,
        truncated=turn.truncated,
        audio_b64=audio_b64,
        audio_mime=mime_out,
        voice_reason=reason,
        seconds_remaining=asking.found.remaining_ms // 1000,
    )


@router.post("/ask", response_model=AskOut)
async def ask(
    session: DbSession,
    principal: CurrentPrincipal,
    shoot_id: Annotated[uuid.UUID, Form()],
    audio: Annotated[UploadFile | None, File()] = None,
    question: Annotated[str | None, Form(max_length=1000)] = None,
    duration_ms: Annotated[int | None, Form(ge=0)] = None,
    session_id: Annotated[uuid.UUID | None, Form()] = None,
    conversation_id: Annotated[uuid.UUID | None, Form()] = None,
) -> AskOut:
    """The push-to-talk: a question about the shoot, answered in text and in voice."""
    asking = await _open_question(session, principal)
    recording = await _recording_of(audio, duration_ms, asking)
    asked = (question or "").strip()
    if recording is not None:
        asked = await _transcribe(session, principal, recording, asking)
    _require_words(asked, asking.locale)
    turn = await _answer_turn(
        session,
        principal,
        asked=asked,
        shoot_id=shoot_id,
        session_id=session_id,
        conversation_id=conversation_id,
    )
    # The defence behind the voice prompt: no Markdown reaches the card or the ear.
    # The STORED turn keeps what the model wrote (the studio's chat history paints
    # Markdown); what this route serves and speaks is the plain text.
    answer = plain_text(turn.answer)
    spoken = await _speak_answer(session, principal, answer, asking)
    return _answered(
        asked=asked,
        answer=answer,
        turn=turn,
        spoken=spoken,
        asking=asking,
        transcribed=recording is not None,
        streamed=False,
    )


@router.post("/ask/stream")
async def ask_stream(
    session: DbSession,
    principal: CurrentPrincipal,
    shoot_id: Annotated[uuid.UUID, Form()],
    audio: Annotated[UploadFile | None, File()] = None,
    question: Annotated[str | None, Form(max_length=1000)] = None,
    duration_ms: Annotated[int | None, Form(ge=0)] = None,
    session_id: Annotated[uuid.UUID | None, Form()] = None,
    conversation_id: Annotated[uuid.UUID | None, Form()] = None,
) -> StreamingResponse:
    """«Preguntar», told step by step as Server-Sent Events (`voice_ask_events.py`).

    The same question as `ask`, through the same steps and in the same order; the
    difference is that the screen hears each one as it happens instead of a dead
    «pensando» for as long as the turn takes. Everything a refusal can come from
    BEFORE money is spent — the switch, the rate, the assistant's quota, a
    recording that cannot be a question, a typed question with no words, the voice
    minutes a transcription needs — is a plain HTTP error, exactly as on `ask`,
    because no stream has opened yet. What can only fail later (the transcription,
    the turn, the voice) is an `error` frame with the refusal's own `code` and the
    status `ask` would have answered, always the last frame: a stream never hangs.

    A failure after the 200 persists and bills NOTHING (`rollback`, as the chat's
    stream does): a half answer nobody saw is not charged.
    """
    asking = await _open_question(session, principal)
    recording = await _recording_of(audio, duration_ms, asking)
    typed = (question or "").strip()
    if recording is None:
        _require_words(typed, asking.locale)

    def sse(payload: dict[str, Any]) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def error(exc: Exception) -> str:
        message = str(exc)
        if isinstance(exc, AgentUnreachable):
            # The DIAGNOSIS goes to the log; the SENTENCE, in the reader's language.
            log.error("agent_relay_failed", tenant=principal.tenant_id, diagnosis=exc.diagnosis)
            message = refusal("voice.answer_failed", asking.locale)
        return sse(
            {
                "type": "error",
                "message": message,
                "code": getattr(exc, "code", None),
                "status": int(getattr(exc, "status_code", 500)),
            }
        )

    async def stream() -> AsyncIterator[str]:
        task: asyncio.Task | None = None
        try:
            asked = typed
            if recording is not None:
                yield sse({"type": "transcribing"})
                asked = await _transcribe(session, principal, recording, asking)
                _require_words(asked, asking.locale)
            yield sse({"type": "heard", "question": asked})

            # The turn runs beside this generator and hands it each `call` as it
            # happens; `None` is the end. Nothing else touches the session meanwhile.
            steps: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

            async def turn_with_progress():
                try:
                    return await _answer_turn(
                        session,
                        principal,
                        asked=asked,
                        shoot_id=shoot_id,
                        session_id=session_id,
                        conversation_id=conversation_id,
                        on_call=steps.put,
                    )
                finally:
                    steps.put_nowait(None)

            task = asyncio.create_task(turn_with_progress())
            while (step := await steps.get()) is not None:
                # Field by field, the assistant's own `CallEvent`.
                yield sse(
                    {
                        "type": "call",
                        "name": step["name"],
                        "shared": step["shared"],
                        "id": step["id"],
                        "state": step["state"],
                        "ms": step["ms"],
                    }
                )
            turn = await task
            answer = plain_text(turn.answer)
            yield sse({"type": "answer", "answer": answer})
            if _will_speak(asking, answer):
                yield sse({"type": "synthesising"})
            spoken = await _speak_answer(session, principal, answer, asking)
            out = _answered(
                asked=asked,
                answer=answer,
                turn=turn,
                spoken=spoken,
                asking=asking,
                transcribed=recording is not None,
                streamed=True,
            )
            await session.commit()
            yield sse(
                {
                    "type": "done",
                    "question": out.question,
                    "answer": out.answer,
                    "conversation_id": str(out.conversation_id),
                    "message_id": str(out.message_id),
                    "truncated": out.truncated,
                    "audio_b64": out.audio_b64,
                    "audio_mime": out.audio_mime,
                    "voice_reason": out.voice_reason,
                    "seconds_remaining": out.seconds_remaining,
                }
            )
        except DomainError as exc:
            await session.rollback()
            yield error(exc)
        except Exception:
            log.exception("live_voice_stream_failed", tenant=principal.tenant_id)
            await session.rollback()
            yield error(
                VoiceNotAvailable(
                    refusal("voice.answer_failed", asking.locale), code="voice.answer_failed"
                )
            )
        finally:
            # The reader went away (the pilot pressed «Cancelar»): the turn is
            # stopped, and with the rollback above nothing of it is kept.
            if task is not None and not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # `no-transform` so no proxy compresses (and so buffers) the frames;
        # `X-Accel-Buffering` for the ones that buffer anyway.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
