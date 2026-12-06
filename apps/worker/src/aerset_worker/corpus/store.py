# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the corpus PDFs live, and what it means that one of them is not there.

Issue #172. Until 2026-08-12 the answer was "on Martin's laptop": `corpus/files/`
carries a `.gitignore` that excludes every PDF (85 MB of third-party
publications, some redistribution-restricted), so the repository keeps the
manifest and the empty directories and nothing else. The worker image is built
from the repository, so it has never carried a single one of them, and running
`python -m aerset_worker.ingest_corpus` inside the stg pod failed with
`missing corpus file` on **21 of 23** documents — measured, in the pod.

## One bucket per environment, and the argument is NOT the catalog's

The other four buckets are split by environment and `infra/gcp/storage.sh` says
why: with a shared catalog bucket, a photo uploaded while testing in stg showed
up in production instantly, with no promotion step. That argument does not
transfer on its own — the corpus is curated reference material, and a *new*
document cannot reach an environment without its `[[document]]` block in the
manifest, which travels in the image and therefore through a deploy.

What does transfer is the other half, and it is enough on its own: **a document
already in the manifest, REPLACED in the bucket, reaches production on the next
ingest with no code change and nobody deciding.** That is precisely how the
corpus goes from citing the current AESA edition to citing a draft somebody was
trying out. And there is a second reason that is harder than the first: stg runs
on RKE2, which has no Workload Identity, so its worker holds a **downloadable
JSON key** — a key that must not be able to read production's corpus. A shared
bucket, or one bucket with two prefixes, would hand it exactly that.

So: `YOUR_PROJECT-corpus` and `YOUR_PROJECT_STG-corpus` (project YOUR_PROJECT_STG since 2026-10-02). The cost is
uploading twice, which `scripts/sync_corpus_files.py` makes one command.

## The key is DERIVED from the manifest, unlike the catalog's

