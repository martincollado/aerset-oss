# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corpus ingestion: text → chunks → embeddings → corpus_documents/_chunks.

The extraction step (PDF/HTML → text) is deliberately not here yet: it waits on
the actual AESA/MITECO documents. What is here is everything downstream, written
as pure, testable functions so the pipeline is proven before the documents
arrive: chunking, embedding, and an idempotent upsert keyed on the document's
source+url.

Idempotent by design. Re-ingesting a document whose checksum is unchanged is a
no-op; a changed document replaces its chunks wholesale rather than trying to
diff them, which is simpler and correct for versioned regulation.

**The checksum is over the BODY, so it cannot answer "is this still the right
vector?" — and for months it was asked to (issue #80).** Changing
`EMBEDDINGS_BACKEND` and re-running the ingest looked like the documented way
back and forth between backends ("one re-embed, ~0,12 €, no migration"); what it
actually did was return `unchanged` for every document whose PDF had not moved,
leaving its vectors in the old model's space while the API queried in the new
one. Measured in the local database on 2026-08-12, ten days after the corpus
moved to `gemini`: two of the twenty-three documents were still on `ollama`
vectors, 38 chunks, and a Gemini query put them at cosine distance **0,97 a 1,02**
against **0,20 a 0,32** for the best real match — i.e. orthogonal noise, invisible
to every question, with nothing logged and the document counter still saying 23.
The two were `Categoría abierta A1/A3 y A2 — formación y examen de piloto` and
`Temario de formación de conocimientos teóricos STS-01 y STS-02`, which between
them are the answer to two of the questions the assistant has actually been
asked. So the embedder joins the checksum in the skip condition.

The same short-circuit hid a second, quieter one: a manifest fixed in place
—a corrected `vintage`, an attribution, a `lang`— never reached an already
ingested document either, because the body had not changed. That is the metadata
a citation is *made of*. It is now applied without re-embedding, which is free:
the chunks and their vectors are untouched.

