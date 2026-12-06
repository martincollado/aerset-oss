# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE vocabulary of the assistant's stream, written once.

Three parties speak it and none of them may drift from the others:

* ``apps/agent`` emits it, turn by turn, from the engine (Pydantic AI since
  wave 89).
* ``apps/api`` relays it to the web island and the phone, adding ``session``
  first and turning ``turn`` into ``done`` once the row is written — until the
  ``INSERT`` happens the ``message_id`` does not exist and a thumb against it
  would be a 404.
* ``apps/web`` (``AgentPanel.tsx``) and ``apps/mobile`` (``assistant/stream.ts``)
  consume the PUBLIC half of it. They are read as text by
  ``test_agent_sse_vocabulary.py`` so a renamed field goes red here before it
  goes silent in a browser.

Two halves, on purpose:

* **Public** — what a client sees: ``session``, ``call``, ``sources``, ``delta``,
  ``ask``, ``done``, ``error``. Six were exactly the ones the dossier of
  2026-09-11 measured in ``AgentPanel.tsx:1327-1352``; ``ask`` is the seventh
  (wave 92, 2026-09-17): a QUESTION the assistant puts to the reader with a
  short list of options, so the screen can paint them as chips instead of the
  reader typing «urbano» from a paragraph. The owner's ask, verbatim: «que el
  agente pueda crear al vuelo formulario de preguntas que la UI interprete y
  pinte bien». It is emitted by the ``ask_user`` tool, BEFORE the text of the
  turn, and answering a chip is sending its label as the next message — there
  is no second channel, so a transcript reads the same whether a chip or the
  keyboard answered.
* **Internal** — what the agent hands the API and the API never forwards:
  ``turn``. It carries everything ``_persist_turn`` and ``record_usage`` need
  (answer, usage, model, calls, citations, trace id) so the AUTHORITY over
  persistence and price stays in the API, which is the reason the split is
  safe.

Wire format is SSE, ``data: <json>\\n\\n`` per event, no ``event:`` line — the
shape ``routes/agent.py`` has served since wave 47 and the clients parse.
"""

from __future__ import annotations

import json
from typing import Any, Literal, TypedDict

PublicEventType = Literal["session", "call", "sources", "delta", "ask", "done", "error"]
InternalEventType = Literal["turn"]

#: The seven events a client may receive, in the order they can appear.
PUBLIC_EVENT_TYPES: tuple[PublicEventType, ...] = (
    "session",
    "call",
    "sources",
    "delta",
    "ask",
    "done",
    "error",
)


class Source(TypedDict):
    """One corpus passage the answer may cite. ``n`` is the number the model saw
    and the reader sees: the same ``[2]`` on both sides."""

    n: int
    title: str
    source: str
    url: str
    doc_type: str
    vintage: str


class SessionEvent(TypedDict):
    type: Literal["session"]
    session_id: str


#: Where a tool call is. ``running`` goes out when the call STARTS and the same
#: ``id`` comes back ``done`` or ``failed`` when it ends, so a reader watches the
#: work instead of learning about it afterwards (wave 93, the owner's «que veo
#: qué haces en cada momento»).
#:
#: ``failed`` is NOT «the tool found nothing»: that is an ordinary ``done`` with
#: an empty payload. It means the call could not be made at all, which is the
#: distinction this repository keeps paying for.
CallState = Literal["running", "done", "failed"]


class CallEvent(TypedDict):
    """A tool call, as it happens. When the reader is shown citations — and always on
    a VOICE turn, where «Rodando» paints it as progress (`voice_ask_events.py`).

    ``shared`` says whether the tool read shared (community) data.

    **``id``, ``state`` and ``ms`` were added in wave 93 and the event is now
    emitted TWICE per call** — once on ``running`` and once on the result. It is
    additive on purpose: a client that reads only ``name`` sees the same list it
    always saw, one entry per call, because it keyed on the name and both frames
    carry it. A client that reads ``state`` can paint the work in progress.

    ``id`` is the provider's call id and the thing to key on: one turn can call
    the same tool three times — 1,63 corpus searches per turn measured in #145 —
    and keying on the name would collapse them into one row that flickers.
    """

    type: Literal["call"]
    name: str
    shared: bool
    #: The provider's tool-call id. Stable across the two frames of one call.
    id: str
    state: CallState
    #: Milliseconds the call took, on a terminal state. ``0`` while running.
    ms: int


class SourcesEvent(TypedDict):
    type: Literal["sources"]
    sources: list[Source]


class DeltaEvent(TypedDict):
    type: Literal["delta"]
    text: str


class AskOption(TypedDict):
    """One answer the reader can pick. ``value`` is what travels back as the next
    message and ``label`` is what the chip shows; today they are the same
    string, and they are two fields so a future short value under a long label
    is an additive change and not a new event."""

    value: str
    label: str


class AskEvent(TypedDict):
    """The assistant asks, with options (wave 92).

    Emitted by the ``ask_user`` tool, at most once per turn, BEFORE the answer's
    text — the text restates the question so a transcript reopened months later
    still reads as a question. ``free_text`` says whether a typed answer is also
    fine (a weight, a model name) or the options are the whole vocabulary (an
    environment, «abierta» or «específica»). A client that ignores this event
    loses nothing but the chips: the question is in the ``delta`` too.
    """

    type: Literal["ask"]
    question: str
    options: list[AskOption]
    free_text: bool


class ToolCallRecord(TypedDict):
    """What ``done`` tells the reader about one tool call, and what the row
    persists: the name and the arguments, never the raw result."""

    name: str
    arguments: dict[str, Any]


class DoneEvent(TypedDict):
    type: Literal["done"]
    session_id: str
    message_id: str
    backend: str
    truncated: bool
    calls: list[ToolCallRecord]


class ErrorEvent(TypedDict):
    type: Literal["error"]
    message: str


class Usage(TypedDict):
    """Tokens of ONE turn, summed over every model request it took. Mirrors
    ``aerset_domain.costs.TokenUsage``; ``reasoning`` is billed as output."""

    input: int
    output: int
    reasoning: int
    cached: int


class ToolCallFull(TypedDict):
    """The internal record of a tool call: with its result, for the audit the
    API persists and the bench reads."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class EmbeddingCall(TypedDict):
    """One call to the embeddings provider, in the terms the biller needs.

    Mirrors ``aerset_domain.retrieval.EmbeddingSpend`` field for field, so the
    API's ``record_embedding_spend`` reads it without reinterpreting anything.
    ``model`` is ``None`` on the backends nobody invoices (``dev``, ``bge-m3``,
    ``ollama``, ``tei``) and then ``usage`` is ``None`` too: the call is counted
    and the price is NOT invented.
    """

    model: str | None
    usage: Usage | None
    #: How many texts went in one request: 1 normally, 2 when the bilingual
    #: dictionary of #218 fired.
    variants: int


