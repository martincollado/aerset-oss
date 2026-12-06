# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset's assistant, as its own service.

Everything that used to live in ``apps/api/src/aerset_api/agent/`` — the chat
turn, the nine tools, the corpus search with its embedding, the briefing, the
prompt, the citations, the empty turn, the retired-model fallback and the
tracing of a turn — lives here since wave 89 (2026-09-17), on Pydantic AI.

The API keeps identity, the quota, the sessions and the price; it talks to this
service over ``httpx2`` and relays the stream. ``docs/decisiones/agente-pydantic-ai-dossier.md``
is the decision and the boundary.
"""
