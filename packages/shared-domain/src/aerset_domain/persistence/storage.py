# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where uploaded documents live.

It lives in `persistence` and not in `apps/api` since 2026-08-05, next to
`database.py`, because THREE applications need it: the API writes, the back
office reads and the worker sweeps orphans. The back office already imported from
`aerset_api` —a coupling between applications that the repo's rule forbids in
the other direction and that nobody here had looked at— and the worker could not
even do that: it does not have that dependency, so the sweep failed with
`ModuleNotFoundError` the moment it really ran.

Duplicating the backend logic in the worker would have been worse: two places
deciding where the files are.


Two backends behind one interface, chosen by `STORAGE_BACKEND`, the same shape
the embeddings backends already follow:

  local  a directory on disk. Development only — a pod with state is not a
         production answer, and it does not survive a rescheduling.
  gcs    Google Cloud Storage. Needs GCS_BUCKET and ambient credentials
         (Workload Identity in the cluster, ADC locally).

The key is opaque to callers, and there are exactly TWO shapes:

  `{tenant_id}/{kind}/{uuid}`       a tenant's file (`build_key`)
  `community/{kind}/{id}/{uuid}`    community data (`build_community_key`)

The tenant prefix is belt and braces over RLS: one tenant's object cannot be
addressed from another's row even if a query forgets its WHERE. Community data
does NOT carry a tenant and that is not an oversight — a spot is uploaded by one
person and seen by everybody (see migration 0029's header). What protects those
files is the very policy of the spot they hang off, checked in the API before
serving them, plus the fact that the bucket is not public.

Nothing here signs public URLs: documents are served through the API, which
checks the session and the tenant first. A signed URL that outlives the check is
a document leak waiting to happen.

## Missing and unreachable are two answers, told apart HERE

`get` raises `ObjetoAusente` where —and only where— the store means «that key is
not here». It is the same rule `backoffice-api/storage.py` and
`worker/corpus/store.py` already write down, and it was missing on the path that
serves a tenant's own papers: a `documents` row pointing at an object that is no
longer in the bucket answered a bare **500**, i.e. «we are broken» about a store
that is working perfectly. Translating at this frontier is what lets a caller
answer 404 to a ghost without an `except Exception` swallowing an outage.
"""

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

#: The classes of file a tenant stores. The value IS the key's segment, so
#: renaming one leaves the old objects where they were — they are read all the
#: same, because the key is stored in the row and nobody rebuilds it.
KIND_DOCUMENTS = "documentos"
KIND_STORYBOARD = "storyboard"
#: A shoot's field dossier (issue #107). It is the ONLY class with no row: it is
#: composed out of the original documents, so it can be generated whole again and
#: storing it in the database would be storing a derivative. That would leave it
#: outside `stored_objects` and therefore the worker's sweep would denounce it as
#: an orphan once a day, with its key and at ERROR level. That is why the segment
#: is its own and `is_ephemeral_key()` exists: the sweep recognises it, does not
#: denounce it, and deletes it once its deadline passes.
KIND_DOSSIER = "dossier"
#: A DJI `.txt` record waiting for the worker to read it (issues #242/#243). It is
#: the SECOND ephemeral class and it is ephemeral for a harder reason than the
#: dossier's: ADR-026 says the uploaded file is not stored, so an object that
#: outlives its `flight_import_jobs` row is not untidiness, it is a movement
#: record of somebody's flight sitting in a bucket. The worker deletes it whatever
#: happens; this segment is what makes the sweep the second floor rather than an
#: accuser — without it, every log the worker failed to delete would come out once
#: a night as `storage_orphans_found` at ERROR and none of them would ever be
#: removed, because the sweep only deletes what it recognises.
#:
#: The segment is English — `storyboard`'s shape and not `documentos`'s. The two
#: Spanish values above are older than the rule (#222: an identifier is English,
#: what a person reads is Spanish) and they may not be corrected, because the
#: value IS the key and the objects already written carry it.
KIND_FLIGHT_LOG = "flight-log"

#: A studio's whole logbook, with telemetry, zipped up (issue #248). The THIRD
#: ephemeral class, and it is ephemeral for the dossier's reason and not the DJI
#: record's: it is a DERIVATIVE this system composed out of rows that stay exactly
#: where they were, so it can be built again by pressing the same button and
#: keeping it for ever would be keeping a second copy of a studio's movement
#: history in a bucket for no reason anybody could name.
#:
#: **Its lifetime is not the dossier's**, and the two are told apart in
#: `storage_sweep` by kind rather than shared. A dossier is downloaded on the spot
#: and what goes to the field is the copy on the phone; this is asked for when
#: somebody is leaving the product or taking a backup, so a person who asks on a
#: Friday must not find a dead link on Monday. See `flight_export.ARCHIVE_LIFETIME`.
#:
#: The segment is English — `flight-log`'s and `storyboard`'s shape, and #222's
#: rule. The two Spanish values above are older than the rule and may not be
#: corrected, because the value IS the key and the objects already written carry it.
KIND_HISTORY_EXPORT = "history-export"

#: The JPEGs a DJI record carries inside it (issue #243). **Not ephemeral**, and
#: that is the whole difference with the class above: the record is thrown away
#: and its photos are kept, because they are the only thing left of the moment
#: they were taken. One class of their own so the bucket listing tells them from
#: a tenant's papers, and so a lifecycle policy can treat them differently.
KIND_FLIGHT_PHOTO = "flight-photo"

#: The thumbnail the BROWSER made of a photo or a video of the aircraft's card,
#: matched to a flight by a person (migration 0155). **Not ephemeral** and not
#: `flight-photo`: the original never leaves the person's machine, this ≤ 480 px
#: WebP is the only copy we hold, and it is a person's choice rather than
#: something the record carried — a class of its own so the bucket listing and a
#: lifecycle policy can tell the two apart.
KIND_FLIGHT_MEDIA = "flight-media"

#: The pre-flight video of «Rodando» (issue #370, migration 0156): a ≤ 30 s clip
#: recorded around the take-off point. **Not ephemeral, and not swept by age
#: here**: it has a ROW (`preflight_videos.video_key`) for as long as it exists, so
#: the orphan sweep sees it through `stored_objects`; it is retired after
#: `preflight_video.VIDEO_RETENTION_DAYS` by its OWN job, which blanks the key on
#: the row first and deletes the object after — the order every removal follows.
KIND_PREFLIGHT_VIDEO = "preflight-video"
#: The keyframes of that clip: up to four small JPEG/WebP the client drew, which
#: stay with the session and the flight after the video is gone.
KIND_PREFLIGHT_FRAME = "preflight-frame"
#: A crew's push-to-talk note from Rodando's tower (issue #372, migration 0158).
#: **Not ephemeral** in the sweep's sense — its row points at it until it expires —
#: and it does expire: `session_channel.VOICE_NOTE_RETENTION_DAYS` (30) after it was
#: recorded, the worker's `voice_note_sweep` clears the row's key and deletes the
#: object (rows → COMMIT → bucket). A class of its own so a bucket listing shows
#: what it is and a lifecycle rule could back the job up.
KIND_SESSION_VOICE = "session-voice"

#: The classes the worker's sweep may DELETE. It is a set and not a chain of
#: `or`s so that adding a third one is one line in one place: the day these
#: names live in two functions is the day one of them stops being swept. **The
#: third arrived on 2026-09-09 (#248) and it was exactly one line**, which is what
#: that sentence was written to buy.
#:
#: What is NOT here is how long each of them lives: the three do not share a
#: deadline and `storage_sweep` decides that per kind. Membership of this set is
#: «the sweep may take this away»; the term is a different question and putting
#: both here would have made one of them wrong for two of the three.
EPHEMERAL_KINDS = frozenset({KIND_DOSSIER, KIND_FLIGHT_LOG, KIND_HISTORY_EXPORT})


def build_key(tenant_id: str, kind: str, filename: str) -> str:
    """`{tenant}/{kind}/{uuid}.ext` — with a tenant prefix, no collisions, and
    keeping the extension so that the download and the sniffing behave.

    The KIND segment was added on 2026-08-05, and it is not cosmetic. Before,
    everything of a tenant's fell into the same drawer: the operator certificate
    and a storyboard sketch were two indistinguishable uuids under the same
    prefix. With what is coming —flight logs, GPX tracks, more certificates— that
    makes two concrete things impossible: setting a different lifecycle policy
    per class in GCS, and looking at a bucket listing and understanding what is
    there.

    It is the same shape `build_community_key` already used. What was odd was
    that the tenant side did not follow it.

    **The old keys are still valid.** They are opaque and they live in their row;
    nothing recomputes them. The bucket stays mixed until somebody decides to
    migrate them, and that is a separate job that is not needed today.
    """
    suffix = Path(filename).suffix[:10]
    return f"{tenant_id}/{kind}/{uuid.uuid4()}{suffix}"


def build_community_key(kind: str, entity_id: str, filename: str) -> str:
    """Key for a community file: a track, a photo of a spot.

    `community/` as the first segment on purpose: in a bucket listing it can be
    seen at a glance what belongs to a customer and what belongs to everybody,
    and a lifecycle policy can treat them differently without guessing.

    It does NOT carry a `tenant_id`, and that absence is the decision: hanging a
    spot off a tenant would make it invisible to everybody else, which is exactly
    the opposite of what it exists for. The protection is given by the API, which
    checks the spot before serving the object.
    """
    suffix = Path(filename).suffix[:10]
    return f"community/{kind}/{entity_id}/{uuid.uuid4()}{suffix}"


#: The class of an object whose key was written BEFORE the kind segment existed
#: (2026-08-05). Two segments, `{tenant}/{uuid}`, and nothing in the key says what
#: the file is. It is a column of the garbage report and not a discard: `build_key`
#: promises those keys stay valid and nobody recomputes them, so without a name of
#: their own their orphans would be counted under whatever the report used as a
#: fallback — or, worse, not counted at all. **Four of them in the local store on
#: 2026-09-13.** English, like every identifier written after #222.
KIND_LEGACY = "legacy"


def kind_of_key(key: str) -> str:
    """The class segment of one of OUR keys, for counting by class.

    It lives beside `build_key` and `is_ephemeral_key` for their reason, which is
    the one that matters here too: whoever writes the key and whoever counts it
    have to agree on where the class is, and a second copy of that rule is a
    report that stops recognising a class the day the shape moves.

    **The report's class comes from the KEY and never from `stored_objects.kind`,
    and that is the decision.** An orphan is a file with no row, so the view's
    column cannot name it at all — and the orphan is the whole subject of the
    report. Deriving every number from the key is what makes a row of that table
    comparable with itself: `documentos` orphans beside `documentos` ghosts. Split
    between the two vocabularies, the screen would grow a `spot_photos` row that
    can never hold an orphan and a `photos` row that can never hold a ghost — two
    half-empty columns for one fact.

    Both of our shapes put the class second (`{tenant}/{kind}/{uuid}` and
    `community/{kind}/{id}/{uuid}`), so one expression covers them. A key with no
    class segment is `KIND_LEGACY` and never an exception: this is called once per
    object in a bucket listing, and a raise there would lose the whole sweep over a
    file somebody copied in by hand.

    **It is for the DOCUMENTS store.** The catalog's keys are
    `catalog/{model}/{uuid}`, so the second segment there is a model id and asking
    this would split that store by MODEL — a listing, not a set of classes. The
    catalog holds exactly one class of file and its sweep says so with a constant.
    """
    parts = key.split("/")
    return parts[1] if len(parts) >= 3 else KIND_LEGACY


def is_ephemeral_key(key: str) -> bool:
    """Is it a derivative this system can regenerate and therefore throw away?

    It lives here and not in the worker because they are TWO sides of the same
    decision: whoever writes the key (the API) and whoever sweeps it (the worker)
    have to agree on what shape it has, and with the rule duplicated, the day the
    prefix changes the sweep would stop recognising them and would start calling
    them orphans.

    Only the tenant shape `{tenant}/{kind}/{uuid}`. Community data is discarded
    explicitly: there the second segment is the spot's kind of data, and a kind
    called «dossier» would delete people's photos.

    **Three classes since #248, and the set is what makes that readable.** The
    dossier and the history archive are derivatives that can be composed again;
    the DJI record is an upload that ADR-026 says is not kept. They are ephemeral
    for two different reasons and this function is asked only one question — «may
    the sweep take it away» — which all three answer the same way. How LONG each
    one lives is the sweep's, and it is not the same number for all three.
    """
    parts = key.split("/")
    return len(parts) == 3 and parts[0] != "community" and parts[1] in EPHEMERAL_KINDS


class ObjetoAusente(LookupError):
    """The key is in the row and the store does not have that object.

    Same name and same shape as `backoffice-api/storage.py::ObjetoAusente`, on
    purpose: one word for one fact, so the two halves of the product can be read
    and searched the same way. It is a type of ours and never each backend's own
    error, because whoever handles it has to be able to tell «that object is not
    there» —a broken row, a 404— from «the store is not answering» —an outage, a
    500. With `FileNotFoundError` on a laptop and Google's `NotFound` in the
    bucket, the only way to treat them alike was an `except Exception`, and that
    `except` turns a GCS outage into a reassuring «no such file».

    **Only the «not there».** A 403, a bucket falling over or a network failure
    keep rising untouched: those are our own outages and have to be seen as such.
    Each backend translates its own at this frontier.

    **Raised by `get` and by nothing else.** `delete` answers the same thing in
    both backends —nothing— and the reasoning is in `Storage.delete`. That is the
    opposite of `backoffice-api/storage.py`, whose `delete` raises this, and the
    difference is not an oversight: see that method's docstring.
    """


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str | None) -> None: ...

    async def get(self, key: str) -> bytes:
        """The object's bytes. `ObjetoAusente` if the key is not there."""
        ...

    async def delete(self, key: str) -> None:
        """Make sure that key is not in the store. **Idempotent: an object that
        is already gone is not an error, in EITHER backend.**

        This used to be the one place the two backends disagreed —disk was silent
        (`missing_ok=True`) and GCS raised Google's `NotFound`— which is the
        asymmetry issue #129 had already fixed in the back office's store, left
        standing here because levelling it needed reading the callers first. They
        were read, and every one of them wants this:

        - **Three did not catch anything at all** (`spots.py::delete_track` and
          the two objects of `delete_photo`). They delete the row, `commit`, and
          only then touch the store, so on GCS a second delete —or a hand-tidied
          bucket— turned a **204 into a 500 after the row is already gone**. The
          request failed and the work was done. **Closed on 2026-08-17**: those
          three go through `spots.py::_delete_or_orphan` and report the orphan
          like everybody else, so today there is no caller of this method left
          without an `except`. That does not soften the argument below — it
          removes the case where a raise would have been *lethal* and leaves the
          case where it would have been a *lie*, which is what decides this.
        - **Six catch `Exception` and report an ORPHAN**
          (`delete_account_orphan_blob`, `spot_delete_orphan_blob`,
          `storyboard_orphan_blob`, the worker's `storage_efimero_no_borrado`).
          That is the opposite word: an orphan is an object with no row, and here
          there is no object at all. `delete_account_orphan_blob` is logged at
          ERROR precisely so it hurts to read — «a personal file left in the
          bucket when somebody asked for nothing to be left» — so a false one is
          the alarm that cries wolf on the one alarm that must not.
        - **The worker's ephemeral purge would never count it**, so a dossier
          whose object went by another route would be retried every night for
          ever and reported as a failure each time.

        Nobody inspects the exception, so nothing is lost by not raising it, and
        the failure it produces today is in every case a lie about what happened.

        **The back office's store keeps raising `ObjetoAusente` from `delete`,
        deliberately.** There the caller USES the distinction: `DELETE
        /v1/catalog/{id}/image` answers `ghost: true` so whoever pressed it is
        told the photo was already missing instead of being sent to hunt for an
        object in a bucket. A distinction nobody reads is noise; that one is read.

        What is NOT swallowed here is everything else: a 403, a bucket falling
        over, a network failure. They keep rising, and the callers above keep
        reporting them — those are the real orphans.
        """
        ...

    async def list_keys(self) -> dict[str, datetime]:
        """Every key in the store with the date it was written.

        It exists for ONE thing: crossing them with what the database says and
        finding files no row points at any more. The `stored_objects` view
        answers the opposite question —which rows there are— and neither of the
        two on its own detects an orphan.

        The DATE goes here and it is not an extra: a freshly written file may be
        between the `put` and the `commit` of its row, so without its age one
        would have to choose between chasing ghosts and skipping the whole sweep
        the moment somebody uploads something — and the latter leaves the job
        never running at all in a system with usage.

        It returns everything unpaginated. With today's volumes that is plenty,
        and the day it is not it will show, because the sweep will take longer:
        better that than a speculative pagination nobody has measured.
        """
        ...

    async def list_objects(self) -> dict[str, tuple[datetime, int]]:
        """Every key with the date it was written AND its size in bytes.

        `list_keys` plus the size, for the ONE caller that adds bytes up: the
        media half of the sweep reconciles each studio's ledger against what the
        bucket really holds (ADR-060, issue #383). Same permission as listing —
        GCS hands the size in the listing, nothing is downloaded.
        """
        ...


class LocalStorage:
    """Files under a directory. Development only."""

    def __init__(self, root: str) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self._root / key).resolve()
        # A key is built by us, but never trust one into a path traversal.
        if not str(p).startswith(str(self._root.resolve())):
            raise ValueError("clave de almacenamiento fuera de la raíz")
        return p

    async def put(self, key: str, data: bytes, content_type: str | None) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    async def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise ObjetoAusente(key) from exc
        except IsADirectoryError as exc:
            # A directory named like the key is not a file that can be served,
            # and answering 500 for it would blame the store for a key that is
            # simply not an object. Same reading as the `is_file` of the back
            # office's `exists`.
            raise ObjetoAusente(key) from exc

    async def delete(self, key: str) -> None:
        # `missing_ok` is the contract of `Storage.delete`, not a convenience:
        # deleting what is already gone is not an error. GCS answers the same.
        self._path(key).unlink(missing_ok=True)

    async def list_keys(self) -> dict[str, datetime]:
        return {
            str(p.relative_to(self._root)): datetime.fromtimestamp(p.stat().st_mtime, tz=UTC)
            for p in self._root.rglob("*")
            if p.is_file()
        }

    async def list_objects(self) -> dict[str, tuple[datetime, int]]:
        out: dict[str, tuple[datetime, int]] = {}
        for p in self._root.rglob("*"):
            if p.is_file():
                st = p.stat()
                out[str(p.relative_to(self._root))] = (
                    datetime.fromtimestamp(st.st_mtime, tz=UTC),
                    st.st_size,
                )
        return out


