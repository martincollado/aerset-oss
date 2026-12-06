# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two internal routes, on plain Starlette. No FastAPI.

## This service has NO identity of its own, and that is the contract

**It trusts what the API signs into the request.** `TurnRequest.tenant_id`,
`.user_id` and `.role` are the API's authenticated principal, travelling in the
body; nothing here validates a session, reads a cookie or knows what a `Bearer`
is. That is not an omission, it is ADR-057's boundary: the API owns identity, the
quota, the transcript and the price, and this process owns the reasoning.

What keeps that trust from being a hole is not a token, it is the network:
`Service` is **ClusterIP with no `HTTPRoute`** (nothing routes to it from
outside), and `infra/kustomize/base/agent/networkpolicy.yaml` admits ingress on
8005 from the API's pods and from nowhere else. The API itself is the internal
surface, protected by its `Bearer` (ADR-007, ADR-055).

## Why Starlette and not FastAPI

Two routes the API alone calls, one of them an SSE generator whose frames are
built by `aerset_domain.agent_events.sse`. There is no OpenAPI to publish, no
dependency graph to resolve and no response model to validate — the contract is a
frozen dataclass in `deps.py`. `RequestLogMiddleware` is pure ASGI, so the log is
the same as the other four services' with nothing framework-shaped in between.
Same reasoning `apps/mcp` writes for its own Starlette app.

## What this stream NEVER emits

`session` and `done` are the API's (`aerset_domain.agent_events`): the API adds
`session` before anything runs, and turns the internal `turn` into `done` only
AFTER the row is written — until that `INSERT` happens there is no `message_id`,
and a thumb against one that does not exist is a 404. So this service emits
`call`, `sources`, `delta` and exactly one `turn` (or one `error`), which is what
`engine.stream_turn` promises.

## `x-request-id` is PROPAGATED, never regenerated

`RequestLogMiddleware` accepts the header, binds it to the log context and returns
it on the response — measured in `aerset_domain.observability`, which mints one
only when the header is absent or malformed. The API sends its own, so a turn's
lines in the aggregator join across the two services on one identifier. This
module therefore does not touch it; it reads `TurnRequest.request_id` for the
payload and lets the middleware own the header.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Any

import structlog
from pydantic import ValidationError as PydanticValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from aerset_agent import briefing as briefing_module
from aerset_agent import engine as engine_module
from aerset_agent.config import Settings
from aerset_agent.db import dispose_engine, session_for
from aerset_agent.deps import TurnRequest, build_deps
from aerset_domain.agent_events import ErrorEvent, sse
from aerset_domain.ai_gateway import (
    AGENT_KEY_HEADER,
    GatewayRoute,
    parse_model_map,
)
from aerset_domain.byok import ByokKeyMissing, ByokRoute, route_from_headers
from aerset_domain.language import resolve as resolve_locale

log = structlog.get_logger(__name__)

#: What a caller sees when the turn dies BEFORE the first byte. Deliberately
#: without the exception's text: a traceback from a provider can carry a prompt
#: fragment, and the prompt carries the operator's question. The `request_id` in
#: the response header is how the real reason is found in the log.
STREAM_FAILED = "el asistente no ha podido responder"


class _MalformedBody(Exception):
    """The caller sent something this contract cannot read.

    Its own class so the two routes translate it once and identically, and so it
    can never be confused with a failure of OURS further in.
    """


def _refuse_malformed(where: str, exc: Exception) -> JSONResponse:
    """**422 and never a 500**, and the difference is who is broken.

    A 500 says «this service is broken» about a request that was simply not the
    shape of the contract, and it is the answer the API would relay to a browser
    as «the assistant is down». The rule is the one the whole product already
    follows — `errors.Coded` and the `problem+json` of `apps/api/src/main.py`:
    a refusal carries a stable CODE, because a caller cannot key behaviour off a
    sentence, and the sentence is the only thing a bare 500 does not even have.

    **The exception's text does NOT travel.** A validation error quotes the input
    it rejected, and the input of these two routes is an operator's question and
    their studio's identity. The `request_id` in the response header is how the
    real reason is found in the log, which is the same trade `STREAM_FAILED`
    makes one function down.
    """
    log.warning("agent_body_malformed", route=where, exc_info=True)
    return JSONResponse(
        {
            "type": "about:blank",
            "title": "Unprocessable Entity",
            "status": 422,
            "code": "agent.malformed_body",
            "detail": "the request body is not the shape this route's contract declares",
        },
        status_code=422,
        media_type="application/problem+json",
    )


