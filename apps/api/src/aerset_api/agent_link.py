# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cable to ``apps/agent``: the API asks, the agent answers, the API bills.

Wave 90, ADR-057. Wave 89 built the service and left it running with nothing
talking to it; this is the half that moves the serving path. Three things travel
and only three, and the split is the whole argument of the ADR:

* **The API keeps the AUTHORITY.** It resolves the principal, checks the plan
  gate, opens or resumes the conversation, loads the history, writes both rows of
  the transcript and prices every token — `usage_events` is `NOT NULL` on
  `tenant_id` with a foreign key to `organization`, `costs.price_for` is this
  application's table, and the agent's database role has no `INSERT` at all
  (migration 0129). The agent REPORTS what it spent, on the `turn` event, and
  this module hands it to `record_usage`.
* **The agent keeps the LOOP.** The model, the nine tools, the rounds, the
  retirement fallback, the #223 output guard and its own tracing.
* **Nothing else.** No token of ours, no session of ours, no credential: the
  trust is the network (ClusterIP, no `HTTPRoute`, a `NetworkPolicy` that admits
  only this pod).

## `AGENT_URL` EMPTY IS THE IN-PROCESS ENGINE, and that is not a fallback

`relay_turn` is only reached when `settings.agent_url` is set. With it empty the
route runs the engine that has been in `aerset_api.agent` since F6 — which is
what keeps a laptop, `pytest` and the evaluation bench working with one process,
and what makes this wave revertible with a ConfigMap key instead of an image.

**What it must never be is a fallback for a bad minute.** A relay that fell back
to the in-process engine on a timeout would serve a perfectly good answer from
the wrong place, bill it under the wrong model and leave nothing to read: the
symptom of a broken cable would be that everything looks fine. So once the URL is
set, a transport failure is an `error` event and never a second attempt
somewhere else.

## HTTPX2, since 2026-09-17, and what that did NOT cost

This section used to argue the opposite: that adding httpx2 for this one call
would be the coexistence the owner's rule forbids, and that the pass moving the
rest was still ahead. The pass happened -- the nineteen source modules of this
workspace moved together, because `aerset_domain.embeddings` is shared by four
apps and one of them cannot move alone.

Two things were measured that day and are worth not rediscovering. The API is the
same: every symbol this file uses exists in httpx2 with an identical signature, so
the change was the import. And **the TLS argument does not apply to this call at
all** -- httpx2 verifies through the system trust store rather than `certifi`, but
what is on the other end here is a ClusterIP over plain HTTP, so there is no
handshake to fail. It applies to the modules that call ENAIRE, Open-Meteo and the
IGN, and even there the base image already ships the store.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx2
import structlog

from aerset_domain import assistant_language
from aerset_domain.agent_events import GeocodeCall
from aerset_domain.agent_events import parse as parse_event
from aerset_domain.ai_gateway import AGENT_KEY_HEADER, GatewayRoute
from aerset_domain.byok import ByokRoute
from aerset_domain.costs import TokenUsage
from aerset_domain.errors import DomainError
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.language import resolve as resolve_locale
from aerset_domain.retrieval import EmbeddingSpend

log = structlog.get_logger(__name__)

#: One turn's whole budget, end to end.
#:
#: It is a READ timeout on a stream, so what it bounds is the gap between two
#: frames and not the length of the answer — a turn that keeps producing deltas
#: never trips it. The number is the measured tail with room: the bench's p95 is
#: ~3,4 s and the slowest real turn measured (four tool rounds over 26 k tokens of
#: history) was under twenty. Ninety is «the agent is not answering», not «this
#: one is long».
#:
#: `connect` is short on purpose and for a different reason: the two pods are one
#: hop apart inside the cluster, so a connect that takes seconds is a pod that is
#: not there, and the reader is better served by an honest error than by a
#: spinner.
TIMEOUT = httpx2.Timeout(connect=5.0, read=90.0, write=15.0, pool=5.0)

#: What a reader is told when the assistant is not answering.
#:
#: The SAME sentence the streaming route puts on its `error` event, written once
#: so the two surfaces of one failure cannot say different things — the browser
#: gets it as an event and the phone as problem+json, and a pilot comparing the
#: two would be reading one outage described twice.
#:
#: It says «try again» because for this failure that is true: unlike a withdrawn
#: model, nothing has to be changed by a person for the next attempt to work.
#:
#: **In the account's language since #522.** This constant is the Spanish text and
#: stays the default (the platform assistant of the back office has its own copy);
#: `unreachable_sentence(locale)` is what a studio reader gets, from
#: `aerset_domain.assistant_language`, where both texts live.
UNREACHABLE_SENTENCE = assistant_language.UNREACHABLE["es"]


