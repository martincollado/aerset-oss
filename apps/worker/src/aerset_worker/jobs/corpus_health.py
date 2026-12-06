# SPDX-License-Identifier: AGPL-3.0-or-later
"""Does the corpus that is SERVED match the corpus this code would produce?

Until issue #172 this job counted rows: 23 documents, 2.225 chunks, all of them
embedded, reported at INFO every morning at 07:00. Every one of those numbers was
correct and together they said nothing, because **the thing that was wrong does
not change any of them**: stg and production were serving text extracted by the
engine issue #138 removed for licensing, and had been since July. Measured by
checksum on the same document, `923ffba4…` here against `dcbfec84…` there. Four
months, no error, no log line, counter still saying 23.

So the counts stay — they are the history this job has in `job_runs` — and the
comparison is what got added. `corpus/review.py` does it, calling the SAME
`is_up_to_date` the ingest calls, so the report and the ingest cannot disagree
about what "fine" means.

## It reports; it does not fix, and that is the money decision

Re-ingesting re-embeds, and a full pass costs ~0,12 €. A health check that fixed
what it found would spend that on its own, on a schedule, because somebody
merged a change to `extract.py` — the same class of thing this repository refuses
for a plan with no ceiling. **The ingest stays a person's decision** (issue #172,
decision 5): it is launched by hand, from the cluster, with the worker's own
identity, and this job is what tells that person it is due.

## Why it goes RED and does not merely log

The lesson is already written in `jobs/watchdog.py`: the orphan sweep failed six
nights running in production, at ERROR, with nobody noticing — "the datum was
there, and a datum nobody goes looking for does not exist". The only thing in
this system that pushes is the watchdog, and the watchdog reads `job_runs`. So a
corpus that does not match the code has to CLOSE THIS ROW AS `error`, or nothing
mails and we are back where we started. The watchdog's own threshold applies
after that: two consecutive failures, i.e. two days for a daily job, so a blip
does not wake anybody.

**`extra` is the one state that must NOT turn the light red**, and it is the
interesting exception. A row for a document withdrawn from the manifest is not a
wrong corpus, it is a bigger one — and no ingest can clear it, because the runner
only walks what is `enabled` and nothing sweeps the leftovers (that is a manual
`DELETE` as the owner; see `corpus/README.md`). A red light that the documented
remedy cannot turn off is one people learn to ignore, which would cost the other
five states their alarm.

## What this looks like the day it ships

Red, immediately, in stg and in production: 21 of 23 documents are `missing`
until the files are in the bucket, and the rest are `stale` until somebody runs
the ingest. That is the true state and it has been the true state since July.
"""

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.embeddings import get_embedder
from aerset_worker.corpus.manifest import load_manifest
from aerset_worker.corpus.review import (
    DENIED,
    EXTRA,
    MISSING,
    NOT_INGESTED,
    STALE,
    UNREADABLE,
    DocumentReview,
    review_corpus,
    tally,
)
from aerset_worker.corpus.store import DEFAULT_MANIFEST, build_corpus_store
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: One log event per state, so a search finds the incidents without reading the
#: healthy ones. The vocabulary is shared with the ingest runner on purpose —
#: same word for the same fact whichever path discovered it, exactly as
#: `catalog_image_ghost` is shared between the panel and the sweep.
EVENTS = {
    MISSING: "corpus_file_missing",
    DENIED: "corpus_file_denied",
    STALE: "corpus_document_stale",
    NOT_INGESTED: "corpus_document_not_ingested",
    UNREADABLE: "corpus_document_unreadable",
    EXTRA: "corpus_document_extra",
}


class CorpusDesfasado(RuntimeError):
    """What closes `job_runs` as `error` so the watchdog has something to read."""


async def _counts(session: AsyncSession) -> dict[str, int]:
    docs = (await session.execute(text("SELECT count(*) FROM corpus_documents"))).scalar_one()
    chunks = (await session.execute(text("SELECT count(*) FROM corpus_chunks"))).scalar_one()
    embedded = (
        await session.execute(
            text("SELECT count(*) FROM corpus_chunks WHERE embedding IS NOT NULL")
        )
    ).scalar_one()
    return {"documents": docs, "chunks": chunks, "embedded_chunks": embedded}


def _summary(reviews: list[DocumentReview]) -> str:
    """The error message, and it has to be actionable inside 2.000 characters.

    `job_runs.error` is what the watchdog's mail quotes, and a mail that says
    "the corpus is stale" without naming a document sends whoever reads it at
    three in the morning to reconstruct the context this line already has.
    """
    by_state: dict[str, list[str]] = {}
    for review in reviews:
        if review.needs_action:
            by_state.setdefault(review.state, []).append(review.title)
    parts = []
    for state, titles in sorted(by_state.items()):
        sample = ", ".join(titles[:3])
        rest = f" (+{len(titles) - 3})" if len(titles) > 3 else ""
        parts.append(f"{state}: {len(titles)} — {sample}{rest}")
    return " | ".join(parts)


async def report_corpus_health(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    settings = get_settings()
    store = build_corpus_store(settings)
    # CONSTRUCTED and never called: `is_up_to_date` compares its name against
    # what the row declares, so this job buys nothing and needs no model to be
    # reachable. Every backend's `name` happens to equal its `EMBEDDINGS_BACKEND`
    # value, so reading the setting would give the same string — building it is
    # kept because it VALIDATES the configuration the ingest would need, and a
    # `gemini` backend with no key is a corpus nobody can refresh. That raises
    # here, which closes the row as `error` naming the missing variable: the
    # right answer, since the stale list would be noise beside it.
    embedder = get_embedder(
        settings.embeddings_backend, settings.embeddings_url, api_key=settings.gemini_api_key
    )

    reviews = await review_corpus(
        session_factory=session_factory,
        entries=load_manifest(DEFAULT_MANIFEST),
        store=store,
        embedder_name=embedder.name,
    )

    for review in reviews:
        event = EVENTS.get(review.state)
        if not event:
            continue
        emit = log.warning if review.state == EXTRA else log.error
        emit(
            event,
            document=review.title,
            source=review.source,
            url=review.url,
            reason=review.reason,
            store=store.description,
        )

    async with session_factory() as session:
        counts = await _counts(session)

    states = tally(reviews)
    log.info("corpus_health", **counts, **states, embedder=embedder.name, store=store.description)

    if any(r.needs_action for r in reviews):
        raise CorpusDesfasado(_summary(reviews))
    return {**counts, **states}
