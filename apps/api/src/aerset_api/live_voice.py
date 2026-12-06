# SPDX-License-Identifier: AGPL-3.0-or-later
"""The premium voice of «Rodando»: its quota, its phrase cache, its record and its preference.

Issue #341, wave D. The ROUTES are `routes/live_voice.py`; this module is what they
share with `/v1/tenant` (the counter) so that the number a screen paints is the
number that refuses — the rule of `tenancy.monthly_usage`, issue #118.

## The quota is SECONDS heard, from `usage_events.audio_ms` (migration 0151)

Three kinds carry a duration and TWO count: `voice_tts` (a synthesis, paid per
character) and `voice_stt` (a transcribed question, paid per hour of audio). The third,
`voice_tts_cached` (a phrase served from the cache, paid once already, cost zero), is
still RECORDED — the panel shows what the cache served against what was synthesised —
but it does NOT spend the plan's minutes: the owner's decision of 2026-10-01, only what
ElevenLabs really bills is spent.

The check runs BEFORE the call and asks only «is there any time left?»: a clip is a
few seconds, so the last one of the month may overshoot by that much. Refusing a
phrase because it is 2 s longer than what is left would leave the pilot with the
system voice for a cost of cents — the overshoot is the cheaper error.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.refusals import VoiceQuotaExhausted
from aerset_api.tenancy import get_plan
from aerset_domain.costs import (
    TRANSCRIPTION_PRICES_USD_PER_HOUR,
    USD_TO_EUR,
    VOICE_PRICES_REVIEWED_AT,
    transcription_cost_nanoeuros,
    voice_cost_nanoeuros,
    voice_price_for,
)
from aerset_domain.entitlements import limits_for, plan_above
from aerset_domain.enums import Plan
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import UsageEvent
from aerset_domain.voice_intents import VOICE_RENDER_VERSION

VOICE_TTS = "voice_tts"
VOICE_TTS_CACHED = "voice_tts_cached"
VOICE_STT = "voice_stt"
#: Every kind that spends the voice quota: what ElevenLabs bills. A phrase served from
#: the cache (`VOICE_TTS_CACHED`) is recorded but spends NOTHING (owner, 2026-10-01).
QUOTA_KINDS: tuple[str, ...] = (VOICE_TTS, VOICE_STT)

#: The periodic report's cadences the pilot can choose, in minutes; 0 = off. THE
#: SAME LIST as the `CHECK` of migration 0151 and `apps/web/src/lib/live-radio.ts`.
REPORT_EVERY_MIN: tuple[int, ...] = (0, 10, 15, 30)
DEFAULT_REPORT_EVERY_MIN = 15
#: The gender of the voice the pilot chooses (`m`, `f`); WHICH voice is ours, one per
#: language and gender in the ConfigMap. THE SAME LIST as the `CHECK` of 0154.
GENDERS: tuple[str, ...] = ("m", "f")
DEFAULT_GENDER = "m"


def _month_start(when: datetime) -> datetime:
    return datetime(when.year, when.month, 1, tzinfo=UTC)


@dataclass(frozen=True)
class VoiceBudget:
    plan: Plan
    limit_ms: int
    used_ms: int

    @property
    def remaining_ms(self) -> int:
        return max(0, self.limit_ms - self.used_ms)

    @property
    def minutes(self) -> int:
        return self.limit_ms // 60_000


async def voice_ms_used(session: AsyncSession, tenant_id: str, when: datetime) -> int:
    """The milliseconds of premium voice this studio SPENT this calendar month.

    Synthesis and transcription only; a phrase served from the cache is free. ONE
    function, called by the gate and by `/v1/tenant`'s counter alike.
    """
    used = (
        await session.execute(
            select(func.coalesce(func.sum(UsageEvent.audio_ms), 0)).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.kind.in_(QUOTA_KINDS),
                UsageEvent.created_at >= _month_start(when),
            )
        )
    ).scalar_one()
    return int(used)


def minutes_used(used_ms: int) -> int:
    """Minutes as the counter paints them: rounded UP, so «0 of 15» never hides a second."""
    return math.ceil(used_ms / 60_000)


async def budget(session: AsyncSession, tenant_id: str, when: datetime) -> VoiceBudget:
    plan = await get_plan(session, tenant_id)
    cap = limits_for(plan).premium_voice_minutes_per_month
    return VoiceBudget(
        plan=plan, limit_ms=cap * 60_000, used_ms=await voice_ms_used(session, tenant_id, when)
    )


def _next_rung_with_voice(plan: Plan) -> Plan | None:
    above = plan_above(plan)
    while above is not None:
        if (
            limits_for(above).premium_voice_minutes_per_month
            > limits_for(plan).premium_voice_minutes_per_month
        ):
            return above
        above = plan_above(above)
    return None


def refuse_if_spent(found: VoiceBudget, locale: Locale) -> None:
    """402 when the plan carries no premium voice, or this month's minutes are used."""
    upgradable = _next_rung_with_voice(found.plan) is not None
    if found.limit_ms == 0:
        raise VoiceQuotaExhausted(
            refusal("voice.not_in_plan", locale), code="voice.not_in_plan", upgradable=upgradable
        )
    if found.remaining_ms <= 0:
        raise VoiceQuotaExhausted(
            refusal("voice.quota_exhausted", locale, minutes=found.minutes),
            code="voice.quota_exhausted",
            upgradable=upgradable,
        )


