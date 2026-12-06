# SPDX-License-Identifier: AGPL-3.0-or-later
"""Art. 54.5 of Ley 42/2007 reaches the top 6 when the question names a space (#489).

On 2026-10-19 ENAIRE's own label for every natural space and every ZEPA sends the
operator to this article, the owner put the Ley into the corpus for that reason
(#478), and in stg and in pro the article did NOT come out for the questions that
were supposed to reach it:

| query                                                        | chunk 54.5 before | position |
|--------------------------------------------------------------|-------------------|----------|
| «¿Puedo volar un dron en una ZEPA?»                          | 0,405             | 1.449    |
| «¿Necesito autorización para volar sobre un parque natural?» | 0,400             | 1.712    |
| «molestar o inquietar a los animales silvestres con un dron» | 0,316             | 34       |

`glossary.py` has the diagnosis and the rule. This file pins the effect against
the REAL database and the REAL corpus, like `test_bilingual_corpus.py`, because
what is asserted is about vectors: with a double it would check that the glossary
contains what its own file says it contains.

Three halves, and none of them is worth anything alone:

1. **What used to fail finds the article** — in the first 6, for the three
   questions of the report.
2. **What used to work does not get worse.** The questions that do not fire the
   glossary come out IDENTICAL, title by title and distance by distance; and for
   the ones that do fire it, the answer is the previous one with ONE passage
   added and, at most, one repeated place taken, nothing else moves.
3. **A probe that bites**: with the glossary off, the article is out again. A
   bench that passed just the same with the mechanism off would not measure
   anything.

It needs the local stack with `EMBEDDINGS_BACKEND=gemini`, the corpus loaded AND
Ley 42/2007 in it (#478; a clone ingested before that has no article to find). It
skips —never passes in silence— if any of the three is missing.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.agent.retrieval import retrieve
from aerset_api.tenancy import record_embedding_spend
from aerset_domain.glossary import ART_54_5, glossary_terms
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

async_case = pytest.mark.asyncio

#: The three questions of the report, as the owner asked them.
CASES_THAT_USED_TO_FAIL: tuple[str, ...] = (
    "¿Puedo volar un dron en una ZEPA?",
    "¿Necesito autorización para volar sobre un parque natural?",
    "molestar o inquietar a los animales silvestres con un dron",
)

#: Questions whose answer is in Spanish sources that have nothing to do with a
#: protected space. None of them may fire the glossary, and that is why none of
#: them may change its result.
CONTROL_CASES: tuple[str, ...] = (
    "¿cómo se registra un operador de drones en España?",
    "¿qué formación necesito para la subcategoría A2?",
    "¿a qué distancia de un aeródromo puedo volar y a quién tengo que pedir permiso?",
    "¿necesito comunicar algo para volar de noche?",
    "¿qué seguro de responsabilidad civil necesito?",
    "¿Cuándo tengo que hacer un SORA y qué es la evaluación del riesgo operacional?",
    "Ley 42/2007 artículo 54.5",
)

#: Every question of the bench that fires the glossary, plus the report's, plus the
#: same ideas as the MODEL writes them (keywords, not a sentence).
FIRING_CASES: tuple[str, ...] = (
    *CASES_THAT_USED_TO_FAIL,
    "¿Necesito autorización para volar sobre un parque natural y quién la concede?",
    "¿Con cuánta antelación exacta hay que pedir la autorización para sobrevolar un "
    "espacio natural protegido en España?",
    "¿puedo volar sobre un parque natural?",
    "dron zepa sobrevuelo restricciones autorizacion",
    "parque natural autorizacion dron gestor espacio protegido",
    "¿Puedo volar un dron en un espacio de la Red Natura 2000?",
    "¿Puedo grabar fauna silvestre con un dron?",
)


@pytest_asyncio.fixture
async def db_session():
    """The OWNER role, as in `test_bilingual_corpus.py` and for the same reasons
    (the corpus is reference data with no RLS, and what is measured is distances),
    plus a real tenant because `retrieve` charges for the embedding BEFORE it
    searches (#145)."""
    if os.getenv("EMBEDDINGS_BACKEND", "") != "gemini":
        pytest.skip("EMBEDDINGS_BACKEND != gemini: sin embeddings semánticos no hay nada que medir")
    if not os.getenv("GEMINI_API_KEY"):
        pytest.skip("sin GEMINI_API_KEY no se puede embeber la consulta")
    engine = build_engine(ADMIN_URL)
    tid = f"t-gloss-{uuid.uuid4().hex[:8]}"
    try:
        async with engine.begin() as conn:
            has_the_article = (
                await conn.execute(
                    text("SELECT count(*) FROM corpus_chunks WHERE content LIKE :needle"),
                    {"needle": f"%{ART_54_5}%"},
                )
            ).scalar_one()
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    if not has_the_article:
        async with engine.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        await engine.dispose()
        pytest.skip(
            "el corpus local no tiene el art. 54.5 de la Ley 42/2007 (#478: falta ingesta); "
            "medido en stg el 2026-10-19, ver la cabecera de glossary.py"
        )
    factory = build_session_factory(engine)
    async with factory() as session:
        yield tid, session
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


async def _search(db_session, query: str):
    tenant_id, session = db_session
    return await retrieve(
        session,
        query,
        tenant_id=tenant_id,
        on_usage=record_embedding_spend,
        backend="gemini",
        api_key=os.environ["GEMINI_API_KEY"],
        limit=6,
    )


def _has_the_article(chunks) -> bool:
    return any(ART_54_5 in c.content for c in chunks)


def _signature(chunks) -> list[tuple[str, float]]:
    """Title and distance, in order. Two searches with the same signature are the
    same answer — not a «parecida» one."""
    return [(c.title, round(c.distance, 6)) for c in chunks]


@pytest.mark.parametrize("query", CASES_THAT_USED_TO_FAIL)
@async_case
async def test_what_used_to_fail_finds_the_article(db_session, query):
    chunks = await _search(db_session, query)
    assert _has_the_article(chunks), (
        f"«{query}» does not bring art. 54.5 in the top 6; the glossary emitted "
        f"{glossary_terms(query)!r}"
    )


@pytest.mark.parametrize("query", CONTROL_CASES)
@async_case
async def test_what_used_to_work_comes_out_identical(db_session, query, monkeypatch):
    """Not one position moves on a question that does not name a space.

    It is checked down the LONG path —the same query with the mechanism on and with
    it off— and not by trusting that `glossary_terms` returns `None`: the latter
    would check the trigger list against itself; this checks the answer, which is
    what whoever asks gets to see.
    """
    assert glossary_terms(query) is None, (
        f"«{query}» should not fire the glossary: it emitted {glossary_terms(query)!r}"
    )
    with_it = _signature(await _search(db_session, query))
    monkeypatch.setattr("aerset_domain.retrieval.glossary_terms", lambda _: None)
    without_it = _signature(await _search(db_session, query))
    assert with_it == without_it


@pytest.mark.parametrize("query", FIRING_CASES)
@async_case
async def test_the_glossary_adds_one_passage_and_displaces_at_most_one(
    db_session, query, monkeypatch
):
    """For the questions that DO fire it, the answer is the previous one with the
    article added and, at most, ONE place taken: everything else stays, in the order
    it had.

    Which place is not arbitrary (`retrieval._admit`): the lowest passage of a
    document that was in the window twice, and the last one only when none was.
    That rule is pinned with doubles in `test_glossary.py`; this pins the
    consequence against the real corpus, which is the property the evaluation bench
    cannot see in a single pass (its noise is ±3, `CLAUDE.md`): retrieval has no
    model in it, so it is exact.
    """
    assert glossary_terms(query) is not None
    with_it = await _search(db_session, query)
    monkeypatch.setattr("aerset_domain.retrieval.glossary_terms", lambda _: None)
    without_it = await _search(db_session, query)

    assert _has_the_article(with_it)
    assert len(with_it) == len(without_it) == 6

    kept = [
        s for c, s in zip(with_it, _signature(with_it), strict=True) if ART_54_5 not in c.content
    ]
    before = iter(_signature(without_it))
    # What stays is a SUBSEQUENCE of the previous answer: nothing was reordered and
    # nothing but the one place was lost.
    assert all(any(k == b for b in before) for k in kept), (
        f"«{query}»: the glossary reordered or removed more than one place"
    )
    assert 6 - len(kept) <= 1
    # ... and the article is the LAST of the six, not ranked among them: its
    # distance is a literal quote against its own chunk and is not comparable with
    # a user query's (`retrieval._admit`).
    assert ART_54_5 in with_it[-1].content
    assert _signature(with_it)[:-1] == kept


@async_case
async def test_the_probe_bites_without_the_glossary(db_session, monkeypatch):
    """With the mechanism off, the report's questions are broken again.

    Without this the bench above would be green by vacuity the day somebody deletes
    the glossary: it would pass just the same if the article came out by itself.
    """
    monkeypatch.setattr("aerset_domain.retrieval.glossary_terms", lambda _: None)
    without = [_has_the_article(await _search(db_session, q)) for q in CASES_THAT_USED_TO_FAIL]
    monkeypatch.undo()
    with_it = [_has_the_article(await _search(db_session, q)) for q in CASES_THAT_USED_TO_FAIL]

    assert not any(without), (
        f"without the glossary the article already comes out for {without}; if the corpus or "
        f"the embedder changed, this bench no longer reproduces the failure of #489 and has to "
        f"be measured again before trusting it"
    )
    assert all(with_it), f"with the glossary on it is still missing for {with_it}"
