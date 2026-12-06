# SPDX-License-Identifier: AGPL-3.0-or-later
"""Re-export of `aerset_domain.retrieval`, which is where this now lives.

It went down to the domain in wave 89 lane C: the engine moves to `apps/agent`
and the API keeps the wire, so the retrieval BOTH of them run cannot belong to
either. The reasoning, the #145 cost rule and the #218 dictionary travelled with
it; what stayed behind is the authority over `usage_events`, which the API hands
in as `on_usage` (`tenancy.record_embedding_spend`).

**Who still imports THIS address, measured over the tree on 2026-09-17**:
`agent/tools.py`, `agent/generation.py` (for `RetrievedChunk`),
`routes/agent.py`, `routes/public_regulation.py`, and the tests
`test_agent.py`, `test_agent_embedding_cost.py`, `test_bilingual_corpus.py`,
`test_citation_doc_type.py`, `test_night_flight_retrieval.py`,
`test_public_regulation.py` and `test_public_regulation_corpus.py`.

**It goes away in wave 90**, when the engine's move rewrites those imports and
`search_regulation` becomes a client of the internal route.
"""

from aerset_domain.retrieval import (
    _MAX_POR_DOCUMENTO,
    EmbeddingSpend,
    EmbeddingUsageSink,
    RetrievedChunk,
    _source_weight,
    corpus_is_loaded,
    retrieve,
)

__all__ = [
    "_MAX_POR_DOCUMENTO",
    "EmbeddingSpend",
    "EmbeddingUsageSink",
    "RetrievedChunk",
    "_source_weight",
    "corpus_is_loaded",
    "retrieve",
]
