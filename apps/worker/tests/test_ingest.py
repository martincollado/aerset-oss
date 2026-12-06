# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ingestion pipeline, proven end to end with the dev embedder.

No model download, no network: the dev embedder makes this run in CI. It cannot
assert retrieval *quality* — dev vectors are not semantic — but it does assert
that chunking, embedding, storage and idempotency all work, and that a cosine
query over stored vectors returns rows in a stable order.
"""

import os
import uuid

import pytest
import pytest_asyncio
from aerset_worker.ingest import (
    CHUNKER_VERSION,
    MAX_CHUNK_CHARS,
    MAX_HEADING_CHARS,
    chunk_text,
    heading_of,
    ingest_document,
)
from sqlalchemy import text

from aerset_domain.embeddings import DevEmbedder, get_embedder
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)


def test_chunk_text_splits_on_paragraphs_with_overlap():
    body = "\n\n".join(f"Párrafo {i} " + "x" * 400 for i in range(6))
    chunks = chunk_text(body, target_chars=1000, overlap=100)
    assert len(chunks) > 1
    # Every chunk stays near the target rather than being one giant blob.
    assert all(len(c) <= 1000 + 500 for c in chunks)


def test_dev_embedder_is_deterministic_and_correct_dim():
    from aerset_domain.persistence.models import EMBEDDING_DIM

    emb = DevEmbedder()
    import asyncio

    a = asyncio.run(emb.embed(["hola"]))
    b = asyncio.run(emb.embed(["hola"]))
    assert a == b, "dev embedder must be deterministic"
    assert len(a[0]) == EMBEDDING_DIM
    # Unit norm.
    assert abs(sum(x * x for x in a[0]) ** 0.5 - 1.0) < 1e-6


def test_get_embedder_rejects_unknown_backend():
    with pytest.raises(ValueError, match="Unknown"):
        get_embedder("does-not-exist")


def test_get_embedder_ollama_defaults_to_localhost():
    # Constructing the backend must not hit the network; it only wires the URL.
    emb = get_embedder("ollama")
    assert emb.name == "ollama"
    assert emb._base_url == "http://localhost:11434"


@pytest_asyncio.fixture
async def factory():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM corpus_documents LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"corpus tables not available: {exc}")
    yield build_session_factory(engine)
    # Clean up anything this test inserted.
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM corpus_documents WHERE source = 'TEST'"))
    await engine.dispose()


@pytest.mark.asyncio
async def test_ingest_is_idempotent_and_retrievable(factory):
    url = f"https://example/test/{uuid.uuid4()}"
    body = "\n\n".join(
        [
            "Para operar en categoría abierta A1 el piloto debe tener formación.",
            "El seguro de responsabilidad civil es obligatorio para uso comercial.",
            "La operación nocturna requiere luces y evaluación de riesgo.",
        ]
    )
    emb = DevEmbedder()

    first = await ingest_document(
        factory, emb, source="TEST", title="Guía de prueba", url=url, body=body, doc_type="A1_A3"
    )
    assert first["status"] == "created"
    assert first["chunks"] >= 1

    # Same bytes → no work.
    again = await ingest_document(
        factory, emb, source="TEST", title="Guía de prueba", url=url, body=body, doc_type="A1_A3"
    )
    assert again["status"] == "unchanged"
    assert again["chunks"] == 0

    # Changed body → replaced, not duplicated.
    updated = await ingest_document(
        factory, emb, source="TEST", title="Guía v2", url=url, body=body + "\n\nNuevo párrafo."
    )
    assert updated["status"] == "updated"

    async with factory() as session:
        doc_count = (
            await session.execute(text("SELECT count(*) FROM corpus_documents WHERE source='TEST'"))
        ).scalar_one()
        assert doc_count == 1, "re-ingesting must not duplicate the document"

        # A cosine query over the stored vectors returns rows, in order.
        query_vec = (await emb.embed(["seguro obligatorio"]))[0]
        rows = (
            await session.execute(
                text(
                    "SELECT content FROM corpus_chunks c "
                    "JOIN corpus_documents d ON d.id = c.document_id "
                    "WHERE d.source = 'TEST' "
                    "ORDER BY c.embedding <=> CAST(:q AS vector) LIMIT 3"
                ),
                {"q": str(query_vec)},
            )
        ).all()
        assert rows, "similarity query must return the stored chunks"


class TestTheSKIPLooksAtTheEmbedderAndNotOnlyAtTheChecksum:
    """Issue #80 — what made a document invisible without raising any error.

    The checksum is of the BODY, so it cannot answer «is the vector still the
    right one?». Changing `EMBEDDINGS_BACKEND` and re-ingesting —which is
    literally what CLAUDE.md describes as the way back— returned `unchanged` for
    every document whose PDF had not moved, and its vectors stayed in the
    previous model's space while the API asked in the new one.

    Measured on the local database on 2026-08-12: two out of twenty-three
    documents were still on `ollama` ten days after the move to `gemini`; 38
    chunks at a cosine distance of **0,97 to 1,02** against **0,20 to 0,32** for
    the best real hit, that is to say orthogonal noise, and the counter still
    said 23 documents.
    """

    @pytest.mark.asyncio
    async def test_another_embedder_re_embeds(self, factory):
        url = f"https://example/test/{uuid.uuid4()}"
        body = "El operador debe registrarse antes de operar.\n\nEl seguro es obligatorio."

        created = await ingest_document(
            factory, DevEmbedder(), source="TEST", title="Guía", url=url, body=body
        )
        assert created["status"] == "created"

        # Same body, same backend: nothing is bought.
        same = await ingest_document(
            factory, DevEmbedder(), source="TEST", title="Guía", url=url, body=body
        )
        assert same["status"] == "unchanged"

        # Same body, ANOTHER backend: it has to be re-embedded, and it shows in
        # the status — this is money, not a no-op pass.
        other = _OtherEmbedder()
        redone = await ingest_document(
            factory, other, source="TEST", title="Guía", url=url, body=body
        )
        assert redone["status"] == "re-embedded"
        assert redone["chunks"] >= 1

        async with factory() as session:
            marked = (
                await session.execute(
                    text("SELECT attributes->>'embedder' FROM corpus_documents WHERE url = :u"),
                    {"u": url},
                )
            ).scalar_one()
            assert marked == other.name, "the document has to declare what it was embedded with"
            docs = (
                await session.execute(
                    text("SELECT count(*) FROM corpus_documents WHERE url = :u"), {"u": url}
                )
            ).scalar_one()
            assert docs == 1, "re-embedding may not duplicate the document"

    @pytest.mark.asyncio
    async def test_fixing_the_manifest_reaches_the_citation_without_paying_for_embeddings(
        self, factory
    ):
        """A hand-corrected `vintage` is what the operator reads under the citation.

        Before, it stayed in the manifest: the body had not changed, so the
        document came out `unchanged` and the screen kept showing the old
        edition. And it cannot cost a re-embed: the text is the same.
        """
        url = f"https://example/test/{uuid.uuid4()}"
        body = "Altura máxima de vuelo en categoría abierta.\n\nSeguro obligatorio."
        emb = DevEmbedder()

        await ingest_document(
            factory, emb, source="TEST", title="Guía", url=url, body=body, vintage="Ed.01"
        )
        async with factory() as session:
            chunks_before = (
                await session.execute(
                    text(
                        "SELECT array_agg(c.id ORDER BY c.ordinal) FROM corpus_chunks c "
                        "JOIN corpus_documents d ON d.id = c.document_id WHERE d.url = :u"
                    ),
                    {"u": url},
                )
            ).scalar_one()

        fixed = await ingest_document(
            factory,
            emb,
            source="TEST",
            title="Guía (Ed. 02)",
            url=url,
            body=body,
            vintage="Ed.02",
            extra_attributes={"attribution": "AESA"},
        )
        assert fixed["status"] == "metadata"
        assert fixed["chunks"] == 0, "nothing is re-chunked and nothing is re-embedded"

        async with factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT title, vintage, attributes->>'attribution' "
                        "FROM corpus_documents WHERE url = :u"
                    ),
                    {"u": url},
                )
            ).one()
            assert row == ("Guía (Ed. 02)", "Ed.02", "AESA")
            chunks_after = (
                await session.execute(
                    text(
                        "SELECT array_agg(c.id ORDER BY c.ordinal) FROM corpus_chunks c "
                        "JOIN corpus_documents d ON d.id = c.document_id WHERE d.url = :u"
                    ),
                    {"u": url},
                )
            ).scalar_one()
            assert chunks_after == chunks_before, "the chunks and their vectors are left alone"


#: A section long enough to be cut into several chunks, which is the only
#: situation issue #233 is about. Several paragraphs and not one long one: a
#: single oversized paragraph puts the heading itself into the overlap, and then
#: there is nothing to inherit and nothing being exercised.
_SECTION_PARAGRAPH = "un requisito técnico bastante largo del marcado de clase. " * 7


def _document(headings: list[str]) -> str:
    return "\n\n".join(part for h in headings for part in (h, *[_SECTION_PARAGRAPH] * 6))


def _inherited(chunks: list[str], heading: str) -> int:
    """How many chunks OPEN with `heading` without the document putting it there.

    A chunk that starts a section carries the heading in its own text and is
    followed by the section's first words; an inheriting chunk is followed by
    whatever the previous chunk's overlap left behind.
    """
    own = f"{heading}\n\n{_SECTION_PARAGRAPH[:20]}"
    return sum(1 for c in chunks if c.startswith(f"{heading}\n\n") and not c.startswith(own))


class TestASplitSectionCarriesItsHeading:
    """Issue #233 — the chunk whose vector was about the wrong thing.

    Measured on 2026-08-17 against the local corpus: «equipar luces para control
    de altitud y vuelo nocturno» lives inside a 1.198-character enumeration of
    the technical requirements of class markings C2 and C3, cut by size, and
    every child chunk of that section started mid-list with no heading. Asked
    with its OWN literal sentence, that chunk answered at 0,399, rank 1.029 of
    3.142 — a passage that cannot be found by quoting it verbatim is not going
    to be found by a question.

    What is pinned here is the mechanism, with no vectors: the retrieval half is
    `apps/api/tests/test_night_flight_retrieval.py`, against the real corpus.
    """

    def test_the_child_chunks_of_a_split_section_inherit_its_heading(self):
        body = "\n\n".join(
            [
                "Subcategoría A2",
                *[f"requisito técnico número {i} del marcado" * 6 for i in range(6)],
            ]
        )
        chunks = chunk_text(body)
        assert len(chunks) > 1, "the case was not exercised: the section did not split"
        assert chunks[0].startswith("Subcategoría A2"), (
            "the first one carries the heading of its own text"
        )
        assert all(c.startswith("Subcategoría A2") for c in chunks[1:]), (
            f"a child chunk came out without its section heading: {chunks[1][:80]!r}"
        )

    def test_the_first_chunk_of_a_section_is_left_BYTE_FOR_BYTE_alone(self):
        """It already holds the heading, so there is nothing to inherit.

        Writing it twice would weight the heading in that vector as if the
        section had said it twice — and it would make the citation the operator
        reads repeat itself.
        """
        body = "Subcategoría A2\n\n" + "un requisito corto de la lista"
        assert chunk_text(body) == [body]

    def test_the_heading_is_the_one_in_force_where_the_chunk_STARTS(self):
        """A chunk that runs over into the next section keeps the one it opened
        under: by its first line it is an answer about that section."""
        body = "\n\n".join(
            [
                "Subcategoría A2",
                *[f"requisito {i} del marcado de clase C2" * 8 for i in range(4)],
                "Subcategoría A3",
                "las operaciones en subcategoría A3 se realizan lejos de personas",
            ]
        )
        crossing = [c for c in chunk_text(body) if "Subcategoría A3" in c]
        assert crossing, "the case was not exercised"
        assert crossing[0].startswith("Subcategoría A2"), (
            "a chunk that crosses into the next section keeps the one it opened in"
        )

    def test_a_document_with_no_headings_comes_out_exactly_as_before(self):
        """The property that keeps this change to what it claims to be.

        Measured over the whole corpus on 2026-08-19: 3.142 chunks before and
        3.142 after, and every prefixed chunk is the old one with one line in
        front of it. Nothing is cut anywhere new — which is the property #80
        measured about the ICAO tables.

        Here it is asserted as «every chunk is contiguous body text»: a chunk
        that had inherited something would open with a line that is not followed
        by that continuation anywhere in the document.
        """
        body = "\n\n".join(f"un párrafo de prosa corriente, el número {i}. " * 20 for i in range(8))
        chunks = chunk_text(body)
        assert len(chunks) > 1
        assert all(c[:80] in body for c in chunks), (
            "a chunk opens with something that is not in the text"
        )

    @pytest.mark.parametrize(
        ("paragraph", "expected"),
        [
            # The two forms that are read as a heading.
            ("## Subcategoría A2", "Subcategoría A2"),
            ("Subcategoría A2", "Subcategoría A2"),
            # A legal article titles itself WITH a full stop, and the opener is
            # the only thing in the line that says so.
            ("Artículo 14. _Certificación de UAS._", "Artículo 14. Certificación de UAS."),
            ("CAPÍTULO V", "CAPÍTULO V"),
            # A list item is never a heading, however short.
            ("fuente de alimentación eléctrica.", None),
            ("MTOM < 25 kg;", None),
            ("ii) número de serie único de la UA", None),
            # A flattened table row: the emphasis markers collapse into the
            # double space that gives it away.
            ("U En aumento _(tendencia del RVR durante los_ _10 minutos previos)_", None),
            ("| ABREV | significado |", None),
            # A whole paragraph is not a title.
            (
                "Las operaciones en subcategoría A2 se realizan " + "manteniendo distancia " * 6,
                None,
            ),
        ],
    )
    def test_what_counts_as_a_heading_and_what_does_not(self, paragraph, expected):
        assert heading_of(paragraph) == expected

    def test_a_running_page_header_is_not_a_heading(self):
        """It has the exact shape of one and names no section.

        Measured over the real corpus: «7a. edición (2007) (comprendida la
        Enmienda 28)» in the ICAO Doc 8400 and «Edition: September 2025» in the
        SORA appear once per page, and without this rule they became the
        inherited heading of a third of those two documents.

        The control alongside is what makes this measure anything: the SAME
        document with six DIFFERENT headings does inherit, so what is being
        asserted is the repetition and not that inheritance is broken.
        """
        header = "Edition September 2025"
        assert heading_of(header) == header, "the probe exercises nothing unless it is a candidate"

        repeated = _document([header] * 6)
        distinct = _document([f"Sección {i} del anexo" for i in range(6)])

        assert _inherited(chunk_text(repeated), header) == 0, (
            "a heading that repeats on every page titles no section"
        )
        assert (
            sum(_inherited(chunk_text(distinct), f"Sección {i} del anexo") for i in range(6)) > 0
        ), "the control inherits nothing, so the probe can tell nothing apart"

    def test_the_inherited_heading_is_capped(self):
        long_heading = "Anexo " + "palabra " * 40
        assert heading_of(long_heading.strip()) is None
        assert len(long_heading) > MAX_HEADING_CHARS


class _OtherEmbedder(DevEmbedder):
    """A different backend producing different vectors, like the real ones."""

    name = "otro-backend"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await super().embed([f"{t} :: {self.name}" for t in texts])


class TestAnOversizedParagraphIsSplitAnyway:
    """The bug that would have made retrieval quietly wrong.

    The size check only ran when ADDING a paragraph to a non-empty chunk, so a
    paragraph bigger than the target on its own skipped the branch and was
    emitted whole. Measured on the real AESA corpus: `RAD.md` produced a single
    1.056.991-character chunk.

    That never raises. Every embedding model truncates instead, so the vector
    would have covered about the first 2% while the database stored all of it —
    retrieval matching on text the vector never saw, and the citation quoting a
    passage that had no part in the match.
    """

    def test_a_giant_paragraph_does_not_become_one_chunk(self):
        # One paragraph, no blank lines: nothing for the paragraph splitter.
        body = "Altura maxima de vuelo. " * 4000
        chunks = chunk_text(body)
        assert len(chunks) > 1
        # The cap, plus the overlap, plus the inherited heading, plus the two
        # separators: that is the real bound, and it is written out whole so you
        # can see where it comes from.
        assert max(len(c) for c in chunks) <= MAX_CHUNK_CHARS + 150 + MAX_HEADING_CHARS + 4

    def test_it_cuts_on_a_full_stop_when_there_is_one(self):
        """A citation cut mid-word reads as a transcription error and costs the
        answer its credibility, even when the retrieval was right."""
        body = ("El operador debe registrarse antes de operar. " * 400).strip()
        chunks = chunk_text(body)
        inner = chunks[:-1]
        assert inner, "the case was not exercised"
        assert all(c.rstrip().endswith(".") for c in inner)

    def test_text_with_no_sentence_end_still_gets_cut(self):
        # base64, a table, an index — nothing to preserve, but it must not come
        # back as one enormous chunk either.
        chunks = chunk_text("QUJDREVGR0hJSktMTU5PUFFSU1RVVld" * 2000)
        assert len(chunks) > 1
        # The cap, plus the overlap, plus the inherited heading, plus the two
        # separators: that is the real bound, and it is written out whole so you
        # can see where it comes from.
        assert max(len(c) for c in chunks) <= MAX_CHUNK_CHARS + 150 + MAX_HEADING_CHARS + 4

    def test_normal_prose_is_unaffected(self):
        # The fix must not change the shape of ordinary documents.
        body = "\n\n".join(f"Parrafo {i} sobre normativa de drones." for i in range(50))
        assert chunk_text(body) == chunk_text(body, max_chars=10_000_000)


#: A REAL extraction: `pymupdf4llm` + `clean_text` over the BOE consolidated PDF of
#: the Ley 42/2007 (BOE-A-2007-21490, last modification 31-12-2020), pages 36-41,
#: read on 2026-10-19. Trimmed, never rewritten — the bold label with the title in
#: italics is what the extractor prints for EVERY article of a BOE PDF, and the
#: three emphasis runs after the label are what `heading_of` used to refuse.
_BOE_ARTICLE_54 = (
    "**Artículo 54.** _Garantía de conservación de especies autóctonas silvestres._\n\n"
    "1. La Administración General del Estado y las comunidades autónomas, en el ámbito de "
    "sus respectivas competencias, adoptarán las medidas necesarias para garantizar la "
    "conservación de la biodiversidad que vive en estado silvestre, atendiendo "
    "preferentemente a la preservación de sus hábitats.\n\n"
    "5. Queda prohibido dar muerte, dañar, molestar o inquietar intencionadamente a los "
    "animales silvestres, sea cual fuere el método empleado o la fase de su ciclo biológico."
)


class TestABoeArticleTitleIsAHeading:
    """Issue #478 — the chunk that carried article 54(5) did not say «Artículo 54».

    ENAIRE's label points at that paragraph, and the chunk holding it inherited the
    title of its CHAPTER because `heading_of` refused `**Artículo 54.** _…_` for
    having four emphasis runs. The rule stays (it keeps a flattened table row from
    titling itself); what is added is the one shape that is unambiguous.
    """

    def test_the_title_of_a_boe_article_is_read_whole(self):
        first = _BOE_ARTICLE_54.split("\n\n")[0]
        assert (
            heading_of(first)
            == "Artículo 54. Garantía de conservación de especies autóctonas silvestres."
        )

    def test_a_title_printed_on_two_lines_is_one_title(self):
        # Printed as two italic spans, the second one a line further down.
        assert (
            heading_of(
                "**Disposición adicional cuarta.** _Comisión Estatal para el Patrimonio_ "
                "_Natural y la Biodiversidad._"
            )
            == "Disposición adicional cuarta. Comisión Estatal para el Patrimonio Natural y la "
            "Biodiversidad."
        )

    def test_a_very_long_title_is_capped_like_any_other_heading(self):
        long_title = "**Disposición adicional duodécima.** _" + "Bienes afectados " * 12 + "._"
        assert len(heading_of(long_title) or "") == MAX_HEADING_CHARS

    @pytest.mark.parametrize(
        "paragraph",
        [
            # Bold and italics, but it is not a section of a regulation.
            "**Nota** _importante para el operador_",
            # A table row: cells, not a label and a title.
            "**Artículo 54.** | _Garantía_ | _otra celda_",
        ],
    )
    def test_what_only_looks_like_one_is_not(self, paragraph):
        assert heading_of(paragraph) is None

    def test_the_chunk_carrying_54_5_says_article_54(self):
        body = "\n\n".join(
            [
                "**Artículo 53.** _Incorporación de la información geográfica._",
                "Texto del artículo 53. " * 30,
                _BOE_ARTICLE_54.split("\n\n")[0],
                "x" * 1400,
                *_BOE_ARTICLE_54.split("\n\n")[1:],
            ]
        )
        carrying = [c for c in chunk_text(body) if "molestar o inquietar" in c]
        assert carrying, "the probe exercises nothing: the paragraph is in no chunk"
        assert carrying[0].startswith("Artículo 54. Garantía de conservación"), carrying[0][:120]

    def test_the_label_moves_no_cut(self):
        """The rule of the chapter: a heading is a LABEL and never a different cut."""
        plain = "\n\n".join(
            ["Garantía de conservación", *[f"párrafo {i} del artículo " * 12 for i in range(8)]]
        )
        titled = plain.replace(
            "Garantía de conservación",
            "**Artículo 54.** _Garantía de conservación de especies autóctonas silvestres._",
            1,
        )
        assert len(chunk_text(titled)) == len(chunk_text(plain))

    def test_an_article_title_repeated_on_every_page_is_still_not_a_title(self):
        """The #233 rule survives the new shape: a running header names no section."""
        header = "**Artículo 54.** _Garantía de conservación._"
        repeated = _document([header] * 6)
        assert _inherited(chunk_text(repeated), "Artículo 54. Garantía de conservación.") == 0

    def test_the_chunker_version_moved_with_the_label(self):
        # Without the bump the new label reaches nothing: `is_up_to_date` answers
        # `unchanged` for every document and stg/pro keep the old text for ever.
        assert CHUNKER_VERSION != "2"
