# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the corpus files come from, and the three answers that are not one.

Issue #172. Before it, every way of failing to read a corpus document came out
of the runner as the same thing — an exception, logged, and a run that ended
green. The distinction these tests pin is not cosmetic: **"upload the file",
"fix the binding" and "look at the source" are three different afternoons**, and
one message covering all three sends whoever reads it to the wrong one.
"""

from pathlib import Path

import pytest
from aerset_worker.corpus.manifest import CorpusEntry
from aerset_worker.corpus.store import (
    CorpusFileDenied,
    CorpusFileMissing,
    CorpusStore,
    build_corpus_store,
    corpus_key,
    load_entry,
)


class _Settings:
    """The four fields `build_corpus_store` reads, and nothing else."""

    def __init__(self, **kwargs):
        self.storage_backend = kwargs.get("storage_backend", "local")
        self.corpus_bucket = kwargs.get("corpus_bucket", "")
        self.corpus_local_dir = kwargs.get("corpus_local_dir", "")
        self.gcs_bucket = kwargs.get("gcs_bucket", "")
        self.catalog_bucket = kwargs.get("catalog_bucket", "")


class TestTheKey:
    def test_it_comes_from_the_manifest_and_not_from_the_database(self):
        """Derived from the path, the other way round from the catalog's.

        It is what lets the ingestion resolve an entry with the manifest in front
        of it and nothing else — with no database, and therefore without each
        environment's ids entering the equation (issue #124).
        """
        assert corpus_key("aesa/formacion-a1-a3-ed12.pdf") == "aesa/formacion-a1-a3-ed12.pdf"

    def test_the_bucket_key_IS_the_laptop_path(self):
        """No prefix, deliberately: this bucket carries the corpus and nothing
        else, so `gs://…/aesa/` and `corpus/files/aesa/` are the same listing and
        neither of the two sides has to be translated to be read."""
        assert corpus_key("/boe/rd.pdf") == "boe/rd.pdf"


class TestWhatItRefusesToBuild:
    """Two configuration errors that do NOT degrade into «faltan documentos».

    The difference between «hay que subir 21 ficheros» and «hay una variable mal
    puesta» is the whole afternoon of whoever reads it.
    """

    def test_gcs_with_no_bucket(self):
        with pytest.raises(RuntimeError, match="CORPUS_BUCKET"):
            build_corpus_store(_Settings(storage_backend="gcs"))

    def test_the_corpus_bucket_cannot_be_the_documents_one(self):
        """If they coincided, the orphan sweep would denounce every corpus PDF
        daily, with its key and at ERROR level — the same ending `_same_store`
        heads off for the other pair."""
        with pytest.raises(RuntimeError, match="GCS_BUCKET"):
            build_corpus_store(_Settings(storage_backend="gcs", corpus_bucket="x", gcs_bucket="x"))

    def test_nor_the_catalog_one(self):
        with pytest.raises(RuntimeError, match="CATALOG_BUCKET"):
            build_corpus_store(
                _Settings(storage_backend="gcs", corpus_bucket="x", catalog_bucket="x")
            )

    def test_locally_empty_means_the_repositorys_one(self):
        """The local path does not change with this issue: the PDF is dropped in
        `corpus/files/` and ingested, exactly as before."""
        store = build_corpus_store(_Settings())
        assert store.description.endswith("corpus/files")


class TestReading:
    async def test_it_returns_the_bytes(self, tmp_path: Path):
        (tmp_path / "boe").mkdir()
        (tmp_path / "boe" / "rd.pdf").write_bytes(b"%PDF-fake")
        store = CorpusStore("local", local_dir=str(tmp_path), bucket="")
        assert await store.read("boe/rd.pdf") == b"%PDF-fake"

    async def test_a_file_that_is_not_there_is_MISSING_and_says_so_with_its_key(
        self, tmp_path: Path
    ):
        store = CorpusStore("local", local_dir=str(tmp_path), bucket="")
        with pytest.raises(CorpusFileMissing) as exc:
            await store.read("boe/rd.pdf")
        # The key and the store, because without both the warning is no use for acting.
        assert "boe/rd.pdf" in str(exc.value)
        assert str(tmp_path) in str(exc.value)

    async def test_a_403_is_DENIED_and_NEVER_missing(self, tmp_path: Path):
        """The distinction that matters: uploading the file again would fix
        nothing, and a «no está» message invites exactly that."""
        file = tmp_path / "boe" / "rd.pdf"
        file.parent.mkdir()
        file.write_bytes(b"x")
        file.chmod(0o000)
        try:
            store = CorpusStore("local", local_dir=str(tmp_path), bucket="")
            with pytest.raises(CorpusFileDenied):
                await store.read("boe/rd.pdf")
        finally:
            file.chmod(0o600)


class TestLoadingAnEntry:
    async def test_an_entry_with_a_path_comes_from_the_store(self, tmp_path: Path):
        (tmp_path / "notas.txt").write_bytes(b"hola")
        store = CorpusStore("local", local_dir=str(tmp_path), bucket="")
        entry = CorpusEntry(source="TEST", title="t", path="notas.txt")
        data, content_type, name = await load_entry(entry, store=store, client=None)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        assert data == b"hola"
        assert name == "notas.txt"
        assert content_type == ""