async def _body_of(request: Request) -> dict[str, Any]:
    """The JSON object of the body, or `_MalformedBody`.

    A body that is valid JSON and NOT an object (`[]`, `"x"`, `3`) is rejected
    here rather than reaching the builders below, where it would surface as a
    `TypeError` about something else entirely.
    """
    try:
        payload = await request.json()
    except Exception as exc:  # any decode failure gets the same answer
        raise _MalformedBody("body is not JSON") from exc
    if not isinstance(payload, dict):
        raise _MalformedBody("body is not a JSON object")
    return payload


def _turn_request(payload: dict[str, Any]) -> TurnRequest:
    """The body as the contract. Explicit, field by field, and never `**payload`.

    `TurnRequest(**payload)` would let the caller decide which fields exist, so a
    renamed field on either side becomes a `TypeError` at the worst moment
    instead of a value this side chose. `resolve` is the domain's own locale
    coercion — an unknown locale falls back to `es` with a log line rather than
    raising, which is what it already does for every other surface.
    """
    return TurnRequest(
        tenant_id=str(payload["tenant_id"]),
        user_id=str(payload["user_id"]),
        role=str(payload["role"]),
        locale=resolve_locale(payload.get("locale"), where="agent.turn"),
        model=str(payload["model"]),
        fallback_model=str(payload.get("fallback_model") or payload["model"]),
        show_citations=bool(payload.get("show_citations", True)),
        question=str(payload["question"]),
        history=list(payload.get("history") or []),
        request_id=str(payload.get("request_id") or ""),
        session_id=str(payload.get("session_id") or ""),
        # Optional on the wire on purpose: an API older than 2026-09-18 sends no
        # token and the tool degrades instead of the turn failing.
        turn_token=str(payload.get("turn_token") or ""),
        # #341: «Preguntar» asks for an answer meant to be HEARD. Folded to the closed
        # list: an unknown value is the chat it always was, never a third prompt.
        mode="voice" if payload.get("mode") == "voice" else "chat",
        # #612: what is left of the studio's monthly geocodings. Absent or not a whole
        # number is «no ceiling» (an API older than this field), never a refusal.
        geocodes_left=(
            payload["geocodes_left"]
            if isinstance(payload.get("geocodes_left"), int)
            and not isinstance(payload.get("geocodes_left"), bool)
            else None
        ),
    )


async def healthz(_request: Request) -> JSONResponse:
    """`/healthz`, like the other five, and the kubelet calls it every few seconds.

    It is logged at DEBUG and not at INFO: `RequestLogMiddleware`'s
    `quiet_prefixes` does that, and without it two replicas probing on three
    timers would be most of this service's log volume (see the cost section of
    `aerset_domain.observability`).

    **It does not touch the database.** A probe that ran a query would turn a slow
    Postgres into a pod the kubelet kills, which takes the only process that could
    still answer a cached turn down with it.
    """
    return JSONResponse({"status": "ok"})


def _gateway_of(request: Request, settings: Settings) -> GatewayRoute | None:
    """The studio's route when the API sent its key for this turn (aerset#610).

    Header and not body: bodies end up in dumps and traces. No key, or no proxy address,
    is the direct backend exactly as before."""
    key = request.headers.get(AGENT_KEY_HEADER, "")
    if not key or not settings.litellm_base_url:
        return None
    return GatewayRoute(settings.litellm_base_url, key, parse_model_map(settings.litellm_model_map))


def _byok_of(request: Request) -> ByokRoute | None:
    """The studio's OWN provider key for this turn (#612), read from headers like the gateway
    key. No header is the platform's turn; a malformed set raises `ByokKeyMissing` and the
    caller answers 400 — never a silent turn on OUR key."""
    return route_from_headers(lambda name, default="": request.headers.get(name, default))


def _refuse_byok() -> Response:
    return JSONResponse(
        {"detail": "The studio's own key arrived malformed.", "code": "byok.malformed"},
        status_code=400,
    )


