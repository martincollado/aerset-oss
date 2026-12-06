# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE vocabulary of the PLATFORM assistant's stream, written once.

Three parties speak it and none of them may drift from the others:

* ``apps/agent-admin`` emits it, turn by turn, from its loop.
* ``apps/backoffice-api`` relays the public half, adding ``session`` first and
  turning ``turn`` into ``done`` once the two rows are written — until that
  ``INSERT`` happens the ``message_id`` does not exist and a proposal hanging
  off it would point at nothing.
* ``apps/backoffice-web`` consumes it: ``pages/api/copiloto.ts`` forwards the
  frames untouched and ``components/copiloto/Copiloto.tsx`` paints them.

## It reuses the studio's WORDS on purpose, and only where they mean the same

``session``, ``call``, ``delta``, ``done`` and ``error`` are
:mod:`aerset_domain.agent_events`' names with
:class:`aerset_domain.agent_events.CallEvent`'s own fields, because a step of
work is the same fact on both surfaces and two words for it is how one client
paints a spinner over something that already finished. The frame format is that
module's too (``sse``/``parse``, ``data: <json>\\n\\n``): one wire format, or the
day one of them learns an ``id:`` line only half the product learns it.

What is NOT shared is the rest of the contract, and that is why this is a module
and not an import: the studio's stream carries corpus citations, ``shared`` (did
this tool read community data) and ``ask`` chips; this one carries PROPOSALS,
which the studio has no concept of, and carries no citation at all — this agent
has no corpus behind it, which is why its output guardrail refuses to talk about
regulation.

## THE TEXT ARRIVES IN ONE `delta`, AND THAT IS MEASURED

Same finding as ``apps/agent``'s engine, for the same reason one floor along:
this agent runs an ``OutputGuardrail`` (``engine._stays_in_scope``) that BLOCKS
an answer straying into regulation, and a guardrail runs after the whole text of
an attempt has already been produced. Streaming the sentence token by token
would serve the reader exactly what the guardrail exists to withhold, and no
ordering fixes it — it is a property of the library's event loop, measured
against 2.43.

So what streams LIVE is the ``call``: which panel endpoint the agent is reading
right now, and how long it took. That is what the owner asked for on 2026-09-17
(«que dé más información en streaming de qué está haciendo … cuánto tiempo
llevas haciendo cosas»), and it is also the only half that can honestly travel
early.

## AND THE PROPOSALS STILL ARRIVE LAST, which is the original decision INTACT

``agent-admin/server.py`` opened by arguing that this surface answers with one
JSON because «a proposal that arrived mid-stream would have to be rendered
before the model finished deciding whether to keep it». That argument was about
PROPOSALS and it still stands: they travel inside ``turn``, after the loop is
over, and the panel writes them before it says ``done``. What the argument never
covered is progress, and progress is what this adds.

## What a `call` may carry, and what it may NOT

The NAME of the tool, its state and its duration. Never a result: a tool result
here is cross-tenant data — the contact inbox, every studio's consumption — and
the panel is the only place that decided what those numbers mean.
``ChatOut.tools_used`` already promised «names only, so the panel can say what
was looked at without this service having to publish what came back»; this is
that promise arriving live, and **the field it promised was empty on every turn
until today** (``turn.py`` hard-coded ``tools_used=[]``), which is the vacuity of
#196 written into the contract itself.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from aerset_domain.agent_events import CallState, parse, sse

__all__ = [
    "PUBLIC_EVENT_TYPES",
    "CallEvent",
    "CallState",
    "CopilotoEvent",
    "DeltaEvent",
    "DoneEvent",
    "ErrorEvent",
    "InternalCopilotoEvent",
    "ProposalOut",
    "SessionEvent",
    "TurnEvent",
    "parse",
    "sse",
]

PublicEventType = Literal["session", "call", "delta", "done", "error"]
InternalEventType = Literal["turn"]

#: The five events the browser may receive, in the order they can appear.
PUBLIC_EVENT_TYPES: tuple[PublicEventType, ...] = (
    "session",
    "call",
    "delta",
    "done",
    "error",
)


class SessionEvent(TypedDict):
    """Minted by the PANEL, never by the model and never by the agent: it is the
    key the per-conversation spend ceiling counts against, and a scope the model
    could influence is a ceiling it resets by starting over."""

    type: Literal["session"]
    session_id: str


class CallEvent(TypedDict):
    """What the assistant is looking at, live.

    Mirrors :class:`aerset_domain.agent_events.CallEvent` minus ``shared``,
    which is a studio concept (community data) and has no meaning on a surface
    whose every read is cross-tenant by definition.
    """

    type: Literal["call"]
    #: The provider's call id, so a client keys on the call and not on the name:
    #: one turn can read the same endpoint twice and two rows must not collapse
    #: into one that flickers.
    id: str
    name: str
    state: CallState
    #: Milliseconds the call took. Only on a terminal state; ``0`` while running.
    ms: int


class DeltaEvent(TypedDict):
    """The answer. ONE of these per turn, after the guardrail approved it."""

    type: Literal["delta"]
    text: str


class ProposalOut(TypedDict):
    """One proposal, as the PANEL wrote it — so it carries the row id the button
    needs to seal, which the agent cannot know."""

    id: str
    action: str
    arguments: dict[str, Any]
    draft: str


class DoneEvent(TypedDict):
    """The panel's last word: the rows exist, here is what is waiting.

    ``proposals`` is the panel's list and not the agent's, and empty is the
    ordinary case — most turns propose nothing.
    """

    type: Literal["done"]
    session_id: str
    message_id: str
    proposals: list[ProposalOut]
    #: Every tool this turn read, in order, with what each one took. The same
    #: calls the ``call`` events carried, repeated here so a transcript reopened
    #: later can still say what was looked at — the events are live, this is the
    #: record.
    calls: list[dict[str, Any]]


class ErrorEvent(TypedDict):
    """Something went wrong and the stream is already open, so it cannot be a
    status code. One sentence, for a person."""

    type: Literal["error"]
    message: str


class TurnEvent(TypedDict):
    """The agent's final word. INTERNAL: the back office turns it into ``done``
    after writing the transcript, and never forwards it.

    It is intercepted rather than relayed because it carries what only the
    AUTHORITY may act on — the answer to persist, and the proposals to write
    before anything can be pressed.
    """

    type: Literal["turn"]
    answer: str
    #: What the model proposed, in the agent's own shape: no row id yet, because
    #: the row does not exist until the panel writes it.
    proposals: list[dict[str, Any]]
    #: ``{"name": str, "ms": int}`` per call, in order.
    calls: list[dict[str, Any]]
    #: True when a spend ceiling fired. The answer is then the ceiling sentence
    #: and there is nothing waiting — the panel still writes the turn, because
    #: what a person read is part of the record.
    ceiling: bool


CopilotoEvent = SessionEvent | CallEvent | DeltaEvent | DoneEvent | ErrorEvent
InternalCopilotoEvent = CallEvent | DeltaEvent | TurnEvent | ErrorEvent
