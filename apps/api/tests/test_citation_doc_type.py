# SPDX-License-Identifier: AGPL-3.0-or-later
"""What KIND of document was cited — `TranscriptCitation.doc_type`.

Wave **70**. `corpus_documents.doc_type` (`A1_A3`, `STS_TRAINING`, `RD_517_2024`…)
has been selected by `agent/retrieval.py` since that module existed and reaches
`RetrievedChunk`, and the chat dropped it in `_numerar`. The briefing path's own
`Citation` has carried it all along, so what wave 70 fixes is that the CHAT lost
it — and `apps/mobile/app/(app)/studio/asistente.tsx` had the gap written out in
prose: «a streamed source is a `TranscriptCitation`, which carries no `doc_type`:
casting one into the other would be claiming a field the wire did not send».

## Why it takes THREE writers and not one, and why that is the whole risk

A citation is built by splatting a dict that travelled: `tools.py::_numerar`
mints it, `tools.py::search_regulation` puts it in the passage the model reads,
and `chat.py::citations_of` re-derives it from the RESULT for the stored
transcript. Widen one and not the others and a conversation carries `doc_type` on
the live turn and `null` on the same turn reopened — the same fact answered two
ways by the same product, with nothing red anywhere.

## And OLD transcripts are the reason the field is optional

`transcript()` does `TranscriptCitation(**cita)` over JSON read out of
`agent_messages.tool_calls`, and every row written before this wave has four keys.
A required field would raise there, and the `except` around that loop swallows it
into a warning — so an old conversation would silently reopen with NO citations at
all, which is the quiet half of a breaking change. That is measured here with a
stored row shaped like the old ones, not argued about.
"""

from __future__ import annotations

from aerset_api.agent.chat import citations_of
from aerset_api.agent.retrieval import RetrievedChunk
from aerset_api.agent.tools import ToolContext, _numerar
from aerset_api.routes.agent import TranscriptCitation

#: One chunk as `retrieval.py` hands it over, `doc_type` included.
CHUNK = RetrievedChunk(
    content="La categoría abierta se subdivide en A1, A2 y A3.",
    source="AESA",
    title="Temario oficial de formación A1/A3",
    url="https://example.test/a1a3",
    doc_type="A1_A3",
    vintage="2024",
    distance=0.21,
)


def _context() -> ToolContext:
    """A context with citations switched ON, which is the only state in which a
    number —and therefore a citation— exists at all."""
    return ToolContext(
        session=None,  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        tenant_id="t",
        embeddings_backend="dev",
        embeddings_url="",
        show_citations=True,
    )


class TestTheThreeWritersAgree:
    """One fact, three dicts. Each is asserted on its own, because widening two of
    the three is exactly the failure this file exists to catch."""

    def test_the_numbering_keeps_the_document_type(self):
        ctx = _context()
        _numerar(ctx, CHUNK)
        assert ctx.citations[0]["doc_type"] == "A1_A3"

    def test_the_stored_transcript_keeps_it(self):
        """`citations_of` walks the tool RESULT, so it has to find the key in the
        passage — which is the second writer, and the reason the passage carries it
        too rather than only the citation entry."""
        result = {
            "passages": [
                {
                    "n": 1,
                    "title": CHUNK.title,
                    "source": CHUNK.source,
                    "url": CHUNK.url,
                    "doc_type": CHUNK.doc_type,
                    "vintage": CHUNK.vintage,
                }
            ]
        }
        assert citations_of(result) == [
            {
                "n": 1,
                "title": CHUNK.title,
                "source": CHUNK.source,
                "url": CHUNK.url,
                "doc_type": "A1_A3",
                "vintage": CHUNK.vintage,
            }
        ]

    def test_a_passage_written_BEFORE_this_wave_reads_back_as_null(self):
        """`.get` and not `[...]` in `citations_of`.

        Those dicts are read out of rows already in `agent_messages`, and a
        `KeyError` there would blank the citations of a whole stored message.
        """
        old = {"passages": [{"n": 1, "title": "Guía AESA", "url": "https://a/1"}]}
        assert citations_of(old)[0]["doc_type"] is None


class TestOldTranscriptsStillReopen:
    def test_a_four_key_citation_still_builds(self):
        """The shape every transcript written before wave 70 has.

        If this raised, `routes/agent.py::transcript` would catch it and log a
        warning — and the conversation would reopen with no citations at all,
        looking like the model had never cited anything.
        """
        cita = {"n": 2, "title": "Guía AESA", "source": None, "url": "https://a/2"}
        built = TranscriptCitation(**cita)
        assert built.doc_type is None
        assert built.n == 2

    def test_nothing_backfills_it(self):
        """`null` on an old turn is «not on record» and stays that way.

        `doc_type` is a fact about the document that was cited, not about the
        conversation, and looking it up today would answer against a corpus that
        has moved since — the ingestion re-reads and re-classifies (#80, #233).
        """
        built = TranscriptCitation(n=1, title="Guía AESA")
        assert built.model_dump()["doc_type"] is None

    def test_the_serialised_shape_is_the_old_one_PLUS_one_key(self):
        """Five keys become six, in the same order, with the same names.

        `test_agent.py` pins the stored dict literally and is the canary this
        mirrors from the model's side: a rename here would leave the transcript
        route splatting a key nothing writes.
        """
        assert list(TranscriptCitation(n=1).model_dump()) == [
            "n",
            "title",
            "source",
            "url",
            "doc_type",
            "vintage",
        ]


def test_the_type_is_a_STRING_and_never_an_enum():
    """The vocabulary is `apps/worker/corpus/manifest.toml`'s and it grows every
    time a document is ingested; `corpus_documents.doc_type` carries no `CHECK`
    (0003). A closed union here would refuse to serialise a citation the corpus can
    already produce."""
    field = TranscriptCitation.model_fields["doc_type"]
    assert field.annotation == (str | None)
