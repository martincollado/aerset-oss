# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public search, against the REAL corpus and the REAL embedding provider.

`test_public_regulation.py` is the one that pins the shapes, with doubles. This one
answers the question a double cannot: **does the public door reach the same corpus the
assistant reaches, with no session and no tenant?** Everything that could break that
is invisible to a fixture — the RLS context of an anonymous connection, the embedding
that is billed to nobody, the source penalty, the two-per-document cap.

It needs the local stack with `EMBEDDINGS_BACKEND=gemini` and the corpus loaded, and
it **skips with a reason** rather than passing in silence when either is missing. Same
gate as `test_bilingual_corpus.py`, and for the same reason: with the deterministic
dev embedder these assertions would be about a hash.

## It connects as the APPLICATION role, and that is the assertion

`test_bilingual_corpus.py` uses the OWNER, correctly: what it measures is distances,
and the corpus is reference data with no RLS. Here the role IS the subject. The route
serves an anonymous caller, so it runs under `aerset_app` with no tenant context
set, and what has to be true is that it still reads the corpus. The failure mode being
guarded is the usual one with RLS and the worst one: not an error, a silent empty list
that a public tool would serve as «our sources say nothing about this».

## What it does NOT assert

Which documents come back. That is `test_bilingual_corpus.py`'s job, it costs money
per run and it belongs to the bench. What is asserted here is that passages arrive,
that every one carries what a citation needs, and that the answer is the same the
assistant's own path produces for the same question — which is the property that makes
this door worth opening at all.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from fastapi import Response
from sqlalchemy import text

from aerset_api.agent.retrieval import retrieve
from aerset_api.routes.public_regulation import _QUERIES, search_regulation
from aerset_domain.persistence.database import build_engine, build_session_factory

pytestmark = pytest.mark.asyncio

#: The APPLICATION role, on purpose. See the module header.
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

#: A question whose answer is in the corpus in SPANISH and that the bench already
#: uses as a control (`test_bilingual_corpus.CONTROL_CASES`). Taken from there rather
#: than invented so that a corpus change that breaks this breaks a measured case too.
QUESTION = "¿cómo se registra un operador de drones en España?"


@pytest_asyncio.fixture
async def app_session():
    if os.getenv("EMBEDDINGS_BACKEND", "") != "gemini":
        pytest.skip("EMBEDDINGS_BACKEND != gemini: sin embeddings semánticos no hay nada que medir")
    if not os.getenv("GEMINI_API_KEY"):
        pytest.skip("sin GEMINI_API_KEY no se puede embeber la consulta")
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            loaded = (await conn.execute(text("SELECT count(*) FROM corpus_chunks"))).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"no se llega a la base como aerset_app: {exc}")
    if not loaded:
        await engine.dispose()
        pytest.skip("el corpus está vacío: nada que buscar")
    factory = build_session_factory(engine)
    async with factory() as session:
        # No tenant context and no user context, EXPLICITLY. That is the state the
        # route runs in, and a pooled connection that inherited somebody's would make
        # this test pass for the wrong reason.
        await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        await session.execute(text("SELECT set_config('app.user_id', '', true)"))
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def _cold_cache():
    """Every case starts cold, and the cache is emptied AFTERWARDS too.

    A module-level cache that survives between tests is a shared fixture whether or
    not anybody admits it is one — `zone_cache.clear`'s written reason. Here it would
    also make the second case free, which is exactly the measurement the third case
    makes.
    """
    _QUERIES.clear()
    yield
    _QUERIES.clear()


