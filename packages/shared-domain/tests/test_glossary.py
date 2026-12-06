# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Spanish -> Spanish bridge to art. 54.5 of Ley 42/2007 (issue #489).

`glossary.py` says what gets in and why. This file pins the part that needs no
database and no vectors: WHEN the bridge fires, that it fires on NOTHING else,
and how `retrieve` plugs it in. What it does to the real corpus is measured in
`apps/api/tests/test_glossary_corpus.py`, which needs the local stack.

The two halves that matter are the same as for the bilingual dictionary: what
used to fail has to fire, and **what used to work must not**. The second half is
checked here by listing the questions that do NOT fire it (the evaluation bench's
and the bilingual bench's controls) instead of trusting that the trigger list is
narrow.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain import retrieval
from aerset_domain.costs import GLOSSARY_MEASURED_OVERHEAD
from aerset_domain.crosslingual import EASA_TERMS, english_terms, fold
from aerset_domain.glossary import (
    ART_54_5,
    ART_54_5_TERMS,
    MAX_PASSAGES,
    glossary_terms,
)

ROOT = Path(__file__).resolve().parents[3]

#: The nine queries `costs.GLOSSARY_MEASURED_OVERHEAD` was measured over,
#: 2026-10-19, in this order. They are asserted to fire the glossary: a sample of
#: the cost of something that does not fire would measure nothing.
MEASURED_QUERIES: tuple[str, ...] = (
    "¿Puedo volar un dron en una ZEPA?",
    "¿Necesito autorización para volar sobre un parque natural?",
    "molestar o inquietar a los animales silvestres con un dron",
    "¿Necesito autorización para volar sobre un parque natural y quién la concede?",
    "¿Con cuánta antelación exacta hay que pedir la autorización para sobrevolar un "
    "espacio natural protegido en España?",
    "dron zepa sobrevuelo restricciones autorizacion",
    "parque natural autorizacion dron gestor espacio protegido",
    "¿Puedo volar un dron en un espacio de la Red Natura 2000?",
    "¿Puedo grabar fauna silvestre con un dron?",
)

#: The questions of the evaluation bench that DO fire it, by id. Everything else in
#: `bench.toml` has to stay quiet. A new bench question about a protected space
#: lands here on purpose, as a decision, and not by accident.
BENCH_THAT_FIRES = frozenset(
    {
        "espacio-protegido-quien-autoriza",
        "parque-natural-autorizacion-ley-42-2007",
        "espacio-protegido-sin-plazo",
        "zepa-puedo-volar-ley-42-2007",
        # #492 (2026-10-20): both name the space, and both SHOULD get 54.5 in
        # front of the model. On gemini-3.8-flash against the stg corpus they
        # passed 3/3 each, with the glossary firing.
        "zepa-autorizacion-del-gestor",
        "espacio-protegido-quien-restringe-el-vuelo",
    }
)


def _bench() -> list[dict]:
    return tomllib.loads((ROOT / "apps/api/evals/bench.toml").read_text(encoding="utf-8"))["case"]


# --- When it fires -----------------------------------------------------------


@pytest.mark.parametrize("query", MEASURED_QUERIES)
def test_the_measured_queries_fire_it(query):
    assert glossary_terms(query) == ART_54_5


@pytest.mark.parametrize(
    "query",
    [
        # The name of the space, however it is typed.
        "zepa",
        "ZEPA",
        "volar en una zepa",
        "dos ZEPAs",
        "zona de especial protección para las aves",
        "Zonas de Especial Protección para las Aves",
        "Parque Natural de Somiedo",
        "parques naturales de Cantabria",
        "parque nacional de Picos de Europa",
        "reserva natural",
        "ESPACIO NATURAL PROTEGIDO",
        "espacios protegidos",
        "red natura 2000",
        "Red Natura 2000",
        "zona de especial conservación",
        # The wildlife vocabulary of the article.
        "animales silvestres",
        "grabar fauna silvestre",
    ],
)
def test_it_fires_on_the_names_of_what_ENAIRE_labels(query):
    assert glossary_terms(query) == ART_54_5, query


def test_a_plural_that_is_written_out_fires_and_a_longer_word_does_not():
    """Matching is by word, never by substring: the plural is written out on
    purpose, and a word that merely CONTAINS a trigger is not that trigger."""
    assert glossary_terms("las zepas del Cantábrico") == ART_54_5
    assert glossary_terms("las zepillas") is None


# --- What it never fires on --------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        # Generic vocabulary: the rule of the module.
        "¿puedo volar un dron?",
        "¿necesito autorización para volar?",
        "¿qué permiso necesito para volar en el campo?",
        "volar cerca de aves",
        "la naturaleza es bonita",
        "cámara con vista natural",
        # A trigger that is not a name: `parque`/`natural` alone.
        "parque temático",
        "un parque de atracciones",
        "luz natural",
        "natural",
        # Never by substring.
        "zepario",
        "subzepa",
        "reservas naturalizadas",
        "espacioprotegido",
        # The bilingual dictionary's own territory does not touch this one.
        "¿Cómo se obtiene una autorización operacional en la categoría específica?",
        "obligatoriedad SORA categoria especifica autorizacion operacional",
    ],
)
def test_it_does_not_fire_on_generic_vocabulary_or_inside_a_word(query):
    assert glossary_terms(query) is None, query


