# SPDX-License-Identifier: AGPL-3.0-or-later
"""The corpus has two languages and the search has to reach both of them (#218).

Since issue #36 the corpus is MIXED: Spanish sources and EU regulations in
Spanish, and the AMC/GM guidance for the specific category —SORA, PDRA and the
«cómo se autoriza una operación»— in English, because EASA publishes nothing
else. Measured on 2026-08-14 against the local database: a query in Spanish
**did not reach the English half**, and a real turn answered «no tengo
información» about when a SORA is due while holding the answer inside.

The bench of cases below IS the measured failure. It is pinned against the REAL
DATABASE with the real corpus, because what is asserted is about vectors and not
about a list of strings: with a double, this would be checking that the
dictionary contains what the file itself says it contains.

The two halves, and neither is worth anything alone:

1. **What used to fail finds the EASA documents.**
2. **What used to work does NOT get worse**, and here something stronger than
   «se parece» is asserted: on the control queries the dictionary does not fire,
   so the six positions come out **identical**, title by title and distance by
   distance. It is the property that makes the change cheap, and it is checked
   instead of promised.

And a probe that bites: without the expansion, the broken cases are broken
again. A bench that passed just the same with the mechanism switched off would
not be measuring anything — the lesson of the 0021 and 0048 tests, green by
vacuity for months.

It needs the local stack with `EMBEDDINGS_BACKEND=gemini` and the corpus loaded.
It skips —never passes in silence— if either of the two is missing.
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
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

async_case = pytest.mark.asyncio

#: The three documents issue #36 put into the corpus, in English. They are named
#: by TITLE and not by id because the id is minted per environment (the lesson of
#: the catalog photos, #124) and these titles are the ones the manifest writes
#: and the ones the reader sees in the citation.
EASA_DOCUMENTS_36 = frozenset(
    {
        "SORA — evaluación del riesgo operacional (AMC1 Art. 11, SORA v2.5)",
        "Evaluaciones de riesgo predefinidas PDRA-G01, G02, S02 y G03 (AMC2-AMC6 Art. 11)",
        "Categoría específica — autorización, declaración operacional y responsabilidades "
        "(Art. 5, 12 y 13, Parte B y apéndices)",
    }
)

#: **The six from the #36 report**, with the two shapes in which they arrive.
#:
#: The first three are the reformulation into keywords that the MODEL writes when
#: it calls `search_regulation` — which is the measured failure, not a
#: hypothesis: the chat embeds what the model writes, not what the person wrote
#: (see `EMBEDDINGS_PER_AGENT_QUERY` in `costs.py`). The next three are the whole
#: natural question, and two of them failed as well, so the failure was wider
#: than the issue described.
CASES_THAT_USED_TO_FAIL: tuple[str, ...] = (
    "obligatoriedad SORA categoria especifica autorizacion operacional",
    "PDRA escenarios riesgo predefinido categoria especifica",
    "declaracion operacional escenario estandar STS presentacion",
    "¿Cuándo tengo que hacer un SORA y qué es la evaluación del riesgo operacional?",
    "¿Qué PDRA existen y cuándo puedo usar uno en vez de un SORA?",
    "¿Cómo se obtiene una autorización operacional en la categoría específica?",
)

#: Questions whose authoritative source is in SPANISH. None of them may touch the
#: dictionary, and that is why none of them may change its result.
CONTROL_CASES: tuple[str, ...] = (
    "¿cómo se registra un operador de drones en España?",
    "¿qué formación necesito para la subcategoría A2?",
    "¿a qué distancia de un aeródromo puedo volar y a quién tengo que pedir permiso?",
    "¿necesito comunicar algo para volar de noche?",
    "¿qué seguro de responsabilidad civil necesito?",
)

#: **«¿puedo volar sobre un parque natural?» WAS the sixth control and is not any
#: more, on purpose (issue #489).** It is still a question with a Spanish source and
#: it still must not touch the English dictionary, but the bridge to art. 54.5 of
#: Ley 42/2007 (`glossary.py`) now fires on it, so its first six positions CHANGE
#: by design. Left in this list it would have kept passing for the wrong reason:
#: the control toggles only `english_terms`, so the glossary would sit on both
#: sides of the comparison and the test would be green while proving nothing about
#: it. What the glossary does to that question is measured, with its own controls
#: and its own probe, in `test_glossary_corpus.py`.


@pytest_asyncio.fixture
async def db_session():
    """The OWNER role, and here it is the right one: the corpus is reference data
    with no `tenant_id` and no RLS, and what is measured are distances, not
    isolation. What goes with the application role is the spend record, and that
    is already pinned by `test_agent_embedding_cost.py`.

    **A real tenant is needed all the same**, and it is not a plumbing detail:
    `retrieve` charges for the embedding BEFORE searching (issue #145), so it
    writes into `usage_events`, which has a foreign key against `organization`.
    A made-up identifier blows up with a `ForeignKeyViolationError` — which means
    the cost discipline is alive and this bench goes through it just like a real
    query. It is deleted at the end, along with the organization, by the cascade.
    """
    if os.getenv("EMBEDDINGS_BACKEND", "") != "gemini":
        pytest.skip("EMBEDDINGS_BACKEND != gemini: sin embeddings semánticos no hay nada que medir")
    if not os.getenv("GEMINI_API_KEY"):
        pytest.skip("sin GEMINI_API_KEY no se puede embeber la consulta")
    engine = build_engine(ADMIN_URL)
    tid = f"t-banco-{uuid.uuid4().hex[:8]}"
    try:
        async with engine.begin() as conn:
            titles = {
                row[0] for row in await conn.execute(text("SELECT title FROM corpus_documents"))
            }
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    if not titles >= EASA_DOCUMENTS_36:
        async with engine.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        await engine.dispose()
        pytest.skip("el corpus local no tiene los tres documentos EASA de la #36 (falta ingesta)")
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
        # The real sink, not a double: this bench goes through the same cost
        # discipline a real query does, which is why it needs a real tenant.
        on_usage=record_embedding_spend,
        backend="gemini",
        api_key=os.environ["GEMINI_API_KEY"],
        limit=6,
    )


def _easa(chunks) -> set[str]:
    return {c.title for c in chunks if c.title in EASA_DOCUMENTS_36}


def _signature(chunks) -> list[tuple[str, float]]:
    """Title and distance, in order. Two searches with the same signature are the
    same answer — not a «parecida» one."""
    return [(c.title, round(c.distance, 6)) for c in chunks]


@pytest.mark.parametrize("query", CASES_THAT_USED_TO_FAIL)
@async_case
async def test_what_used_to_fail_finds_the_easa_documents(db_session, query):
    """Each of the six cases brings back at least one EASA document from #36.

    ONE is asked for and not the three deliberately: how many come in depends on
    what each case asks —the operational declaration lives in a single document—
    and demanding three would turn this test into a measure of the chunking. What
    the issue asks to be able to assert is that the source that answers is in
    front of the model instead of outside the top 6.
    """
    found = _easa(await _search(db_session, query))
    assert found, (
        f"«{query}» brings back not one EASA document from #36 in the top 6; "
        f"the dictionary emitted {english_terms(query)!r}"
    )


@pytest.mark.parametrize("query", CONTROL_CASES)
@async_case
async def test_what_used_to_work_comes_out_identical(db_session, query, monkeypatch):
    """Not one position moves on the questions with a Spanish source.

    It is checked down the LONG path —the same query with the mechanism on and
    with the mechanism off— instead of trusting that `english_terms` returns
    `None`. The latter would check the dictionary against itself; this checks the
    result, which is what whoever asks gets to see.
    """
    assert english_terms(query) is None, (
        f"«{query}» has a Spanish source and should not trigger the dictionary: "
        f"it emitted {english_terms(query)!r}. See the rule in `crosslingual.py`."
    )
    with_it = _signature(await _search(db_session, query))

    monkeypatch.setattr("aerset_domain.retrieval.english_terms", lambda _: None)
    without_it = _signature(await _search(db_session, query))

    assert with_it == without_it, (
        f"«{query}» gives a different answer once the expansion is switched on"
    )


@async_case
async def test_the_probe_bites_without_the_expansion(db_session, monkeypatch):
    """With the mechanism off, the broken cases are broken again.

    Without this the bench above would be green by vacuity the day somebody
    deletes the expansion: it would pass just the same, because half the cases
    also found something before. What is asserted is the DIFFERENCE, and it is
    asserted over the whole bench so that it does not depend on one particular
    case.
    """
    monkeypatch.setattr("aerset_domain.retrieval.english_terms", lambda _: None)
    without_expansion = [len(_easa(await _search(db_session, c))) for c in CASES_THAT_USED_TO_FAIL]

    monkeypatch.undo()
    with_expansion = [len(_easa(await _search(db_session, c))) for c in CASES_THAT_USED_TO_FAIL]

    broken = sum(1 for n in without_expansion if n == 0)
    assert broken >= 3, (
        f"without the expansion only {broken} of {len(CASES_THAT_USED_TO_FAIL)} cases end up with "
        f"no EASA document; if the corpus or the embedder changed, this bench no longer "
        f"reproduces the bug from #36 and has to be measured again before trusting it"
    )
    assert all(n >= 1 for n in with_expansion), (
        f"with the expansion on there are still cases at zero: {with_expansion}"
    )
    assert sum(with_expansion) > sum(without_expansion), (
        f"the expansion improves nothing: {without_expansion} -> {with_expansion}"
    )


# --- The dictionary, with no database ----------------------------------------
# Properties of the vocabulary that need no vectors. They go here and not in
# another file because they are the small print of the bench above.


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        # Accents and case: whoever types fast does not put in accents.
        ("categoría específica", "specific category"),
        ("CATEGORIA ESPECIFICA", "specific category"),
        # The long term beats the short one, or the query asks for the wrong
        # document.
        ("evaluación de riesgo predefinida", "predefined risk assessment PDRA"),
        # ... and the short one still works on its own.
        ("evaluación de riesgo", "risk assessment"),
        # No repeats: two mentions of the same concept are one term.
        ("categoría específica y categoria especifica", "specific category"),
    ],
)
def test_the_dictionary_matches_what_it_says_it_matches(query, expected):
    assert english_terms(query) == expected


def test_never_by_substring():
    """The lesson of `test_slug_impersonation.py`, in the other place where it hurts.

    `contencion` is in the dictionary; `contenciones` and `retencion` are not
    that word. Matching by substring would put SORA vocabulary into a query that
    is not about that, and the cost of that is not an error: it is a worse answer
    with no symptom at all.
    """
    assert english_terms("retencion de datos") is None
    assert english_terms("subcontencion") is None
    assert english_terms("la contencion del area") == "containment"


def test_a_query_with_no_english_vocabulary_returns_None_and_not_an_empty_string():
    """`""` gets embedded just like anything else and would cost money for
    saying nothing. `None` is what lets the caller take the previous path."""
    assert english_terms("¿cuántas horas de vuelo llevo este mes?") is None


def test_the_dictionary_does_not_name_topics_with_a_spanish_source():
    """The rule of `crosslingual.py` turned into a signal.

    These concepts have their authoritative source in Spanish —RD 517/2024,
    AESA's guidance, the consolidated regulations—, so translating them only
    puts English noise into questions that were already answered well. Measured:
    with a broad dictionary, «¿qué seguro de responsabilidad civil necesito?»
    lost its best passage.

    The signal is TEXTUAL over the keys, so adding one of these forces its line
    here to be deleted, and that deletion is the conversation.
    """
    from aerset_api.agent.crosslingual import EASA_TERMS

    with_a_spanish_source = (
        "seguro",
        "responsabilidad civil",
        "formacion",
        "examen",
        "registro",
        "operador",
        "piloto a distancia",
        "aerodromo",
        "espacio aereo",
        "zona geografica",
        "vuelo nocturno",
        "de noche",
        "parque natural",
        "espacio protegido",
        "requisitos",
        "limitaciones",
    )
    intruders = [t for t in with_a_spanish_source if t in EASA_TERMS]
    assert not intruders, (
        f"{intruders} have an authoritative Spanish source and cannot be in the "
        f"bilingual dictionary: see the rule in `crosslingual.py`"
    )