def unreachable_sentence(locale: Locale = DEFAULT_LOCALE) -> str:
    """The sentence above in the reader's language."""
    return assistant_language.sentence(assistant_language.UNREACHABLE, locale)


class AgentUnreachable(DomainError):
    """The agent did not answer, or answered something that is not our contract.

    **A 502 and not a 500**, and the difference is the one a caller can act on:
    nothing broke in the request, the service behind this one did not answer. The
    streaming route catches it and turns it into an `error` event; the plain one
    lets it reach `main.py`'s handler, which serves it as problem+json with the
    key below — so the phone can tell «the assistant is down» from «your question
    was refused» without matching Spanish prose.

    The sentence a customer reads is composed by the route, not by this: what
    travels in the message is the diagnosis (a status, a transport failure, a body
    the two ends disagree about) and that belongs in the log.
    """

    status_code = 502
    title = "Bad Gateway"
    code = "agent.unreachable"

    def __init__(self, diagnosis: str, locale: Locale = DEFAULT_LOCALE) -> None:
        # **Two audiences, two strings, and that is why this constructor
        # exists.** `main.py`'s handler puts `str(exc)` into the problem+json's
        # `detail`, so a diagnosis passed as the message would serve «agent
        # transport failure: ConnectError…» to a pilot in the field. The
        # diagnosis rides beside it and goes to the log, which is where a status
        # code, a body and a connection error are worth something.
        self.diagnosis = diagnosis
        super().__init__(unreachable_sentence(locale))


@dataclass
class RelayedTurn:
    """The agent's `turn` event in the shape `_persist_turn` already reads.

    An adapter and not a second model: every field below is the same fact the
    in-process `ChatTurn` carries, so the persistence and the billing cannot tell
    the two paths apart — which is the property that makes this wave a change of
    WHERE and not of WHAT.

    `embedding`, `geocoding` and `trace_id` are the three the in-process turn
    never had, because in-process two of them were already here and the third
    did not exist: the embedding spend was written by `retrieve()` on this side,
    the trace was opened by this side's `root_run`, and the in-process engine
    has no geocoder at all (wave 91 gave one to `apps/agent` only). Across the
    cable the agent does all three and reports them; this side bills the two
    that cost money.
    """

    answer: str
    backend: str
    model: str
    usage: TokenUsage
    calls: list[RelayedCall]
    truncated: bool
    empty: bool
    embedding: list[EmbeddingSpend] = field(default_factory=list)
    #: What geocoding the turn bought, one entry per call to Google — cached
    #: answers included and flagged. The route bills the ones with
    #: `cached=False` through `record_metered` (kind `geocode_lookup`) and
    #: writes nothing for the rest: nothing was bought. Empty is the ordinary
    #: state (a turn with no place in it) AND what an agent older than wave 91
    #: sends, since the key is read with a default.
    geocoding: list[GeocodeCall] = field(default_factory=list)
    #: The OTel trace of the turn, hex, empty when tracing is off.
    #:
    #: **It lands in `agent_messages.trace_run_id`, which is a `uuid` column
    #: (migration 0061), and that works by ARITHMETIC and not by design**:
    #: 0061 was written for a LangSmith run id, which is a UUID, and an OTel
    #: trace id is thirty-two hex characters — the same 128 bits, so PostgreSQL
    #: parses it and gives it back hyphenated. Measured, not assumed.
    #:
    #: What it costs is written here so nobody discovers it from a 500: a trace
    #: identifier that is ever not 32 hex characters stops being insertable, and
    #: the fix then is a migration to `text` and not a coercion at this seam.
    trace_id: str = ""


