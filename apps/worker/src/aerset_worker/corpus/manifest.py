# SPDX-License-Identifier: AGPL-3.0-or-later
"""The corpus manifest: model + loader.

A manifest entry declares one source document. It must resolve to exactly one
origin — a local file under corpus/files/ (`path`) or a public `url` — never
both and never neither, because that ambiguity is how a document silently gets
ingested from the wrong place or not at all.
"""

import re
import tomllib
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: One `12-34` or `12` range inside a `pages` spec.
_RANGE = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$")


class CorpusEntry(BaseModel):
    """One source document to ingest, with the metadata every citation carries."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=40)  # e.g. "AESA", "MITECO"
    title: str = Field(min_length=1)
    doc_type: str | None = None  # e.g. "A1_A3", "STS-01", "A2", "PROTECTED_AREAS"
    #: e.g. "2026", "Ed.02 (12/11/2024)" — the edition the text reflects.
    #:
    #: Capped at the width `corpus_documents.vintage` actually is. Without this
    #: an over-long value passes validation, the PDF is extracted, the chunks are
    #: embedded — a paid call — and only THEN does Postgres reject the insert.
    #: That happened: two of twenty-three documents failed two thirds of the way
    #: through a load, after their embeddings had been bought and thrown away.
    #: A manifest is cheap to check and a corpus load is not.
    #:
    #: If a longer label is genuinely needed, widen the column in a migration
    #: rather than raising this — the two must not drift.
    vintage: str | None = Field(default=None, max_length=20)
    lang: str = "es"
    published_date: date | None = None

    # Provenance. Exactly one of these:
    path: str | None = None  # relative to the corpus files dir
    url: str | None = None  # a public document to fetch

    #: Which PAGES of a local PDF this entry is, `"40-203, 297-331"`, 1-based and
    #: inclusive, exactly as the document prints them. Absent means the whole file.
    #:
    #: It exists for compilations: one PDF that carries several guides, of which
    #: this corpus wants some. The EASA Easy Access Rules for UAS is the case it
    #: was written for (issue #36) — 617 pages that reprint, in English, two
    #: regulations this corpus already serves in Spanish, plus a PDRA it already
    #: has standalone. See the manifest's own comment there for the measurements.
    #:
    #: **A sliced entry gets its own identity** (see `origin_url`), so several
    #: entries may share one `path` without colliding on the `(source, url)`
    #: unique constraint of `corpus_documents`. That is not a nicety: three
    #: guides out of one file want three citations, and `_MAX_POR_DOCUMENTO` in
    #: the API's retrieval caps chunks PER DOCUMENT, so merging them into one row
    #: would let whichever guide is longest crowd the other two out of an answer.
    #:
    #: Only meaningful for a PDF, and only for `path`: a fetched HTML page has no
    #: pages, and silently ignoring the field there would be a slice nobody made.
    pages: str | None = None

    # Licence obligation (MITECO is CC-BY): shown wherever the data appears.
    license: str | None = None
    attribution: str | None = None

    # Skip without deleting the line — for documents not yet collected.
    enabled: bool = True

    @model_validator(mode="after")
    def _exactly_one_origin(self) -> CorpusEntry:
        if bool(self.path) == bool(self.url):
            raise ValueError(f"entry {self.title!r} must set exactly one of `path` or `url`")
        if self.pages is not None:
            if not self.path:
                raise ValueError(f"entry {self.title!r} sets `pages` on a fetched url")
            if not self.page_ranges:
                raise ValueError(f"entry {self.title!r} has an empty `pages`")
        return self

    @property
    def page_ranges(self) -> list[tuple[int, int]]:
        """`pages` as 1-based inclusive `(first, last)` pairs. Raises if malformed.

        Strict on purpose, and each rule is a way a slice goes wrong QUIETLY —
        which is the only way it can go wrong at all, because a page range that
        selects the wrong text still extracts, still chunks and still embeds. The
        run stays green and the corpus answers a specific-category question out of
        the LUC chapter.

        So: a range that counts backwards, a zero, or two ranges that overlap or
        run out of order are all errors here rather than something normalised into
        a plausible slice. Overlap in particular is the expensive one — it pays
        twice for the same text and hands retrieval two copies of it.
        """
        if not self.pages:
            return []
        out: list[tuple[int, int]] = []
        for part in self.pages.split(","):
            m = _RANGE.match(part)
            if not m:
                raise ValueError(f"entry {self.title!r}: cannot read page range {part.strip()!r}")
            first = int(m.group(1))
            last = int(m.group(2)) if m.group(2) else first
            if first < 1 or last < first:
                raise ValueError(f"entry {self.title!r}: impossible page range {part.strip()!r}")
            if out and first <= out[-1][1]:
                raise ValueError(
                    f"entry {self.title!r}: page range {part.strip()!r} overlaps or precedes "
                    f"the previous one ({out[-1][0]}-{out[-1][1]})"
                )
            out.append((first, last))
        return out

    def page_indices(self, page_count: int) -> list[int] | None:
        """The 0-based pages to extract, or `None` for the whole document.

        `page_count` is the document's real length, and it is a PARAMETER because
        the check that matters can only be made with the file open: a range that
        runs past the end of the PDF means the manifest is describing a different
        edition of the document than the one in the store. PyMuPDF would just
        return the pages that do exist, so the slice would silently shrink — and
        a revision that inserts twenty pages at the front shifts every range
        without changing the length at all, which is why the entry also carries
        the edition in `vintage` and why re-slicing is part of updating it.
        """
        ranges = self.page_ranges
        if not ranges:
            return None
        last = ranges[-1][1]
        if last > page_count:
            raise ValueError(
                f"entry {self.title!r}: `pages` asks for page {last} of a {page_count}-page "
                f"document — the file in the store is not the edition this entry describes"
            )
        return [n - 1 for first, last_ in ranges for n in range(first, last_ + 1)]

    @property
    def origin_url(self) -> str | None:
        """The value stored as the document's url (its citable location).

        For a fetched document that is the url. For a local file we still want a
        stable, unique identity for the source+url upsert key, so we synthesise a
        `file://` reference from the path.

        A sliced entry carries its range in a `#page=` fragment, which is both
        what makes several entries out of one file distinguishable to the
        `(source, url)` upsert key and the standard way to point at pages of a
        PDF (RFC 3778). An entry with no `pages` is unchanged, so adding this
        field re-ingested nothing.

        **The fragment is NORMALISED from the parsed ranges, never the raw
        string.** This is a document's identity: built from the raw text,
        reflowing `"297-331, 350-386"` to `"297-331,350-386"` — a whitespace edit
        that changes nothing about which pages are read — would mint a second
        `corpus_documents` row and leave the first behind as an `extra` that no
        ingest can remove, because nothing sweeps what is left over.
        """
        base = self.url if self.url else f"file://{self.path}"
        if not self.pages:
            return base
        spec = ",".join(f"{a}-{b}" if a != b else str(a) for a, b in self.page_ranges)
        return f"{base}#page={spec}"


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[CorpusEntry] = Field(default_factory=list, alias="document")


def load_manifest(path: str | Path) -> list[CorpusEntry]:
    """Parse the TOML manifest. Raises on a malformed or ambiguous entry."""
    raw = Path(path).read_bytes()
    data = tomllib.loads(raw.decode("utf-8"))
    return Manifest.model_validate(data).entries
