# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is what the corpus SERVES what this code would produce today?

Issue #172. `corpus_health` counted rows — 23 documents, 2.225 chunks — and a
count cannot answer that question, so for four months stg and production served
text extracted by an engine this repository removed for licensing (issue #138).
Measured by checksum on the same document: the RD 517/2024 is `923ffba4…` with
today's extractor and `dcbfec84…` in stg. Nothing failed, nothing logged, and
the counter said 23 the whole time.

## What this does, and why it is the ingest with the writes taken out

For every enabled manifest entry: load the bytes (from the corpus store, or
fetch the url), extract with today's extractor, checksum the body, and compare
against the stored row with `ingest.is_up_to_date` — **the same function the
ingest uses to decide what not to buy**. That shared call is the whole design:
a review that reimplemented the comparison would answer "fine" the day the
ingest learns about a fourth input, which is precisely how this got missed.

It writes nothing. Re-embedding costs ~0,12 € a pass and that is a decision
somebody takes, never a side effect of a health check (see the module header of
`jobs/corpus_health.py`).

## The cost is real and it is measured, not assumed

A full pass downloads the corpus and extracts it. Measured on 2026-08-12 against
the real 23 documents: **89,5 MB, 61,4 s of PDF extraction, and 2 min 17 s
end to end** on a laptop (95 s of CPU; the rest is reading 89,5 MB off a
cloud-synced filesystem and fetching the two live pages, neither of which
applies in a pod). Daily, that is ~2,7 GB/month of egress per environment —
cents at GCS's rates, and the corpus buckets sit in the pro cluster's own region
precisely so production's half of it is not cross-region traffic. The CPU lands
in the 07:00 slot, next to the other daily jobs.

The cheap alternative was considered and rejected: fingerprint the extractor
(library versions plus a hash of `extract.py`) and compare the fingerprint
instead of the output. It costs nothing and it is a CLAIM — the same shape of
mistake as asking a body checksum whether a vector is still valid, one floor up.
A fingerprint's blind spot is whatever it forgot to include, and this repository
has already paid for that blind spot once. If the cost ever bites, that is the
escape route, and it comes with that sentence attached.

## The two fetched entries ARE checked, and that was measured too

Two of the 23 documents are AESA pages fetched live rather than files. The worry
about including them is a page that changes on every request — a nonce, a
timestamp — which would report "stale" forever and teach everyone to ignore the
signal. Measured 2026-08-12, both pages fetched twice and extracted: byte-for-byte
identical bodies (`0bc17346…`, `9d7da7d1…`). So a difference there means AESA
edited the page, which is a genuinely stale corpus and the one thing no file in a
bucket can tell us.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_worker.corpus.manifest import CorpusEntry
from aerset_worker.corpus.store import (
    CorpusFileDenied,
    CorpusFileMissing,
    CorpusStore,
    load_entry,
)
from aerset_worker.extract import extract_text, slice_of
from aerset_worker.ingest import CHUNKER_VERSION, checksum, is_up_to_date

log = structlog.get_logger(__name__)

#: The document is ingested and matches what this code produces today.
UP_TO_DATE = "up_to_date"
#: Ingested, but today's extractor or embedder would produce something else.
#: This is the state that went unseen for four months.
STALE = "stale"
#: In the manifest, enabled, and never ingested anywhere.
NOT_INGESTED = "not_ingested"
#: The manifest declares a file the store does not have. Fixed by uploading it.
MISSING = "missing"
#: The store said 403. Fixed by a binding, never by uploading anything.
DENIED = "denied"
#: Reachable and extracts to nothing — a scanned PDF, a fetch that answered an
#: error page. It is not in the corpus whatever the row says.
UNREADABLE = "unreadable"
#: A row with no enabled manifest entry behind it. Reported, never an alarm:
#: see `jobs/corpus_health.py` for why this one may not turn the light red.
EXTRA = "extra"

#: Every state that means somebody has to do something. Written out rather than
#: derived as "not UP_TO_DATE", because `EXTRA` is the one that must NOT be in
#: it and a negation would swallow it silently.
NEEDS_ACTION = (STALE, NOT_INGESTED, MISSING, DENIED, UNREADABLE)


def declared_keys(entries: list[CorpusEntry]) -> set[tuple[str, str | None]]:
    """The `(source, url)` identities the manifest declares ENABLED.

    ONE definition, two callers, and that is the whole reason it is a function —
    the same argument as `ingest.is_up_to_date`. This review asks it what is
    `EXTRA` (a row nothing declares any more); `corpus/purge.py` asks it what to
    DELETE. Written twice, the day one of them learns something about identity
    the other does not, the purge deletes a document the report calls healthy —
    and a purge is the one operation in this subsystem that cannot be undone by
    re-running it.

    `enabled` is load-bearing: an entry left in the manifest with
    `enabled = false` is deliberately withdrawn, so its row is `EXTRA` and the
    purge is what removes it. That is the point of the flag — see the manifest.
    """
    return {(e.source, e.origin_url) for e in entries if e.enabled}


@dataclass(frozen=True)
class DocumentReview:
    """One document's verdict, with enough in it to act without asking anyone."""

    title: str
    source: str
    #: The stored identity of the document: the url, or `file://<path>`.
    url: str | None
    state: str
    reason: str = ""

    @property
    def needs_action(self) -> bool:
        return self.state in NEEDS_ACTION


async def _stored_documents(session: AsyncSession) -> dict[tuple[str, str | None], dict]:
    rows = (
        (
            await session.execute(
                text(
                    "SELECT source, url, title, checksum, attributes "
                    "FROM corpus_documents ORDER BY source, url"
                )
            )
        )
        .mappings()
        .all()
    )
    return {(r["source"], r["url"]): dict(r) for r in rows}


async def _review_entry(
    entry: CorpusEntry,
    stored: dict | None,
    *,
    store: CorpusStore,
    client: httpx2.AsyncClient,
    embedder_name: str,
) -> DocumentReview:
    def verdict(state: str, reason: str = "") -> DocumentReview:
        return DocumentReview(
            title=entry.title, source=entry.source, url=entry.origin_url, state=state, reason=reason
        )

    try:
        data, content_type, filename = await load_entry(entry, store=store, client=client)
    except CorpusFileMissing as exc:
        return verdict(MISSING, str(exc))
    except CorpusFileDenied as exc:
        return verdict(DENIED, str(exc))
    except Exception as exc:
        # A url that does not answer is not a missing FILE and must not read as
        # one: uploading something would fix nothing. It is unreadable today,
        # and tomorrow's run says whether that was the network or the source.
        return verdict(UNREADABLE, f"{type(exc).__name__}: {exc}")

    # CPU-bound, and 61 s over the whole corpus: off the event loop, exactly as
    # `ingest_entry` does it. This runs inside the worker process that also
    # serves the ops dashboard.
    #
    # `pages` is passed here for the same reason every other input is: this is
    # the ingest with the writes taken out, and an input it does not reproduce is
    # a document reported `stale` on every run for ever. See `extract_text`.
    try:
        pages = slice_of(entry, data)
    except ValueError as exc:
        # The manifest asks for pages the file does not have: the store holds a
        # different edition than this entry describes. That is not "the corpus
        # moved", it is an entry nobody can ingest — so it is reported as
        # unreadable rather than crashing the pass for the other documents.
        return verdict(UNREADABLE, str(exc))
    body = await asyncio.to_thread(
        extract_text, data, content_type=content_type, filename=filename, pages=pages
    )
    if not body.strip():
        return verdict(UNREADABLE, "the extractor produced no text")

    if stored is None:
        return verdict(NOT_INGESTED, "declared and enabled, with no row in this database")

    attributes = stored["attributes"] or {}
    if is_up_to_date(
        stored_checksum=stored["checksum"],
        stored_embedder=attributes.get("embedder"),
        stored_chunker=attributes.get("chunker"),
        digest=checksum(body),
        embedder_name=embedder_name,
    ):
        return verdict(UP_TO_DATE)

    # The three halves in the message, because they cost different things to
    # fix: a body that moved is a re-extraction, a backend or a chunker that
    # moved is money — and which of the three it was decides whether the answer
    # is «somebody edited the source» or «this environment has not been
    # re-ingested since a deploy».
    stored_embedder = attributes.get("embedder")
    stored_chunker = attributes.get("chunker")
    parts = []
    if stored["checksum"] != checksum(body):
        parts.append(f"checksum {str(stored['checksum'])[:8]} → {checksum(body)[:8]}")
    if stored_embedder != embedder_name:
        parts.append(f"embedder {stored_embedder} → {embedder_name}")
    if stored_chunker != CHUNKER_VERSION:
        parts.append(f"troceado {stored_chunker} → {CHUNKER_VERSION}")
    return verdict(STALE, "; ".join(parts))


async def review_corpus(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    entries: list[CorpusEntry],
    store: CorpusStore,
    embedder_name: str,
) -> list[DocumentReview]:
    """Every enabled entry's verdict, plus the rows nothing declares any more.

    One document's failure is that document's verdict and never the pass's: a
    single unreachable url must not hide the state of the other twenty-two.
    """
    enabled = [e for e in entries if e.enabled]
    async with session_factory() as session:
        stored = await _stored_documents(session)

    reviews: list[DocumentReview] = []
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(60.0, connect=10.0)) as client:
        for entry in enabled:
            reviews.append(
                await _review_entry(
                    entry,
                    stored.get((entry.source, entry.origin_url)),
                    store=store,
                    client=client,
                    embedder_name=embedder_name,
                )
            )

    declared = declared_keys(entries)
    for key, row in stored.items():
        if key in declared:
            continue
        reviews.append(
            DocumentReview(
                title=row["title"],
                source=row["source"],
                url=row["url"],
                state=EXTRA,
                reason="ingested and no longer declared: nothing sweeps what is left over",
            )
        )
    return reviews


def tally(reviews: list[DocumentReview]) -> dict[str, int]:
    """`{state: count}` with every state present, zeros included.

    The zeros are the point: a `detail` column whose keys change from run to run
    cannot be aggregated (`detail->>'stale'`), which is the reading migration
    0025 exists for.
    """
    counts = dict.fromkeys((UP_TO_DATE, *NEEDS_ACTION, EXTRA), 0)
    for review in reviews:
        counts[review.state] = counts.get(review.state, 0) + 1
    return counts
