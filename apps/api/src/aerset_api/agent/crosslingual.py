# SPDX-License-Identifier: AGPL-3.0-or-later
"""Re-export of `aerset_domain.crosslingual`, which is where this now lives.

It went down to the domain in wave 89 lane C, along with `retrieval.py`: the
assistant's engine moves to `apps/agent` and the API keeps the wire, so the
retrieval both sides run cannot belong to either of them. Nothing changed but
the address — the dictionary, its rule and the `#218` measurements are the same
bytes in the new file.

**Who still imports THIS address, measured over the tree on 2026-09-17**:
`aerset_api.agent.retrieval` (itself a shim), `apps/api/tests/
test_bilingual_corpus.py` and `apps/api/tests/test_night_flight_retrieval.py`.

**It goes away in wave 90**, when the engine's move rewrites those imports.
"""

from aerset_domain.crosslingual import EASA_TERMS, english_terms, fold

__all__ = ["EASA_TERMS", "english_terms", "fold"]
