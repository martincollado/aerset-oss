# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turn a raw source document into clean text for the ingestion pipeline.

This is the step that was deliberately left out of ingest.py until the real
AESA/MITECO documents arrived. Given the bytes of a PDF (an AESA guide), an HTML
page (a MITECO article) or plain text, it returns body text that chunk_text can
split. Everything downstream — chunking, embedding, the idempotent upsert — is
already proven in ingest.py.

PDF extraction is ported from an earlier internal worker: pymupdf4llm produces RAG-friendly
Markdown that preserves the tables AESA guides lean on (weight classes, distance
limits), and it falls back to plain page text when to_markdown yields nothing,
so a document with a good text layer is never silently dropped.

PyMuPDF is AGPL/commercial-licensed. It runs only in this server-side worker
during ingestion; nothing PyMuPDF-derived is shipped to a tenant.

**That argument covers the AGPL and nothing else.** It works because the AGPL is
a distribution licence and its §13 trips on remote interaction, so a component
no tenant ever reaches stays inside it. It does NOT stretch to a licence that
restricts *use* — which is what `pymupdf-layout` (Polyform Noncommercial) does,
and why `apps/worker/pyproject.toml` holds `pymupdf4llm` below 1.0 rather than
reasoning about where the code runs. Read that pin before widening it.
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:  # only for the annotation; no runtime coupling to the manifest.
    from aerset_worker.corpus.manifest import CorpusEntry

log = structlog.get_logger(__name__)

# Importing pymupdf4llm 0.x calls `pymupdf._warn_layout_once()`, which `print`s
# "Consider using the pymupdf_layout package…" to **stdout**. Two problems, and
# the second is the one that matters: stdout here is the JSON log stream
# (ADR-019), so a bare sentence lands in the aggregator as an unparseable line;
# and it is an advert for the exact package issue #138 removed for restricting
# commercial use. `PYMUPDF_SUGGEST_LAYOUT_ANALYZER=0` is the vendor's own
# documented off-switch. `setdefault`, not a hard set: whoever is evaluating the
# Artifex commercial licence should still be able to turn the hint back on.
os.environ.setdefault("PYMUPDF_SUGGEST_LAYOUT_ANALYZER", "0")

# Block-level tags whose boundaries become paragraph breaks in extracted HTML.
_HTML_BLOCKS = {
    "p",
    "div",
    "section",
    "article",
    "br",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "pre",
    "table",
}
# Tags whose entire subtree is page chrome, not content.
_HTML_SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg"}


