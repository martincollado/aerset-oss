# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a turn is allowed to know about who is asking — the CONTRACT of wave 89.

Frozen on purpose: the identity here comes from the API's authenticated
principal and travels in the request the API signs; a tool never receives it as
an argument, so the model cannot point a tool at somebody else's data. Same
property ``ToolContext`` had in ``aerset_api/agent/tools.py``.

Lane 89b owns this module (fills ``build_deps``); lane 89a builds the session
and calls it. The shapes below are fixed for both.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.agent_events import AskEvent, Source
from aerset_domain.ai_gateway import GatewayRoute
from aerset_domain.byok import ByokRoute
from aerset_domain.language import DEFAULT_LOCALE, Locale

#: How the answer will be RECEIVED. ``chat`` is painted by the studio's panel, which
#: renders Markdown; ``voice`` is «Preguntar» in «Rodando» (#341): printed as plain
#: text on a card and read ALOUD to a pilot mid-flight, so the prompt asks for short
#: spoken prose and the output guard adds the spoken surface's own shapes
#: (``aerset_domain.no_promises.SPOKEN``). Anything else on the wire is ``chat``.
TurnMode = Literal["chat", "voice"]


@dataclass(frozen=True)
class TurnRequest:
    """One turn as the API hands it over ``POST /internal/chat/stream``.

    ``history`` is the last ``HISTORY_TURNS`` rows of ``agent_messages``, oldest
    first, each ``{"role": "user" | "assistant", "content": str}`` — the API
    keeps the transcript; this service never stores one.
    """

    tenant_id: str
    user_id: str
    role: str
    locale: Locale
    #: The model the panel chose for this plan (``served_model_for``), and the
    #: reserve to fall back to when it is retired (a 404).
    model: str
    fallback_model: str
    show_citations: bool
    question: str
    history: list[dict[str, str]]
    #: The API's ``x-request-id``, propagated and never regenerated.
    request_id: str
    session_id: str
    #: A string the API signed for THIS turn (``auth.mint_studio_turn``): what
    #: lets ``flight_requirements`` read the weather window and the airspace over
    #: a point through ``/v1/geo/*`` as this tenant, for five minutes, GET only.
    #: Empty means the API has no key configured and the tool answers without
    #: the sky — a legitimate, degraded state and never an error here.
    turn_token: str = ""
    #: See ``TurnMode``. Optional on the wire: an API older than #341's voice mode
    #: sends nothing and the turn is the chat it always was.
    mode: TurnMode = "chat"
    #: Paid geocodings the studio may still make THIS month, computed by the API (the
    #: agent's role cannot read the month's usage rows), or ``None`` for no ceiling
    #: (#612, D7). One call that leaves the pod weighs one; the tool counts the ones it
    #: makes in this turn against it, since the number is a photograph taken at the start.
    geocodes_left: int | None = None


@dataclass(frozen=True)
class AgentDeps:
    """Injected into every tool through ``RunContext[AgentDeps]``."""

    #: This service's OWN connection (role ``aerset_agent``), with the tenant
    #: and user context already set by ``aerset_agent.db.session_for``.
    session: AsyncSession
    tenant_id: str
    user_id: str
    role: str
    locale: Locale = DEFAULT_LOCALE
    show_citations: bool = True
    request_id: str = ""
    #: See ``TurnRequest.turn_token``. Carried, never minted here.
    turn_token: str = ""
    #: See ``TurnMode``: decides the prompt's reading block and the output guard.
    mode: TurnMode = "chat"
    #: See ``TurnRequest.geocodes_left``.
    geocodes_left: int | None = None
    embeddings_backend: str = "gemini"
    embeddings_url: str = ""
    embeddings_api_key: str = ""
    #: The studio's AI-gateway route for THIS turn (aerset#610), or None (direct). Carries
    #: the studio's virtual key: excluded from repr and comparison so it reaches no dump.
    gateway: GatewayRoute | None = field(default=None, repr=False, compare=False)
    #: The studio's OWN provider key for THIS turn (#612), or None (the platform pays).
    #: Excluded from repr and comparison, like the gateway key.
    byok: ByokRoute | None = field(default=None, repr=False, compare=False)
    #: The corpus citations retrieved in THIS turn, in order and without
    #: repeats. Mutable inside a frozen dataclass on purpose: built once per
    #: turn, so the numbering the model sees is the numbering the reader sees.
    citations: list[Source] = field(default_factory=list)
    #: The questions the `ask_user` tool put to the reader in THIS turn (wave
    #: 92). Same mutability argument as `citations`: written by the tool, read by
    #: the engine to emit the `ask` event and to fall back to the question as the
    #: turn's text when the model, having asked, writes nothing else.
    asks: list[AskEvent] = field(default_factory=list)


def build_deps(
    request: TurnRequest,
    session: AsyncSession,
    *,
    embeddings_backend: str,
    embeddings_url: str,
    embeddings_api_key: str,
    gateway: GatewayRoute | None = None,
    byok: ByokRoute | None = None,
) -> AgentDeps:
    """The one place a ``TurnRequest`` becomes an ``AgentDeps``. Lane 89b."""
    return AgentDeps(
        session=session,
        tenant_id=request.tenant_id,
        user_id=request.user_id,
        role=request.role,
        locale=request.locale,
        show_citations=request.show_citations,
        request_id=request.request_id,
        turn_token=request.turn_token,
        geocodes_left=request.geocodes_left,
        mode=request.mode,
        embeddings_backend=embeddings_backend,
        embeddings_url=embeddings_url,
        embeddings_api_key=embeddings_api_key,
        gateway=gateway,
        byok=byok,
    )
