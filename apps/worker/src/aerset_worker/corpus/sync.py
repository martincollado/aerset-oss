# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking the corpus PDFs from one environment to the next (issue #172).

The files are 85 MB of third-party publications that the repository deliberately
does not carry, so "deploy" never moves them and there has to be another road.
This is that road, and it is shaped like `catalog_sync.py` because the failure it
guards against is the same one: writing to production while believing you are in
staging.

## The three properties, and none of them is a flag

1. **The bucket of each environment is WRITTEN HERE, never read from a variable.**
   A mis-set variable is exactly how a script writes to production, and there is
   no variable here to mis-set. `test_corpus_sync.py` reads
   `infra/kustomize/overlays/{stg,pro}/kustomization.yaml` and fails if the two
   drift, so changing a bucket there cannot leave this pointing at the old one.
2. **One direction, and the reverse is not disabled — it cannot be NAMED.**
   `local-a-stg`, `stg-a-pro`, `local-a-banco`. There is no route that reaches
   production in one step, because that is the command nobody should be able to
   type at three in the morning. And nothing can bring production's corpus
   backwards: `pro` appears as a destination and never as a source.
3. **Dry run by default.** `--ejecutar` says the destination out loud and makes
   you type its name.

`banco` is a made-up environment that lives on your laptop, for rehearsing this
against something that is not one of the real buckets. `bucket = None` there is
not a default: that environment **cannot write to any bucket by construction**.

## What is compared, and why a second pass costs nothing

MD5, which is what GCS publishes per object, listed once per side. So a dry run
is a listing and a few bytes rather than 85 MB downloaded to discover that
everything already matches — and the dry run is a real reading of both stores,
not a promise.

## What this does NOT do

- It never deletes at the destination. An object the source no longer declares
  is reported, and removing it is a person's decision (the same reasoning as the
  catalog sync, and here with a second edge: an ingested document survives its
  manifest entry being disabled, so deleting the object would leave a citable
  document whose source cannot be re-read).
- It never writes a database row. Unlike the catalog, a corpus object has no
  column pointing at it: the manifest is the index, and the manifest travels in
  the image. Uploading a file changes nothing until somebody runs the ingest.
- It does not upload a file for a `[[document]]` that is disabled. Those are
  documents not collected yet (`corpus/README.md`), and shipping bytes for one is
  how a store fills up with things no environment reads.
"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aerset_worker.corpus.manifest import CorpusEntry
from aerset_worker.corpus.store import REPOSITORY_FILES_DIR, corpus_key

# ------------------------------------------------------------ environments --


@dataclass(frozen=True)
class Environment:
    """Where one environment's corpus lives.

    `bucket = None` means disk, and it means besides that this environment
    **cannot write to any bucket by construction**, not by configuration.
    """

    name: str
    #: The GCS bucket, or None for disk. A constant, never a variable.
    bucket: str | None
    #: Disk environments only: the environment variable holding the directory.
    dir_env: str | None = None
    dir_default: str = ""

    @property
    def readable(self) -> str:
        return f"gs://{self.bucket}" if self.bucket else f"disco {self.dir_default}"


ENVIRONMENTS: dict[str, Environment] = {
    "local": Environment(
        name="local",
        bucket=None,
        dir_env="CORPUS_LOCAL_DIR",
        # The repository's own corpus/files, which is where a laptop already
        # keeps them and what the ingest reads with no configuration at all.
        dir_default=str(REPOSITORY_FILES_DIR),
    ),
    "stg": Environment(name="stg", bucket="YOUR_PROJECT_STG-corpus"),
    "pro": Environment(name="pro", bucket="YOUR_PROJECT-corpus"),
    "banco": Environment(
        name="banco",
        bucket=None,
        dir_env="BANCO_CORPUS_DIR",
        dir_default=".corpus-banco",
    ),
}

#: The permitted routes, one way only. The inverse is not switched off and not
#: guarded by a question: there is no way to name it.
ROUTES: dict[str, tuple[str, str]] = {
    "local-a-stg": ("local", "stg"),
    "stg-a-pro": ("stg", "pro"),
    "local-a-banco": ("local", "banco"),
}

# -------------------------------------------------------------------- plan --

UPLOAD = "SUBIR"
REPLACE = "REEMPLAZAR"
SAME = "IGUAL"
MISSING_AT_SOURCE = "FALTA_EN_ORIGEN"
DISABLED = "DESACTIVADO"
UNDECLARED = "NO_DECLARADO"

#: What is going to be written. Everything else is information.
WRITES = (UPLOAD, REPLACE)
#: What has to be said even though the sync does nothing about it. Silence is
#: how a document nobody collected stays uncollected for another six months.
REPORTS = (MISSING_AT_SOURCE, DISABLED, UNDECLARED)