@dataclass
class RelayedCall:
    """One tool call, with the three fields `serialise_calls` reads."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


def _usage_of(raw: Any) -> TokenUsage:
    """The wire `Usage` as `TokenUsage`, field by field and never `**raw`.

    Explicit for the reason `_turn_request` on the other side is: `**raw` lets the
    sender decide which fields exist, so a renamed one becomes a `TypeError` in
    the middle of a turn that has already been paid for. A missing field reads
    zero, which under-counts rather than inventing tokens.

    **THE TWO SPELLINGS ARE DIFFERENT ON PURPOSE AND THIS IS THE SEAM.**
    `agent_events.Usage` is `input`/`output`/`reasoning`/`cached` — a payload the
    two ends agreed on — and `costs.TokenUsage` is `input_tokens`/… , which is
    what `record_usage` and `price_for` read. It is the rule migration 0095 wrote
    down for `Advisory.field` behind `OperatorWarningOut.campo`: a wire key is a
    copy for a reader and only moves when the reader moves. Renaming either side
    to «make them match» is what couples the tariff table to a stream format.
    """
    if not isinstance(raw, dict):
        return TokenUsage()
    return TokenUsage(
        input_tokens=int(raw.get("input") or 0),
        output_tokens=int(raw.get("output") or 0),
        reasoning_tokens=int(raw.get("reasoning") or 0),
        cached_tokens=int(raw.get("cached") or 0),
    )


def _spend_of(raw: Any) -> list[EmbeddingSpend]:
    """The turn's embedding calls, one `EmbeddingSpend` each.

    `model` stays `None` on the backends nobody invoices, and then `usage` is
    `None` too: the call is counted and the price is NOT invented. That is the
    rule `retrieve()` already applies on this side, carried across the wire
    unchanged — reading a missing model as «free» would be the same silence
    issue #145 paid for.
    """
    if not isinstance(raw, list):
        return []
    spend: list[EmbeddingSpend] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        model = item.get("model")
        spend.append(
            EmbeddingSpend(
                model=str(model) if model else None,
                usage=_usage_of(item.get("usage")) if model else None,
                variants=int(item.get("variants") or 1),
            )
        )
    return spend


def _geocoding_of(raw: Any) -> list[GeocodeCall]:
    """The turn's geocoder calls, one `GeocodeCall` each — `_spend_of`'s sibling.

    A missing key is an empty list, on purpose: an agent image older than wave
    91 sends no `geocoding` at all and it must keep entering, because the two
    images roll out separately and the cable is not the place that decides
    versions. A malformed item is SKIPPED rather than read as a paid call —
    counting it would bill a tenant for a frame the two ends disagree about.
    `cached` is read as a bool and the counts as ints, field by field and never
    `**raw`, for the reason `_usage_of` gives.
    """
    if not isinstance(raw, list):
        return []
    calls: list[GeocodeCall] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            calls.append(
                GeocodeCall(
                    query_chars=int(item.get("query_chars") or 0),
                    results=int(item.get("results") or 0),
                    cached=bool(item.get("cached")),
                )
            )
        except TypeError, ValueError:
            log.error("agent_geocode_call_unreadable", item=str(item)[:200])
    return calls


def turn_of(event: dict[str, Any]) -> RelayedTurn:
    """The `turn` frame as a turn. See :class:`RelayedTurn`."""
    calls = [
        RelayedCall(
            name=str(c.get("name") or ""),
            arguments=c.get("arguments") if isinstance(c.get("arguments"), dict) else {},
            result=c.get("result") if isinstance(c.get("result"), dict) else {},
        )
        for c in (event.get("calls") or [])
        if isinstance(c, dict)
    ]
    return RelayedTurn(
        answer=str(event.get("answer") or ""),
        backend=str(event.get("backend") or ""),
        model=str(event.get("model") or ""),
        usage=_usage_of(event.get("usage")),
        calls=calls,
        truncated=bool(event.get("truncated")),
        empty=bool(event.get("empty")),
        embedding=_spend_of(event.get("embedding")),
        geocoding=_geocoding_of(event.get("geocoding")),
        trace_id=str(event.get("trace_id") or ""),
    )


def turn_body(
    *,
    principal,
    model,
    question: str,
    history: list[dict],
    session_id: str,
    request_id: str,
    show_citations: bool,
    turn_token: str = "",
    mode: str = "chat",
    geocodes_left: int | None = None,
) -> dict[str, Any]:
    """The body of `POST /internal/chat/stream`, field by field.

    Explicit and never a `model_dump()` of something else, for the reason the
    other side builds its `TurnRequest` explicitly: the two ends are one contract
    written twice, and a field that travels by accident is a field nobody
    decided. `test_agent_cable.py` crosses this against the reader over there.
    """
    return {
        "tenant_id": principal.tenant_id,
        "user_id": principal.user_id,
        "role": str(principal.role),
        "locale": principal.locale,
        # The model the panel chose for this plan, plus the reserve to fall back
        # to when the provider retires it. Resolved on THIS side (issue #99) so
        # the row is priced with the same answer the call was made with.
        "model": model.served,
        "fallback_model": model.fallback,
        "show_citations": show_citations,
        "question": question,
        "history": history,
        # Propagated and never regenerated: it is what joins a line of the
        # agent's log to the request that caused it.
        "request_id": request_id,
        "session_id": session_id,
        # A string THIS side signed for this turn (`auth.mint_studio_turn`): what
        # lets `flight_requirements` over there read the weather and the airspace
        # of a point through `/v1/geo/*` as this tenant. Empty when no key is
        # configured, and the tool degrades — see `config.agent_turn_secret`.
        "turn_token": turn_token,
        # How the answer will be RECEIVED (#341): `chat` is painted by the panel
        # in Markdown; `voice` is «Preguntar», printed as plain text and read
        # aloud, so the agent swaps its reading block and its output guard grows
        # the spoken shapes. The agent folds anything else to `chat`.
        "mode": mode,
        # What is left of the studio's monthly geocodings (#612, D7), counted HERE because
        # the agent's role cannot read the usage rows. `None` = no ceiling.
        "geocodes_left": geocodes_left,
    }


async def relay_turn(
    base_url: str,
    body: dict[str, Any],
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    gateway: GatewayRoute | None = None,
    byok: ByokRoute | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream one turn from the agent, frame by frame, parsed.

    Yields the events of `aerset_domain.agent_events` as dictionaries — the
    six public ones plus the internal `turn`, which the caller intercepts and
    never forwards.

    Raises :class:`AgentUnreachable` only BEFORE the first frame. After that the
    generator ends: a stream that dies halfway is the caller's to report as an
    `error` event, because by then the 200 is already on the wire.

    `transport` is the test seam and the shape is the one this repository already
    uses for the same problem (`createRenewal`'s `fetch?`): the DEFAULT is the
    real one, so no caller in the product passes anything and the decision cannot
    be made by omission. A double injected here replaces the network and nothing
    else — the client, the timeouts, the frame reader and the parser are the
    product's, which is the only placement that measures this module.
    """
    url = base_url.rstrip("/") + "/internal/chat/stream"
    # The studio's key for THIS turn travels in a header, never in the body (aerset#610).
    headers = {AGENT_KEY_HEADER: gateway.key} if gateway is not None else {}
    # The studio's OWN provider key (#612): headers too, and never alongside the gateway key,
    # because a BYOK turn is not routed through our credits at all.
    if byok is not None:
        headers = byok.headers()
    headers = headers or None
    # The reader's language, for the sentence the exception carries. The body is
    # what the API itself built from the principal, so this is not a new source.
    reader = resolve_locale(body.get("locale"), where="agent_link.relay_turn")
    try:
        async with (
            httpx2.AsyncClient(timeout=TIMEOUT, transport=transport) as client,
            client.stream("POST", url, json=body, headers=headers) as response,
        ):
            if response.status_code != 200:
                # Read it before raising: the agent answers a contract
                # mismatch as `application/problem+json` with a `code`, and
                # that body is the whole of the diagnosis. A 422 here is OUR
                # bug — the two ends disagree about the shape — so it is
                # logged loudly rather than counted as a bad minute.
                detail = (await response.aread())[:400].decode(errors="replace")
                raise AgentUnreachable(f"agent answered {response.status_code}: {detail}", reader)
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    # Blank lines separate frames and anything else is not
                    # ours. Skipped rather than raising: a proxy that adds a
                    # comment line must not kill a turn.
                    continue
                raw = line[5:].strip()
                if not raw:
                    continue
                try:
                    yield parse_event(raw)
                except ValueError, json.JSONDecodeError:
                    # A frame we cannot read is a frame we do not forward.
                    # It is logged because it can only be a version skew
                    # between the two images, which is a deploy problem and
                    # not a user's.
                    log.error("agent_frame_unreadable", frame=raw[:200])
    except httpx2.HTTPError as exc:
        raise AgentUnreachable(f"agent transport failure: {exc}", reader) from exc
