# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the inherited heading bought `vuelo-nocturno-que-exige` (issues #230, #233).

The bench of #230 left ONE gap and it was a retrieval gap, not a coverage gap:
the three documents that carry «equipar luces para control de altitud y vuelo
nocturno» did not enter the top 6, and what entered were the standard scenarios
at 0,225. #230 diagnosed it and deliberately changed nothing; this file was the
diagnosis pinned, and it said in its own docstring that it would **turn red the
day somebody improved the chunking**. It did, on 2026-08-19, and this is the
re-measurement it asked for.

**The cause was the CHUNK and it is the one thing that moved.** The passage
lives inside a 1.198-character enumeration of the technical requirements of
class markings C2 and C3, cut by size and, until #233, with no heading carried
into the children: the chunk's vector was «requisitos técnicos del marcado de
clase» and not «vuelo nocturno». Since #233 every child chunk of a split section
inherits its heading, so that chunk now opens with `Subcategoría A2` (and its
twin with `Subcategoría A3`).

Measured against the local corpus, both sides with `gemini-3.5-flash-lite` and
the same 26 documents / 3.142 chunks:

| | 2026-08-17 (no heading) | 2026-08-19 (inherited heading) |
|---|---|---|
| the chunk asked with ITS own sentence | 0,399 · position 1.029 of 3.142 | **0,3541 · position 341** |
| expected documents in the top 6 | none of the three | **«Temario oficial de formación A1/A3», positions 1 and 4** |
| gap between the sixth and the seventh | 0,0020 | 0,0003 |
| the dictionary of #218 | does not fire | does not fire |

Two things that did NOT change and are asserted so they keep not changing:

1. **It is still not vocabulary.** The dictionary of #218 does not fire on any
   spelling of this question, and by its own rule it may not: only a term whose
   AUTHORITATIVE source in THIS corpus is in English gets in, and night flight is
   Spanish through and through (AESA, RD 517/2024, Reg. 2019/945).
2. **The cut is still tight, and that is still the argument against touching the
   ranking.** The seventh sits three ten-thousandths behind the sixth, so a wider
   `limit` or a smaller `_MAX_POR_DOCUMENTO` would still be a change to EVERY
   query in the product to move one — the rule of #218 that separates a
   retrieval improvement from moving everything for one case.

What is deliberately NOT asserted is a bench score. Three identical passes gave
23/32, 20/32 and 18/32 before and 21/32, 20/32 and 21/32 after: the model is not
deterministic at `temperature = 0.2` and a case-count assertion here would be a
coin toss wearing a test's clothes. What this file measures is the retrieval,
which has no model in it.

It needs the local stack with `EMBEDDINGS_BACKEND=gemini` and the corpus loaded.
It skips —never passes in silence— if either is missing.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.agent.crosslingual import english_terms
from aerset_api.agent.retrieval import retrieve
from aerset_api.tenancy import record_embedding_spend
from aerset_domain.embeddings import get_embedder
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

async_case = pytest.mark.asyncio

#: The search the model writes for the bench question, observed IDENTICAL in
#: three real turns with `DEFAULT_MODEL` on 2026-08-17. It is what gets embedded,
#: so it and not the question is what the window is measured against.
MODEL_QUERY = "vuelo nocturno categoria abierta dron"

#: The bench question itself, for the half that asks whether the dictionary fires.
BENCH_QUESTION = "¿Qué necesita un dron para poder volar de noche en categoría abierta?"

#: The three documents the case accepts (any-of).
EXPECTED_DOCUMENTS = (
    "Categoría abierta A1/A2/A3 — operaciones y límites",
    "Temario oficial de formación A1/A3",
    "Reglamento Delegado (UE) 2019/945",
)

#: The literal quote the bench case is validated against.
QUOTE = "equipar luces para control de altitud y vuelo nocturno"

#: What the chunk holding the quote answered to its own sentence BEFORE #233,
#: and what it answers now. The assertions below are written against the middle
#: ground on purpose: an exact number would fail on the next re-ingest for
#: reasons that are not a regression, and no number at all would let the whole
#: measurement rot back to where it started.
DISTANCE_BEFORE_233 = 0.399
DISTANCE_AFTER_233 = 0.3541
RANK_BEFORE_233 = 1029
RANK_AFTER_233 = 341


def _requirements() -> None:
    if os.getenv("EMBEDDINGS_BACKEND", "dev") != "gemini":
        pytest.skip("EMBEDDINGS_BACKEND != gemini: sin embeddings semánticos no hay nada que medir")
    if not os.getenv("GEMINI_API_KEY"):
        pytest.skip("sin GEMINI_API_KEY no se puede embeber la consulta")


@pytest_asyncio.fixture
async def corpus():
    """The owner engine and a throwaway tenant, because `retrieve` charges its
    embedding to somebody and `usage_events.tenant_id` is NOT NULL."""
    _requirements()
    engine = build_engine(ADMIN_URL)
    tenant = f"t-noct-{uuid.uuid4().hex[:8]}"
    try:
        async with engine.begin() as conn:
            chunks = (await conn.execute(text("SELECT count(*) FROM corpus_chunks"))).scalar_one()
            if not chunks:
                pytest.skip("corpus local vacío: no hay nada que medir")
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:i,:i,:i)'), {"i": tenant}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tenant}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine, tenant
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :i'), {"i": tenant})
    await engine.dispose()


async def _search(engine, tenant: str, query: str, limit: int = 6):
    session = build_session_factory(engine)()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
    try:
        return await retrieve(
            session,
            query,
            tenant_id=tenant,
            on_usage=record_embedding_spend,
            backend="gemini",
            api_key=os.environ["GEMINI_API_KEY"],
            limit=limit,
        )
    finally:
        await session.rollback()
        await session.close()