@dataclass(frozen=True)
class Action:
    kind: str
    title: str
    key: str | None = None
    note: str = ""


@dataclass
class Plan:
    source: str
    destination: str
    actions: list[Action] = field(default_factory=list)

    def of(self, *kinds: str) -> list[Action]:
        return [a for a in self.actions if a.kind in kinds]

    @property
    def counts(self) -> Counter[str]:
        return Counter(a.kind for a in self.actions)

    @property
    def writes(self) -> list[Action]:
        return self.of(*WRITES)


def _title_of(declarantes: list[CorpusEntry]) -> str:
    """How a FILE declared by several entries gets named.

    The file is named after what is inside it, not after whichever entry comes
    out first: whoever reads the plan before executing it has to be able to see
    that those 8,6 MB carry three guides, or they will believe the other two are
    still to be uploaded.
    """
    if len(declarantes) == 1:
        return declarantes[0].title
    return f"{len(declarantes)} entradas: " + " · ".join(e.title for e in declarantes)


def plan_sync(
    entries: list[CorpusEntry],
    *,
    source: dict[str, str],
    destination: dict[str, str],
) -> Plan:
    """What would be uploaded, what would be overwritten, what is not there.

    Pure on purpose: this is the half somebody has to be able to read before
    executing, and the half that has to be testable with no bucket in front of
    it. `source` and `destination` are `{key: md5}` as read from each store.

    **It is planned per FILE and not per entry**, which since issue #36 is not
    the same thing: several entries can declare the same `path` with different
    `pages`. Without grouping, the EASA guide's three entries produced three
    SUBIR of the same key — 26 MB for the 8,6 MB that have to move, and three
    lines for a single file in the output somebody reads before executing.

    A file is needed if AT LEAST ONE active entry declares it: disabling one of
    three does not withdraw the file the other two still need.
    """
    plan = Plan(source="origen", destination="destino")
    declared: set[str] = set()

    by_file: dict[str, list[CorpusEntry]] = {}
    for entry in sorted(entries, key=lambda e: (e.path or "", e.title)):
        if not entry.path:
            # A fetched url has no file to move. It is not reported as missing:
            # nothing about it belongs in a bucket.
            continue
        by_file.setdefault(corpus_key(entry.path), []).append(entry)

    for key, declarantes in by_file.items():
        declared.add(key)
        activos = [e for e in declarantes if e.enabled]
        title = _title_of(declarantes)
        if not activos:
            plan.actions.append(Action(DISABLED, title, key, "el manifiesto no lo tiene activado"))
            continue
        origin = source.get(key)
        if origin is None:
            plan.actions.append(
                Action(
                    MISSING_AT_SOURCE,
                    title,
                    key,
                    "el manifiesto lo declara y el origen no lo tiene",
                )
            )
            continue
        target = destination.get(key)
        if target is None:
            plan.actions.append(Action(UPLOAD, title, key))
        elif target == origin:
            plan.actions.append(Action(SAME, title, key))
        else:
            plan.actions.append(
                Action(REPLACE, title, key, "el destino tiene otro fichero en esa clave")
            )

    for key in sorted(set(destination) - declared):
        plan.actions.append(
            Action(UNDECLARED, key, key, "está en el destino y ningún documento lo declara")
        )
    return plan


# ------------------------------------------------------------------ stores --


def _md5_hex(data: bytes) -> str:
    # Not a security use: it is the digest GCS publishes per object, so it is the
    # one that lets both sides be compared without downloading either.
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def disk_index(directory: str) -> dict[str, str]:
    """`{key: md5}` for a directory laid out like the corpus files tree."""
    root = Path(directory)
    if not root.is_dir():
        return {}
    return {
        corpus_key(str(p.relative_to(root))): _md5_hex(p.read_bytes())
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".gitignore"
    }


def bucket_index(bucket: str) -> dict[str, str]:
    """`{key: md5}` for a bucket, from ONE listing and no download.

    The whole bucket, with no prefix: this one holds the corpus and nothing
    else, which is exactly why `corpus_key` has no prefix either.

    `blob.md5_hash` comes base64-encoded; it is decoded so both sides speak the
    same alphabet, because a comparison between two encodings of the same digest
    silently reports every object as different — and this script's output is
    read as "here is what will be overwritten".
    """
    from google.cloud import storage

    client = storage.Client()
    index: dict[str, str] = {}
    for blob in client.list_blobs(bucket):
        if not blob.md5_hash:
            continue
        index[blob.name] = base64.b64decode(blob.md5_hash).hex()
    return index


def content_type_for(key: str) -> str:
    """What the object is served as. A wrong one is not fatal here — nothing
    renders these in a browser — but `application/octet-stream` on a PDF makes a
    bucket listing unreadable to the person auditing it."""
    guessed, _ = mimetypes.guess_type(key)
    return guessed or "application/octet-stream"