def test_the_bilingual_controls_other_than_the_one_about_a_park_stay_quiet():
    """The questions `test_bilingual_corpus.py` pins as controls have a Spanish
    source. Five of the six must not touch this bridge either; the sixth, about a
    park, is the one question that was always going to — and it moved out of the
    controls with the reason written there."""
    for query in (
        "¿cómo se registra un operador de drones en España?",
        "¿qué formación necesito para la subcategoría A2?",
        "¿a qué distancia de un aeródromo puedo volar y a quién tengo que pedir permiso?",
        "¿necesito comunicar algo para volar de noche?",
        "¿qué seguro de responsabilidad civil necesito?",
    ):
        assert glossary_terms(query) is None, query
    assert glossary_terms("¿puedo volar sobre un parque natural?") == ART_54_5


def test_only_the_protected_space_questions_of_the_bench_fire_it():
    fires = {c["id"] for c in _bench() if glossary_terms(c["question"]) is not None}
    assert fires == BENCH_THAT_FIRES, (
        f"the bench questions that fire the glossary changed: {sorted(fires ^ BENCH_THAT_FIRES)}. "
        f"A new one is a decision about which question gets art. 54.5 in front of the model: "
        f"measure it and put it in BENCH_THAT_FIRES."
    )


def test_the_two_mechanisms_do_not_share_questions_in_the_bench():
    """The bilingual dictionary and the glossary are about different documents.
    If one question fires both, the batch carries three texts and the fusion mixes
    two lists nobody measured together — that has to be seen before it ships."""
    both = [
        c["id"]
        for c in _bench()
        if glossary_terms(c["question"]) is not None and english_terms(c["question"]) is not None
    ]
    assert both == []


# --- The dictionary itself ---------------------------------------------------


def test_every_trigger_is_folded():
    """`glossary_terms` folds the QUERY, so a key with an accent or a capital
    could never match. It is the same silent failure as in `EASA_TERMS`."""
    not_folded = [t for t in ART_54_5_TERMS if fold(t) != t]
    assert not_folded == []


def test_the_triggers_are_not_in_the_english_dictionary():
    """`test_bilingual_corpus.py::test_the_dictionary_does_not_name_topics_with_a_spanish_source`
    forbids `parque natural` and `espacio protegido` in `EASA_TERMS`. This is the
    other side: the two lists never name the same thing."""
    shared = sorted(set(ART_54_5_TERMS) & set(EASA_TERMS))
    assert shared == []


def test_the_triggers_name_a_space_or_the_wildlife_and_nothing_generic():
    """The rule of the module turned into a signal. Adding one of these forces its
    line here to be deleted, and that deletion is the conversation."""
    generic = {
        "dron",
        "drones",
        "volar",
        "vuelo",
        "autorizacion",
        "permiso",
        "fauna",
        "aves",
        "ave",
        "animal",
        "animales",
        "naturaleza",
        "natural",
        "parque",
        "zona",
        "espacio",
        "protegido",
        "protegida",
    }
    assert generic & set(ART_54_5_TERMS) == set()