**And the CHUNKER is the third input, added by issue #233 for the same reason
and after the same trap almost bit again.** The checksum is over the body and
the body does not move when `chunk_text` does, so changing how the corpus is
cut used to be a change that reached NOTHING: `ingest_document` answered
`unchanged` for all 26 documents, the local run cost 0,00 € and produced no new
chunk, and stg and production would have kept serving the old cut for ever with
`corpus_health` reporting everything fine. Exactly the shape of #80, one input
further along. So `CHUNKER_VERSION` travels in the document's attributes and
joins the skip condition — see `is_up_to_date`.
"""

import hashlib
import re
from datetime import date

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.embeddings import Embedder
from aerset_domain.persistence.models import CorpusChunk, CorpusDocument

#: Hard ceiling on a chunk, whatever the paragraph structure says.
#:
#: Every embedding model has an input limit and NONE of them raise when you
#: exceed it — they truncate. A chunk over the limit is therefore embedded from
#: its first fragment while the database stores the whole thing, so retrieval
#: matches on text the vector never saw and the citation quotes a passage that
#: had no part in the match. Silent, and impossible to spot from the results.
#:
#: 6000 characters is roughly 1500-2000 tokens of Spanish, which fits bge-m3
#: (8192) with room to spare and stays inside the ~2048 of Gemini's embedding
#: models, so the corpus can move between backends without re-chunking.
#:
#: The real ceiling is `MAX_CHUNK_CHARS + overlap + MAX_HEADING_CHARS + 4` — a
#: split piece gets the previous chunk's tail and, since #233, its section's
#: heading, each with a "\n\n". Deliberate slack rather than an oversight: the
#: headroom above is sized for it, and threading either of them into the split
#: arithmetic would couple things that are otherwise independent.
MAX_CHUNK_CHARS = 6000

#: How much of a section heading a child chunk may inherit.
#:
#: A cap and not a target: what is prepended is one line of context, and a
#: "heading" longer than this is a paragraph that happens to sit alone.
MAX_HEADING_CHARS = 120

#: How many times a candidate may appear in ONE document before it stops being
#: read as a heading.
#:
#: A running page header has exactly the shape of a heading — short, standalone,
#: no full stop — and names no section. Measured over the real corpus: «7a.
#: edición (2007) (comprendida la Enmienda 28)» in the ICAO Doc 8400 and
#: «Edition: September 2025» in the SORA appear once per page, and without this
#: they became the inherited heading of a third of those two documents. A title
#: names a section; a string that recurs on every page names nothing.
MAX_HEADING_REPEATS = 3

#: `## Título`, with the optional closing hashes ATX allows.
_ATX_HEADING = re.compile(r"^#{1,6}\s+(?P<text>\S.*?)\s*#*$")

#: Markdown emphasis markers. They are REMOVED rather than rejected, because
#: `Artículo 14. _Certificación de UAS._` is the way a Spanish regulation titles
#: an article and refusing it would throw away the single most valuable heading
#: in the whole corpus.
#:
#: What is rejected is a line carrying MORE THAN ONE emphasis span, which is the
#: shape of a flattened table row and not of a title: the ICAO Doc 8400 comes
#: out of the extractor as `U En aumento _(tendencia del RVR durante los_ _10
#: minutos previos)_`, i.e. one span per cell. It is a weak signal and it is
#: written down as one — a two-cell row with one span walks past it — but it
#: costs nothing and it is what keeps the abbreviation tables from titling
#: themselves with their own contents.
_EMPHASIS_MARKERS = re.compile(r"[*_]+")
_ONE_EMPHASIS_SPAN = 2

#: How a BOE consolidated PDF titles an article once `pymupdf4llm` has read it:
#: a BOLD label and the title in ITALICS, the italics split in as many spans as
#: the title has printed lines — `**Artículo 54.** _Garantía de conservación de
#: especies autóctonas silvestres._`, or `**Disposición adicional duodécima.**
#: _Bienes afectados a la Defensa Nacional, al Ministerio_ _de Defensa …_`.
#:
#: **This is the shape `heading_of` used to reject** (issue #478): four emphasis
#: runs against the limit of two, which exists to keep a flattened table row from
#: titling itself with its own cells. So every article of the Ley 42/2007, of the
#: RD 1180/2018 and of the RD 517/2024 went unlabelled, and the chunk carrying
#: article 54(5) —the one ENAIRE's label points at— inherited the title of its
#: CHAPTER and said «Artículo 54» nowhere in its vector.
#:
#: It is narrow on purpose: ONE bold span that opens like a section of a
#: regulation (`_SECTION_OPENER`), then nothing but italic spans. A table row has
#: many bold or plain cells and does not start with «Artículo».
_BOLD_LABEL_ITALIC_TITLE = re.compile(
    r"^\*\*(?P<label>[^*\n]+?)\*\*\s*(?P<title>(?:_[^_\n]+_\s*)*)$"
)

#: Column padding the extractor left behind. Whatever survives with two spaces
#: in it was laid out, not written.
_DOUBLE_SPACE = re.compile(r"\s\s")

#: An enumeration item, which is never a heading however short it is.
_LIST_MARKER = re.compile(r"^(?:[ivxlcdm]{1,5}|[a-z]|\d{1,3})[).]\s")

#: How regulation names its own sections, in the two languages this corpus is
#: written in. It buys exactly one thing: a heading is allowed to end in a full
#: stop when it opens with one of these, because `Artículo 14. Certificación de
#: UAS.` is a title and `fuente de alimentación eléctrica.` is a list item, and
#: nothing else in the line tells them apart.
#:
#: The blind spot is written down rather than discovered later: a document that
#: titles its sections some other way falls back to the shape rules below, and
#: at worst inherits nothing — which is what every chunk had before #233.
_SECTION_OPENER = re.compile(
    r"^(?:art[íi]culo|article|secci[óo]n|section|cap[íi]tulo|chapter|t[íi]tulo|title|"
    r"anexo|annex|ap[ée]ndice|appendix|subparte|subpart|parte|part|"
    r"disposici[óo]n|subcategor[íi]a|subcategory)\b",
    re.IGNORECASE,
)

#: Punctuation that ends a clause. A heading does not carry it.
_ENDS_A_CLAUSE = (";", ",", ":", "!", "?", "…")


def _boe_title(paragraph: str) -> str | None:
    """The title of a BOE article as `pymupdf4llm` prints it, or None.

    A line break inside the paragraph is part of the shape and not a reason to
    refuse it: a title printed on two lines of the PDF comes out as two italic
    spans separated by a newline, and `heading_of` refuses every other
    multi-line paragraph.
    """
    match = _BOLD_LABEL_ITALIC_TITLE.match(paragraph.replace("\n", " ").strip())
    if match is None or not _SECTION_OPENER.match(match.group("label").strip()):
        return None
    text = " ".join(
        _EMPHASIS_MARKERS.sub("", f"{match.group('label')} {match.group('title')}").split()
    )
    return text[:MAX_HEADING_CHARS] or None


def heading_of(paragraph: str) -> str | None:
    """The section title this paragraph declares, or None if it declares none.

    Deliberately conservative, because the cost of the two errors is not the
    same. A heading missed costs what the corpus already had — a child chunk
    with no context, which is the state issue #233 measured. A heading INVENTED
    puts a wrong sentence at the head of a passage and into its vector, and
    nothing downstream can tell it apart from the passage's own text.

    Three forms and nothing else:

    - **An ATX heading** (`## Subcategoría A2`), which is structure the extractor
      recovered from the document and not a guess of ours.
    - **A BOE article title** — a bold label that opens like a section and its
      title in italics (`_BOLD_LABEL_ITALIC_TITLE`), which the shape rule below
      would reject for carrying four emphasis runs. Added by issue #478.
    - **A short standalone line that titles what follows it**: no table pipe, no
      leftover `#`, two to fourteen words, opening in upper case or a digit, not
      an enumeration item, and followed by a longer paragraph — a heading
      introduces something, so a short line followed by another short line is a
      list and not a title.
    """
    if "|" in paragraph:
        return None
    boe = _boe_title(paragraph)
    if boe is not None:
        return boe
    if "\n" in paragraph:
        return None
    atx = _ATX_HEADING.match(paragraph)
    if atx:
        # The markers come out here too, and the spacing is collapsed with
        # them: this line is already known to be a heading, so a run of spaces
        # is layout the extractor left behind and would only travel into the
        # vector and into the citation the operator reads.
        text = " ".join(_EMPHASIS_MARKERS.sub("", atx.group("text")).split())
        return text[:MAX_HEADING_CHARS] or None

    if len(_EMPHASIS_MARKERS.findall(paragraph)) > _ONE_EMPHASIS_SPAN:
        return None
    text = _EMPHASIS_MARKERS.sub("", paragraph).strip()
    if not text or len(text) > MAX_HEADING_CHARS or "#" in text:
        return None
    if not 2 <= len(text.split()) <= 14:
        return None
    if _DOUBLE_SPACE.search(text) or " . " in text:
        return None
    if not (text[0].isupper() or text[0].isdigit()) or _LIST_MARKER.match(text):
        return None
    if text.endswith(_ENDS_A_CLAUSE):
        return None
    if text.endswith(".") and not _SECTION_OPENER.match(text):
        return None
    return text


def _headings_by_paragraph(paragraphs: list[str]) -> list[str | None]:
    """Which paragraphs are headings, once the running page headers are out.

    Two passes because the second question cannot be answered one paragraph at a
    time: whether a candidate is a title or a page header depends on how many
    times the whole document says it. See `MAX_HEADING_REPEATS`.
    """
    candidates = [heading_of(p) for p in paragraphs]
    times: dict[str, int] = {}
    for candidate in candidates:
        if candidate is not None:
            times[candidate] = times.get(candidate, 0) + 1
    headings: list[str | None] = []
    for i, candidate in enumerate(candidates):
        following = paragraphs[i + 1] if i + 1 < len(paragraphs) else ""
        # A BOE article title is exempt from the «followed by something longer»
        # test: that test tells a title from a list item by the SHAPE of what
        # follows, and a bold «Artículo N.» label is not ambiguous. Measured on
        # the RD 517/2024 it was dropping a third of the articles, always the
        # ones whose first paragraph is shorter than their own title.
        keep = (
            candidate is not None
            and times[candidate] <= MAX_HEADING_REPEATS
            and (len(following) > len(paragraphs[i]) or _boe_title(paragraphs[i]) is not None)
        )
        headings.append(candidate if keep else None)
    return headings


def _with_heading(chunk: str, heading: str) -> str:
    """Prepend the section heading, unless the chunk already carries it.

    The containment check is what keeps the FIRST chunk of a section byte for
    byte as it was: that one holds the heading in its own text, so there is
    nothing to inherit. It is also what stops a heading being written twice into
    the same vector, which would weight it as if the section said it twice.
    """
    if not heading or heading in chunk:
        return chunk
    return f"{heading}\n\n{chunk}"


def _split_long(paragraph: str, limit: int) -> list[str]:
    """Cut an oversized paragraph, preferring a sentence boundary.

    Only reached when a single paragraph exceeds the ceiling on its own, which
    real documents do produce: a converted PDF can emit a whole page as one
    paragraph, and the biggest one in the AESA corpus is over a MILLION
    characters. Splitting on a full stop keeps the pieces readable as citations;
    a blind slice would cut mid-word.
    """
    out: list[str] = []
    rest = paragraph
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind(". "), window.rfind(".\n"))
        # No sentence end in the whole window means it is not prose — a table, a
        # base64 blob, an index. Cut at the limit; there is nothing to preserve.
        cut = cut + 1 if cut > limit // 2 else limit
        out.append(rest[:cut].strip())
        rest = rest[cut:].lstrip()
    if rest:
        out.append(rest)
    return out


def chunk_text(
    body: str,
    *,
    target_chars: int = 1200,
    overlap: int = 150,
    max_chars: int = MAX_CHUNK_CHARS,
) -> list[str]:
    """Split text into overlapping windows on paragraph boundaries.

    Legal text is structured in articles and paragraphs; splitting mid-sentence
    loses the antecedent a clause depends on. So chunks grow by whole paragraphs
    up to ~target_chars, and consecutive chunks overlap by a little so a
    requirement that straddles a boundary is retrievable from either side.

    **A paragraph longer than `max_chars` is split anyway.** It used to be
    emitted whole, because the size check only ran when ADDING a paragraph to a
    non-empty chunk — a single oversized paragraph skipped the branch entirely.
    Measured against the real corpus that produced a 1.056.991-character chunk,
    of which an embedder would have seen about the first 2%.

    **And when a section is cut by size, every child chunk INHERITS its heading**
    (issue #233). Growing by whole paragraphs keeps a sentence whole and does
    nothing at all for the sentence's subject: the heading sits in the first
    chunk and every one after it starts inside an enumeration, so its vector is
    about the enumeration and not about what the enumeration is FOR. Measured on
    2026-08-17 on the case that named the issue: «equipar luces para control de
    altitud y vuelo nocturno» lives inside a 1.198-character list of the
    technical requirements of class markings C2 and C3, and asked with its OWN
    literal sentence that chunk answered at **0,399, rank 1.029 of 3.142**.

    The heading a chunk inherits is the one in force where the chunk STARTS, not
    where it ends: a chunk that runs over into the next section is still, by its
    first line, an answer about the section it opened in.

    **The boundaries do not move.** The heading is composed onto a chunk that is
    already closed, so the cut points, the overlap and the number of chunks come
    out exactly as before — measured over the whole corpus, 3.142 chunks before
    and 3.142 after. That is what keeps this change to what it claims to be: a
    label on a passage, never a different cut, and in particular not a different
    cut through the ICAO tables that #80 measured.
    """
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    headings = _headings_by_paragraph(paragraphs)
    chunks: list[str] = []
    current = ""
    #: The heading in force for the paragraph being read, and the one that was
    #: in force when the open chunk started. They are two, because a chunk can
    #: cross a heading and must keep the one it opened under.
    heading = ""
    chunk_heading = ""
    for paragraph, declared in zip(paragraphs, headings, strict=True):
        if declared is not None:
            heading = declared
        for piece in (
            _split_long(paragraph, max_chars) if len(paragraph) > max_chars else [paragraph]
        ):
            if current and len(current) + len(piece) + 2 > target_chars:
                chunks.append(_with_heading(current, chunk_heading))
                # Carry the tail of the previous chunk as overlap.
                current = (current[-overlap:] + "\n\n" + piece) if overlap else piece
                chunk_heading = heading
            else:
                if not current:
                    chunk_heading = heading
                current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(_with_heading(current, chunk_heading))
    return chunks


def checksum(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


#: What cut of the corpus a stored document was written with.
#:
#: A plain counter and NOT a hash of this module: a hash would move with a typo
#: in a docstring and buy a full re-embed in three environments for nothing,
#: which is the cost `corpus/review.py` already refuses to pay for a
#: fingerprint. Bump it by hand when `chunk_text` would cut or label the corpus
#: differently — that bump IS the decision to spend ~0,12 € per environment, and
#: it is the only thing that makes the new cut reach stg and production.
#:
#: `"1"` is the cut before issue #233 (paragraph windows, no heading). Documents
#: ingested before this constant existed carry no `chunker` at all, which reads
#: as stale and is correct: their chunks are the old cut.
#:
#: `"2"` is #233 (a child chunk inherits its section's heading). `"3"` is #478:
#: the title of a BOE article, `**Artículo 54.** _…_`, now counts as a heading,
#: so the chunk carrying article 54(5) says «Artículo 54». **The cut did not
#: move** — chunks per document are identical before and after on the six
#: documents compared — but the text of ~a third of the chunks of a BOE document
#: gained a first line, and so did its vector: the bump is what makes that reach
#: stg and production, at ~0,12 € per environment.
CHUNKER_VERSION = "3"


def is_up_to_date(
    *,
    stored_checksum: str | None,
    stored_embedder: str | None,
    stored_chunker: str | None,
    digest: str,
    embedder_name: str,
    chunker_version: str = CHUNKER_VERSION,
) -> bool:
    """Is what is stored still what today's extractor, chunker and embedder produce?

    Two callers, one definition, and that is the point of it being a function
    (issue #172). `ingest_document` asks it to decide what NOT to buy;
    `jobs/corpus_health.py` asks it to decide what to REPORT. With the condition
    written twice, the day one of them learns about a fourth input the other
    keeps saying the corpus is fine — which is the exact shape of the four months
    of drift that health check exists to end.

    The three inputs are load-bearing and none is enough alone. The checksum is
    over the extracted BODY, so it moves when the document moves *and* when the
    extractor does — that is how the `pymupdf4llm<1` pin of issue #138 changed
    every document. The embedder is what issue #80 added: same body, different
    model behind the vectors, and the old vectors sit in the wrong space with
    nothing logged. The chunker is what issue #233 added, and it is the same
    failure one step further along: same body, same model, and the stored chunks
    are cut some other way than the one this code would produce, so the vectors
    are of text nobody would write today. All three are invisible to a checksum
    over the body, which is why each of them cost a measurement to find.
    """
    return (
        stored_checksum == digest
        and stored_embedder == embedder_name
        and stored_chunker == chunker_version
    )


def _describe(doc: CorpusDocument) -> tuple:
    """Everything a citation shows, as one comparable value.

    Deliberately NOT the whole row: `checksum` and `fetched_at` answer other
    questions, and `id`/`created_at` are the row's own identity.
    """
    return (doc.title, doc.doc_type, doc.vintage, doc.lang, doc.published_date, doc.attributes)


def _apply_metadata(
    doc: CorpusDocument,
    *,
    title: str,
    doc_type: str | None,
    vintage: str | None,
    lang: str,
    published_date: date | None,
    attributes: dict,
) -> None:
    """Write what the manifest says onto the row, everywhere it is written.

    One function so the metadata-only path and the re-chunking path cannot drift:
    a field added to the manifest and set on only one of them would be applied or
    not depending on whether the PDF happened to change that day.
    """
    doc.title = title
    doc.doc_type = doc_type
    doc.vintage = vintage
    doc.lang = lang
    doc.published_date = published_date
    doc.attributes = attributes


async def ingest_document(
    session_factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    *,
    source: str,
    title: str,
    url: str | None,
    body: str,
    doc_type: str | None = None,
    vintage: str | None = None,
    lang: str = "es",
    published_date: date | None = None,
    extra_attributes: dict | None = None,
) -> dict:
    """Upsert one document and its embedded chunks. Returns a small summary.

    `extra_attributes` (licence, attribution, source page) is merged into the
    document's JSONB attributes alongside the embedder tag, so a citation can
    carry the licence obligation MITECO's data comes with.
    """
    digest = checksum(body)
    attributes = {
        "embedder": embedder.name,
        "chunker": CHUNKER_VERSION,
        **(extra_attributes or {}),
    }

    async with session_factory() as session:
        existing = (
            await session.execute(
                select(CorpusDocument).where(
                    CorpusDocument.source == source, CorpusDocument.url == url
                )
            )
        ).scalar_one_or_none()

        # Same bytes AND the same model behind the vectors: there is nothing to
        # buy. A different embedder falls through to the full path below — see
        # the module header for what skipping it cost.
        reusable = existing is not None and is_up_to_date(
            stored_checksum=existing.checksum,
            stored_embedder=existing.attributes.get("embedder"),
            stored_chunker=existing.attributes.get("chunker"),
            digest=digest,
            embedder_name=embedder.name,
        )
        if reusable:
            assert existing is not None  # narrowed by `reusable`
            before = _describe(existing)
            _apply_metadata(
                existing,
                title=title,
                doc_type=doc_type,
                vintage=vintage,
                lang=lang,
                published_date=published_date,
                attributes=attributes,
            )
            if _describe(existing) == before:
                return {"document": title, "status": "unchanged", "chunks": 0}
            # The citation changed, the text did not. No chunk is touched and no
            # embedding is bought; `fetched_at` stays where it was, because the
            # document was not fetched again.
            await session.commit()
            return {"document": title, "status": "metadata", "chunks": 0}

        body_is_the_same = existing is not None and existing.checksum == digest
        re_chunked = body_is_the_same and existing.attributes.get("embedder") == embedder.name

        pieces = chunk_text(body)
        vectors = await embedder.embed(pieces)

        if existing:
            # Replace wholesale: delete old chunks, update the document row.
            await session.execute(
                text("DELETE FROM corpus_chunks WHERE document_id = :id"), {"id": existing.id}
            )
            doc = existing
            _apply_metadata(
                doc,
                title=title,
                doc_type=doc_type,
                vintage=vintage,
                lang=lang,
                published_date=published_date,
                attributes=attributes,
            )
            doc.checksum = digest
            await session.execute(
                text("UPDATE corpus_documents SET fetched_at = now() WHERE id = :id"),
                {"id": doc.id},
            )
        else:
            doc = CorpusDocument(
                source=source,
                title=title,
                url=url,
                doc_type=doc_type,
                vintage=vintage,
                lang=lang,
                published_date=published_date,
                checksum=digest,
                attributes=attributes,
            )
            session.add(doc)
            await session.flush()

        for ordinal, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
            session.add(
                CorpusChunk(
                    document_id=doc.id,
                    ordinal=ordinal,
                    content=piece,
                    token_count=len(piece.split()),
                    embedding=vector,
                    metadata_={},
                )
            )

        await session.commit()
        # The four are told apart on purpose, because each names a different
        # reason for the same money: the BACKEND moved (`re-embedded`), the
        # CHUNKER moved (`re-chunked`, issue #233), or the document itself did
        # (`updated`). A run reporting the same one for the whole corpus is one
        # of the ~0,12 € passes CLAUDE.md prices, and which one it was should be
        # readable in the log without anyone diffing checksums afterwards.
        if existing is None:
            status = "created"
        elif re_chunked:
            status = "re-chunked"
        elif body_is_the_same:
            status = "re-embedded"
        else:
            status = "updated"
        return {"document": title, "status": status, "chunks": len(pieces)}