async def record_synthesis(
    session: AsyncSession,
    tenant_id: str,
    *,
    model: str,
    characters: int,
    audio_ms: int,
    cached: bool,
) -> None:
    """One row per phrase heard: priced when it was synthesised, zero when cached.

    The cached row keeps its `audio_ms` so the panel can say what the cache served,
    but `QUOTA_KINDS` leaves it out: it spends no minutes.
    """
    event = UsageEvent(
        tenant_id=tenant_id,
        kind=VOICE_TTS_CACHED if cached else VOICE_TTS,
        model=model,
        audio_ms=audio_ms,
    )
    if not cached:
        price = voice_price_for(model)
        event.input_tokens = characters
        event.cost_nanoeuros = voice_cost_nanoeuros(model, characters)
        event.unit_prices = {
            "usd_per_1k_characters": price.usd_per_1k_characters,
            "unit": "character",
            "usd_to_eur": USD_TO_EUR,
            "reviewed_at": VOICE_PRICES_REVIEWED_AT,
        }
    session.add(event)
    await session.flush()


async def record_transcription(
    session: AsyncSession, tenant_id: str, *, model: str, audio_ms: int
) -> None:
    session.add(
        UsageEvent(
            tenant_id=tenant_id,
            kind=VOICE_STT,
            model=model,
            audio_ms=audio_ms,
            cost_nanoeuros=transcription_cost_nanoeuros(model, audio_ms),
            unit_prices={
                "usd_per_hour": TRANSCRIPTION_PRICES_USD_PER_HOUR.get(model),
                "unit": "hour",
                "usd_to_eur": USD_TO_EUR,
                "reviewed_at": VOICE_PRICES_REVIEWED_AT,
            },
        )
    )
    await session.flush()


# --- the phrase cache (`voice_clips`, migration 0151) ---------------------------------


def fingerprint(model: str, voice_id: str, intent: str, phrase: str) -> str:
    """The cache key: the same words, said the same way, are the same audio.

    (model, voice, intent, `VOICE_RENDER_VERSION`, phrase): the intent decides the tags
    and the settings, and the version moves when either is tuned — so a tuned intent
    is synthesised again instead of served from yesterday's audio.
    """
    raw = f"{model}\x1f{voice_id}\x1f{intent}\x1f{VOICE_RENDER_VERSION}\x1f{phrase}"
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class Clip:
    audio: bytes
    mime: str
    audio_ms: int


async def cached_clip(session: AsyncSession, key: str) -> Clip | None:
    row = (
        await session.execute(
            text("SELECT audio, mime, audio_ms FROM voice_clips WHERE fingerprint = :k"),
            {"k": key},
        )
    ).first()
    if row is None:
        return None
    await session.execute(
        text(
            "UPDATE voice_clips SET served_at = now(), served = served + 1 WHERE fingerprint = :k"
        ),
        {"k": key},
    )
    return Clip(audio=bytes(row.audio), mime=row.mime, audio_ms=int(row.audio_ms))


#: The ceiling of one cached clip, THE SAME as the `CHECK` of migration 0154 (1 MB:
#: a ~19 s report at 128 kbps is ~300 KB).
MAX_CLIP_BYTES = 1_048_576


async def remember_clip(
    session: AsyncSession,
    *,
    key: str,
    model: str,
    voice_id: str,
    locale: str,
    phrase: str,
    clip: Clip,
    characters: int,
) -> None:
    """Keep a synthesised ANNOUNCER phrase. Never an assistant answer — see 0151."""
    if not 0 < len(clip.audio) <= MAX_CLIP_BYTES:
        return
    await session.execute(
        text(
            "INSERT INTO voice_clips (fingerprint, model, voice_id, locale, text, mime, audio, "
            "audio_ms, characters, served) VALUES (:k, :m, :v, :l, :t, :mime, :a, :ms, :c, 1) "
            "ON CONFLICT (fingerprint) DO NOTHING"
        ),
        {
            "k": key,
            "m": model,
            "v": voice_id,
            "l": locale,
            "t": phrase,
            "mime": clip.mime,
            "a": clip.audio,
            "ms": clip.audio_ms,
            "c": characters,
        },
    )


# --- the pilot's preference (`voice_preferences`, migration 0151) ---------------------


@dataclass(frozen=True)
class Preferences:
    style: str = "natural"
    report_every_min: int = DEFAULT_REPORT_EVERY_MIN
    premium: bool = True
    voice_gender: str = DEFAULT_GENDER


async def read_preferences(session: AsyncSession, user_id: str) -> Preferences:
    """The caller must have bound `app.user_id` (`set_user_context`): RLS by author."""
    row = (
        await session.execute(
            text(
                "SELECT style, report_every_min, premium, voice_gender "
                "FROM voice_preferences WHERE user_id = :u"
            ),
            {"u": user_id},
        )
    ).first()
    if row is None:
        return Preferences()
    return Preferences(
        style=row.style,
        report_every_min=int(row.report_every_min),
        premium=bool(row.premium),
        voice_gender=row.voice_gender,
    )


async def save_preferences(session: AsyncSession, user_id: str, prefs: Preferences) -> None:
    """Upsert by the author. `ON CONFLICT` reads the arbiter under the author's policy,
    which SELECT grants — measured; the trap of 0118 is a FORCE table read by a
    DEFINER, not the author reading its own row."""
    await session.execute(
        text(
            "INSERT INTO voice_preferences (user_id, style, report_every_min, premium, "
            "voice_gender) VALUES (:u, :s, :r, :p, :g) ON CONFLICT (user_id) DO UPDATE SET "
            "style = :s, report_every_min = :r, premium = :p, voice_gender = :g, "
            "updated_at = now()"
        ),
        {
            "u": user_id,
            "s": prefs.style,
            "r": prefs.report_every_min,
            "p": prefs.premium,
            "g": prefs.voice_gender,
        },
    )