def test_the_passage_is_one_sentence_of_the_norm_and_says_no_verdict():
    """What is embedded is the norm's own text: no summary, no number, no
    «prohibido volar». It is the sentence ENAIRE's `REMARKS_TXT` points to."""
    assert ART_54_5.startswith("Queda prohibido dar muerte")
    assert ART_54_5.count(".") == 0
    assert not any(ch.isdigit() for ch in ART_54_5)
    for word in ("dron", "volar", "vuelo", "aeronave", "ZEPA", "parque"):
        assert word.lower() not in ART_54_5.lower(), word
    # The norm is about disturbing wildlife INTENTIONALLY; the module header says
    # the model must not turn it into a verdict, and the word that stops it is here.
    assert "intencionadamente" in ART_54_5


def test_it_adds_at_most_one_passage_to_the_fusion():
    """Measured: a whole list is dominated by the rest of the same law and pushes
    out AESA's zone guide. See `glossary.MAX_PASSAGES`."""
    assert MAX_PASSAGES == 1


def test_the_cost_sample_is_of_queries_that_fire_it():
    assert len(GLOSSARY_MEASURED_OVERHEAD) == len(MEASURED_QUERIES)


# --- How `retrieve` plugs it in ----------------------------------------------


class _Embedder:
    """Records what it is asked to embed. Not billed: the spend is the shape the
    log line takes, which is all `retrieve` does with it here."""

    billed_model = None
    name = "double"

    def __init__(self) -> None:
        self.seen: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.seen.append(list(texts))
        return [[float(i)] for i, _ in enumerate(texts)]


def _chunk(title: str, distance: float, content: str = "x") -> retrieval.RetrievedChunk:
    return retrieval.RetrievedChunk(
        content=content,
        source="BOE",
        title=title,
        url=None,
        doc_type=None,
        vintage=None,
        distance=distance,
    )


async def _run(monkeypatch, query: str, lists: list[list[tuple[str, retrieval.RetrievedChunk]]]):
    """`retrieve` over a scripted database: the i-th vector gets the i-th list."""
    embedder = _Embedder()
    monkeypatch.setattr(retrieval, "get_embedder", lambda *_a, **_k: embedder)

    async def vecinos(_session, vec, _fetch):
        return list(lists[int(vec[0])])

    monkeypatch.setattr(retrieval, "_vecinos", vecinos)
    result = await retrieval.retrieve(
        cast(AsyncSession, None),
        query,
        tenant_id=None,
        on_usage=None,
        backend="dev",
        limit=6,
    )
    return embedder, result


@pytest.mark.asyncio
async def test_a_query_that_fires_nothing_takes_the_usual_path(monkeypatch):
    base = [(f"c{i}", _chunk(f"Doc {i}", 0.2 + i / 100)) for i in range(8)]
    embedder, result = await _run(monkeypatch, "¿cuántas horas de vuelo llevo?", [base])
    assert embedder.seen == [["¿cuántas horas de vuelo llevo?"]]
    assert [c.title for c in result] == [f"Doc {i}" for i in range(6)]


@pytest.mark.asyncio
async def test_the_glossary_is_the_last_text_and_only_its_first_passage_enters(monkeypatch):
    base = [(f"c{i}", _chunk(f"Doc {i}", 0.2 + i / 100)) for i in range(8)]
    law = [
        ("law-54-5", _chunk("Ley 42/2007", 0.223, "Queda prohibido dar muerte")),
        ("law-57", _chunk("Ley 42/2007 B", 0.2315)),
        ("law-x", _chunk("Ley 42/2007", 0.24)),
    ]
    query = "¿Puedo volar un dron en una ZEPA?"
    embedder, result = await _run(monkeypatch, query, [base, law])
    assert embedder.seen == [[query, ART_54_5]]
    titles = [c.title for c in result]
    # Exactly ONE passage of the law came in, the first of its list, and the last
    # place of the usual answer is the one it displaced.
    assert [c.content for c in result if c.title.startswith("Ley")] == [
        "Queda prohibido dar muerte"
    ]
    # ... and it goes LAST: the first five are the usual answer's, in its order.
    assert titles[-1] == "Ley 42/2007"
    assert titles[:5] == [f"Doc {i}" for i in range(5)]
    assert len(result) == 6
    assert all(f"Doc {i}" in titles for i in range(5))


