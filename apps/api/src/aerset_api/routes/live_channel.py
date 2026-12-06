# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rodando's TOWER: the crew's channel of a shoot session — alerts, chat, voice notes (#372).

The owner (2026-10-01): «un canal de comunicaciones en tiempo real […] algo como un
chat por si hay más de un participante en rodaje […] algo así como un tts de walkie
pero online […] que el operador pueda decir que hay una alerta y les llegue por la
voz». Six routes under the session of 0150, all behind the per-ACCOUNT switch of
«Rodando» (`live_mode.require_live_mode`, 403 `live.not_enabled`):

- `GET  …/sessions/{sid}/messages` — the channel's log (newest `limit`, or every
  message after `after`), who is here now, and what this studio's notes get
  (transcribed or not, and why). The first read of a screen and the polling
  fallback when a stream cannot pass.
- `POST …/sessions/{sid}/messages` — a CREW ALERT (`alert_type` from a closed list,
  `sector` for traffic, `text` ≤ 80 for `custom`) or a CHAT line (`text` ≤ 500).
- `POST …/sessions/{sid}/voice-notes` — a push-to-talk note (multipart, ≤ 20 s),
  stored in the documents bucket for 30 days and transcribed AFTER it is delivered
  when the studio has premium minutes.
- `GET  …/sessions/{sid}/messages/{mid}/audio` — the note's audio, 410 once expired.
- `POST …/sessions/{sid}/presence` — «I'm here» / «I'm leaving», for the polling
  fallback and for a screen that closes.
- `POST …/sessions/{sid}/shared-answers` — a «Preguntar» answer its ASKER shares
  with the crew (`{message_id}` = `AskOut.message_id`; migration 0160): the question,
  the answer, when and what the assistant consulted, read from the asker's own
  conversation and written as a message of kind `ask`. Shown, never spoken. Sharing
  the same answer twice is the same row (200 the second time).
