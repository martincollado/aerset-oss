# SPDX-License-Identifier: AGPL-3.0-or-later
"""The regulatory assistant.

"¿Qué necesito para este vuelo?" — grounds an answer in the shoot's
deterministic context (what the engine decided) plus the retrieved corpus, and
returns it with the sources it cited. The engine's verdict is authoritative; the
agent explains and cites on top of it and never overrides it.

## Who can (issue #186 audit)

**Any member**: asking the assistant is the day's work, and what bounds the
spend is the plan's quota (`enforce_agent_query`), not the role.

**And what stopped being inert with #60 is closed by #197, with a migration and
not with a role.** `agent_sessions` had no author column, so its only frontier
was `tenant_id` and any member listed, read and DELETED their colleagues'
conversations. `RequireAdmin` would only have changed who looks, which was not
the question: what was missing was the **third class of data** this repository
already knows —the AUTHOR's, `app.user_id` and `app_current_user()`, like the
spots, the community profile, the catalogue proposals and the support tickets—.
Migration **0076** brings it.

## Private by default, shareable by hand

A conversation belongs to WHOEVER had it (`created_by`), and its author can
share it with the studio (`shared_at`). Three rules to have in view when reading
any query in this file:

· **What is READ is one's own and what is shared; what is WRITTEN is only one's
  own.** Sharing grants reading, it does not hand over the pen: a colleague does
  not continue, does not rename and does not delete somebody else's thread. The
  measured exception is the THUMB, which whoever reads a shared thread can
  indeed press — it says whether OUR answer helped and `feedback_user_id` leaves
  it written down who.
· **The frontier is set by the DATABASE.** 0076's policies are four per table,
  and `agent_messages` inherits them from its session through 0061's composite
  key. The queries here repeat the condition just as they repeat `tenant_id`:
  the policy is the backstop, not the excuse.
· **With no `app.user_id` in the context there is nothing to be done**, and it
  fails silently: the `INSERT` is rejected by the policy and the `SELECT`
  returns zero. That is why every route in this file calls
  `community/context.py::set_user_context`, just like `spots.py` and
  `support.py`. Tenancy only sets `app.tenant_id`.

**The platform panel still cannot see a conversation, and that is 0061's
decision finally written down.** `app_platform_agent_feedback()` returns VOTED
turns and nothing else, and `agent_sessions` has no platform policy, so there is
no way to list threads nor to reach one nobody voted on. With the conversations
now private that argument gets stronger.

"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace as _replace
from datetime import UTC, datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api import ai_keys, reservations
from aerset_api.agent.chat import SHARED_ONLY, SURFACE, get_chat_engine, serialise_calls
from aerset_api.agent.context import build_shoot_context
from aerset_api.agent.generation import choose_backend, get_generator
from aerset_api.agent.retrieval import corpus_is_loaded, retrieve
from aerset_api.agent.tools import ToolContext
from aerset_api.agent.tracing import Tracing, root_run, send_feedback
from aerset_api.agent_link import (
    AgentUnreachable,
    relay_turn,
    turn_body,
    turn_of,
    unreachable_sentence,
)
from aerset_api.ai_route import AiGatewayDown, current_gateway_route
from aerset_api.auth import CurrentPrincipal, mint_studio_turn
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.model_for_request import ChosenModel, served_model_for
from aerset_api.refusals import (
    AiKeyRefused,
    AiKeyUnavailable,
    AssistantForbidden,
    InvalidAssistantRequest,
)
from aerset_api.tenancy import (
    AGENT_EMPTY_TURN,
    AGENT_QUERY,
    AGENT_QUERY_BYOK,
    AGENT_QUERY_TRIAL,
    AGENT_TRIAL_QUOTA,
    GEOCODE_LOOKUP,
    geocodings_left,
    record_embedding_spend,
    record_metered,
    record_usage,
    reserve_agent_query,
)
from aerset_domain.costs import METERED_PRICES
from aerset_domain.errors import (
    ModelWithdrawn,
    NotFoundError,
)
from aerset_domain.messages import refusal
from aerset_domain.model_eligibility import PROVIDER_GEMINI, provider_of
from aerset_domain.observability import current_request_id

router = APIRouter(prefix="/agent", tags=["agent"])
log = structlog.get_logger()

DEFAULT_QUESTION = "¿Qué necesito para este vuelo y cómo lo tramito?"

#: What can be READ: one's own and what its author shared with the studio.
#: Written once and pasted into the queries that need it, because it is the same
#: sentence as 0076's policy and two different copies of a frontier drift apart
#: without raising any error at all.
VISIBLE = "(s.created_by = :u OR s.shared_at IS NOT NULL)"

#: What can be WRITTEN: only one's own.
MINE = "s.created_by = :u"


def _messages_of_a_visible_session(extra: str = "") -> str:
    """The `WHERE` of a query over `agent_messages`, with the three frontiers.

    Tenant, session and author. Repeating here what the policy already says is
    the discipline of the whole repository — and here it matters more than
    usual, because what lies on the other side of forgetting is not a 500 but
    somebody else's transcript read without anyone noticing.
    """
    return (
        "m.session_id = :s AND m.tenant_id = :t"
        " AND EXISTS (SELECT 1 FROM agent_sessions s"
        "              WHERE s.id = m.session_id AND s.tenant_id = m.tenant_id"
        f"                AND {VISIBLE})" + extra
    )


class Citation(BaseModel):
    n: int
    source: str
    title: str
    url: str | None
    doc_type: str | None
    vintage: str | None


class BriefingRequest(BaseModel):
    question: str | None = None


class BriefingResponse(BaseModel):
    answer: str
    backend: str
    citations: list[Citation]
    context: dict
    # The licence/attribution and the standing disclaimer travel with the answer.
    disclaimer: str = (
        "Esto no es asesoramiento legal. El operador es responsable de verificar "
        "la normativa vigente ante AESA, ENAIRE y el organismo que corresponda."
    )


def _tracing(settings, principal) -> Tracing:
    """The identity that travels with every trace.

    It is built here and not at startup because half of what makes a trace
    useful —who asked and from which organization— only exists when there is a
    request.

    **The id AND the email travel**, decided on 2026-08-07 (ADR-017, amended).
    This comment said the opposite —«the ID travels, not the email»— while the
    line below was sending `email=principal.email`: the decision changed and the
    prose stayed. The id is what joins back to our own tables; the email is what
    makes a trace readable without a lookup first, and it is also the line where
    LangSmith stops processing content and starts processing personal data. See
    `agent/tracing.py`.
    """
    return Tracing(
        enabled=settings.langsmith_tracing,
        api_key=settings.langsmith_api_key,
        environment=settings.environment,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        email=principal.email,
        role=str(principal.role),
    )


@router.post("/shoot/{shoot_id}/briefing", response_model=BriefingResponse)
async def shoot_briefing(
    shoot_id: uuid.UUID,
    body: BriefingRequest,
    session: DbSession,
    principal: CurrentPrincipal,
) -> BriefingResponse:
    # The agent is a paid, metered capability (pro and up): each request is a real
    # Gemini call. Gate + monthly cap are checked BEFORE spending the call; the
    # usage is recorded AFTER it succeeds, so a failed generation is not billed.
    plan, reservation = await reserve_agent_query(
        session,
        principal.tenant_id,
        datetime.now(tz=UTC),
        locale=principal.locale,
        user_id=principal.user_id,
    )
    try:
        return await _briefing(session, principal, shoot_id, body, plan, reservation)
    except Exception:
        await reservations.refund(session, reservation)
        raise
    except BaseException:
        await reservations.abandon(session, reservation, kind=AGENT_QUERY)
        raise


async def _briefing(session, principal, shoot_id, body, plan, reservation) -> BriefingResponse:
    settings = get_settings()
    question = (body.question or DEFAULT_QUESTION).strip()
    # Which model answers THIS plan (issue #99). Resolved once and used twice
    # —to call and to price—, which is what stops the recorded spend from being
    # another model's.
    model = await served_model_for(session, SURFACE, plan)

    context_text, summary = await build_shoot_context(session, principal.tenant_id, shoot_id)

    chunks = await retrieve(
        session,
        question,
        # The embedding is recorded inside `retrieve`, with its own `kind` and
        # its own tariff: it is paid up here, before any answer exists.
        tenant_id=principal.tenant_id,
        # The API keeps the authority over the row and hands it in: since wave
        # 89 lane C `retrieve()` lives in `aerset_domain` and cannot write it.
        on_usage=record_embedding_spend,
        backend=settings.embeddings_backend,
        embeddings_url=settings.embeddings_url,
        api_key=settings.gemini_api_key,
    )

    # With no corpus the model is NOT called, however configured the backend is:
    # it invented regulation. The why is in `choose_backend`, with the measure.
    generator = get_generator(
        choose_backend(settings.generation_backend, corpus_loaded=await corpus_is_loaded(session)),
        gemini_api_key=settings.gemini_api_key,
        **_in_process_gemini(model),
        show_citations=settings.show_citations,
        tracing=_tracing(settings, principal),
    )
    answer = await generator.generate(context=context_text, sources=chunks, question=question)

    # Only now, past the call that actually cost money, does it count against the
    # month. Tied to the shoot for support and analytics, and priced from the
    # real token counts — a briefing is the same Gemini call the chat makes and
    # was the last paid path still recording only that it happened.
    await record_usage(
        session,
        principal.tenant_id,
        AGENT_QUERY,
        ref_id=shoot_id,
        # The model that was ACTUALLY called, which is why it is read from the
        # generator and not from the variable: since #230 a live retirement
        # falls back to the plan's reserve, so `model.served` is what was ASKED
        # FOR and `last_model` what ANSWERED. The tariff frozen on the row comes
        # from here, and freezing the dead model's would price the substitute's
        # tokens at somebody else's rate.
        model=generator.last_model if generator.name == "gemini" else None,
        usage=getattr(generator, "last_usage", None) if generator.name == "gemini" else None,
    )
    await reservations.settle(session, reservation)

    # The citations are suppressed HERE, in the API, and not by hiding them in
    # the web.
    #
    # The web is not the only possible client and it is not where the decision
    # lives: if the endpoint returns them, they are returned — in the JSON, in
    # the developer tools and in anything that calls the API. Hiding in the
    # template what the server keeps sending is the kind of "off" that only
    # looks like it.
    return BriefingResponse(
        answer=answer,
        backend=generator.name,
        citations=(
            [
                Citation(
                    n=i,
                    source=c.source,
                    title=c.title,
                    url=c.url,
                    doc_type=c.doc_type,
                    vintage=c.vintage,
                )
                for i, c in enumerate(chunks, start=1)
            ]
            if settings.show_citations
            else []
        ),
        context=summary,
    )


# --- Conversational chat ------------------------------------------------------
# The briefing above answers one question about one shoot. This is the AI-first
# surface: an open conversation that reaches the whole platform through tools.
#
# The tenant is bound into the ToolContext from the authenticated principal and
# is NOT a parameter of anything the model can call. See `agent/tools.py`.


class ChatRequest(BaseModel):
    message: str
    #: Continues an existing conversation. A session belonging to another tenant
    #: simply is not found — RLS makes the lookup return nothing rather than
    #: needing a check we could forget.
    session_id: uuid.UUID | None = None


class ChatToolCall(BaseModel):
    name: str
    arguments: dict
    #: True when the tool only read shared platform knowledge. Surfaced so the
    #: UI can show which answers touched private data and which did not.
    shared: bool


class ChatAsk(BaseModel):
    """The question the assistant put to the reader, with its options (wave 92).

    The streaming route carries it as the `ask` event; this is the same thing on
    the one-shot route, so a client of `/chat` is not handed a question with the
    chips stripped off. `options` is `[{value, label}]` exactly as the event
    writes it — see `aerset_domain.agent_events.AskEvent`.
    """

    question: str
    options: list[dict[str, str]]
    free_text: bool = False


class ChatResponse(BaseModel):
    session_id: uuid.UUID
    #: The answer's row. It is what gets scored (issue #103): without it the
    #: thumb would have nothing to hold on to, and deducing it from "the last
    #: message of the conversation" would fail the moment two tabs talked at
    #: once.
    message_id: uuid.UUID
    answer: str
    backend: str
    calls: list[ChatToolCall]
    #: The round cap was reached, so the answer may be partial. Said out loud
    #: rather than presenting a truncated exchange as a complete one.
    truncated: bool = False
    #: The question the turn ended on, if it ended on one (wave 92). Optional and
    #: additive: a client that has never heard of it reads the answer, which
    #: restates the question, exactly as before.
    ask: ChatAsk | None = None
    disclaimer: str = (
        "Esto no es asesoramiento legal. El operador es responsable de verificar "
        "la normativa vigente ante AESA, ENAIRE y el organismo que corresponda."
    )


#: Turns of history replayed into a new question. Enough for a conversation to
#: hold a thread, bounded so an old session cannot grow the prompt without limit.
HISTORY_TURNS = 12


def _in_process_gemini(model: ChosenModel) -> dict[str, Any]:
    """The two model kwargs of the IN-PROCESS engines, which are Gemini-only.

    `GeminiChatEngine` and the briefing generator call `google-genai` directly:
    they have no provider seam, and with `AGENT_URL` empty — a laptop, `pytest`,
    the bench — a plan pointed at an OpenAI model (#272) would hand Gemini an
    OpenAI name, get a 404 and `call_or_fall_back` would report a RETIREMENT
    that never happened. So the reserve serves and the line says why. stg and
    pro set `AGENT_URL`, so the chat never reaches this there; the briefing
    still runs in process everywhere and is the case this exists for.
    """
    served = model.served
    gemini_fallback = _gemini_rung_of(model)
    if provider_of(served) != PROVIDER_GEMINI:
        log.error(
            "modelo_de_otro_proveedor_sin_agente",
            requested=served,
            model=gemini_fallback or served,
            hint="el motor en proceso es Gemini; sirve la reserva (AGENT_URL para OpenAI)",
        )
        served = gemini_fallback or served
    return {"gemini_model": served, "gemini_fallback_model": gemini_fallback}


def _gemini_rung_of(model: ChosenModel) -> str | None:
    """The second rung an IN-PROCESS engine can actually climb to.

    Since form 4 (#272) `model.fallback` behind a Gemini model is
    `gpt-5.6-terra`, which `GeminiChatEngine` cannot call — handed to it, a
    retirement would retry Gemini with an OpenAI name and read a second 404 as
    «both rungs gone». The cross-provider rung is the agent's, and the agent is
    what stg and pro serve; in process the rung is the one the product had
    before form 4, the plan's own Gemini default, which `ChosenModel` carries
    for exactly this. Nothing when it is the served model itself (a second call
    to the same name learns the same thing) or when there is none to carry.
    """
    if provider_of(model.fallback) == PROVIDER_GEMINI:
        return model.fallback
    own = model.code_default
    if own and own != model.served and provider_of(own) == PROVIDER_GEMINI:
        return own
    return None


async def _prepare_turn(
    session, principal, body: ChatRequest
) -> tuple[str, uuid.UUID, list[dict], ChosenModel, reservations.Reservation]:
    """Validate, gate, resolve-or-open the session and load history — the part
    of a chat turn that is identical whether the answer streams or not.

    **The model comes out of here and not out of each route** (issue #99). It is
    the same thing `_prepare_turn` and `_persist_turn` already did with the gate
    and with the billing: the two routes share the place where it is decided, so
    they cannot drift apart on which model answers nor on which one they price
    it with.

    **And it is the place where the AUTHOR is bound** (issue #197):
    `set_user_context` goes here, before the first `INSERT`, because without it
    0076's policy rejects the row and the history comes out empty.
    """
    await set_user_context(session, principal.user_id)

    question = (body.message or "").strip()
    if not question:
        raise InvalidAssistantRequest(
            refusal("assistant.question_required", principal.locale),
            code="assistant.question_required",
        )

    # The studio's own key is resolved BEFORE the unit is reserved: a turn the provider is
    # paid for directly is not a unit of the plan's monthly cap (#612, D7) and takes the
    # lease for simultaneous turns instead. A key that cannot pay is refused here.
    route = await _own_key_route(session, principal)
    plan, reservation = await reserve_agent_query(
        session,
        principal.tenant_id,
        datetime.now(tz=UTC),
        locale=principal.locale,
        user_id=principal.user_id,
        own_key=route is not None,
        trial_ok=True,
    )
    try:
        model = await served_model_for(session, SURFACE, plan)
        model = _use_own_key(session, model, route)
        opened = await _open_turn(session, principal, body, question, model)
    except BaseException:
        # Nothing has called the model yet: the unit goes back.
        await reservations.refund(session, reservation)
        raise
    return (*opened, reservation)


async def _open_turn(
    session, principal, body: ChatRequest, question: str, model: ChosenModel
) -> tuple[str, uuid.UUID, list[dict], ChosenModel]:
    """Resume-or-open the thread and load its history (no money spent yet)."""
    # Resume or open. The tenant filter is explicit on top of RLS, as everywhere.
    session_id = body.session_id
    if session_id is not None:
        # **The AUTHOR is read instead of asking whether it exists**, and that
        # is the difference that avoids a 500. Under 0076's read policy a thread
        # SHARED by a colleague is found perfectly well; writing into it would
        # then be rejected by `agent_messages_alta`, i.e. a database error in
        # the middle of a turn already billed. It is decided beforehand.
        author = (
            await session.execute(
                text(
                    "SELECT s.created_by FROM agent_sessions s "
                    "WHERE s.id = :id AND s.tenant_id = :t "
                    f"AND {VISIBLE}"
                ),
                {"id": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
            )
        ).scalar_one_or_none()
        if author is None:
            raise InvalidAssistantRequest(
                refusal("assistant.no_such_conversation", principal.locale),
                code="assistant.no_such_conversation",
            )
        if author != principal.user_id:
            # There is NO oracle to protect here —whoever asks is already seeing
            # the thread in their list— so saying «it does not exist» would be
            # lying to their face about something they have in front of them.
            # What is happening is said, and what the way out is.
            raise AssistantForbidden(
                refusal("assistant.not_your_conversation_ask", principal.locale),
                code="assistant.not_your_conversation_ask",
            )
    else:
        session_id = (
            await session.execute(
                text(
                    "INSERT INTO agent_sessions (tenant_id, created_by, title) "
                    "VALUES (:t, :u, :title) RETURNING id"
                ),
                # The first question IS the title. Asking someone to name a
                # conversation before having it is a click for nothing.
                #
                # `created_by` comes from the principal and NEVER from the body:
                # it is the same thing `spots_alta` does, and the policy checks
                # it again against `app_current_user()` in case this line ever
                # changes.
                {"t": principal.tenant_id, "u": principal.user_id, "title": question[:200]},
            )
        ).scalar_one()

    # ORDERING BY `created_at` ALONE RETURNS THE TURN BACKWARDS, and that is what
    # made the model REPEAT its last answer (issue #76).
    #
    # `agent_messages.created_at` is `DEFAULT now()`, and `now()` is the
    # TRANSACTION's time: the two rows of a turn —the question and the answer—
    # are written in the same one and come out with EXACTLY the same timestamp.
    # Measured: four rows, two turns, two pairs tied to the microsecond. Nobody
    # breaks a tie, so the order was decided by the plan: with `Seq Scan + Sort`
    # the question came out before the answer and, on reversing the list, each
    # turn reached the model as «answer, question». The last turn of the history
    # ended up being an unanswered user question, so the model answered it again
    # —copying its previous answer— before attending to the new one. Reproduced
    # with the real model.
    #
    # `id` is `uuidv7()`, i.e. monotonic and generated per ROW (not per
    # transaction): it breaks the tie by real insertion order, also fixes the
    # conversations ALREADY in the database and needs no migration.
    history_rows = (
        (
            await session.execute(
                text(
                    "SELECT role, content FROM agent_messages "
                    "WHERE session_id = :s AND tenant_id = :t "
                    "ORDER BY created_at DESC, id DESC LIMIT :limit"
                ),
                {"s": str(session_id), "t": principal.tenant_id, "limit": HISTORY_TURNS},
            )
        )
        .mappings()
        .all()
    )
    history = [dict(r) for r in reversed(history_rows)]
    return question, session_id, history, model


async def _persist_turn(
    session, principal, session_id, question: str, turn, trace_run_id=None, reservation=None
) -> uuid.UUID:
    """Store both sides of the exchange and bill the real tokens — shared by the
    plain and the streaming endpoints so they cannot drift on accounting.

    Returns the id of the ANSWER's row, which is what a thumb is pressed on.
    `trace_run_id` is the LangSmith run of this turn, or `None` when it was not
    traced; it rides on the same row so a vote knows where to travel without a
    second lookup.
    """
    shared_only = bool(turn.calls) and all(c.name in SHARED_ONLY for c in turn.calls)
    await session.execute(
        text(
            "INSERT INTO agent_messages (tenant_id, session_id, role, content) "
            "VALUES (:t, :s, 'user', :c)"
        ),
        {"t": principal.tenant_id, "s": str(session_id), "c": question},
    )
    message_id = (
        await session.execute(
            text(
                "INSERT INTO agent_messages "
                "(tenant_id, session_id, role, content, tool_calls, used_shared_only, "
                " trace_run_id) "
                "VALUES (:t, :s, 'model', :c, :calls, :shared, :run) RETURNING id"
            ),
            {
                "t": principal.tenant_id,
                "s": str(session_id),
                "c": turn.answer,
                "calls": serialise_calls(turn.calls),
                "shared": shared_only,
                "run": str(trace_run_id) if trace_run_id else None,
            },
        )
    ).scalar_one()
    await session.execute(
        text(
            "UPDATE agent_sessions AS s SET updated_at = now() "
            f"WHERE s.id = :s AND s.tenant_id = :t AND {MINE}"
        ),
        {"s": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
    )
    # Real token counts from the call that just happened, priced here. Recorded
    # AFTER the model succeeded, so a failed generation is not billed.
    #
    # **The `kind` is decided by `turn.empty`, and that is what makes an empty
    # turn priced the same and free of quota.** Both halves are one line because
    # they are one decision: the money is already spent — the model and the
    # tokens are passed exactly as they are for any other turn, so the tariff is
    # frozen on the row the same way — and `monthly_usage` filters on
    # `AGENT_QUERY`, so writing another `kind` is what takes it out of the
    # counter without any query learning an exception. See
    # `tenancy.AGENT_EMPTY_TURN`.
    await record_usage(
        session,
        principal.tenant_id,
        AGENT_EMPTY_TURN if turn.empty else _turn_kind(session, reservation),
        model=turn.model or None,
        usage=turn.usage if turn.model else None,
        # Tokens are recorded either way; on the studio's own key the cost for US is zero.
        payer="byok" if session.info.get("byok_route") else None,
    )
    # The reservation becomes the row above, in THIS transaction (#543).
    await reservations.settle(session, reservation)
    return message_id


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ChatResponse:
    """One turn of conversation.

    Metered like the briefing: the plan gate and the monthly cap are checked
    BEFORE the model call, and the usage is recorded only after it succeeds, so
    a failed generation is not billed to the tenant.
    """
    return await run_chat_turn(body, session, principal)


def _call_frame(event: dict[str, Any]) -> dict[str, Any]:
    """One `call` frame, normalised to `agent_events.CallEvent`'s five fields.

    The cable's frame already carries them; the in-process engine's has no
    `shared` (only this side knows `SHARED_ONLY`) — the same completion the chat's
    streaming route writes by hand. A frame from an agent older than wave 93 (no
    `id`, no `state`) is a call that already FINISHED, which is how
    `activity-core.ts::applyCall` reads it too.
    """
    name = str(event.get("name") or "")
    return {
        "name": name,
        "shared": bool(event.get("shared", name in SHARED_ONLY)),
        "id": str(event.get("id") or ""),
        "state": str(event.get("state") or "done"),
        "ms": int(event.get("ms") or 0),
    }


async def run_chat_turn(
    body: ChatRequest,
    session,
    principal,
    *,
    mode: Literal["chat", "voice"] = "chat",
    on_call: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> ChatResponse:
    """The body of `/chat`, callable with a MODE the public body cannot set.

    `mode="voice"` is «Preguntar» in «Rodando» (#341, `routes/live_voice.py`): the
    same turn, quota and billing, and the agent answers under its spoken prompt —
    plain prose meant to be heard — instead of the panel's Markdown. It is a
    keyword here and NOT a field of `ChatRequest`, because the chat panel has no
    business asking for it. The in-process engine (an empty `AGENT_URL`: laptops,
    pytest, the bench) has no voice prompt; the caller's own instruction in the
    message and its plain-text defence are what cover it there.

    `on_call` is how the STREAMED «Preguntar» (`live_voice.py::ask_stream`) shows
    the turn's progress: every `call` frame of the vocabulary (`agent_events.
    CallEvent`) is handed to it the moment it happens, field by field, and the turn
    itself — gate, persistence, billing — is this function's and nobody else's, so
    the streamed answer and the JSON one cannot drift. Without it nothing changes:
    the cable's `call` frames are skipped and the in-process engine runs `run`.
    """
    prepared = await _prepare_turn(session, principal, body)
    reservation = prepared[4]
    try:
        return await _run_prepared_turn(prepared, session, principal, mode=mode, on_call=on_call)
    except Exception:
        # Not streamed: nothing reached the reader, so the unit goes back (#543).
        await reservations.refund(session, reservation)
        raise
    except BaseException:
        # Cancelled mid-turn: the model may have spent. It stays counted.
        await reservations.abandon(session, reservation, kind=_turn_kind(session, reservation))
        raise


def _turn_kind(session, reservation=None) -> str:
    """The `kind` a turn is recorded under: the plan's, the studio's own key's (not counted),
    or the one-time trial's (not counted either). The RESERVATION says which bucket it took,
    so every place that ends a turn (persist, abandon) reads the same answer."""
    if session.info.get("byok_route"):
        return AGENT_QUERY_BYOK
    if reservation is not None and reservation.quota == AGENT_TRIAL_QUOTA:
        return AGENT_QUERY_TRIAL
    return AGENT_QUERY


async def _own_key_route(session, principal) -> Any:
    """The studio's OWN provider key for this turn (#612, D5/D6), when it has one.

    Then the turn is paid by the provider directly: the model is the banked model of that key
    (never the plan's choice, which may be a model the key cannot pay), the second rung exists
    only when the studio gave BOTH keys, and the route is stashed on the session so the relay
    sends it and the usage row says who paid. No key at all is the platform's turn as before;
    a key that cannot pay is refused here, BEFORE anything streams, never served with ours."""
    try:
        route = await ai_keys.byok_route(
            session, tenant_id=principal.tenant_id, settings=get_settings()
        )
        if route is not None and not get_settings().agent_url:
            # The in-process engine (an empty `AGENT_URL`: a laptop, pytest) has no provider
            # seam and would spend OUR key on a turn reserved as the studio's own: no cap, no
            # cost row. stg and pro always set `AGENT_URL`; anywhere else, fail closed through
            # the same refusal as a key that cannot be opened.
            log.error("byok_without_agent", tenant_id=principal.tenant_id)
            raise ai_keys.KeyUnusable("unopenable")
    except ai_keys.KeyUnusable as exc:
        log.info("byok_key_unusable", tenant_id=principal.tenant_id, reason=exc.reason)
        if exc.reason == "invalid":
            raise AiKeyRefused(
                refusal("ai_key.turn_rejected", principal.locale),
                code="ai_key.turn_rejected",
            ) from None
        raise AiKeyUnavailable(
            refusal("ai_key.turn_unavailable", principal.locale), code="ai_key.turn_unavailable"
        ) from None
    if route is None:
        session.info.pop("byok_route", None)
    else:
        session.info["byok_route"] = route
    return route


def _use_own_key(session, model: ChosenModel, route) -> ChosenModel:
    """The turn's model once the key is known: the key's banked model, or the plan's own."""
    if route is None:
        return model
    return _replace(model, served=route.model, fallback=route.fallback_model)


async def _run_prepared_turn(
    prepared,
    session,
    principal,
    *,
    mode: Literal["chat", "voice"],
    on_call: Callable[[dict[str, Any]], Awaitable[None]] | None,
) -> ChatResponse:
    question, session_id, history, model, reservation = prepared
    settings = get_settings()

    if settings.agent_url:
        # **The cable, consumed whole (wave 90).** There is no second endpoint
        # over there and there must not be: a `/internal/chat` that answered in
        # one shot would be a second copy of the loop's exit — two places
        # deciding what an empty turn is, what a retirement is and what gets
        # reported as spent. This waits for the same stream the browser gets and
        # keeps the last word of it.
        turn = None
        asked: ChatAsk | None = None
        own_key = session.info.get("byok_route")
        async for event in relay_turn(
            settings.agent_url,
            gateway=None if own_key else await current_gateway_route(principal.tenant_id),
            byok=own_key,
            body=turn_body(
                principal=principal,
                model=model,
                question=question,
                history=history,
                session_id=str(session_id),
                request_id=current_request_id(),
                show_citations=settings.show_citations,
                turn_token=mint_studio_turn(
                    settings.agent_turn_secret, principal, session_id=str(session_id)
                ),
                mode=mode,
                geocodes_left=await geocodings_left(
                    session, principal.tenant_id, datetime.now(tz=UTC)
                ),
            ),
        ):
            if event.get("type") == "turn":
                turn = turn_of(event)
            elif event.get("type") == "call":
                if on_call is not None:
                    await on_call(_call_frame(event))
            elif event.get("type") == "ask":
                # Kept for the response body: on this route there is no stream to
                # ride, so the question travels beside the answer.
                asked = ChatAsk(
                    question=str(event.get("question") or ""),
                    options=[
                        {"value": str(o.get("value", "")), "label": str(o.get("label", ""))}
                        for o in (event.get("options") or [])
                        if isinstance(o, dict)
                    ],
                    free_text=bool(event.get("free_text", False)),
                )
            elif event.get("type") == "error":
                # There is no half-open response to protect here, so the failure
                # can still be an HTTP error — which is what a non-streaming
                # caller can actually act on. Nothing is persisted and nothing is
                # billed.
                raise AgentUnreachable(str(event.get("message") or "agent error"), principal.locale)
        if turn is None:
            raise AgentUnreachable("agent stream ended without a turn", principal.locale)
        run_id = turn.trace_id or None
        # Billed here because the agent's role cannot write the row (0129). See
        # the streaming route for the whole argument.
        for spend in turn.embedding:
            await record_embedding_spend(session, principal.tenant_id, spend)
        # And the geocoding the same way: one row per PAID call, none for a
        # cached one — nothing was bought. See the streaming route.
        for call in turn.geocoding:
            if not call["cached"]:
                await record_metered(
                    session,
                    principal.tenant_id,
                    GEOCODE_LOOKUP,
                    price=METERED_PRICES["google_geocoding"],
                )
    else:
        # The in-process engine (an empty `AGENT_URL`) asks nothing: `ask_user`
        # is a tool of `apps/agent`.
        asked = None
        ctx = ToolContext(
            session=session,
            tenant_id=principal.tenant_id,
            embeddings_backend=settings.embeddings_backend,
            embeddings_url=settings.embeddings_url,
            embeddings_api_key=settings.gemini_api_key,
            # **Cambio mínimo de #249**: el idioma de quien pregunta baja a las
            # herramientas porque `flight_lookup` devuelve NOTAS que el modelo lee como
            # datos y repite en su respuesta (`agent/flight.py`). Sin esta línea, quien
            # eligió inglés en `/studio/cuenta` recibiría una respuesta con una frase
            # castellana incrustada, que es media traducción — y media traducción no
            # falla en ninguna parte. Es lectura de la preferencia, nunca escritura: el
            # único escritor de esa columna sigue siendo Node (migración 0096).
            locale=principal.locale,
            # One single switch decides all three things: whether the passages come
            # out numbered, whether the prompt allows citing with [n] and whether
            # the list travels to the client. Separating them is how one ends up
            # with a text full of brackets that point nowhere.
            show_citations=settings.show_citations,
        )
        engine = get_chat_engine(
            settings.generation_backend,
            gemini_api_key=settings.gemini_api_key,
            **_in_process_gemini(model),
            show_citations=settings.show_citations,
            tracing=_tracing(settings, principal),
            locale=principal.locale,
        )
        # One single root run per turn, so the three or four model calls hang off
        # something a thumb can be attached to. With tracing off it returns `None`
        # and everything else carries on the same.
        with root_run(
            _tracing(settings, principal),
            surface="chat",
            model=model.served,
            question=question,
        ) as run_id:
            if on_call is None:
                turn = await engine.run(ctx, question, history)
            else:
                # The SAME loop, streamed, so the progress is the engine's own —
                # the stub emits both frames of each call exactly so a progress
                # list is exercisable with no key (see `StubChatEngine.run_stream`).
                turn = None
                async for event in engine.run_stream(ctx, question, history):
                    if event.get("type") == "turn":
                        turn = event["turn"]
                    elif event.get("type") == "call":
                        await on_call(_call_frame(event))
                if turn is None:
                    raise RuntimeError("engine stream ended without a turn")
    message_id = await _persist_turn(
        session, principal, session_id, question, turn, trace_run_id=run_id, reservation=reservation
    )

    # `calls` is what the chat shows as backing — «Consultado: list_shoots,
    # search_regulation» — so it follows the same switch as the briefing's
    # citations. It is still STORED whole in agent_messages: turning it off is a
    # presentation decision, and losing the trace of what the model consulted
    # would leave no way to audit an odd answer.
    return ChatResponse(
        session_id=session_id,
        message_id=message_id,
        answer=turn.answer,
        backend=turn.backend,
        calls=(
            [
                ChatToolCall(name=c.name, arguments=c.arguments, shared=c.name in SHARED_ONLY)
                for c in turn.calls
            ]
            if settings.show_citations
            else []
        ),
        truncated=turn.truncated,
        ask=asked,
    )


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    session: DbSession,
    principal: CurrentPrincipal,
) -> StreamingResponse:
    """One turn, streamed as Server-Sent Events.

    Same gate, same persistence, same billing as `/chat` — the shared
    `_prepare_turn`/`_persist_turn` are what keeps the two from drifting. The
    quota check runs BEFORE the stream opens, so a blocked tenant gets a plain
    402 JSON the client can render, not a broken stream.

    Event shapes (each as `data: <json>\n\n`):
      {"type": "session", "session_id"}       first, so the client can pin the thread
      {"type": "call", "name", "shared"}      a tool ran (only when citations are shown)
      {"type": "delta", "text"}               a chunk of the answer, in real time
      {"type": "done", ...}                   the full ChatResponse payload
      {"type": "error", "message"}            something broke mid-stream

    Errors after the stream opened cannot become HTTP errors any more — the 200
    is already on the wire — so they travel as an `error` event and the turn is
    NOT persisted nor billed: a half-answer nobody saw charged to the tenant
    would be worse than the failure itself.
    """
    question, session_id, history, model, reservation = await _prepare_turn(
        session, principal, body
    )
    settings = get_settings()

    def sse(payload: dict) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    async def stream():
        yield sse({"type": "session", "session_id": str(session_id)})
        try:
            turn = None
            run_id = None
            # Whether the ANSWER side already said why it could not finish. It is
            # tracked rather than inferred from `turn is None`, because the two
            # need opposite endings: a reported failure has already put its
            # sentence on the wire and must not get a second one, and a stream
            # that ended with neither a turn nor a reason is a bug on our side.
            reported = False

            if settings.agent_url:
                # **THE CABLE (wave 90).** The loop runs in `apps/agent`; what
                # stays here is everything that decides money and identity —
                # `_prepare_turn` above already resolved the principal, checked
                # the gate, opened the thread and loaded the history, and
                # `_persist_turn` below writes the two rows and prices the
                # tokens. See `agent_link` for why this is not a fallback and
                # why it is httpx and not httpx2.
                own_key = session.info.get("byok_route")
                relayed = relay_turn(
                    settings.agent_url,
                    gateway=None if own_key else await current_gateway_route(principal.tenant_id),
                    byok=own_key,
                    body=turn_body(
                        principal=principal,
                        model=model,
                        question=question,
                        history=history,
                        session_id=str(session_id),
                        request_id=current_request_id(),
                        show_citations=settings.show_citations,
                        turn_token=mint_studio_turn(
                            settings.agent_turn_secret, principal, session_id=str(session_id)
                        ),
                        geocodes_left=await geocodings_left(
                            session, principal.tenant_id, datetime.now(tz=UTC)
                        ),
                    ),
                )
                async for event in relayed:
                    kind = event.get("type")
                    if kind == "turn":
                        # Intercepted and NEVER forwarded: it carries the raw
                        # tool results, the token counts and the trace id, which
                        # are this side's business and not the reader's. It is
                        # the one event `PUBLIC_EVENT_TYPES` leaves out.
                        turn = turn_of(event)
                        run_id = turn.trace_id or None
                    elif kind == "error":
                        # The agent already composed the sentence and already
                        # logged why. Forwarded verbatim so the reader is not
                        # told a different story by each hop.
                        reported = True
                        yield sse(event)
                    else:
                        # `session`, `call`, `sources`, `delta` — relayed
                        # untouched. `show_citations` is honoured over there
                        # because it travels in the body, so filtering here
                        # again would be a second place deciding one switch.
                        yield sse(event)
            else:
                # **The in-process engine, and an empty `AGENT_URL` is what
                # selects it.** It is what a laptop, `pytest` and the evaluation
                # bench run, and it is what makes this wave revertible with a
                # ConfigMap key. The tracing is opened HERE on this path and
                # over there on the other one, which is why `run_id` is set in
                # two places and never in both.
                ctx = ToolContext(
                    session=session,
                    tenant_id=principal.tenant_id,
                    embeddings_backend=settings.embeddings_backend,
                    embeddings_url=settings.embeddings_url,
                    embeddings_api_key=settings.gemini_api_key,
                    # **Cambio mínimo de #249**: el idioma de quien pregunta baja a
                    # las herramientas porque `flight_lookup` devuelve NOTAS que el
                    # modelo lee como datos y repite en su respuesta
                    # (`agent/flight.py`). Sin esta línea, quien eligió inglés en
                    # `/studio/cuenta` recibiría una respuesta con una frase
                    # castellana incrustada, que es media traducción — y media
                    # traducción no falla en ninguna parte. Es lectura de la
                    # preferencia, nunca escritura: el único escritor de esa columna
                    # sigue siendo Node (migración 0096).
                    locale=principal.locale,
                    # One single switch decides all three things: whether the
                    # passages come out numbered, whether the prompt allows citing
                    # with [n] and whether the list travels to the client.
                    # Separating them is how one ends up with a text full of
                    # brackets that point nowhere.
                    show_citations=settings.show_citations,
                )
                engine = get_chat_engine(
                    settings.generation_backend,
                    gemini_api_key=settings.gemini_api_key,
                    **_in_process_gemini(model),
                    show_citations=settings.show_citations,
                    tracing=_tracing(settings, principal),
                    locale=principal.locale,
                )
                with root_run(
                    _tracing(settings, principal),
                    surface="chat",
                    model=model.served,
                    question=question,
                ) as opened:
                    run_id = opened
                    async for event in engine.run_stream(ctx, question, history):
                        if event["type"] == "turn":
                            turn = event["turn"]
                        elif event["type"] == "call":
                            if settings.show_citations:
                                # Written out FIELD BY FIELD and never as
                                # `{**event, …}`: `test_agent_sse_vocabulary.py`
                                # reads this file with `ast` to know what can go
                                # on the wire, and a spread is opaque to it — the
                                # guard went red the moment it was tried, which
                                # is the guard working. `shared` is the only
                                # field this side knows and the engine does not.
                                yield sse(
                                    {
                                        "type": "call",
                                        "name": event["name"],
                                        "shared": event["name"] in SHARED_ONLY,
                                        "id": event.get("id", ""),
                                        "state": event.get("state", "done"),
                                        "ms": event.get("ms", 0),
                                    }
                                )
                        else:
                            yield sse(event)

            if reported:
                # Nothing is persisted and nothing is billed: a half answer
                # nobody saw, charged to the tenant, would be worse than the
                # failure itself. The agent itself reported the failure, so the
                # unit goes back (#543).
                await session.rollback()
                await reservations.refund(session, reservation)
                return
            if turn is None:
                raise RuntimeError("engine stream ended without a turn")

            # **The embedding the corpus search bought, billed HERE.**
            #
            # In process, `retrieve()` writes that row itself through
            # `record_embedding_spend` — the sink this API hands it, because
            # `usage_events` and `costs.price_for` are this application's
            # authority. Across the cable the agent CANNOT write it (its role has
            # no `INSERT`, migration 0129), so it reports the spend on the `turn`
            # and the row is written here instead. An empty list is a legitimate
            # state and not «it was free»: a turn the model answered without
            # searching buys no embedding.
            for spend in getattr(turn, "embedding", ()):
                await record_embedding_spend(session, principal.tenant_id, spend)

            # **The geocoding the turn bought, billed HERE too (wave 91).** Same
            # split for the same reason: the agent calls Google in its own pod
            # with its own copy of the key, reports each call on the `turn`, and
            # this side writes the row — priced per CALL by `record_metered`
            # from `METERED_PRICES["google_geocoding"]`, not per token. A call
            # the agent's cache answered arrives with `cached=True` and gets no
            # row: nothing was bought. `getattr` with a default, like the
            # embedding's, because the in-process `ChatTurn` has no geocoder.
            for call in getattr(turn, "geocoding", ()):
                if not call["cached"]:
                    await record_metered(
                        session,
                        principal.tenant_id,
                        GEOCODE_LOOKUP,
                        price=METERED_PRICES["google_geocoding"],
                    )

            message_id = await _persist_turn(
                session,
                principal,
                session_id,
                question,
                turn,
                trace_run_id=run_id,
                reservation=reservation,
            )
            await session.commit()
            yield sse(
                {
                    "type": "done",
                    "session_id": str(session_id),
                    # It arrives with the `done` and not before: until the row
                    # is written, that identifier does not exist and a thumb
                    # against it would be a 404.
                    "message_id": str(message_id),
                    "backend": turn.backend,
                    "truncated": turn.truncated,
                    "calls": (
                        [
                            {
                                "name": c.name,
                                "shared": c.name in SHARED_ONLY,
                            }
                            for c in turn.calls
                        ]
                        if settings.show_citations
                        else []
                    ),
                }
            )
        except AgentUnreachable as exc:
            # The cable, and only before the first frame — once the relay has
            # started yielding, a break just ends the generator and lands on the
            # `turn is None` path above. It is kept apart from the generic
            # `except` by the TREATMENT: this one is ours to fix (a pod that is
            # not there, a contract the two ends disagree on) and it must never
            # be answered by quietly running the other engine. See `agent_link`.
            #
            # The DIAGNOSIS is logged and the SENTENCE is served: a status code
            # and a body tell whoever is on call which of the two ends is wrong,
            # and tell a pilot nothing at all.
            log.error(
                "agent_relay_failed",
                tenant=principal.tenant_id,
                diagnosis=exc.diagnosis,
            )
            await session.rollback()
            await reservations.refund(session, reservation)
            yield sse({"type": "error", "message": unreachable_sentence(principal.locale)})
        except AiGatewayDown:
            # The studio has no key at the gateway (feature off, proxy down): resolved
            # BEFORE the first byte goes anywhere, so nothing was spent and the unit goes
            # back. The generic `except` below would keep it counted, and a 503 on our
            # side would eat the studio's monthly quota (#610 with #543).
            log.error("agent_gateway_unavailable", tenant=principal.tenant_id)
            await session.rollback()
            await reservations.refund(session, reservation)
            yield sse({"type": "error", "message": unreachable_sentence(principal.locale)})
        except ModelWithdrawn as exc:
            # The provider retired the model AND its reserve. It is kept apart
            # from the `except` below by the TREATMENT and not by the mechanism:
            # that one says «try again», and here trying again cannot work until
            # somebody changes the model. The ERROR line with the dead model has
            # already been left by `call_or_fall_back`, so it is not logged
            # again here: two lines for one fact get counted twice.
            await session.rollback()
            await reservations.refund(session, reservation)
            yield sse({"type": "error", "message": str(exc)})
        except Exception:
            log.exception("agent_stream_failed", tenant=principal.tenant_id)
            await session.rollback()
            # Mid-stream and unknown: the model may already have spent, so the
            # unit STAYS counted, unpriced (#543). Only the two failures above —
            # provably before any spend — give it back.
            await reservations.abandon(session, reservation, kind=_turn_kind(session, reservation))
            yield sse({"type": "error", "message": unreachable_sentence(principal.locale)})
        except asyncio.CancelledError, GeneratorExit:
            # The client closed the stream. Whatever the agent is still doing
            # costs money, and closing the connection must not make it free.
            await reservations.abandon(session, reservation, kind=_turn_kind(session, reservation))
            raise

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # Without this, any intermediate proxy with buffering (nginx, Envoy in
        # according modes) turns the streaming into a single delivery at the end.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class SessionSummary(BaseModel):
    id: uuid.UUID
    title: str
    updated_at: datetime
    #: `True` when the conversation belongs to whoever is asking. It is what
    #: decides whether the screen offers to rename, delete and share it, or only
    #: to read it.
    mine: bool = True
    #: Since when it has been shared with the studio, or `None` if it is
    #: private. A date and not a boolean: it also answers «since when?», which
    #: is what makes a thread that suddenly appeared in everybody's list
    #: readable.
    shared_at: datetime | None = None
    #: **Whose it is**, by name. It travels on one's own too, because the list
    #: mixes both and a label that only appears sometimes reads as a bug. `None`
    #: when the account no longer exists — which today cannot happen (0076's
    #: foreign key takes the thread with the account) and is contemplated all
    #: the same, because a `LEFT JOIN` taken for granted is a 500 waiting.
    author: str | None = None


#: The three derived columns that accompany a conversation, written just once:
#: the listing and the rename have to return THE SAME THING, or the screen loses
#: the author label the moment somebody changes a name.
_COLUMNS = (
    "s.id, s.title, s.updated_at, s.shared_at, "
    "(s.created_by = :u) AS mine, u.name AS author "
    'FROM agent_sessions s LEFT JOIN "user" u ON u.id = s.created_by '
)


@router.get("/sessions", response_model=list[SessionSummary])
async def sessions(session: DbSession, principal: CurrentPrincipal) -> list[SessionSummary]:
    """The conversations this person can open: their own and the shared ones.

    The `OR s.shared_at IS NOT NULL` is written here as well as in 0076's
    policy, just like the `tenant_id`. It is not redundancy for its own sake: if
    the policy is ever relaxed, this query still shows what it says it shows.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    f"SELECT {_COLUMNS}"
                    f"WHERE s.tenant_id = :t AND {VISIBLE} "
                    "ORDER BY s.updated_at DESC LIMIT 50"
                ),
                {"t": principal.tenant_id, "u": principal.user_id},
            )
        )
        .mappings()
        .all()
    )
    return [SessionSummary(**dict(r)) for r in rows]


class TranscriptCitation(BaseModel):
    """A corpus source exactly as it was cited, with its number and its link.

    **`doc_type` since wave 70, and it is OPTIONAL for a reason that is about
    stored rows and not about taste.** This model is built by splatting a dict
    read out of `agent_messages.tool_calls` (`transcript()` below), and every
    transcript written before that wave has four keys in it. A required field
    would make `TranscriptCitation(**cita)` raise on those, and the `except`
    around that loop swallows the failure into a warning — so an old
    conversation would silently reopen with NO citations at all, which is the
    quiet half of a breaking change. Optional, it reopens with `null`.

    That is also why nothing backfills: `doc_type` is not a fact about the
    conversation, it is a fact about the document that was cited, and the
    honest answer for a turn that did not record it is «not on record» rather
    than one looked up today against a corpus that has moved since.
    """

    n: int
    title: str | None = None
    source: str | None = None
    url: str | None = None
    #: `A1_A3`, `STS`, `RD_517_2024`… — `corpus_documents.doc_type`, free text
    #: with no `CHECK` (0003) and governed by `apps/worker/corpus/manifest.toml`.
    #: A `str` and never an enum on this wire: the vocabulary is the manifest's
    #: and it grows every time a document is ingested, so a closed union here
    #: would refuse to serialise a citation the corpus can already produce.
    doc_type: str | None = None
    vintage: str | None = None


class TranscriptMessage(BaseModel):
    #: The row, so it can be scored when the conversation is reopened. Without
    #: this the thumb would only exist on the live turn, which is exactly when
    #: it is least known whether the answer helped.
    id: uuid.UUID
    role: str
    content: str
    #: The vote it already has: `True` useful, `False` not useful, `None` not
    #: voted. It is returned so the screen can paint the thumb marked and not
    #: offer to vote on something that was already voted on.
    feedback: bool | None = None
    #: Which tools that turn consulted, already parsed. The audit trail is the
    #: point: reopening a three-month-old answer has to show what it rested on.
    calls: list[ChatToolCall] = []
    #: The corpus sources that turn cited, numbered as in the text. Without
    #: this, reopening a conversation leaves the `[2]` with no destination. It
    #: follows the same switch as `calls`.
    citations: list[TranscriptCitation] = []
    created_at: datetime


@router.get("/sessions/{session_id}/messages", response_model=list[TranscriptMessage])
async def transcript(
    session_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[TranscriptMessage]:
    """One conversation, oldest first, so reopening it restores what was said.

    Filtered by tenant explicitly on top of RLS: a session id from another
    tenant finds nothing rather than needing a check we could forget. **And
    since #197 by the author too**: a transcript that is not yours and that
    nobody shared comes out empty, with 0076's policy behind it saying the same.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    "SELECT m.id, m.role, m.content, m.tool_calls, m.feedback_useful, "
                    "       m.created_at "
                    "FROM agent_messages m "
                    # Same tiebreak as in `_prepare_turn`, and for the same
                    # reason: the two rows of a turn share `created_at` to the
                    # microsecond, so without `id` a reopened conversation can
                    # show the answer BEFORE the question.
                    f"WHERE {_messages_of_a_visible_session()} "
                    "ORDER BY m.created_at, m.id"
                ),
                {"s": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
            )
        )
        .mappings()
        .all()
    )

    # Same switch as on the live turn: if the citations are not shown, they are
    # not returned. Hiding them in the template while the server keeps sending
    # them is the kind of "off" that only looks like it.
    settings = get_settings()

    out: list[TranscriptMessage] = []
    for row in rows:
        calls: list[ChatToolCall] = []
        citations: list[TranscriptCitation] = []
        if row["tool_calls"]:
            try:
                parsed = json.loads(row["tool_calls"])
                calls = [
                    ChatToolCall(
                        name=c["name"],
                        arguments=c.get("arguments", {}),
                        shared=c["name"] in SHARED_ONLY,
                    )
                    for c in parsed
                ]
                vistas: set[int] = set()
                for c in parsed:
                    for cita in c.get("citations") or []:
                        if cita["n"] in vistas:
                            continue
                        vistas.add(cita["n"])
                        citations.append(TranscriptCitation(**cita))
                citations.sort(key=lambda c: c.n)
            except ValueError, KeyError, TypeError:
                # A malformed transcript row must not hide the message itself —
                # the answer is what the operator came back for.
                log.warning("agent_transcript_calls_unreadable", session=str(session_id))
        out.append(
            TranscriptMessage(
                id=row["id"],
                role=row["role"],
                content=row["content"],
                feedback=row["feedback_useful"],
                calls=calls if settings.show_citations else [],
                citations=citations if settings.show_citations else [],
                created_at=row["created_at"],
            )
        )
    return out


# --- Renaming and deleting a conversation (issue #139) ------------------------
#
# The two are the same piece and that is why they go together: a thread with the
# assistant piles up, and until now the only way to get rid of one was to delete
# the whole account.
#
# **The frontier is set by the QUERY, not by the foreign key.** Both filter by
# `id` AND by `tenant_id` on top of running under RLS, which is the discipline
# of the rest of the repository: the policy is the backstop, not the excuse. It
# matters twice as much here because a deletion drags a cascade, and a cascade
# IGNORES RLS (measured in migration 0039). 0061 also closes the other half,
# which was the database and not the code: the foreign key is
# `(session_id, tenant_id)`, so a message hanging off somebody else's session is
# a state that can no longer be written.


class SessionRename(BaseModel):
    #: Empty is NOT an error: it means «give it back the name it had on its
    #: own». See `rename_session` — a conversation with no name would be worse
    #: than the one there is, and forcing something to be typed turns «I changed
    #: my mind» into a dead end.
    title: str = ""


async def _require_it_is_mine(session, principal, session_id: uuid.UUID) -> None:
    """«It does not exist» and «it is not yours» are two different answers, and
    here they CAN be told apart without opening any oracle.

    The repository's criterion —the 404 of the custom domain (#156) and that of
    somebody else's invitation (#60)— is not to allow enumerating what cannot be
    seen. Here whoever asks **is already seeing the thread in their list**,
    because its author shared it with the studio: answering «it does not exist»
    would be denying them something they have in front of them, and the screen
    would have nothing to tell them. What is invisible is still a 404.
    """
    author = (
        await session.execute(
            text(
                f"SELECT s.created_by FROM agent_sessions s "
                f"WHERE s.id = :sid AND s.tenant_id = :t AND {VISIBLE}"
            ),
            {"sid": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
        )
    ).scalar_one_or_none()
    if author is None:
        raise NotFoundError("Conversación", session_id)
    if author != principal.user_id:
        raise AssistantForbidden(
            refusal("assistant.not_your_conversation_read", principal.locale),
            code="assistant.not_your_conversation_read",
        )


async def _author_name(session, principal) -> str | None:
    """The name of whoever is asking, to fill in `SessionSummary.author`.

    It is read from `user`, which is Better Auth's and carries no RLS. That is
    why the lookup is ALWAYS by the principal's id and never by one coming from
    outside: this query cannot become a directory of names by identifier.
    """
    return (
        await session.execute(
            text('SELECT name FROM "user" WHERE id = :u'), {"u": principal.user_id}
        )
    ).scalar_one_or_none()


async def _default_title(session, principal, session_id: uuid.UUID) -> str:
    """The default name: the first question, trimmed.

    It is RECOMPUTED instead of being stored apart, because it is exactly the
    same rule `_prepare_turn` applies when opening the conversation (the first
    question IS the title) and two copies of a rule drift apart. The tiebreak by
    `id` is there for the same reason as in every other query in this file: the
    two rows of a turn share `created_at` to the microsecond.
    """
    where = _messages_of_a_visible_session(" AND m.role = 'user'")
    first = (
        await session.execute(
            text(
                "SELECT m.content FROM agent_messages m "
                f"WHERE {where} ORDER BY m.created_at, m.id LIMIT 1"
            ),
            {"s": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
        )
    ).scalar_one_or_none()
    # With not one question inside there is nowhere to take it from: the same
    # value the column has carried by default since 0023 is used.
    return (first or "Consulta").strip()[:200] or "Consulta"


@router.patch("/sessions/{session_id}", response_model=SessionSummary)
async def rename_session(
    session_id: uuid.UUID,
    body: SessionRename,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SessionSummary:
    """Giving a conversation a name once one knows what it was about.

    The default value —the first question trimmed to 200— **is not touched**:
    asking somebody to christen a conversation before having it is a click for
    nothing. What was missing was being able to change it afterwards.

    Three decisions that are not visible in the SQL:

    · **The cap of 200 is enforced by the server**, not by the form. It is the
      width of the column, and a longer string travelled all the way to
      PostgreSQL to come back as `StringDataRightTruncationError`, i.e. a 500 —
      the same bug as the portfolio pieces (`test_portfolio_limits.py`).
    · **`updated_at` is NOT touched.** That column orders the history by "the
      last thing I used", and renaming is not using: if it moved it, naming a
      month-old conversation would raise it to the top of the list and would
      disorder the history of somebody who was only tidying up.
    · **Only `title` is written.** The `SET` names neither `tenant_id` nor
      `created_by` in any shape, so this path cannot move a conversation to
      another tenant nor give it away to another person, neither by oversight
      nor through a body with extra fields — and 0076's policy checks it again
      in the `WITH CHECK`.

    **Renaming belongs to its AUTHOR** (issue #197). A shared thread is read,
    not relabelled: the name is how whoever had it finds it.
    """
    await set_user_context(session, principal.user_id)
    await _require_it_is_mine(session, principal, session_id)

    title = (body.title or "").strip()[:200]
    if not title:
        title = await _default_title(session, principal, session_id)

    row = (
        (
            await session.execute(
                text(
                    "UPDATE agent_sessions AS s SET title = :ti "
                    f"WHERE s.id = :sid AND s.tenant_id = :t AND {MINE} "
                    "RETURNING s.id, s.title, s.updated_at, s.shared_at"
                ),
                {
                    "ti": title,
                    "sid": str(session_id),
                    "t": principal.tenant_id,
                    "u": principal.user_id,
                },
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Conversación", session_id)

    log.info("agent_session_renamed", session=str(session_id))
    # `mine` is true by construction: we have just checked it and the `UPDATE`
    # repeats it. The author's name is resolved separately so as not to put a
    # `JOIN` into a write.
    return SessionSummary(**dict(row), mine=True, author=await _author_name(session, principal))


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(
    session_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """HARD deletion, and that is the decision (reasoned in `CLAUDE.md`).

    There is no recycle bin anywhere in this product and one is not invented
    here. Three reasons, in order of weight:

    1. **A transcript is the most sensitive thing this stores** (migration
       0023): what somebody asked about their licences and their gaps. A soft
       deletion in that particular table means whoever pressed «delete» still
       has it all written down, and would merely stop seeing it. That is not
       what they asked for.
    2. **The repository's precedent is hard deletion**, through
       `app_delete_account()`, and with the same shape: the dangerous capability
       through a single door and the frontier in the query.
    3. **There is no counter here that can be reset by deleting.** It is the OCR
       quota's trap —it counted rows of `documents`, and the `DELETE` removed
       them, so twenty deleted documents were twenty free reads— and that is why
       it was checked before choosing: the assistant's quota is counted by
       `tenancy.monthly_usage` over `usage_events`, a table that **no route
       deletes from**. Deleting the conversation gives back not one query.

    What does NOT go, said here because this is where it is decided: **the
    LangSmith trace stays**. The SDK has no per-run delete (checked in 0.10.16),
    so an attempt «just in case» would be a promise that cannot be kept. Ours
    goes —the transcript and the vote that hung off it— and the vendor's
    **expires after 14 days**, measured against the account on 2026-08-13 (issue
    #203) and not assumed. See `agent/tracing.py`, which carries the whole
    reading and why it cannot go below that.

    **Deleting belongs to its AUTHOR** (issue #197), shared or not. Sharing
    grants reading; a colleague being able to delete somebody else's thread is
    exactly the hole #197 closed, with a button on top.
    """
    await set_user_context(session, principal.user_id)
    await _require_it_is_mine(session, principal, session_id)

    result = await session.execute(
        text(f"DELETE FROM agent_sessions AS s WHERE s.id = :sid AND s.tenant_id = :t AND {MINE}"),
        {"sid": str(session_id), "t": principal.tenant_id, "u": principal.user_id},
    )
    if result.rowcount == 0:
        raise NotFoundError("Conversación", session_id)
    log.info("agent_session_deleted", session=str(session_id))


# --- Sharing a conversation with the studio (issue #197) ----------------------


class SessionShare(BaseModel):
    #: `True` shares it, `False` withdraws it. **An explicit and reversible
    #: act**, and that is why it does not travel inside the rename: naming a
    #: thread and showing it to the team are not the same decision, and joining
    #: them in one `PATCH` would make a slip in one action carry out the other.
    shared: bool


@router.put("/sessions/{session_id}/shared", response_model=SessionSummary)
async def share_session(
    session_id: uuid.UUID,
    body: SessionShare,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SessionSummary:
    """Showing a conversation to the studio, or stopping showing it.

    **The default is private and this is the only thing that changes it.** The
    column is born `NULL` (migration 0076) and only this route writes it, so
    forgetting leaves the conversation inside — it fails closed, which is the
    half that matters when what is at stake is what somebody asked about their
    own licences.

    **Genuinely reversible, and one has to know what «reversible» means here.**
    Withdrawing it takes it out of everybody else's list on the next query and
    closes their reading in the database. What it cannot do —and does not
    pretend to— is undo what somebody already read. That is why the screen says
    so when sharing and not when withdrawing: the warning is useful before, not
    after.

    **Only its author.** It does not carry `RequireAdmin` and it must not: this
    is neither money nor identity, it is somebody deciding about their own text
    — and an administrator who could share somebody else's conversation would be
    #197's hole with permissions.
    """
    await set_user_context(session, principal.user_id)
    await _require_it_is_mine(session, principal, session_id)

    row = (
        (
            await session.execute(
                text(
                    # `now()` only when sharing; on withdrawal it goes back to
                    # NULL, which is the birth state and not a third value.
                    #
                    # `updated_at` is NOT touched, for the same reason as when
                    # renaming: that column orders by "the last thing I used",
                    # and sharing a month-old thread cannot raise it to the top
                    # of anybody's list.
                    "UPDATE agent_sessions AS s "
                    "SET shared_at = CASE WHEN :on THEN coalesce(s.shared_at, now()) END "
                    f"WHERE s.id = :sid AND s.tenant_id = :t AND {MINE} "
                    "RETURNING s.id, s.title, s.updated_at, s.shared_at"
                ),
                {
                    "on": body.shared,
                    "sid": str(session_id),
                    "t": principal.tenant_id,
                    "u": principal.user_id,
                },
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Conversación", session_id)

    # The log line says WHAT happened and with which thread, never what it was
    # about: a title is text a person wrote, and the Logs section leaves bodies
    # out. The tenant and the user already travel bound by `bind_principal`.
    log.info("agent_session_shared", session=str(session_id), shared=body.shared)
    return SessionSummary(**dict(row), mine=True, author=await _author_name(session, principal))


# --- The thumb on each answer (issue #103) -----------------------------------


class FeedbackIn(BaseModel):
    #: `True` useful, `False` not useful. There is no third value: retracting a
    #: vote is not offered, because what already went out to LangSmith cannot be
    #: retracted from there and the two halves would end up saying different
    #: things. Changing one's mind is pressing the other thumb.
    useful: bool
    #: The «why», which is worth more than the thumb. Optional on purpose:
    #: demanding it would turn a click into a form and there would be neither
    #: thumbs nor reasons.
    comment: str | None = None


#: What fits in a reason. It is not the width of any column —`feedback_comment`
#: is `text`— but a sanity cap: above this it is no longer a reason, it is a
#: support ticket, and there is a place for that.
COMMENT_MAX = 1000


@router.post("/messages/{message_id}/feedback", status_code=204)
async def message_feedback(
    message_id: uuid.UUID,
    body: FeedbackIn,
    session: DbSession,
    principal: CurrentPrincipal,
    background: BackgroundTasks,
) -> None:
    """A thumb up or down on an answer, with its optional reason.

    **It is stored in our database and ALSO sent to LangSmith**, in that order
    and not the other way round. The why is written out in full in `CLAUDE.md`;
    what one needs to know to read this is that the row is the truth and the
    send is an extra: if the vendor is down, or off —which is the normal state
    locally—, the vote is stored all the same and only the hook to the trace is
    lost.

    The send goes in a background task because whoever pressed already has their
    answer and a third party's latency cannot be theirs. `send_feedback` never
    raises: it is the same criterion applied to tracing, and the one the issue
    asks for — a failure while scoring does not break the chat.

    **`role = 'model'` is in the WHERE and not in an `if`.** An operator's
    question is not scored, and 0061's `CHECK` says the same in the database: if
    this condition fell out of the query, the `INSERT` would fail instead of
    storing a vote on the wrong row.

    **The thumb goes against what is VISIBLE and not against what is one's own,
    and it is the only write of #197 that works that way.** Whoever reads a
    shared thread can score it: what the thumb says is whether OUR answer
    helped, which is the house's and not the asker's. `feedback_user_id` (0061)
    leaves it written down who, so a change of vote between two people is
    visible instead of being a mystery.
    """
    await set_user_context(session, principal.user_id)
    comment = (body.comment or "").strip()[:COMMENT_MAX]

    # `.first()` and not `.scalar_one_or_none()`: «that answer does not exist»
    # has to be told apart from «it exists and has no trace», and the second
    # also returns `None` in the column. The empty row is the 404; the empty
    # column is a vote that is stored and does not travel.
    row = (
        await session.execute(
            text(
                "UPDATE agent_messages AS m SET "
                "  feedback_useful = :useful, feedback_comment = :c, "
                "  feedback_user_id = :u, feedback_at = now() "
                "WHERE m.id = :mid AND m.tenant_id = :t AND m.role = 'model' "
                "  AND EXISTS (SELECT 1 FROM agent_sessions s"
                "               WHERE s.id = m.session_id AND s.tenant_id = m.tenant_id"
                f"                 AND {VISIBLE}) "
                "RETURNING m.trace_run_id"
            ),
            {
                "useful": body.useful,
                "c": comment or None,
                "u": principal.user_id,
                "mid": str(message_id),
                "t": principal.tenant_id,
            },
        )
    ).first()
    if row is None:
        raise NotFoundError("Respuesta", message_id)
    run_id = row[0]

    # The log line carries the thumb and NEVER the reason. A comment is the body
    # of a request and a person writes it about their own work: the Logs section
    # of `CLAUDE.md` leaves bodies out, and this one is not the exception for
    # being short. The tenant and the user already travel bound by
    # `bind_principal`, so the line says who without naming anybody.
    log.info(
        "agent_feedback",
        message=str(message_id),
        useful=body.useful,
        with_comment=bool(comment),
        traced=run_id is not None,
    )

    if run_id is not None:
        settings = get_settings()
        background.add_task(
            send_feedback,
            _tracing(settings, principal),
            run_id=run_id,
            useful=body.useful,
            comment=comment,
        )