class GcsStorage:
    """Google Cloud Storage. Lazy import so the API runs without the package
    when the backend is not in use."""

    def __init__(self, bucket: str) -> None:
        try:
            from google.cloud import storage
        except ImportError as exc:  # pragma: no cover - depends on deployment
            raise RuntimeError(
                "STORAGE_BACKEND=gcs necesita google-cloud-storage instalado"
            ) from exc
        self._bucket = storage.Client().bucket(bucket)

    async def put(self, key: str, data: bytes, content_type: str | None) -> None:
        import anyio

        blob = self._bucket.blob(key)
        # The client is synchronous; keep it off the event loop.
        await anyio.to_thread.run_sync(lambda: blob.upload_from_string(data, content_type))

    async def get(self, key: str) -> bytes:
        import anyio
        from google.api_core import exceptions as gcs_errors

        blob = self._bucket.blob(key)
        try:
            return await anyio.to_thread.run_sync(blob.download_as_bytes)
        except gcs_errors.NotFound as exc:
            # Only the «not there». A 403 (`Forbidden`), a 500 from the bucket or
            # a network failure keep rising: they are outages, not ghosts, and
            # answering 404 to them invites the one fix that fixes nothing —
            # uploading the file again.
            raise ObjetoAusente(key) from exc

    async def delete(self, key: str) -> None:
        import anyio
        from google.api_core import exceptions as gcs_errors

        blob = self._bucket.blob(key)
        try:
            await anyio.to_thread.run_sync(lambda: blob.delete(if_generation_match=None))
        except gcs_errors.NotFound:
            # The only one swallowed, and it is swallowed rather than translated:
            # `Storage.delete` promises idempotence, so «it was already gone» is
            # success and there is nothing for a caller to tell apart. A 403 or a
            # bucket falling over keep rising — those leave a real orphan, which
            # is what the callers' ERROR lines are for.
            return

    async def list_keys(self) -> dict[str, datetime]:
        import anyio

        # The client is synchronous and listing a whole bucket can take a while;
        # off the event loop, like the rest of this backend.
        def _listar() -> dict[str, datetime]:
            return {
                b.name: (b.time_created or datetime.now(UTC)) for b in self._bucket.list_blobs()
            }

        return await anyio.to_thread.run_sync(_listar)

    async def list_objects(self) -> dict[str, tuple[datetime, int]]:
        import anyio

        def _listar() -> dict[str, tuple[datetime, int]]:
            return {
                b.name: (b.time_created or datetime.now(UTC), int(b.size or 0))
                for b in self._bucket.list_blobs()
            }

        return await anyio.to_thread.run_sync(_listar)