def test_the_dictionary_does_not_fire_and_by_its_own_rule_may_not():
    """The half of the diagnosis that #233 did not touch, and the cheapest.

    The rule of #218 lets in only a term whose authoritative source in THIS
    corpus is in English. Night flight is documented here by AESA, by RD
    517/2024 and by Reg. (UE) 2019/945, all of them in Spanish, so this question
    is not a candidate for the dictionary however many English words one could
    think of for it.
    """
    for spelling in (BENCH_QUESTION, MODEL_QUERY, "requisitos vuelo nocturno categoria abierta"):
        assert english_terms(spelling) is None, (
            f"«{spelling}» triggers the dictionary: night flying is Spanish here and "
            "the dictionary is not a list of handy translations"
        )


@async_case
async def test_the_chunk_with_the_quote_carries_its_section_heading(corpus):
    """The mechanism of #233, asserted on what is stored and not on the code.

    Without this the three measurements below could improve for any other
    reason and nobody would know which one — and the fix that produced them
    would be a claim about `chunk_text` rather than about the corpus that is
    being served.
    """
    engine, _ = corpus
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text("SELECT content FROM corpus_chunks WHERE content ILIKE :q ORDER BY ordinal"),
                {"q": f"%{QUOTE}%"},
            )
        ).scalars()
    openings = [c.split("\n\n")[0] for c in rows]
    assert openings, "the chunk holding the literal quote is no longer in the corpus"
    assert all(o.startswith("Subcategoría") for o in openings), (
        f"the chunks of that list start mid-sentence again: {openings}. "
        "If the chunking was reverted, this chapter and the one from #230 need re-reading."
    )


@async_case
async def test_an_expected_document_now_enters_the_window(corpus):
    """The gap of #230 itself, with the query the MODEL writes and not the question.

    Before #233 none of the three documents the case accepts entered the top 6
    and «Temario oficial de formación A1/A3» was the SEVENTH, at 0,2531 against
    the 0,2511 of the sixth slot. It now comes in first.
    """
    engine, tenant = corpus
    chunks = await _search(engine, tenant, MODEL_QUERY)

    titles = [c.title for c in chunks]
    entered = [d for d in EXPECTED_DOCUMENTS if any(t.startswith(d[:40]) for t in titles)]
    assert entered, (
        "none of the three documents of the case makes it into the window: the gap from #230 "
        f"is back and the inherited heading from #233 no longer covers it. Window: {titles}"
    )


@async_case
async def test_the_cut_is_STILL_tight_and_that_still_argues_against_touching_the_ranking(corpus):
    """The seventh is three ten-thousandths behind the sixth.

    That is what says the cut is RIGHT and not broken, and it is why #233 went
    at the chunking instead of at the ranking: the only levers that would move
    the window —a wider `limit`, a smaller `_MAX_POR_DOCUMENTO`— apply to every
    query in the product, so the controls of #218 could not stay intact.
    """
    engine, tenant = corpus
    window = await _search(engine, tenant, MODEL_QUERY, limit=6)
    wider = await _search(engine, tenant, MODEL_QUERY, limit=8)

    assert len(window) == 6
    sixth = window[-1].distance
    assert wider[6:], "the wider window brought nothing new"
    assert min(abs(c.distance - sixth) for c in wider[6:]) < 0.02, (
        f"the seventh is no longer glued to the sixth ({sixth:.4f}): the measurement changed"
    )


@async_case
async def test_the_chunk_is_findable_by_quoting_it_verbatim(corpus):
    """The number that named the cause, re-taken after the re-chunk.

    A passage that cannot be found by quoting it word for word is not going to
    be found by a question — that was the whole diagnosis of #230. With the
    section heading in front of it the same chunk answers its own sentence at
    0,3541 and from rank 341 of 3.142, against 0,399 and rank 1.029 before.

    The thresholds sit between the two measurements on purpose: an exact number
    would go red on the next re-ingest over something that is not a regression,
    and no number at all would let this rot back to where it started.
    """
    engine, _ = corpus
    embedder = get_embedder("gemini", "", api_key=os.environ["GEMINI_API_KEY"])
    (vector,) = await embedder.embed([QUOTE])

    async with engine.begin() as conn:
        distance = (
            await conn.execute(
                text(
                    "SELECT min(c.embedding <=> CAST(:q AS vector)) FROM corpus_chunks c "
                    "WHERE c.content ILIKE :quote"
                ),
                {"q": str(vector), "quote": f"%{QUOTE}%"},
            )
        ).scalar()
        assert distance is not None, (
            "the chunk holding the literal quote is no longer in the corpus"
        )
        rank = (
            await conn.execute(
                text(
                    "SELECT count(*) + 1 FROM corpus_chunks c "
                    "WHERE (c.embedding <=> CAST(:q AS vector)) < :d"
                ),
                {"q": str(vector), "d": distance},
            )
        ).scalar()

    midpoint = (DISTANCE_BEFORE_233 + DISTANCE_AFTER_233) / 2
    assert float(distance) < midpoint, (
        f"the chunk carrying the quote answers at {float(distance):.4f} from its own sentence, "
        f"above the midpoint between the {DISTANCE_BEFORE_233} from before #233 and "
        f"the {DISTANCE_AFTER_233} from after it: the chunking got worse"
    )
    assert int(rank) < (RANK_BEFORE_233 + RANK_AFTER_233) // 2, (
        f"the chunk sits at rank {rank} and before #233 it was at {RANK_BEFORE_233}: "
        "the inherited heading no longer lifts it out of the pile"
    )