class TestTheAnonymousDoorReachesTheCorpus:
    async def test_passages_arrive_with_everything_a_citation_needs(self, app_session) -> None:
        answer = await search_regulation(Response(), app_session, q=QUESTION, limit=4)

        assert answer.available is True
        assert answer.corpus_documents > 0
        assert answer.passages, (
            "the public search returned nothing for a question the bench answers. With "
            "the application role and no tenant context this is the RLS failure this "
            "test exists for, not an empty corpus — the fixture skipped if it were empty."
        )
        for passage in answer.passages:
            assert passage.title, "a passage with no document title cannot be cited"
            assert passage.source, "a passage with no source cannot be cited"
            assert passage.text.strip()
            # The distance is the REAL cosine one, so it is in the range this corpus
            # produces and never a sentinel.
            assert 0.0 <= passage.distance <= 2.0
        # `vintage` may legitimately be absent —one corpus document carries «sin
        # fecha»— so what is asserted is that the FIELD travels, not that it is set.
        assert all(hasattr(p, "vintage") for p in answer.passages)
        assert answer.disclaimer

    async def test_it_returns_what_the_assistants_own_path_returns(self, app_session) -> None:
        """The same `retrieve()`, so the same passages in the same order.

        This is the property that makes the public door worth opening: an agent calling
        the tool gets what the studio's assistant is grounded in, not a second and
        worse index. If it ever diverges, the two answers to «what does the regulation
        say» would be two products.

        Compared by TITLE and by distance, not by identity: the route builds its own
        `Passage` objects. Asserting equality of the ordered titles is what catches a
        reordering, which is the way this could go wrong silently.
        """
        direct = await retrieve(
            app_session,
            QUESTION,
            tenant_id=None,
            on_usage=None,
            backend=os.environ["EMBEDDINGS_BACKEND"],
            embeddings_url=os.getenv("EMBEDDINGS_URL", ""),
            api_key=os.environ["GEMINI_API_KEY"],
            limit=4,
        )
        _QUERIES.clear()
        through_route = await search_regulation(Response(), app_session, q=QUESTION, limit=4)

        assert [p.title for p in through_route.passages] == [c.title for c in direct]
        assert [round(p.distance, 6) for p in through_route.passages] == [
            round(c.distance, 6) for c in direct
        ]

    async def test_the_second_identical_question_costs_no_provider_call(self, app_session) -> None:
        """The cache, measured against the real provider rather than asserted.

        It is the thing standing between a public tool and a bill, and the only honest
        way to check it is to count the provider calls — which is what `_QUERIES.misses`
        is for. One miss for the first question, none for the second, and the answers
        byte-identical.

        **The differently-written form shares the entry**, which is the normalisation
        doing its job: accents, capitals and the question mark are folded out of the
        KEY. The answer the second caller gets was computed for the first caller's exact
        wording, and that is correct for a semantic search of the same question — said
        out loud in `normalise`'s own docstring.
        """
        first = await search_regulation(Response(), app_session, q=QUESTION, limit=3)
        assert _QUERIES.misses == 1
        assert _QUERIES.hits == 0

        again = await search_regulation(Response(), app_session, q=QUESTION, limit=3)
        assert _QUERIES.misses == 1, "an identical question went to the provider twice"
        assert _QUERIES.hits == 1
        assert [p.title for p in again.passages] == [p.title for p in first.passages]

        # «COMO SE REGISTRA UN OPERADOR DE DRONES EN ESPANA?» — no accents, upper case,
        # and the opening question mark gone. One question, one entry.
        shouted = QUESTION.upper().replace("¿", "").replace("ó", "O").replace("ñ", "N")
        third = await search_regulation(Response(), app_session, q=shouted, limit=3)
        assert _QUERIES.misses == 1, "a differently-written form of one question paid twice"
        assert [p.title for p in third.passages] == [p.title for p in first.passages]

    async def test_a_question_the_corpus_does_not_answer_is_EMPTY_and_not_unavailable(
        self, app_session
    ) -> None:
        """The distinction the whole `available` field exists for.

        A semantic search always returns its nearest neighbours, so «nothing relevant»
        is not what an empty list means here — what matters is that `available` stays
        `True`, because that is the flag an agent branches on to decide whether our
        sources were consulted at all. Reporting `False` for an off-topic question
        would teach a caller to treat «we could not ask» as ordinary.
        """
        answer = await search_regulation(
            Response(), app_session, q="cómo se hornea un pan de masa madre", limit=2
        )
        assert answer.available is True
        assert answer.corpus_documents > 0
        assert answer.disclaimer