def _ai_wiring(settings: Settings, gateway: GatewayRoute | None) -> dict[str, str]:
    """Embedder settings. Through the gateway the embedding is the studio's too: the
    proxy's OpenAI-format route with the studio's key (identical vectors to Google's)."""
    if gateway is not None:
        return {
            "embeddings_backend": "litellm",
            "embeddings_url": gateway.root,
            "embeddings_api_key": gateway.key,
        }
    return {
        "embeddings_backend": settings.embeddings_backend,
        "embeddings_url": settings.embeddings_url,
        "embeddings_api_key": settings.embedding_key,
    }


async def chat_stream(request: Request) -> Response:
    """One turn, streamed as SSE. The route the API relays to the browser.

    The session is opened INSIDE the generator and not before it: a
    `StreamingResponse` body runs after this function returns, so a session
    acquired here would be held open across the handshake and — worse — closed by
    its own context manager before the first tool ran.
    """
    try:
        turn = _turn_request(await _body_of(request))
    except (_MalformedBody, KeyError, TypeError, ValueError) as exc:
        # BEFORE the first byte, so a real response is still possible. Once the
        # generator below has started, the only honest channel left is the
        # `error` EVENT — which is why these two failures are answered in two
        # different shapes and not folded into one.
        return _refuse_malformed("/internal/chat/stream", exc)
    settings: Settings = request.app.state.settings
    gateway = _gateway_of(request, settings)
    try:
        byok = _byok_of(request)
    except ByokKeyMissing:
        return _refuse_byok()

    async def frames() -> AsyncIterator[str]:
        try:
            async with session_for(turn) as session:
                deps = build_deps(
                    turn,
                    session,
                    **_ai_wiring(settings, gateway),
                    gateway=gateway,
                    byok=byok,
                )
                async for event in engine_module.stream_turn(turn, deps):
                    yield sse(event)
        except Exception:
            # **An event and not a 500.** By the time this can happen the response
            # has usually started on the other side, so raising would leave the
            # relay with a truncated stream and no reason. `engine.stream_turn`
            # promises to raise nothing past its own `error`; this is the belt for
            # what happens BEFORE it — the session, the context, the deps.
            log.error("agent_turn_failed", request_id=turn.request_id, exc_info=True)
            failure: ErrorEvent = {"type": "error", "message": STREAM_FAILED}
            yield sse(failure)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Without this an nginx-shaped hop buffers the whole stream and
            # delivers it as one block: the answer still arrives, and every token
            # of the typing effect arrives at once. Copied from
            # `apps/api/src/aerset_api/routes/agent.py`, which serves the same
            # stream one hop further out.
            "X-Accel-Buffering": "no",
        },
    )