def get_storage(backend: str, *, local_dir: str, gcs_bucket: str | None) -> Storage:
    if backend == "gcs":
        if not gcs_bucket:
            raise RuntimeError("STORAGE_BACKEND=gcs necesita GCS_BUCKET")
        return GcsStorage(gcs_bucket)
    return LocalStorage(local_dir)


#: Environments where `local` storage means losing documents rather than
#: keeping them somewhere convenient.
DEPLOYED_ENVIRONMENTS = frozenset({"stg", "pro"})


def check_configuration(backend: str, *, gcs_bucket: str | None, environment: str) -> None:
    """Fail at startup, not on the first upload — and not months later.

    The failure this exists for is not exotic. `local` is the DEFAULT, it writes
    to a path inside the container, and the API deployment mounts no volume
    there. So a deployment that merely forgot to set `STORAGE_BACKEND` accepts
    uploads, writes them to the pod's ephemeral layer and loses every one of
    them on the next restart — while the database rows survive, pointing at keys
    that no longer resolve. Nothing errors, nothing logs, and the documents
    section keeps listing files that 404 on download. That is exactly how
    staging ran until 2026-07-29.

    Refusing to start is the right answer because the alternative is accepting a
    licence or an insurance certificate from a customer and silently throwing it
    away. A pod that will not start is loud; this is not.

    Deliberately NOT checked: whether GCS is reachable. Reaching a remote
    service at startup would make every pod restart depend on that service being
    up, and an outage of document storage must not stop the API serving the rest
    of the product. Configuration is ours to get right; availability is not.
    """
    if backend == "local":
        if environment in DEPLOYED_ENVIRONMENTS:
            raise RuntimeError(
                f"STORAGE_BACKEND=local en ENVIRONMENT={environment}: los documentos "
                "subidos irían al sistema de ficheros efímero del pod y se perderían "
                "en el siguiente reinicio, dejando filas en la base de datos que "
                "apuntan a nada. Usa STORAGE_BACKEND=gcs con GCS_BUCKET."
            )
        return

    if backend != "gcs":
        raise RuntimeError(f"STORAGE_BACKEND desconocido: {backend!r}")

    if not gcs_bucket:
        raise RuntimeError("STORAGE_BACKEND=gcs necesita GCS_BUCKET")

    try:
        from google.cloud import storage  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("STORAGE_BACKEND=gcs necesita google-cloud-storage instalado") from exc

    cred = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    # Empty is fine where Workload Identity supplies ADC with no file on disk.
    # Set-but-missing is not: it means the Secret did not mount, and the client
    # would quietly fall back to whatever ambient identity exists — or to none —
    # and only say so when a user tries to upload something.
    if cred and not Path(cred).is_file():
        raise RuntimeError(
            f"GOOGLE_APPLICATION_CREDENTIALS apunta a {cred}, que no existe. "
            "¿Falta el Secret aerset-gcs-credentials?"
        )