It is the `path` the entry already declares (`aesa/formacion-a1-a3-ed12.pdf`),
with no prefix — see `corpus_key`. A catalog key mints a fresh uuid per upload
and carries the model's id, because there the truth is a database row whose id
differs per environment (issue #124). Here the truth is the manifest, it is in
the image and in git, and it is the same file in every environment — so the key
has to be computable **without a database**, which is what lets the ingest
resolve an entry with nothing but the manifest in front of it.

The consequence to know: the same path always means the same object, so
uploading a corrected edition under the same path REPLACES it. That is the
intended behaviour (a corrected PDF is the same document) and it is why the sync
script prints what it is about to overwrite.

## Missing, denied and unreadable are three different answers

`FileNotFoundError` on a laptop, `NotFound` and `Forbidden` from GCS. They are
translated into types of ours at this boundary and never collapsed into an
`except Exception`, for the reason `backoffice-api/storage.py::ObjetoAusente`
already records: an `except Exception` turns a GCS outage into a reassuring "not
there". Here it would be worse than reassuring — the ingest already treats one
failing document as "log it and carry on", so a 403 that reads like "this file
does not exist yet" is a corpus that goes half-loaded with the run reporting
success. That is the state issue #172 was opened over.
"""

from __future__ import annotations

from pathlib import Path

import httpx2
import structlog

from aerset_worker.corpus.manifest import CorpusEntry

log = structlog.get_logger(__name__)

#: `apps/worker/corpus` — the manifest, and on a laptop the PDFs too.
CORPUS_DIR = Path(__file__).resolve().parents[3] / "corpus"
DEFAULT_MANIFEST = CORPUS_DIR / "manifest.toml"
#: The repository's own files directory. It is the DEFAULT local store, so a
#: laptop keeps working exactly as it did: drop the PDF here, run the ingest.
REPOSITORY_FILES_DIR = CORPUS_DIR / "files"


def corpus_key(path: str) -> str:
    """The object key for a manifest `path`. Pure, and the only place it is built.

    Both halves — the ingest that reads and the sync that writes — call it, so
    the two cannot disagree about where a document lives. That is the same
    discipline `is_ephemeral_key()` applies to the ephemeral dossier.

    **There is no prefix, and that is a decision rather than an omission.**
    `community/` exists in `persistence/storage.py` because that bucket mixes a
    tenant's files with the commons and a listing has to say which is which.
    This bucket holds the corpus and nothing else, so a prefix would buy no
    distinction and would cost the one property worth having: the key on the
    bucket is byte for byte the path on a laptop, so `gs://…/aesa/` and
    `corpus/files/aesa/` are the same listing and neither side has to be
    translated to be read.
    """
    return path.lstrip("/")


class CorpusFileMissing(LookupError):
    """The manifest declares this file and the store does not have it.

    Told apart from `CorpusFileDenied` on purpose: this one is fixed by
    uploading the file, the other by a binding in `infra/gcp/storage.sh`, and a
    single message covering both sends whoever reads it to the wrong place.
    """


class CorpusFileDenied(PermissionError):
    """The store answered 403.

    Almost always the worker's identity: `storage.objects.get` is granted ONLY
    on the corpus bucket, and only through `aersetCorpusReader`. A 403 here
    with the object present means the role, the binding or the namespace moved —
    see `infra/kustomize/base/worker/serviceaccount.yaml`.
    """


class CorpusStore:
    """Reads corpus objects. Read-only, deliberately: it has no `put`.

    Nothing in the worker writes to this bucket and nothing should — the upload
    path is `scripts/sync_corpus_files.py`, run by a person with their own
    credentials. The absence of a `put` here is the code-side half of the
    absence of `storage.objects.create` in the worker's role: two halves of the
    same decision, in the two files where each is enforceable.
    """

    def __init__(self, backend: str, *, local_dir: str, bucket: str) -> None:
        from aerset_domain.persistence.storage import get_storage

        self._backend = backend
        self._bucket = bucket
        self._local_dir = local_dir
        self._inner = get_storage(backend, local_dir=local_dir, gcs_bucket=bucket)

    @property
    def description(self) -> str:
        """Where this store is, in one line, for a log and for a person."""
        return f"gs://{self._bucket}" if self._backend == "gcs" else f"disk {self._local_dir}"

    async def read(self, path: str) -> bytes:
        key = corpus_key(path)
        try:
            return await self._inner.get(key)
        except Exception as exc:
            raise _translate(exc, key=key, where=self.description) from exc


def _translate(exc: Exception, *, key: str, where: str) -> Exception:
    """Each backend's "not there" and "not allowed", as one pair of types.

    The Google exceptions are imported inside the function: `google-cloud-storage`
    is a hard dependency of this worker (issue #128) but the local backend must
    keep working in a test environment that does not import it, and an
    unconditional import at module scope would make this module's failure mode
    depend on a package it does not otherwise use.
    """
    from aerset_domain.persistence.storage import ObjetoAusente

    # The store has translated its own «not there» since 2026-08-14. Without this
    # clause the ingest would stop saying `missing corpus file` and would report
    # the raw exception instead —no error, just a worse sentence— which is the
    # difference between «somebody has to upload this» and «something broke».
    if isinstance(exc, ObjetoAusente):
        return CorpusFileMissing(f"missing corpus file: {key} in {where}")
    if isinstance(exc, FileNotFoundError):
        return CorpusFileMissing(f"missing corpus file: {key} in {where}")
    if isinstance(exc, PermissionError):
        return CorpusFileDenied(f"corpus file denied: {key} in {where}")
    try:
        from google.api_core import exceptions as gcs_errors
    except ImportError:  # pragma: no cover - only where the package is absent
        return exc
    if isinstance(exc, gcs_errors.NotFound):
        return CorpusFileMissing(f"missing corpus file: {key} in {where}")
    if isinstance(exc, gcs_errors.Forbidden):
        return CorpusFileDenied(f"corpus file denied: {key} in {where}")
    return exc


def build_corpus_store(settings) -> CorpusStore:
    """The store this environment's corpus lives in, or a refusal to guess.

    Two configuration errors are refused here rather than reported as 21 missing
    documents, because that is the difference between "somebody has to upload the
    files" and "somebody has to fix a variable", and the second one read as the
    first is a whole afternoon:

    - `STORAGE_BACKEND=gcs` with no `CORPUS_BUCKET`. Falling back to the image's
      directory would read an empty directory and blame the corpus.
    - `CORPUS_BUCKET` naming the documents or the catalog bucket. That is not
      theoretical: `storage_sweep` crosses those two buckets against the
      database, so 21 PDFs with no row would come out as 21 ORPHANS at ERROR
      every night, with their keys. Same ending as migration 0052, caught one
      step earlier — exactly what `_same_store` already does for the other pair.
    """
    if settings.storage_backend == "gcs":
        if not settings.corpus_bucket:
            raise RuntimeError(
                "STORAGE_BACKEND=gcs necesita CORPUS_BUCKET: sin él el corpus se "
                "leería del directorio de la imagen, que está vacío a propósito."
            )
        collisions = {
            "GCS_BUCKET": settings.gcs_bucket,
            "CATALOG_BUCKET": settings.catalog_bucket,
        }
        for name, other in collisions.items():
            if other and other == settings.corpus_bucket:
                raise RuntimeError(
                    f"CORPUS_BUCKET y {name} nombran el mismo bucket "
                    f"({settings.corpus_bucket}): el barrido de huérfanos denunciaría "
                    "cada PDF del corpus a diario y a nivel ERROR."
                )
    return CorpusStore(
        settings.storage_backend,
        local_dir=settings.corpus_local_dir or str(REPOSITORY_FILES_DIR),
        bucket=settings.corpus_bucket,
    )


async def load_entry(
    entry: CorpusEntry, *, store: CorpusStore, client: httpx2.AsyncClient
) -> tuple[bytes, str, str]:
    """`(data, content_type, filename)` for one manifest entry.

    A `path` entry comes from the store; a `url` entry is fetched. The manifest
    guarantees exactly one of the two (`_exactly_one_origin`), which is why there
    is no third branch here and no default.
    """
    if entry.path:
        return await store.read(entry.path), "", entry.path
    resp = await client.get(entry.url, follow_redirects=True)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    resp.raise_for_status()
    return resp.content, resp.headers.get("content-type", ""), entry.url or ""