class _EmbeddingSpendReport:
    """Where a briefing's embedding spend goes: **into the response, for the API**.

    `aerset_domain.retrieval.retrieve` takes `on_usage` as a required keyword
    since lane 89c, and it is required precisely so this decision cannot be made
    by omission — a sink defaulted to `None` is how the embedding spend of the
    corpus search went unrecorded for months (issue #145).

    **This service must not write the row**: `aerset_agent` holds no `INSERT` on
    `usage_events` (migration 0129) and the authority over price is the API's
    (ADR-057). So there are two honest ways to keep the spend from being lost, and
    they are not equally good:

    * **Return it**, so the API prices it with `record_usage` exactly as it does
      today. It needs a slot on the wire.
    * **Log it**, so it is recoverable from the aggregator but is not billed.

    **This route returns it**, because the wire of `POST /internal/briefing` is
    this file's and a slot can simply exist: `embedding` next to `usage`. The chat
    stream cannot do the same yet — its wire is `TurnEvent` in
    `aerset_domain.agent_events`, which has no slot and is not this lane's to
    widen, so `tools.py` logs it there and says so. That asymmetry is real and is
    written down rather than smoothed over: until wave 90 gives `TurnEvent` a
    field, a chat turn's embedding is counted in the log and a briefing's is
    billed.

    It ACCUMULATES rather than keeping the last one: `crosslingual.py` can embed
    two variants of one question, and a briefing that searched twice cost twice.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.variants = 0
        self.input_tokens = 0
        #: The model that was really called, or `None` on the backends nobody
        #: invoices (`dev`, `bge-m3`, `ollama`, `tei`). Counted, never priced.
        self.model: str | None = None

    async def __call__(self, _session: Any, _tenant_id: str, spend: Any) -> None:
        self.calls += 1
        self.variants += spend.variants
        if spend.usage is not None:
            self.input_tokens += spend.usage.input_tokens
        if spend.model:
            self.model = spend.model

    def as_wire(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "variants": self.variants,
            "input": self.input_tokens,
            "model": self.model,
        }


async def briefing(request: Request) -> Response:
    """The shoot briefing: one structured generation, answered in one shot.

    JSON and not SSE, because there is nothing to stream — the API asks for a
    briefing, waits, and prices what comes back. `usage` is that price's input and
    the reason this route returns three objects instead of a string: the AUTHORITY
    over `record_usage` stays in the API (ADR-057), so this side reports tokens
    and never writes a row.
    """
    try:
        ask = briefing_module.BriefingRequest.model_validate(await _body_of(request))
    except (_MalformedBody, PydanticValidationError) as exc:
        return _refuse_malformed("/internal/briefing", exc)
    settings: Settings = request.app.state.settings

    # A briefing is one turn's worth of reading, over the same tenant frontier, so
    # it goes through the same door. `TurnRequest` is what `session_for` takes;
    # building the narrow one here keeps `db.py` with a single entry point instead
    # of two that could drift on which context they set.
    #
    # `question` is the operator's if they wrote one. It is carried through to
    # `generate_briefing` as well, which is where `DEFAULT_QUESTION` is applied —
    # the same `(question or DEFAULT) .strip()` the API does today. Filling it in
    # HERE as well would be a second place deciding the default.
    turn = TurnRequest(
        tenant_id=ask.tenant_id,
        user_id=ask.user_id,
        role="member",
        locale=resolve_locale(ask.locale, where="agent.briefing"),
        model=ask.model,
        fallback_model=ask.fallback_model,
        show_citations=True,
        question=ask.question or "",
        history=[],
        request_id=ask.request_id,
        session_id="",
    )
    spend = _EmbeddingSpendReport()
    async with session_for(turn) as session:
        gateway = _gateway_of(request, settings)
        deps = build_deps(
            turn,
            session,
            **_ai_wiring(settings, gateway),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            gateway=gateway,
        )
        text, usage = await briefing_module.generate_briefing(
            ask,
            deps,
            on_usage=spend,
            # What the operator asked, passed explicitly. The route this replaces
            # accepts it and the web sends it; a briefing composed from the
            # default instead would have lost what somebody wrote, with no error
            # and a plausible answer on top.
            question=ask.question,
        )

    return JSONResponse(
        {
            "briefing": text.model_dump(),
            # A frozen dataclass, so `asdict`. It mirrors
            # `aerset_domain.costs.TokenUsage` plus the model that really ran,
            # which is what `record_usage` prices — the reserve model may have
            # answered (`fallback_model`) and pricing the one that was ASKED for
            # would be a silent margin error.
            "usage": asdict(usage),
            # The corpus search's embedding, counted here and BILLED BY THE API
            # under its own tariff (`AGENT_EMBEDDING`). See `_EmbeddingSpendReport`
            # for why this one is returned and the chat turn's is only logged.
            "embedding": spend.as_wire(),
        }
    )


def build_app(settings: Settings) -> Starlette:
    """The ASGI app. No middleware here — `main.py` wraps it.

    `RequestLogMiddleware` is pure ASGI and is applied by WRAPPING, the same shape
    `apps/mcp/src/aerset_mcp/main.py` uses, so it sits OUTSIDE Starlette's own
    `ServerErrorMiddleware` and the `x-request-id` reaches even the 500 that layer
    writes by itself.
    """

    @contextlib.asynccontextmanager
    async def _lifespan(_app: Starlette):
        # `lifespan` and never the shutdown-hook argument: Starlette 1.x REMOVED the
        # `on_startup`/`on_shutdown` constructor arguments, and the keyword died
        # at import inside granian's worker — a pod in `CrashLoopBackOff` with the
        # whole test suite green, because nothing here built the app (measured
        # in stg on 2026-09-19, the day starlette went 0.52 → 1.6).
        # `test_app_builds.py` is what now builds it.
        try:
            yield
        finally:
            await dispose_engine()

    app = Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route("/internal/chat/stream", chat_stream, methods=["POST"]),
            Route("/internal/briefing", briefing, methods=["POST"]),
        ],
        lifespan=_lifespan,
    )
    app.state.settings = settings
    return app


__all__ = ["STREAM_FAILED", "briefing", "build_app", "chat_stream", "healthz"]
