# SPDX-License-Identifier: AGPL-3.0-or-later
"""The corpus ingestion against a real store, and what is now told apart.

Issue #172. Against a real database and the `local` store, which is exactly the
shape the GCS path has with another backend behind it — the same `get_storage`,
the same `CorpusStore`, the same error translation.

The three properties pinned here are the three that were failing:

1. **A MISSING file does not look like an UNCHANGED one.** Before, both ended up
   in a summary that finished green: 21 `missing corpus file` and 2 `unchanged`,
   and the job said it had gone well. Now they are different states, the process
   exits with a non-zero code and `corpus_health` closes its row in `error`.
2. **One pass after another is free.** Not «it does not rewrite»: it does not
   BUY. The embedder counts its calls and the second lap has to be zero, because
   a complete pass costs ~0,12 € and a job that runs daily cannot spend them.
3. **`corpus_health` compares against what TODAY's extractor produces.** It is
   what it did not do —it counted rows— and it is why stg and production served
   for four months text from an engine this repository removed over its licence.
"""

import os
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.corpus.manifest import load_manifest
from aerset_worker.corpus.review import (
    MISSING,
    NOT_INGESTED,
    STALE,
    UNREADABLE,
    UP_TO_DATE,
    review_corpus,
)
from aerset_worker.corpus.store import CorpusStore
from aerset_worker.ingest_corpus import run_corpus_ingest
from sqlalchemy import text

from aerset_domain.embeddings import DevEmbedder
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

SOURCE = "TEST-172"

MANIFEST = f"""
[[document]]
source = "{SOURCE}"
title = "El que está"
path = "boe/presente.txt"
vintage = "2026"
enabled = true

[[document]]
source = "{SOURCE}"
title = "El que no está"
path = "boe/ausente.txt"
vintage = "2026"
enabled = true
"""


class _CountingEmbedder(DevEmbedder):
    """It counts what would be bought. An `unchanged` that embeds all the same is
    issue #80, and it shows up in no row."""

    def __init__(self, name: str = "dev") -> None:
        self.name = name
        self.llamadas = 0

    async def embed(self, texts):
        self.llamadas += 1
        return await super().embed(texts)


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
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM corpus_documents WHERE source = :s"), {"s": SOURCE})
    await engine.dispose()


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, CorpusStore]:
    files = tmp_path / "files"
    (files / "boe").mkdir(parents=True)
    (files / "boe" / "presente.txt").write_text(
        "Artículo 1.\n\nEl plazo es de un mes.\n\nArtículo 2.\n\nY nada más.",
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.toml"
    manifest.write_text(MANIFEST, encoding="utf-8")
    return manifest, CorpusStore("local", local_dir=str(files), bucket="")


def _by_title(results: list[dict]) -> dict[str, str]:
    return {r["document"]: r["status"] for r in results}


async def _reviews_of(factory, manifest, store, embedder_name="dev"):
    reviews = await review_corpus(
        session_factory=factory,
        entries=load_manifest(manifest),
        store=store,
        embedder_name=embedder_name,
    )
    # The local database has the real corpus inside; only the ones from here matter.
    return {r.title: r for r in reviews if r.source == SOURCE}


class TestAMissingFileIsNotAnUnchangedOne:
    async def test_the_first_pass_separates_them(self, factory, corpus):
        manifest, store = corpus
        results = await run_corpus_ingest(
            session_factory=factory,
            embedder=_CountingEmbedder(),
            manifest_path=manifest,
            store=store,
        )
        statuses = _by_title(results)
        assert statuses["El que está"] == "created"
        assert statuses["El que no está"] == MISSING

    async def test_and_the_missing_one_stays_missing_when_the_other_no_longer_changes(
        self, factory, corpus
    ):
        """The exact state of the stg pod on 2026-08-12: 21 missing and 2
        unchanged, and a summary that ended up saying everything had gone well."""
        manifest, store = corpus
        await run_corpus_ingest(
            session_factory=factory,
            embedder=_CountingEmbedder(),
            manifest_path=manifest,
            store=store,
        )
        statuses = _by_title(
            await run_corpus_ingest(
                session_factory=factory,
                embedder=_CountingEmbedder(),
                manifest_path=manifest,
                store=store,
            )
        )
        assert statuses["El que está"] == "unchanged"
        assert statuses["El que no está"] == MISSING


class TestOnePassAfterAnotherIsFree:
    async def test_the_second_one_buys_not_a_single_embedding(self, factory, corpus):
        manifest, store = corpus
        first = _CountingEmbedder()
        await run_corpus_ingest(
            session_factory=factory, embedder=first, manifest_path=manifest, store=store
        )
        assert first.llamadas == 1, "the first pass does embed"

        second = _CountingEmbedder()
        await run_corpus_ingest(
            session_factory=factory, embedder=second, manifest_path=manifest, store=store
        )
        assert second.llamadas == 0, (
            "a pass with nothing changed bought embeddings: that is ~0,12 EUR a round, "
            "and it is what makes scheduling the ingestion unthinkable"
        )


class TestHealthLooksAtTodaysExtractorAndDoesNotCountRows:
    async def test_what_was_ingested_comes_out_up_to_date(self, factory, corpus):
        manifest, store = corpus
        await run_corpus_ingest(
            session_factory=factory,
            embedder=_CountingEmbedder(),
            manifest_path=manifest,
            store=store,
        )
        reviews = await _reviews_of(factory, manifest, store)
        assert reviews["El que está"].state == UP_TO_DATE
        assert reviews["El que no está"].state == MISSING

    async def test_a_text_that_changes_comes_out_STALE_with_both_checksums(self, factory, corpus):
        """It is the case of #138: the file did not move, the extractor did. Here
        it is provoked from the other side —the body changes— because what health
        compares is the result, which is exactly what a new extractor moves."""
        manifest, store = corpus
        await run_corpus_ingest(
            session_factory=factory,
            embedder=_CountingEmbedder(),
            manifest_path=manifest,
            store=store,
        )
        file = manifest.parent / "files" / "boe" / "presente.txt"
        file.write_text("Artículo 1.\n\nEl plazo es de TREINTA DÍAS.", encoding="utf-8")

        revision = (await _reviews_of(factory, manifest, store))["El que está"]
        assert revision.state == STALE
        assert "checksum" in revision.reason

    async def test_another_embedder_is_also_STALE(self, factory, corpus):
        """Half of issue #80: same text, another model behind the vectors.
        Without this the counter kept saying 23 and two documents were orthogonal
        noise."""
        manifest, store = corpus
        await run_corpus_ingest(
            session_factory=factory,
            embedder=_CountingEmbedder(),
            manifest_path=manifest,
            store=store,
        )
        revision = (await _reviews_of(factory, manifest, store, embedder_name="gemini"))[
            "El que está"
        ]
        assert revision.state == STALE
        assert "embedder" in revision.reason

    async def test_what_is_declared_and_never_ingested_does_not_read_as_up_to_date(
        self, factory, corpus
    ):
        manifest, store = corpus
        reviews = await _reviews_of(factory, manifest, store)
        assert reviews["El que está"].state == NOT_INGESTED

    async def test_an_empty_file_is_not_a_document(self, factory, corpus):
        """Reachable and yet with no text: a scanned PDF, an error page served
        with a 200. It is not in the corpus whatever its row says."""
        manifest, store = corpus
        (manifest.parent / "files" / "boe" / "presente.txt").write_text("   ", encoding="utf-8")
        reviews = await _reviews_of(factory, manifest, store)
        assert reviews["El que está"].state == UNREADABLE
