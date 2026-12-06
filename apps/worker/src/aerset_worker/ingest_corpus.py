# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corpus ingestion runner: manifest → store → extractor → the proven pipeline.

Reads corpus/manifest.toml, resolves each entry to bytes (an object in this
environment's corpus store, or a fetched URL), extracts clean text and hands it
to ingest_document, which chunks, embeds and idempotently upserts it. Re-running
is safe: an unchanged document is a no-op, a changed one is replaced.

Run it by hand while building the corpus:

    uv run python -m aerset_worker.ingest_corpus            # all enabled entries
    uv run python -m aerset_worker.ingest_corpus --only AESA
    uv run python -m aerset_worker.ingest_corpus --manifest /path/to/manifest.toml
    uv run python -m aerset_worker.ingest_corpus --purge-extra   # + retirar lo que sobra

And in a deployed environment, from the cluster, with the worker's own identity:

    kubectl -n aerset exec deploy/aerset-worker -- \
      python -m aerset_worker.ingest_corpus

**It is deliberately NOT scheduled** (issue #172). It re-embeds, a full pass
costs ~0,12 €, and the corpus changes when a person changes it — the manifest or
the files. What is scheduled is `corpus_health`, which does this same comparison
without writing and turns red when a run is due. See that module's header.

It connects as the OWNER role (see settings.admin_database_url) and uses
EMBEDDINGS_BACKEND. With the default `dev` backend the vectors are not semantic —
set EMBEDDINGS_BACKEND=gemini (or bge-m3, tei) for a real ingest.

## A document that could not be read is not "one that did not change"

Before issue #172 every failure came out of here the same way: an exception per
entry, logged, and the run finished reporting success. Measured in the stg pod on
2026-08-12 — 21 `missing corpus file`, 2 `unchanged`, exit code 0. The tally line
said `error=21` and nothing anywhere read it. Now the summary separates what a
person has to do about each one (upload a file, fix a binding, look at a source)
and **the process exits non-zero**, so a run inside the cluster fails visibly
instead of ending in a green shell prompt with a half-loaded corpus.

## `--purge-extra`: retirar del manifiesto ya BORRA, y solo si se pide

Hasta el 2026-08-21 poner `enabled = false` no quitaba nada de ninguna base —
este runner solo recorre lo `enabled` y nadie barría lo que sobraba— así que un
documento retirado seguía entrando en la ventana de `retrieve` y seguía
citándose. `--purge-extra` es lo que cierra esa mitad, con sus tres números por
delante; el porqué de cada decisión está en `corpus/purge.py`.

**Va DESPUÉS de la ingesta y en el mismo comando, y ese orden es la decisión.**
Al revés habría un instante en el que un documento declarado no está en la base:
la ingesta crea y actualiza lo que el manifiesto declara, y solo entonces se
retira lo que no declara nadie. Y **no se purga si la ingesta dejó documentos
fuera**: con veintiún ficheros que el almacén no tiene, el corpus está en un
estado que nadie ha comprobado, y ese es exactamente el momento en que un
borrado irreversible no se ejecuta. Sale el mismo código de error de siempre y
la purga se vuelve a pedir cuando el corpus esté entero.

**`--only` y `--purge-extra` no se combinan.** El filtro acota lo que se
INGIERE; lo sobrante se calcula sobre el manifiesto entero, así que juntarlos
lee como «purga solo lo de esta fuente» y hace otra cosa. Se rechaza en el
parser en vez de documentarse.
"""

import argparse
import asyncio
import sys
from pathlib import Path

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.embeddings import Embedder, get_embedder
from aerset_worker.corpus.manifest import CorpusEntry, load_manifest
from aerset_worker.corpus.purge import purge_extra
from aerset_worker.corpus.store import (
    DEFAULT_MANIFEST,
    CorpusFileDenied,
    CorpusFileMissing,
    CorpusStore,
    build_corpus_store,
    load_entry,
)
from aerset_worker.db import get_session_factory
from aerset_worker.extract import extract_text, slice_of
from aerset_worker.ingest import ingest_document
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: Statuses that mean the document is in the corpus. Everything else is a
#: document that is NOT there, whatever the run's exit looked like before.
INGESTED = frozenset({"created", "updated", "re-embedded", "re-chunked", "unchanged", "metadata"})


async def ingest_entry(
    entry: CorpusEntry,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    client: httpx2.AsyncClient,
    store: CorpusStore,
) -> dict:
    """Extract and ingest one manifest entry. Returns the pipeline summary."""
    data, content_type, filename = await load_entry(entry, store=store, client=client)
    # PDF extraction is CPU-bound; keep the event loop free.
    # `pages` has to be here AND in `corpus/review.py`; see `extract_text`.
    body = await asyncio.to_thread(
        extract_text,
        data,
        content_type=content_type,
        filename=filename,
        pages=slice_of(entry, data),
    )
    if not body.strip():
        log.warning("corpus_document_unreadable", title=entry.title, url=entry.origin_url)
        return {"document": entry.title, "status": "unreadable", "chunks": 0}

    extra = {k: v for k, v in (("license", entry.license), ("attribution", entry.attribution)) if v}
    return await ingest_document(
        session_factory,
        embedder,
        source=entry.source,
        title=entry.title,
        url=entry.origin_url,
        body=body,
        doc_type=entry.doc_type,
        vintage=entry.vintage,
        lang=entry.lang,
        published_date=entry.published_date,
        extra_attributes=extra or None,
    )


async def run_corpus_ingest(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    manifest_path: Path,
    store: CorpusStore,
    only: str | None = None,
) -> list[dict]:
    """Ingest every enabled manifest entry (optionally filtered by source).

    One failing document is logged and skipped, never aborts the batch — a
    single unreachable URL should not block the rest of the corpus. What CHANGED
    with issue #172 is what happens afterwards: the caller reads the statuses and
    fails the run, so "carry on" no longer means "and say nothing".

    The three failures are told apart because their remedies are different, and
    the log vocabulary is the health check's, so one search finds a document
    reported by the nightly report and the same document reported by a run.
    """
    entries = [e for e in load_manifest(manifest_path) if e.enabled]
    if only:
        entries = [e for e in entries if e.source.lower() == only.lower()]
    if not entries:
        log.warning("corpus_no_entries", manifest=str(manifest_path), only=only)
        return []

    results: list[dict] = []
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(60.0, connect=10.0)) as client:
        for entry in entries:
            try:
                summary = await ingest_entry(
                    entry,
                    session_factory=session_factory,
                    embedder=embedder,
                    client=client,
                    store=store,
                )
            except CorpusFileMissing as exc:
                # The manifest declares a file this store does not have. Fixed by
                # uploading it — `scripts/sync_corpus_files.py` — and by nothing
                # else. This is the state 21 of 23 documents were in.
                log.error("corpus_file_missing", document=entry.title, error=str(exc))
                summary = {"document": entry.title, "status": "missing", "error": str(exc)}
            except CorpusFileDenied as exc:
                # 403. The file may well be there; what is missing is the
                # binding. Never reported as absent, because uploading the file
                # again would "fix" nothing and look like it should have.
                log.error("corpus_file_denied", document=entry.title, error=str(exc))
                summary = {"document": entry.title, "status": "denied", "error": str(exc)}
            except Exception as exc:
                log.exception("corpus_entry_failed", title=entry.title)
                summary = {"document": entry.title, "status": "error", "error": str(exc)}
            log.info("corpus_entry_done", **summary)
            results.append(summary)
    return results


async def _amain(only: str | None, manifest: Path, purge: bool = False) -> int:
    settings = get_settings()
    store = build_corpus_store(settings)
    embedder = get_embedder(
        settings.embeddings_backend, settings.embeddings_url, api_key=settings.gemini_api_key
    )
    log.info(
        "corpus_ingest_start",
        manifest=str(manifest),
        embedder=embedder.name,
        store=store.description,
        only=only,
    )
    session_factory = get_session_factory()
    results = await run_corpus_ingest(
        session_factory=session_factory,
        embedder=embedder,
        manifest_path=manifest,
        store=store,
        only=only,
    )
    tally: dict[str, int] = {}
    for r in results:
        tally[r["status"]] = tally.get(r["status"], 0) + 1
    failed = sorted(r["document"] for r in results if r["status"] not in INGESTED)
    log.info("corpus_ingest_done", documents=len(results), failed=len(failed), **tally)
    if failed:
        # The exit code is the point. A run inside the cluster that leaves 21
        # documents out has to end red in the terminal of whoever launched it.
        log.error("corpus_ingest_incomplete", documents=failed[:20])
        if purge:
            # And the purge does NOT run on top of it: see the module header.
            # A corpus nobody has verified is not where an irreversible delete
            # belongs, and the remedy is to fix what failed and ask again.
            log.error("corpus_purge_skipped", reason="la ingesta dejó documentos fuera")
        return 1

    if purge:
        report = await purge_extra(session_factory, load_manifest(manifest))
        # Printed and not only logged: whoever typed the flag is looking at a
        # terminal, and the three numbers are the whole point of the operation.
        print(f"purgado: {report.line}")
        for document in report.removed:
            print(f"  - [{document.source}] {document.title} ({document.chunks} trozos)")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest the regulatory corpus.")
    parser.add_argument("--only", help="ingest only entries with this source (e.g. AESA)")
    parser.add_argument(
        "--manifest", type=Path, default=DEFAULT_MANIFEST, help="path to manifest.toml"
    )
    parser.add_argument(
        "--purge-extra",
        action="store_true",
        help=(
            "después de ingerir, BORRA los documentos que el manifiesto ya no declara "
            "`enabled`. Irreversible; mira antes el informe `extra` de corpus_health"
        ),
    )
    args = parser.parse_args()
    if args.purge_extra and args.only:
        # See the module header: the filter narrows what is INGESTED and the
        # leftovers are computed over the whole manifest, so the combination
        # reads as something it does not do.
        parser.error("--purge-extra no se combina con --only: lo sobrante es del manifiesto entero")
    sys.exit(asyncio.run(_amain(args.only, args.manifest, purge=args.purge_extra)))


if __name__ == "__main__":
    main()