- `GET  …/sessions/{sid}/channel` — the STREAM (Server-Sent Events): `hello`,
  `message` (with `id:` = the message's id, so `Last-Event-ID` resumes), `transcript`,
  `presence` and `ended`. Vocabulary: `session_channel.EVENTS`.

## Who can (issue #186 audit)

**Any member of the studio whose ACCOUNT has «Rodando» switched on**, on every plan —
the frontier of `routes/live.py` and of the session itself: any member runs a
session, so any member talks on its channel. No money moves, no identity, no
credential. What is spent is bounded elsewhere: the voice minutes of a
transcription by the plan (`live_voice.budget`, the same counter as «Preguntar»),
the volume by three per-person rate limits (`rate_limits.CREW_ALERTS_PER_USER`,
`SESSION_MESSAGES_PER_USER`, `VOICE_NOTES_PER_USER`, SIN MEDIR). A message is never
edited or deleted by anybody (the log is append-only, 0158), so there is no
«somebody else's message» question to decide.

## Realtime: SSE + Postgres `LISTEN/NOTIFY`, in windows of 25 s

A `POST` writes its row and rings `pg_notify(NOTIFY_CHANNEL, <session id>)` in the
same transaction; each API process holds ONE `LISTEN` (`channel_hub.py`) and wakes
the streams of that session, which read what is new through RLS under their own
tenant. It crosses replicas, it adds no service, and the doorbell's loss is covered
by a re-read every heartbeat (see the hub's header).

**Each stream lives `WINDOW_S` (25 s) and the server closes it**; the client
reconnects after `retry:` with `Last-Event-ID` and the server resumes from that id.
This is deliberate and it is the decision of this file: production enters through
an external Application Load Balancer whose backend timeout is a REQUEST timeout
(30 s by default, the whole response), and through a Gateway that is not ours; a
stream that always ends first passes whatever that number is. The resume makes the
reconnect lossless: a message written while the client was between two windows is
read on the next one. A `: ping` comment every `HEARTBEAT_S` keeps any proxy from
calling the stream idle. **The stream holds no pooled connection between reads**:
the request's session is committed before the stream starts, and each read is a
short transaction of its own.

If a stream cannot pass at all (a buffering proxy), the clients fall back to
polling `GET …/messages?after=` every few seconds — the same rows, the same order.

## The crew alert: spoken, and through which voice

A crew call enters every other participant's alert queue at the TOP of the owner's
order (`packages/live-core/crew.ts`) and is SAID through the announcer and the
voice. Two decisions of #372, written where the route is read:

1. **It is spoken outside «in flight» too, unless the person muted the voice.**
   The periodic report and the system's alerts wait for the flight
   (`live-speech.ts`); a human calling «para» does not. Muted means the person
   CHOSE silence, so it is respected — the call is still shown big on the screen
   and buzzes on a phone. `session_channel.speaks_crew_alert`.
2. **The six closed calls go to the PREMIUM voice when the listener's plan and
   minutes allow; the FREE TEXT never does.** The closed calls are announcer
   phrases («Aviso de la tripulación. El observador pide parar.») from a TYPE and a
   ROLE, so `/v1/live/voice/speak` says them like any alert and caches them — a
   phrase said a thousand times is paid once. The custom call (`crew.custom`, ≤ 80
   characters) is composed for the SCREEN and the SYSTEM voice only, and that is
   decided by three things: **abuse** — `/speak` synthesises only what the
   announcer composes (`VoiceFactsIn` has no text field, `crew.custom` is not in
   `REASONS`), and a text field would turn it into a free text-to-speech service for
   anybody with a session; **cost** — free text never repeats, so the cache cannot
   help, and EVERY listener's device would synthesise it again (N participants, N
   paid syntheses of one sentence); **the name** — the phrase names the caller's
   ROLE, never the account's free-text name, for the same reason. The price is that
   a custom call is heard in the system voice while the closed ones may be heard in
   the premium one; the earcon is the same. Written in `live_announcer.py` too.

## Voice notes: transcribed when the studio has minutes, and said so when not

The note is DELIVERED first (row + bell, then 201) and transcribed after, in the
background, so the 1-2 s the owner asked for do not wait for ElevenLabs. With a key
and premium minutes left the row starts `pending` and becomes `done` (or `failed`)
with a `transcript` event on the stream; the minutes are counted as `voice_stt`,
exactly as «Preguntar» counts them. Without (no key, a plan with no premium voice,
the month spent) it is `none` from the start and the screen says why
(`ChannelOut.transcription_reason`). A note left `pending` by a pod that died
mid-transcription is painted as «sin transcripción» after a minute.

## Limits written for iOS (and the radio)

The channel works with the app OPEN and the screen ON — Rodando keeps the device
awake — and there is no VoIP push: iOS suspends a backgrounded app, so a locked
phone receives nothing until it is opened again, and then reads the log. Every
screen says it, and says that this **does not replace the aeronautical radio nor
the coordination with ATC**.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import structlog
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_api import elevenlabs
from aerset_api import live_voice as voice
from aerset_api.auth import CurrentPrincipal, set_tenant_context
from aerset_api.channel_hub import ChannelHub, ring_session, ring_shoot
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.live_mode import require_live_mode
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.refusals import (
    InvalidShootSession,
    RateCapped,
    SharedAnswerNotYours,
    StoredFileMissing,
    VoiceNoteExpired,
)
from aerset_api.routes import live as live_routes
from aerset_api.routes.live_voice import AUDIO_TYPES
from aerset_api.voice_notes import forget_voice_notes
from aerset_domain import live_announcer as announcer
from aerset_domain import session_channel as channel
from aerset_domain import shared_answer
from aerset_domain.costs import DEFAULT_TRANSCRIPTION_MODEL
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.storage import (
    KIND_SESSION_VOICE,
    ObjetoAusente,
    build_key,
    get_storage,
)
from aerset_domain.rate_limits import (
    CREW_ALERTS_PER_USER,
    SESSION_MESSAGES_PER_USER,
    SHARED_ANSWERS_PER_USER,
    VOICE_NOTES_PER_USER,
    Limit,
)
from aerset_domain.spoken_answer import plain_text

router = APIRouter(prefix="/shoots", tags=["live"])
log = structlog.get_logger()

#: A note's device-side length may run a little past the ceiling (the recorder stops
#: on a timer, the encoder rounds); beyond this slack it is refused, within it clamped.
VOICE_NOTE_SLACK_MS = 500
#: The suffix each recorder's container is stored under — a key keeps its extension.
_SUFFIX = {
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
}
#: How long a note may sit `pending` before the screen calls it «sin transcripción»:
#: the background task died with its pod.
PENDING_GIVES_UP_S = 60
#: The newest messages a first read returns.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500

AlertType = Literal["stop", "land", "hold", "traffic", "people", "battery", "custom"]
Sector = Literal["n", "ne", "e", "se", "s", "sw", "w", "nw"]


# --- the shapes -------------------------------------------------------------------------


class MessageIn(BaseModel):
    """A crew alert or a chat line. A voice note is multipart (`/voice-notes`)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["alert", "text"]
    alert_type: AlertType | None = None
    #: For a `traffic` call only: where from the point.
    sector: Sector | None = None
    #: A chat line (≤ 500) or a custom alert (≤ 80). Generous here; the ceilings are
    #: applied to the CLEANED text so a sentence is not refused for its spaces.
    text: str | None = Field(default=None, max_length=4000)


class SharedAnswerIn(BaseModel):
    """Share ONE answer of «Preguntar» with the crew: named by its id, never by its words."""

    model_config = ConfigDict(extra="forbid")

    #: `AskOut.message_id` — the assistant's turn «Preguntar» answered with. The API
    #: reads the question and the answer from the asker's own conversation; a client
    #: cannot send words for the assistant to have said.
    message_id: uuid.UUID


class CrewFactsOut(BaseModel):
    """What the announcer composes a crew call from: a ROLE, a sector, the free text."""

    crew_role: str
    sector: str | None = None
    #: Only for `custom`. Never sent to the premium voice (`crew.custom` is not one of
    #: its reasons and its facts model has no text field).
    text: str | None = None


class SessionMessageOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    #: `alert` | `text` | `voice` | `ask` (a shared «Preguntar» answer, 0160).
    kind: str
    created_at: datetime
    by_me: bool
    #: The sender's account name NOW; `None` once the account is gone (#184).
    sender_name: str | None
    #: `pilot` | `observer` | `crew` — the sender's role on this shoot when they sent it.
    crew_role: str
    # --- a crew alert -----------------------------------------------------------------
    alert_type: str | None = None
    sector: str | None = None
    #: The queue's rank (`warning` | `caution`), so it sorts with the system's alerts.
    severity: str | None = None
    #: The announcer's reason (`crew.stop` … `crew.custom`) and its facts.
    reason: str | None = None
    facts: CrewFactsOut | None = None
    #: The call as a SCREEN prints it, in the reader's language.
    message: str | None = None
    # --- a chat line, or a custom alert's text -------------------------------------------
    #: For a shared answer (`ask`): the whole of it as ONE line, so a client that does
    #: not know the kind (the phone builds published before 0160) prints the question,
    #: the answer and the assistant's rule — never the assistant's words as the
    #: sender's own.
    text: str | None = None
    # --- a voice note --------------------------------------------------------------------
    audio_ms: int | None = None
    audio_mime: str | None = None
    #: `False` once the 30 days have passed: the row and the transcript stay.
    audio_available: bool = False
    #: When the audio goes (created + 30 days); `None` when gone or not a note.
    audio_expires_at: datetime | None = None
    #: `pending` | `done` | `none` | `failed`.
    transcript_status: str | None = None
    transcript: str | None = None
    # --- a shared «Preguntar» answer (`ask`, 0160) ---------------------------------------
    #: The question as its asker said it, without Rodando's live context.
    question: str | None = None
    #: The answer as the asker's card painted it: plain text, the assistant's words.
    answer: str | None = None
    #: When the assistant answered — not when it was shared.
    answered_at: datetime | None = None
    #: The assistant's tools that answer consulted (identifiers; each client labels
    #: them like the streamed card, `ask-progress.ts::STEP_KEYS`). Empty when none ran.
    consulted: list[str] | None = None
    #: The assistant turn it was copied from, so the asker's card knows it is shared.
    answer_message_id: uuid.UUID | None = None


class PresenceOut(BaseModel):
    """Somebody with the channel open now. Their name, their role, and whether it is me."""

    user_name: str | None
    crew_role: str
    me: bool
    since: datetime


class TranscriptOut(BaseModel):
    """The `transcript` event: a note's transcript arrived (or will not)."""

    id: uuid.UUID
    transcript_status: str
    transcript: str | None = None


class ChannelHelloOut(BaseModel):
    """The `hello` event: who is here, and the stream's own clock."""

    session_id: uuid.UUID
    presence: list[PresenceOut]
    window_s: float
    heartbeat_s: float
    #: Whether this process's `LISTEN` is up; `False` = messages arrive on the heartbeat.
    listening: bool
    server_time: datetime


class ChannelOut(BaseModel):
    session_id: uuid.UUID
    open: bool
    messages: list[SessionMessageOut]
    presence: list[PresenceOut]
    #: Whether a voice note sent NOW would be transcribed, and why not.
    transcribes: bool
    #: `not_configured` | `not_in_plan` | `quota_exhausted` | `None`.
    transcription_reason: str | None = None
    #: The closed lists and ceilings, served so no client carries a copy.
    alert_types: list[str] = list(channel.ALERT_TYPES)
    sectors: list[str] = list(channel.SECTORS)
    max_text_chars: int = channel.MAX_TEXT_CHARS
    max_custom_alert_chars: int = channel.MAX_CUSTOM_ALERT_CHARS
    max_voice_note_ms: int = channel.MAX_VOICE_NOTE_MS
    voice_note_retention_days: int = channel.VOICE_NOTE_RETENTION_DAYS
    window_s: int = channel.WINDOW_S
    heartbeat_s: int = channel.HEARTBEAT_S
    presence_ttl_s: int = channel.PRESENCE_TTL_S


class PresenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["here", "left"]


# --- the stream's two seams (overridden by the tests) ----------------------------------


def stream_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    """The factory a stream and a transcription open their SHORT sessions from."""
    return request.app.state.session_factory


def channel_hub(request: Request) -> ChannelHub:
    """The process's one `LISTEN` (created on first use, per event loop)."""
    hub: ChannelHub | None = getattr(request.app.state, "channel_hub", None)
    if hub is None or not hub.belongs_to_running_loop():
        hub = ChannelHub(get_settings().database_url)
        request.app.state.channel_hub = hub
    return hub


StreamFactory = Annotated[async_sessionmaker[AsyncSession], Depends(stream_factory)]
Hub = Annotated[ChannelHub, Depends(channel_hub)]


# --- helpers -------------------------------------------------------------------------------


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


async def _over_the_pace(session, limit: Limit, principal):
    """The mark of a person who has gone over `limit`, or `None` while they have not.

    It no longer raises, and that is the whole change of the i18n audit
    (2026-10-31, #521): a `RateCapped` needs a LITERAL key at its raise site —
    `test_error_codes.py` refuses one assembled at runtime — so the four callers
    below each raise their own, with their own sentence of the catalogue, instead
    of handing this helper a Spanish string to raise.
    """
    mark = await hit_limit(session, limit, principal.user_id)
    if mark.exceeded:
        note_excess(mark)
        return mark
    return None


async def _open_session(session, principal, shoot_id: uuid.UUID, session_id: uuid.UUID):
    """The switch, the shoot, the session of this studio — and that it is still open."""
    await require_live_mode(session, principal)
    await live_routes._live_shoot(session, principal.tenant_id, shoot_id)
    row = await live_routes._session_row(session, principal.tenant_id, shoot_id, session_id)
    return row


_ROLE_SQL = (
    "SELECT sc.role FROM crew_members cm "
    "JOIN shoot_crew sc ON sc.crew_member_id = cm.id AND sc.tenant_id = cm.tenant_id "
    "WHERE cm.tenant_id = :t AND cm.user_id = :u AND sc.shoot_id = :shoot LIMIT 1"
)


async def _role_of(session, tenant_id: str, user_id: str, shoot_id: uuid.UUID) -> str:
    found = (
        await session.execute(
            text(_ROLE_SQL), {"t": tenant_id, "u": user_id, "shoot": str(shoot_id)}
        )
    ).scalar_one_or_none()
    return channel.role_of(found)


_MESSAGE_COLUMNS = (
    "m.id, m.session_id, m.kind, m.created_at, m.created_by, m.crew_role, m.alert_type, "
    "m.sector, m.body, m.audio_key, m.audio_ms, m.audio_mime, m.audio_expired_at, "
    "m.transcript, m.transcript_status, m.ask_message_id, m.ask_question, m.ask_answer, "
    "m.ask_answered_at, m.ask_consulted, u.name AS sender_name"
)
_MESSAGE_FROM = (
    'FROM shoot_session_messages m LEFT JOIN "user" u ON u.id = m.created_by '
    "WHERE m.session_id = :s AND m.tenant_id = :t"
)


def message_out(row, *, user_id: str, locale: Locale, now: datetime) -> SessionMessageOut:
    """One row as a reader sees it: `by_me` and the alert's sentence are the READER's."""
    out = SessionMessageOut(
        id=row["id"],
        session_id=row["session_id"],
        kind=row["kind"],
        created_at=row["created_at"],
        by_me=row["created_by"] is not None and row["created_by"] == user_id,
        sender_name=row["sender_name"],
        crew_role=row["crew_role"],
    )
    if row["kind"] == channel.ALERT:
        reason = channel.reason_of(row["alert_type"])
        facts = CrewFactsOut(
            crew_role=row["crew_role"],
            sector=row["sector"],
            text=row["body"] if row["alert_type"] == "custom" else None,
        )
        out.alert_type = row["alert_type"]
        out.sector = row["sector"]
        out.severity = channel.severity_of(row["alert_type"])
        out.reason = reason
        out.facts = facts
        out.message = announcer.crew_sentence(reason, facts.model_dump(exclude_none=True), locale)
        out.text = row["body"]
    elif row["kind"] == channel.TEXT:
        out.text = row["body"]
    elif row["kind"] == channel.ASK:
        out.question = row["ask_question"]
        out.answer = row["ask_answer"]
        out.answered_at = row["ask_answered_at"]
        out.consulted = list(row["ask_consulted"] or [])
        out.answer_message_id = row["ask_message_id"]
        out.text = shared_answer.fallback_line(row["ask_question"], row["ask_answer"], locale)
    else:
        status = row["transcript_status"]
        if status == "pending" and now - row["created_at"] > timedelta(seconds=PENDING_GIVES_UP_S):
            status = "failed"
        out.audio_ms = row["audio_ms"]
        out.audio_mime = row["audio_mime"]
        out.audio_available = row["audio_key"] is not None
        out.audio_expires_at = (
            row["created_at"] + timedelta(days=channel.VOICE_NOTE_RETENTION_DAYS)
            if row["audio_key"] is not None
            else None
        )
        out.transcript_status = status
        out.transcript = row["transcript"]
    return out


async def presence_of(session, tenant_id: str, shoot_id, session_id, user_id: str):
    rows = (
        (
            await session.execute(
                text(
                    "SELECT p.user_id, p.connected_at, u.name, sc.role "
                    "FROM shoot_session_presence p "
                    'LEFT JOIN "user" u ON u.id = p.user_id '
                    "LEFT JOIN crew_members cm ON cm.tenant_id = p.tenant_id "
                    "  AND cm.user_id = p.user_id "
                    "LEFT JOIN shoot_crew sc ON sc.crew_member_id = cm.id "
                    "  AND sc.tenant_id = p.tenant_id AND sc.shoot_id = :shoot "
                    "WHERE p.session_id = :s AND p.tenant_id = :t AND p.left_at IS NULL "
                    "  AND p.seen_at > now() - make_interval(secs => :ttl) "
                    "ORDER BY p.connected_at, p.user_id"
                ),
                {
                    "s": str(session_id),
                    "t": tenant_id,
                    "shoot": str(shoot_id),
                    "ttl": channel.PRESENCE_TTL_S,
                },
            )
        )
        .mappings()
        .all()
    )
    return [
        PresenceOut(
            user_name=r["name"],
            crew_role=channel.role_of(r["role"]),
            me=r["user_id"] == user_id,
            since=r["connected_at"],
        )
        for r in rows
    ]


async def _mark_here(session, tenant_id: str, session_id, user_id: str) -> bool:
    """Refresh this person's presence. True when they were NOT here a moment ago."""
    was_here = (
        await session.execute(
            text(
                "SELECT 1 FROM shoot_session_presence WHERE session_id = :s AND user_id = :u "
                "AND tenant_id = :t AND left_at IS NULL "
                "AND seen_at > now() - make_interval(secs => :ttl)"
            ),
            {"s": str(session_id), "u": user_id, "t": tenant_id, "ttl": channel.PRESENCE_TTL_S},
        )
    ).scalar_one_or_none()
    await session.execute(
        text(
            "INSERT INTO shoot_session_presence (tenant_id, session_id, user_id) "
            "VALUES (:t, :s, :u) ON CONFLICT (session_id, user_id) DO UPDATE SET "
            "seen_at = now(), left_at = NULL, "
            "connected_at = CASE WHEN shoot_session_presence.left_at IS NOT NULL "
            "  OR shoot_session_presence.seen_at <= now() - make_interval(secs => :ttl) "
            "  THEN now() ELSE shoot_session_presence.connected_at END"
        ),
        {"s": str(session_id), "u": user_id, "t": tenant_id, "ttl": channel.PRESENCE_TTL_S},
    )
    return was_here is None


async def _transcription(session, tenant_id: str) -> tuple[bool, str | None]:
    """Whether a note sent now would be transcribed — the studio's minutes, as today."""
    if not get_settings().elevenlabs_api_key:
        return False, "not_configured"
    found = await voice.budget(session, tenant_id, datetime.now(UTC))
    if found.limit_ms == 0:
        return False, "not_in_plan"
    if found.remaining_ms <= 0:
        return False, "quota_exhausted"
    return True, None


async def _count(session, tenant_id: str, session_id) -> int:
    return (
        await session.execute(
            text(
                "SELECT count(*) FROM shoot_session_messages "
                "WHERE session_id = :s AND tenant_id = :t"
            ),
            {"s": str(session_id), "t": tenant_id},
        )
    ).scalar_one()


async def _too_many(session, principal, session_id) -> None:
    if await _count(session, principal.tenant_id, session_id) >= channel.MAX_MESSAGES_PER_SESSION:
        raise InvalidShootSession(
            refusal(
                "shoot_session.too_many_messages",
                principal.locale,
                limit=channel.MAX_MESSAGES_PER_SESSION,
            ),
            code="shoot_session.too_many_messages",
        )


async def _read_one(session, principal, message_id) -> SessionMessageOut:
    row = (
        (
            await session.execute(
                text(
                    f"SELECT {_MESSAGE_COLUMNS} FROM shoot_session_messages m "
                    'LEFT JOIN "user" u ON u.id = m.created_by '
                    "WHERE m.id = :id AND m.tenant_id = :t"
                ),
                {"id": str(message_id), "t": principal.tenant_id},
            )
        )
        .mappings()
        .one()
    )
    return message_out(
        row, user_id=principal.user_id, locale=principal.locale, now=datetime.now(UTC)
    )


# --- the routes ------------------------------------------------------------------------------


@router.get("/{shoot_id}/sessions/{session_id}/messages", response_model=ChannelOut)
async def read_channel(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
    after: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> ChannelOut:
    """The log (the newest `limit`, or everything after `after`), who is here, and the notes' fate."""
    row = await _open_session(session, principal, shoot_id, session_id)
    response.headers["Cache-Control"] = "private, no-store"
    params = {"s": str(session_id), "t": principal.tenant_id, "n": limit}
    if after is not None:
        rows = (
            (
                await session.execute(
                    text(
                        f"SELECT {_MESSAGE_COLUMNS} {_MESSAGE_FROM} AND (m.created_at, m.id) > "
                        "(SELECT created_at, id FROM shoot_session_messages "
                        " WHERE id = :after AND tenant_id = :t) "
                        "ORDER BY m.created_at, m.id LIMIT :n"
                    ),
                    {**params, "after": str(after)},
                )
            )
            .mappings()
            .all()
        )
    else:
        rows = list(
            reversed(
                (
                    await session.execute(
                        text(
                            f"SELECT {_MESSAGE_COLUMNS} {_MESSAGE_FROM} "
                            "ORDER BY m.created_at DESC, m.id DESC LIMIT :n"
                        ),
                        params,
                    )
                )
                .mappings()
                .all()
            )
        )
    now = datetime.now(UTC)
    transcribes, reason = await _transcription(session, principal.tenant_id)
    return ChannelOut(
        session_id=session_id,
        open=row["ended_at"] is None,
        messages=[
            message_out(r, user_id=principal.user_id, locale=principal.locale, now=now)
            for r in rows
        ],
        presence=await presence_of(
            session, principal.tenant_id, shoot_id, session_id, principal.user_id
        ),
        transcribes=transcribes,
        transcription_reason=reason,
    )


@router.post(
    "/{shoot_id}/sessions/{session_id}/messages",
    response_model=SessionMessageOut,
    status_code=201,
)
async def send_message(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    body: MessageIn,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SessionMessageOut:
    """A crew alert or a chat line, to everybody with the channel open."""
    row = await _open_session(session, principal, shoot_id, session_id)
    if row["ended_at"] is not None:
        live_routes._already_ended(principal.locale)
    response.headers["Cache-Control"] = "private, no-store"
    locale = principal.locale
    if body.kind == channel.ALERT:
        if (mark := await _over_the_pace(session, CREW_ALERTS_PER_USER, principal)) is not None:
            raise RateCapped(
                refusal("rate.crew_alerts", locale),
                code="rate.crew_alerts",
                retry_after=mark.reset_seconds,
                limit=CREW_ALERTS_PER_USER.limit,
            )
    elif (mark := await _over_the_pace(session, SESSION_MESSAGES_PER_USER, principal)) is not None:
        raise RateCapped(
            refusal("rate.session_messages", locale),
            code="rate.session_messages",
            retry_after=mark.reset_seconds,
            limit=SESSION_MESSAGES_PER_USER.limit,
        )

    cleaned = channel.clean(body.text, one_line=body.kind == channel.ALERT) if body.text else ""
    incomplete = (
        body.alert_type is None or (body.alert_type == "custom" and not cleaned)
        if body.kind == channel.ALERT
        else not cleaned or body.alert_type is not None
    )
    if incomplete:
        raise InvalidShootSession(
            refusal("shoot_session.message_incomplete", locale),
            code="shoot_session.message_incomplete",
        )
    ceiling = (
        channel.MAX_CUSTOM_ALERT_CHARS if body.kind == channel.ALERT else channel.MAX_TEXT_CHARS
    )
    if len(cleaned) > ceiling:
        raise InvalidShootSession(
            refusal("shoot_session.message_too_long", locale, limit=ceiling),
            code="shoot_session.message_too_long",
        )
    await _too_many(session, principal, session_id)

    alert_type = body.alert_type if body.kind == channel.ALERT else None
    # The sector is a traffic call's and nobody else's; the text is a chat line's or a
    # custom call's — a closed call's text would be a second channel nobody reads.
    sector = body.sector if alert_type == "traffic" else None
    stored_text = cleaned if (body.kind == channel.TEXT or alert_type == "custom") else None
    role = await _role_of(session, principal.tenant_id, principal.user_id, shoot_id)
    message_id = (
        await session.execute(
            text(
                "INSERT INTO shoot_session_messages (tenant_id, session_id, created_by, "
                "crew_role, kind, alert_type, sector, body) "
                "VALUES (:t, :s, :u, :role, :kind, :alert, :sector, :body) RETURNING id"
            ),
            {
                "t": principal.tenant_id,
                "s": str(session_id),
                "u": principal.user_id,
                "role": role,
                "kind": body.kind,
                "alert": alert_type,
                "sector": sector,
                "body": stored_text,
            },
        )
    ).scalar_one()
    await ring_session(session, session_id)
    # And every live socket of the shoot (ADR-059): the message is re-read there.
    await ring_shoot(session, shoot_id, "tower")
    # The text is not logged: a person's words. The kind and the type are enough.
    log.info(
        "session_message_sent",
        shoot_id=str(shoot_id),
        session_id=str(session_id),
        message_id=str(message_id),
        kind=body.kind,
        alert_type=alert_type,
        crew_role=role,
    )
    return await _read_one(session, principal, message_id)


async def _shared_already(session, tenant_id: str, session_id, answer_id) -> uuid.UUID | None:
    """The row this answer was already shared as in this session, if any (0160's index)."""
    return (
        await session.execute(
            text(
                "SELECT id FROM shoot_session_messages WHERE session_id = :s AND tenant_id = :t "
                "AND ask_message_id = :a"
            ),
            {"s": str(session_id), "t": tenant_id, "a": str(answer_id)},
        )
    ).scalar_one_or_none()


#: The assistant's turn and the question it answered, read as the ASKER: the answer
#: row (`model`) and the user row written beside it in the same transaction —
#: `_persist_turn` inserts both, so they share `created_at` to the microsecond.
_TURN_SQL = (
    "SELECT m.content AS answer, m.tool_calls, m.created_at, s.created_by, "
    "  (SELECT q.content FROM agent_messages q WHERE q.session_id = m.session_id "
    "     AND q.tenant_id = m.tenant_id AND q.role = 'user' AND q.created_at = m.created_at "
    "   ORDER BY q.id DESC LIMIT 1) AS asked "
    "FROM agent_messages m "
    "JOIN agent_sessions s ON s.id = m.session_id AND s.tenant_id = m.tenant_id "
    "WHERE m.id = :id AND m.tenant_id = :t AND m.role = 'model'"
)


@router.post(
    "/{shoot_id}/sessions/{session_id}/shared-answers",
    response_model=SessionMessageOut,
    status_code=201,
    responses={200: {"model": SessionMessageOut, "description": "Already shared: that row."}},
)
async def share_answer(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    body: SharedAnswerIn,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SessionMessageOut:
    """Share ONE «Preguntar» answer of MINE with the crew of this session (0160).

    The owner's rule (2026-10-02): an answer is private to whoever asked — it is a
    turn of their own conversation (#197) — until they share it on purpose. What is
    copied is the question (without the live context), the answer as the card
    painted it, when it was answered and which tools it consulted; it goes into the
    tower log like any message (ring + socket), it is NOT spoken by anybody's voice,
    and it stays with the session as long as the log does.

    Who can: the switch, the shoot and the session of this studio (open), and the
    ASKER — the answer is read from a conversation whose `created_by` is this person.
    Another person's private turn or another studio's is the plain 404; a turn of a
    conversation a colleague shared with me is visible and not mine, a 403 that says
    so (#197). A turn that is not a Rodando answer, or was answered before this
    session opened, is a 422. Sharing it again answers 200 with the row already there.
    """
    row = await _open_session(session, principal, shoot_id, session_id)
    if row["ended_at"] is not None:
        live_routes._already_ended(principal.locale)
    response.headers["Cache-Control"] = "private, no-store"
    locale = principal.locale

    # Idempotent BEFORE the rate: a double tap or a retry is the same row, and it is
    # not a second share for the limit to count.
    existing = await _shared_already(session, principal.tenant_id, session_id, body.message_id)
    if existing is not None:
        response.status_code = 200
        return await _read_one(session, principal, existing)
    if (mark := await _over_the_pace(session, SHARED_ANSWERS_PER_USER, principal)) is not None:
        raise RateCapped(
            refusal("rate.shared_answers", principal.locale),
            code="rate.shared_answers",
            retry_after=mark.reset_seconds,
            limit=SHARED_ANSWERS_PER_USER.limit,
        )

    # The conversations are the PERSON's (0076): without this context RLS shows none.
    await set_user_context(session, principal.user_id)
    turn = (
        (
            await session.execute(
                text(_TURN_SQL), {"id": str(body.message_id), "t": principal.tenant_id}
            )
        )
        .mappings()
        .first()
    )
    if turn is None:
        raise NotFoundError("Respuesta", body.message_id)
    if turn["created_by"] != principal.user_id:
        raise SharedAnswerNotYours(
            refusal("shoot_session.answer_not_yours", locale),
            code="shoot_session.answer_not_yours",
        )
    asked = shared_answer.asked_part(turn["asked"] or "")
    answer = plain_text(turn["answer"] or "").strip()
    if asked is None or not answer:
        raise InvalidShootSession(
            refusal("shoot_session.answer_not_from_rodando", locale),
            code="shoot_session.answer_not_from_rodando",
        )
    if turn["created_at"] < row["started_at"]:
        raise InvalidShootSession(
            refusal("shoot_session.answer_before_session", locale),
            code="shoot_session.answer_before_session",
        )
    question = channel.clean(asked, one_line=True)
    if (
        len(question) > shared_answer.MAX_QUESTION_CHARS
        or len(answer) > shared_answer.MAX_ANSWER_CHARS
    ):
        raise InvalidShootSession(
            refusal("shoot_session.answer_too_long", locale, limit=shared_answer.MAX_ANSWER_CHARS),
            code="shoot_session.answer_too_long",
        )
    await _too_many(session, principal, session_id)

    role = await _role_of(session, principal.tenant_id, principal.user_id, shoot_id)
    message_id = (
        await session.execute(
            text(
                "INSERT INTO shoot_session_messages (tenant_id, session_id, created_by, "
                "crew_role, kind, ask_message_id, ask_question, ask_answer, ask_answered_at, "
                "ask_consulted) VALUES (:t, :s, :u, :role, 'ask', :a, :q, :answer, :at, "
                ":consulted) ON CONFLICT (session_id, ask_message_id) "
                "WHERE ask_message_id IS NOT NULL DO NOTHING RETURNING id"
            ),
            {
                "t": principal.tenant_id,
                "s": str(session_id),
                "u": principal.user_id,
                "role": role,
                "a": str(body.message_id),
                "q": question,
                "answer": answer,
                "at": turn["created_at"],
                "consulted": shared_answer.consulted_of(turn["tool_calls"]),
            },
        )
    ).scalar_one_or_none()
    if message_id is None:
        # Two shares raced and the other one wrote first: that row is the share.
        found = await _shared_already(session, principal.tenant_id, session_id, body.message_id)
        response.status_code = 200
        return await _read_one(session, principal, found)
    await ring_session(session, session_id)
    # And every live socket of the shoot (ADR-059): the message is re-read there.
    await ring_shoot(session, shoot_id, "tower")
    # Neither the question nor the answer is logged: a person's words and the
    # assistant's reply to them. Ids and sizes are enough to read the feature back.
    log.info(
        "session_answer_shared",
        shoot_id=str(shoot_id),
        session_id=str(session_id),
        message_id=str(message_id),
        answer_chars=len(answer),
        crew_role=role,
    )
    return await _read_one(session, principal, message_id)


async def _transcribe_note(
    factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: str,
    shoot_id: str | None = None,
    session_id: str,
    message_id: str,
    data: bytes,
    mime: str,
    audio_ms: int,
    locale: Locale,
) -> None:
    """AFTER the note was delivered: transcribe it, write the transcript, ring again.

    Its own session (the request's is committed and gone), its own tenant context.
    Every failure ends as `failed` on the row — never an exception in a task nobody
    awaits — and the minutes are counted only for what ElevenLabs transcribed.
    """
    status, said = "failed", None
    async with factory() as session:
        try:
            await set_tenant_context(session, tenant_id)
            try:
                heard = await elevenlabs.transcribe(
                    session=session,
                    tenant_id=tenant_id,
                    api_key=get_settings().elevenlabs_api_key,
                    model=DEFAULT_TRANSCRIPTION_MODEL,
                    audio=data,
                    mime=mime,
                    locale=locale,
                )
            except elevenlabs.VoiceUnavailable as exc:
                log.warning("session_voice_note_not_transcribed", reason=exc.reason)
            else:
                status, said = "done", (heard.text.strip() or None)
                await voice.record_transcription(
                    session,
                    tenant_id,
                    model=DEFAULT_TRANSCRIPTION_MODEL,
                    audio_ms=max(min(audio_ms, channel.MAX_VOICE_NOTE_MS), heard.spoken_ms),
                )
            await session.execute(
                text(
                    "UPDATE shoot_session_messages SET transcript = :said, "
                    "transcript_status = :status, transcribed_at = now() "
                    "WHERE id = :id AND tenant_id = :t AND transcript_status = 'pending'"
                ),
                {"said": said, "status": status, "id": message_id, "t": tenant_id},
            )
            await ring_session(session, session_id)
            if shoot_id is not None:
                await ring_shoot(session, shoot_id, "tower")
            await session.commit()
        except Exception:
            log.exception("session_voice_note_transcription_failed", message_id=message_id)
            await session.rollback()
            return
    log.info("session_voice_note_transcribed", message_id=message_id, status=status)


@router.post(
    "/{shoot_id}/sessions/{session_id}/voice-notes",
    response_model=SessionMessageOut,
    status_code=201,
)
async def send_voice_note(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
    factory: StreamFactory,
    background: BackgroundTasks,
    audio: Annotated[UploadFile, File()],
    duration_ms: Annotated[int, Form(ge=0)],
) -> SessionMessageOut:
    """A push-to-talk note: stored, delivered, and transcribed after when there are minutes."""
    row = await _open_session(session, principal, shoot_id, session_id)
    if row["ended_at"] is not None:
        live_routes._already_ended(principal.locale)
    response.headers["Cache-Control"] = "private, no-store"
    locale = principal.locale
    if (mark := await _over_the_pace(session, VOICE_NOTES_PER_USER, principal)) is not None:
        raise RateCapped(
            refusal("rate.voice_notes", locale),
            code="rate.voice_notes",
            retry_after=mark.reset_seconds,
            limit=VOICE_NOTES_PER_USER.limit,
        )
    mime = (audio.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO_TYPES:
        raise InvalidShootSession(
            refusal("shoot_session.voice_note_format", locale),
            code="shoot_session.voice_note_format",
        )
    data = await audio.read(channel.MAX_VOICE_NOTE_BYTES + 1)
    if not data or duration_ms <= 0:
        raise InvalidShootSession(
            refusal("shoot_session.voice_note_empty", locale),
            code="shoot_session.voice_note_empty",
        )
    if (
        len(data) > channel.MAX_VOICE_NOTE_BYTES
        or duration_ms > channel.MAX_VOICE_NOTE_MS + VOICE_NOTE_SLACK_MS
    ):
        raise InvalidShootSession(
            refusal(
                "shoot_session.voice_note_too_long",
                locale,
                seconds=channel.MAX_VOICE_NOTE_MS // 1000,
            ),
            code="shoot_session.voice_note_too_long",
        )
    await _too_many(session, principal, session_id)
    transcribes, _reason = await _transcription(session, principal.tenant_id)
    role = await _role_of(session, principal.tenant_id, principal.user_id, shoot_id)

    # The OBJECT first and the row second: the state both orders forbid is a row
    # pointing at an object that is not there (CLAUDE.md, the catalogue photo). An
    # INSERT that fails after the upload leaves an orphan the sweep denounces.
    key = build_key(principal.tenant_id, KIND_SESSION_VOICE, f"note{_SUFFIX.get(mime, '')}")
    await _storage().put(key, data, mime)
    audio_ms = min(duration_ms, channel.MAX_VOICE_NOTE_MS)
    try:
        message_id = (
            await session.execute(
                text(
                    "INSERT INTO shoot_session_messages (tenant_id, session_id, created_by, "
                    "crew_role, kind, audio_key, audio_bytes, audio_ms, audio_mime, "
                    "transcript_status) VALUES (:t, :s, :u, :role, 'voice', :key, :bytes, "
                    ":ms, :mime, :status) RETURNING id"
                ),
                {
                    "t": principal.tenant_id,
                    "s": str(session_id),
                    "u": principal.user_id,
                    "role": role,
                    "key": key,
                    "bytes": len(data),
                    "ms": audio_ms,
                    "mime": mime,
                    "status": "pending" if transcribes else "none",
                },
            )
        ).scalar_one()
        await ring_session(session, session_id)
        await ring_shoot(session, shoot_id, "tower")
        out = await _read_one(session, principal, message_id)
        # Committed HERE and not by the dependency: the transcription below runs after
        # the response and must find the row written.
        await session.commit()
    except Exception:
        await session.rollback()
        await forget_voice_notes([key], reason="insert_failed")
        raise
    log.info(
        "session_voice_note_sent",
        shoot_id=str(shoot_id),
        session_id=str(session_id),
        message_id=str(message_id),
        audio_ms=audio_ms,
        bytes=len(data),
        mime=mime,
        transcribes=transcribes,
    )
    if transcribes:
        background.add_task(
            _transcribe_note,
            factory,
            tenant_id=principal.tenant_id,
            shoot_id=str(shoot_id),
            session_id=str(session_id),
            message_id=str(message_id),
            data=data,
            mime=mime,
            audio_ms=audio_ms,
            locale=locale,
        )
    return out


@router.get(
    "/{shoot_id}/sessions/{session_id}/messages/{message_id}/audio",
    responses={200: {"content": {"audio/webm": {}, "audio/mp4": {}, "audio/mpeg": {}}}},
)
async def voice_note_audio(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> Response:
    """A note's audio. 410 once its 30 days have passed; 404 for a ghost, said as one."""
    await _open_session(session, principal, shoot_id, session_id)
    row = (
        (
            await session.execute(
                text(
                    "SELECT audio_key, audio_mime, audio_expired_at FROM shoot_session_messages "
                    "WHERE id = :id AND session_id = :s AND tenant_id = :t AND kind = 'voice'"
                ),
                {"id": str(message_id), "s": str(session_id), "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("SessionMessage", message_id)
    if row["audio_key"] is None:
        raise VoiceNoteExpired(
            refusal(
                "shoot_session.voice_note_expired",
                principal.locale,
                days=channel.VOICE_NOTE_RETENTION_DAYS,
            ),
            code="shoot_session.voice_note_expired",
        )
    try:
        data = await _storage().get(row["audio_key"])
    except ObjetoAusente as exc:
        log.error(
            "session_voice_note_ghost",
            store="documents",
            kind="session_voice",
            message=str(message_id),
            key=row["audio_key"],
        )
        raise StoredFileMissing(
            refusal("stored_file.voice_note_missing", principal.locale),
            code="stored_file.voice_note_missing",
        ) from exc
    return Response(
        content=data,
        media_type=row["audio_mime"],
        headers={"Cache-Control": "private, no-store", "Vary": "Cookie, Authorization"},
    )


@router.post("/{shoot_id}/sessions/{session_id}/presence", status_code=204)
async def mark_presence(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    body: PresenceIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    """«I'm here» (the polling fallback's heartbeat) or «I'm leaving» (a screen closing)."""
    await _open_session(session, principal, shoot_id, session_id)
    if body.state == "here":
        if await _mark_here(session, principal.tenant_id, session_id, principal.user_id):
            await ring_session(session, session_id)
            await ring_shoot(session, shoot_id, "tower")
        return
    left = (
        await session.execute(
            text(
                "UPDATE shoot_session_presence SET left_at = now() "
                "WHERE session_id = :s AND user_id = :u AND tenant_id = :t AND left_at IS NULL "
                "RETURNING 1"
            ),
            {"s": str(session_id), "u": principal.user_id, "t": principal.tenant_id},
        )
    ).first()
    if left is not None:
        await ring_session(session, session_id)
        await ring_shoot(session, shoot_id, "tower")


def transcript_out(row) -> TranscriptOut:
    """The `transcript` event: a note's transcript finished, or was given up on.

    A function with its return type on purpose: the stream's events are the wire too,
    and `test_wire_field_names.py` reaches a model through a route's annotations.
    """
    return TranscriptOut(
        id=row["id"], transcript_status=row["transcript_status"], transcript=row["transcript"]
    )


async def hello_out(
    session, tenant: str, shoot_id: uuid.UUID, session_id: uuid.UUID, user: str, hub: ChannelHub
) -> ChannelHelloOut:
    """The `hello` event that opens every window: who is here, and the stream's pace."""
    return ChannelHelloOut(
        session_id=session_id,
        presence=await presence_of(session, tenant, shoot_id, session_id, user),
        window_s=channel.WINDOW_S,
        heartbeat_s=channel.HEARTBEAT_S,
        listening=hub.listening,
        server_time=datetime.now(UTC),
    )


def _sse(event: str, data: BaseModel | dict, event_id: str | None = None) -> str:
    payload = data.model_dump_json() if isinstance(data, BaseModel) else json.dumps(data)
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {event}\ndata: {payload}\n\n"


@router.get(
    "/{shoot_id}/sessions/{session_id}/channel",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def channel_stream(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    factory: StreamFactory,
    hub: Hub,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: uuid.UUID | None = None,
) -> StreamingResponse:
    """The channel as Server-Sent Events, in windows of `WINDOW_S`. See the header."""
    row = await _open_session(session, principal, shoot_id, session_id)
    if row["ended_at"] is not None:
        # A 409 and not an empty stream: `EventSource` stops reconnecting on any
        # status that is not 200, which is exactly what an ended session wants.
        live_routes._already_ended(principal.locale)
    tenant, user, locale = principal.tenant_id, principal.user_id, principal.locale
    resume = after
    if last_event_id:
        try:
            resume = uuid.UUID(last_event_id.strip())
        except ValueError:
            resume = after
    cursor = (
        await session.execute(
            text(
                "SELECT created_at FROM shoot_session_messages "
                "WHERE id = :id AND session_id = :s AND tenant_id = :t"
            ),
            {"id": str(resume) if resume else None, "s": str(session_id), "t": tenant},
        )
    ).scalar_one_or_none()
    if cursor is None:
        cursor = (await session.execute(text("SELECT now()"))).scalar_one()
        resume = None
    joined = await _mark_here(session, tenant, session_id, user)
    if joined:
        await ring_session(session, session_id)
        await ring_shoot(session, shoot_id, "tower")
    hello = await hello_out(session, tenant, shoot_id, session_id, user, hub)
    # The request's transaction ends HERE: a stream must not hold a pooled connection
    # for its whole window. Everything below runs in short sessions of its own.
    await session.commit()
    log.info("session_channel_window", session_id=str(session_id), resumed=resume is not None)

    async def stream() -> AsyncIterator[str]:
        bell = hub.subscribe(str(session_id))
        sent: deque[str] = deque(maxlen=400)
        sent_set: set[str] = set()
        transcripts: dict[str, str] = {}
        last_presence = [p.model_dump() for p in hello.presence]
        since = cursor
        transcripts_since = cursor
        if resume is not None:
            sent.append(str(resume))
            sent_set.add(str(resume))
        started = time.monotonic()
        next_beat = started + channel.HEARTBEAT_S
        try:
            yield f"retry: {channel.RETRY_MS}\n\n"
            yield _sse("hello", hello)
            while True:
                beat = time.monotonic() >= next_beat
                async with factory() as s:
                    await set_tenant_context(s, tenant)
                    rows = (
                        (
                            await s.execute(
                                text(
                                    f"SELECT {_MESSAGE_COLUMNS} {_MESSAGE_FROM} "
                                    "AND m.created_at > CAST(:since AS timestamptz) - make_interval(secs => :overlap) "
                                    "ORDER BY m.created_at, m.id LIMIT 200"
                                ),
                                {
                                    "s": str(session_id),
                                    "t": tenant,
                                    "since": since,
                                    "overlap": channel.OVERLAP_S,
                                },
                            )
                        )
                        .mappings()
                        .all()
                    )
                    done = (
                        (
                            await s.execute(
                                text(
                                    "SELECT id, transcript, transcript_status "
                                    "FROM shoot_session_messages WHERE session_id = :s "
                                    "AND tenant_id = :t AND kind = 'voice' "
                                    "AND transcribed_at > CAST(:since AS timestamptz) - make_interval(secs => :overlap)"
                                ),
                                {
                                    "s": str(session_id),
                                    "t": tenant,
                                    "since": transcripts_since,
                                    "overlap": channel.OVERLAP_S,
                                },
                            )
                        )
                        .mappings()
                        .all()
                    )
                    ended = (
                        await s.execute(
                            text(
                                "SELECT ended_at FROM shoot_sessions WHERE id = :s AND tenant_id = :t"
                            ),
                            {"s": str(session_id), "t": tenant},
                        )
                    ).scalar_one_or_none()
                    if beat and await _mark_here(s, tenant, session_id, user):
                        await ring_session(s, session_id)
                    presence = await presence_of(s, tenant, shoot_id, session_id, user)
                    now_db = (await s.execute(text("SELECT now()"))).scalar_one()
                    await s.commit()
                now = datetime.now(UTC)
                for r in rows:
                    rid = str(r["id"])
                    if rid in sent_set:
                        continue
                    if len(sent) == sent.maxlen:
                        sent_set.discard(sent[0])
                    sent.append(rid)
                    sent_set.add(rid)
                    since = max(since, r["created_at"])
                    yield _sse("message", message_out(r, user_id=user, locale=locale, now=now), rid)
                for d in done:
                    did = str(d["id"])
                    if transcripts.get(did) == d["transcript_status"]:
                        continue
                    transcripts[did] = d["transcript_status"]
                    yield _sse("transcript", transcript_out(d))
                transcripts_since = max(transcripts_since, now_db - timedelta(seconds=1))
                dumped = [p.model_dump() for p in presence]
                if dumped != last_presence:
                    last_presence = dumped
                    yield _sse(
                        "presence", {"presence": [p.model_dump(mode="json") for p in presence]}
                    )
                if ended is not None:
                    yield _sse("ended", {"session_id": str(session_id)})
                    return
                if beat:
                    yield ": ping\n\n"
                    next_beat = time.monotonic() + channel.HEARTBEAT_S
                left = started + channel.WINDOW_S - time.monotonic()
                if left <= 0:
                    return
                wait = min(left, max(0.0, next_beat - time.monotonic()))
                rang = False
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(bell.wait(), timeout=wait)
                    rang = True
                bell.clear()
                # The window is over and nothing rang: close without a last read. What
                # lands now is read by the next window from `Last-Event-ID`, so closing
                # loses nothing — and a delivery inside a window is the BELL's, which is
                # what the tests can then prove.
                if not rang and time.monotonic() >= started + channel.WINDOW_S:
                    return
        finally:
            hub.unsubscribe(str(session_id), bell)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # No buffering anywhere on the way (nginx, Envoy in some modes), never a
        # cached copy of somebody's channel, and `no-transform` so the load
        # balancer's dynamic compression (Cloud CDN in pro) leaves the stream alone.
        headers={"Cache-Control": "no-cache, no-store, no-transform", "X-Accel-Buffering": "no"},
    )