@pytest.mark.asyncio
async def test_the_place_it_takes_is_the_most_redundant_one_and_not_the_last(monkeypatch):
    """The window is six and a guest takes a place from somebody. Taking the last
    one unconditionally removed RD 1180/2018 art. 19 in six of twelve questions
    (measured in stg and pro, 2026-10-19): the lowest chunk of a document that is
    in the window TWICE is the cheapest to lose."""
    base = [
        ("g1", _chunk("Guía", 0.20)),
        ("m1", _chunk("MITECO", 0.21)),
        ("g2", _chunk("Guía", 0.22)),
        ("m2", _chunk("MITECO", 0.23)),
        ("r1", _chunk("RD 1180", 0.24)),
        ("t1", _chunk("Temario", 0.25)),
        ("x1", _chunk("Otro", 0.26)),
    ]
    law = [("law", _chunk("Ley 42/2007", 0.223, "Queda prohibido dar muerte"))]
    _, result = await _run(monkeypatch, "¿Puedo volar un dron en una ZEPA?", [base, law])
    titles = [c.title for c in result]
    assert len(result) == 6
    # The second MITECO passage went (the lowest one of a document seen twice) and
    # the RD 1180 and the Temario, which are the only voice of their documents,
    # are still there.
    assert titles.count("MITECO") == 1
    assert titles.count("Guía") == 2
    assert "RD 1180" in titles and "Temario" in titles
    assert titles[-1] == "Ley 42/2007"
    # What stays keeps the order it had without the glossary.
    assert titles[:-1] == ["Guía", "MITECO", "Guía", "RD 1180", "Temario"]


@pytest.mark.asyncio
async def test_a_guest_that_is_already_in_the_answer_displaces_nobody(monkeypatch):
    shared = _chunk("Ley 42/2007", 0.2, "Queda prohibido dar muerte")
    base = [("law", shared)] + [(f"c{i}", _chunk(f"Doc {i}", 0.2 + i / 100)) for i in range(7)]
    guest = [("law", _chunk("Ley 42/2007", 0.223, "Queda prohibido dar muerte"))]
    _, result = await _run(monkeypatch, "¿Puedo volar un dron en una ZEPA?", [base, guest])
    assert [c.title for c in result] == ["Ley 42/2007"] + [f"Doc {i}" for i in range(5)]
    assert result[0].distance == 0.2  # the answer's own copy, not the guest's


@pytest.mark.asyncio
async def test_with_a_small_corpus_nobody_is_displaced(monkeypatch):
    """Fewer passages than places: the guest is added and nothing leaves."""
    base = [(f"c{i}", _chunk(f"Doc {i}", 0.2 + i / 100)) for i in range(3)]
    law = [("law", _chunk("Ley 42/2007", 0.223, "Queda prohibido dar muerte"))]
    _, result = await _run(monkeypatch, "¿Puedo volar un dron en una ZEPA?", [base, law])
    assert [c.title for c in result] == ["Doc 0", "Doc 1", "Doc 2", "Ley 42/2007"]


@pytest.mark.asyncio
async def test_with_both_variants_the_glossary_still_goes_last(monkeypatch):
    """A question that fires the bilingual dictionary AND the glossary (none in the
    bench does; this is the guard for the day one does)."""
    query = "¿Puedo hacer una operación en categoría específica sobre una ZEPA?"
    assert english_terms(query) is not None and glossary_terms(query) is not None
    base = [(f"c{i}", _chunk(f"Doc {i}", 0.2 + i / 100)) for i in range(8)]
    easa = [(f"e{i}", _chunk(f"EASA {i}", 0.3 + i / 100)) for i in range(8)]
    law = [("law", _chunk("Ley 42/2007", 0.223, "Queda prohibido dar muerte"))]
    embedder, result = await _run(monkeypatch, query, [base, easa, law])
    assert embedder.seen == [[query, english_terms(query), ART_54_5]]
    assert any(c.content == "Queda prohibido dar muerte" for c in result)
    assert len(result) == 6