class GeocodeCall(TypedDict):
    """One PAID call to the geocoder, in the terms the biller needs and no more.

    The agent resolves a place name to a point in-process (Google Geocoding,
    `apps/agent/.../geo.py`) and REPORTS it here; the API bills it as
    ``geocode_lookup`` with ``record_metered`` — the same split as
    :class:`EmbeddingCall`, for the same reason: the agent's role has no
    ``INSERT`` on ``usage_events`` (migration 0129) and the price is the API's.

    **The query itself does not travel.** It is a person's words and this frame
    reaches the API's log; what the biller needs is that a call happened, not
    what was typed. ``query_chars`` is enough to see abuse without keeping it.
    ``cached`` is ``True`` when the in-process cache answered and no request left
    the pod — the API writes NO row for those: nothing was bought.
    """

    query_chars: int
    results: int
    cached: bool


class TurnEvent(TypedDict):
    """The agent's final word on a turn. Internal: the API turns it into
    ``done`` after persisting, and into ``record_usage`` after pricing."""

    type: Literal["turn"]
    answer: str
    backend: str
    model: str
    usage: Usage
    calls: list[ToolCallFull]
    citations: list[Source]
    truncated: bool
    empty: bool
    #: What embedding the retrieval of THIS turn bought, one entry per call to
    #: the provider — measured at 1,63 per turn in #145, because the model
    #: refines its query across rounds.
    #:
    #: **It travels instead of being written here, and that is the whole point of
    #: the split.** `usage_events.tenant_id` is `NOT NULL` with a foreign key to
    #: `organization`, `costs.price_for` is the API's authority, and the agent's
    #: database role has no `INSERT` at all (migration 0129). So the agent
    #: REPORTS and the API BILLS, with `record_embedding_spend`.
    #:
    #: Empty is a legitimate state and NOT «it was free»: a turn the model
    #: answered without searching buys no embedding. What must never happen is a
    #: turn that DID search reporting nothing — that is the `agent_embedding`
    #: rule of «Costes» (the spend is counted even when the answer never
    #: arrives) going silent, and it is why this rides on the turn instead of
    #: hanging off the answer.
    embedding: list[EmbeddingCall]
    #: What geocoding the turn bought, one entry per call to the geocoder —
    #: cached answers included, flagged, so the API can tell «resolved from
    #: memory» from «resolved for money». Same split as `embedding`: the agent
    #: reports, the API bills (`record_metered`, kind `geocode_lookup`). Empty is
    #: the ordinary state: a turn with no place in it geocodes nothing.
    geocoding: list[GeocodeCall]
    #: The OpenTelemetry trace id of the turn (hex), so a thumb can reach the
    #: LangSmith run. Empty when tracing is off.
    trace_id: str


PublicEvent = (
    SessionEvent | CallEvent | SourcesEvent | DeltaEvent | AskEvent | DoneEvent | ErrorEvent
)
InternalEvent = CallEvent | SourcesEvent | DeltaEvent | AskEvent | TurnEvent | ErrorEvent


def sse(event: PublicEvent | InternalEvent) -> str:
    """One SSE frame. ``ensure_ascii=False`` because the answers are Spanish and
    a frame full of ``\\u00f1`` is bytes nobody asked for."""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def parse(data: str) -> dict[str, Any]:
    """The inverse of :func:`sse` for the ``data`` of one frame. Raises on
    anything that is not an object with a ``type``: a frame without a type is a
    bug on the emitting side, not something to relay."""
    obj = json.loads(data)
    if not isinstance(obj, dict) or "type" not in obj:
        raise ValueError("an agent event is an object with a `type`")
    return obj