class _TextHTMLParser(HTMLParser):
    """Collect readable text, dropping chrome subtrees and marking block breaks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HTML_SKIP:
            self._skip_depth += 1
        elif tag in _HTML_BLOCKS:
            self._parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _HTML_SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _HTML_BLOCKS:
            self._parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


# A hyphen at the end of a line, splitting a word across a PDF line break.
#: A stray HTML tag. Deliberately narrow: it demands the tag opens with a letter
#: or `/`, so it does not eat a `<250 g` or an `a < b` out of the regulatory
#: text, which is exactly where a greedy regex would do damage unnoticed.
_HTML_TAG = re.compile(r"</?[A-Za-z][^<>]{0,60}>")
_LINEWRAP_HYPHEN = re.compile(r"(\w)-\n(\w)")
# Three or more newlines collapse to a paragraph break.
_EXCESS_NEWLINES = re.compile(r"\n{3,}")
# Runs of spaces/tabs.
_EXCESS_SPACES = re.compile(r"[ \t]{2,}")


def clean_text(body: str) -> str:
    """Normalise extracted text: mend hyphenated line-wraps, collapse whitespace.

    PDF extraction wraps lines mid-word ("aeró-\nnave") and sprinkles ragged
    spacing; left as-is it fragments the very terms a query must match. Paragraph
    structure (blank lines) is preserved because chunk_text splits on it.
    """
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    # `<mark>` from the underlining of whoever studied the PDF. pymupdf4llm
    # turns highlight annotations into HTML, and in a corpus that is doubly bad:
    # it spends the vector's tokens on markup, and it comes out LITERALLY in the
    # citation shown to the operator. Measured: 129 of 2.235 chunks carried it,
    # and 117 were from the same document — somebody had highlighted nearly all
    # of it.
    #
    # The tags go and the text stays: what was highlighted is content, the
    # highlighting is not. It works for any stray HTML tag that slips in the
    # same way; legitimate Markdown (##, **, tables) is untouched, because that
    # IS structure that helps a citation read.
    body = _HTML_TAG.sub("", body)
    body = _LINEWRAP_HYPHEN.sub(r"\1\2", body)
    # Join single line breaks inside a paragraph into spaces, keep blank lines.
    body = re.sub(r"(?<!\n)\n(?!\n)", " ", body)
    body = _EXCESS_NEWLINES.sub("\n\n", body)
    body = _EXCESS_SPACES.sub(" ", body)
    lines = [ln.strip() for ln in body.split("\n")]
    return "\n".join(lines).strip()


def extract_pdf(data: bytes, pages: list[int] | None = None) -> str:
    """Extract a PDF's text. CPU-bound — call via asyncio.to_thread.

    `pages` is a list of 0-based page numbers, or None for the whole document —
    see `CorpusEntry.pages` for why a manifest entry may be a slice of a file.
    It is passed to `to_markdown` AND applied to the plain-text fallback below,
    because a fallback that quietly returned all 617 pages of a compilation
    would be the slice failing open: more text than anyone asked for, ingested
    without a word.

    Prefers pymupdf4llm Markdown (tables preserved); falls back to plain page
    text when Markdown comes back empty, which happens on some version combos
    even for a PDF with a perfectly good text layer.

    OCR is off. pymupdf4llm otherwise OCRs the images embedded in a page *on top
    of* the real text layer, and on the AESA A1/A3 syllabus (a slide deck full of
    diagrams) that injected mangled text into the corpus — "Construccién",
    "superacién", "adofabricanteel Pdelpor elUAS" — which poisons retrieval.
    Disabling it lost nothing there: 158k characters either way, zero garbage.
    The trade-off: a genuinely scanned PDF now yields no text, but it would come
    back empty anyway and the ingest runner logs `corpus_entry_empty`.

    **`use_ocr` DOES NOT EXIST on the 0.x branch this workspace is pinned to**
    (issue #138 caps `pymupdf4llm<1` because 1.x drags in the Polyform
    Noncommercial `pymupdf-layout`). There is a `pymupdf4llm.ocr` module in
    0.3.4, but no `OCRMode` in it, so the import is resolved defensively rather
    than at the top of the function: an unconditional `from pymupdf4llm.ocr
    import OCRMode` raises ImportError *outside* the try below and takes the
    whole ingest down. 0.x does no OCR at all — `to_markdown` has no OCR
    parameter — so the absence of the flag IS the behaviour the paragraph above
    asks for, and passing it when it does exist keeps a future 1.x honest.

    `force_text` + `ignore_images` recover most of what the layout engine was
    doing for us. They are not cosmetic: on the two AESA slide decks the text is
    drawn over pictures, and without them 0.3.4 discards it. Measured token
    recall against the PDF's own text layer, marcado-clase-dri / formacion-a1-a3:
    58,6% / 91,6% with the defaults, **77,3% / 92,1%** with these two. The third
    knob, `ignore_graphics=True`, scores higher still on one deck (83,4%) and is
    deliberately NOT set: it wipes out **every** table (269 → 0 pipe rows on
    operaciones-transfronterizas), and the tables are the whole reason this
    library was chosen over pypdf.
    """
    import pymupdf
    import pymupdf4llm

    kwargs: dict[str, object] = {"force_text": True, "ignore_images": True}
    if pages is not None:
        kwargs["pages"] = pages
    try:  # 1.x only; see the docstring. 0.x neither has it nor needs it.
        from pymupdf4llm.ocr import (
            OCRMode,  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-import]
        )

        kwargs["use_ocr"] = OCRMode.NEVER
    except ImportError:
        pass

    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            try:
                markdown = pymupdf4llm.to_markdown(doc, **kwargs)  # pyright: ignore[reportArgumentType]
            except Exception:
                log.exception("pdf_markdown_failed")
                markdown = ""
            if markdown and markdown.strip():
                return markdown
            wanted = range(doc.page_count) if pages is None else pages
            plain = "\n".join(doc[n].get_text() for n in wanted)
            if plain.strip():
                log.info("pdf_extract_plain_fallback", chars=len(plain.strip()))
            return plain
    except Exception:
        log.exception("pdf_extract_failed")
        return ""


def slice_of(entry: CorpusEntry, data: bytes) -> list[int] | None:
    """The 0-based pages `entry` declares, checked against the real document.

    One definition with two callers — the ingest and the health review — for the
    same reason `is_up_to_date` has one: the review's whole job is to reproduce
    what the ingest would produce, so any step written twice is a step that can
    disagree, and this one disagreeing means a permanent false `stale`.

    Returns None for an entry with no `pages`, without opening anything: the 21
    whole-file documents must not start paying for a PDF parse they do not use.
    """
    if not entry.pages:
        return None
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return entry.page_indices(doc.page_count)


def extract_html(html: str) -> str:
    """Best-effort main text from an HTML page, dropping nav/header/footer/scripts.

    This is deliberately simple (stdlib only): good enough for the article-style
    MITECO pages the corpus draws on. Prefer a PDF where the source offers one.
    """
    parser = _TextHTMLParser()
    parser.feed(html)
    return clean_text(parser.text())


def extract_text(
    data: bytes, *, content_type: str = "", filename: str = "", pages: list[int] | None = None
) -> str:
    """Dispatch to the right extractor by content-type, then filename extension.

    Returns cleaned body text, or "" when the format is unknown or extraction
    failed — the caller treats an empty body as "skip", never as "ingested".

    `pages` only reaches the PDF branch, and `CorpusEntry` refuses to set it on
    anything else, so it cannot be quietly dropped here. **Both callers must
    pass it**: `ingest_corpus.ingest_entry` and `corpus.review._review_entry`.
    They are two halves of one comparison — the review checksums what today's
    extractor produces against what the ingest stored — so a slice honoured by
    one and not the other reports `stale` on every run, for ever, about a
    document that is perfectly up to date. That is the alarm nobody can turn off
    and therefore the alarm everybody learns to ignore, which is the failure the
    health check exists to end (`corpus/review.py`).
    """
    ct = content_type.lower()
    name = filename.lower()

    if "pdf" in ct or name.endswith(".pdf"):
        return clean_text(extract_pdf(data, pages))
    if "html" in ct or name.endswith((".html", ".htm")):
        return extract_html(data.decode("utf-8", errors="replace"))
    if "text" in ct or name.endswith((".txt", ".md", ".markdown")) or not ct:
        return clean_text(data.decode("utf-8", errors="replace"))

    log.warning("extract_unknown_format", content_type=content_type, filename=filename)
    return ""
