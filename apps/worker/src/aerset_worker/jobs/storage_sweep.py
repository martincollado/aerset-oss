# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files in the store no row points at any more.

## Why it is needed

The `stored_objects` view answers «what rows are there»; the bucket answers
«what files are there». Neither of the two on its own detects the mismatch, and
the mismatch costs money every month and —worse— is personal data still stored
after somebody asked for it to be deleted.

It happens through normal paths: a delete that fails after committing the
transaction (the account endpoint already records that case at ERROR level), a
process that dies between the `put` and the `commit`, or a partial restore.

## It only reports, it never deletes — with ONE exception, and it is enumerated

**And since wave 83a somebody ELSE can delete one, by hand, one at a time.** That is
`POST /v1/almacen/orphans/delete` in the panel, which re-checks the key against
`app_platform_stored_objects()` before touching anything — a key this pass called an
orphan last night may have grown a row since. Nothing about THIS job changes: it still
denounces and still deletes only expired ephemerals, and the reason is the one below —
its own IAM role holds `objects.delete` on the documents buckets to purge those, and
nothing else. What wave 83a added is the KEYS in `detail`, so the panel has something
to name.

It is this job's important decision. A sweep that deletes on its own is a sweep
that one day gets its criterion wrong and takes customers' documents with it —
and there is no wastebasket. Reporting costs one alert a month; getting it wrong
while deleting costs an operator licence somebody has to ask for again.

The exception are the **ephemerals**: today, a shoot's field dossier
(issue #107). It is nobody's file, it is a DERIVATIVE the API composes out of
the original documents, which stay intact where they are. It can be regenerated
by pressing the same button, it has no row backing it and one is written per
press, so without this the bucket grows with no ceiling.

The difference with an orphan is not one of degree: an orphan is a file whose
origin we do NOT know —hence it is only reported—, and an ephemeral was written
by this system with a lifetime decided in advance. `is_ephemeral_key()` lives in
`storage.py`, next to whoever builds the key, so the two halves cannot disagree.
And the ephemerals stay out of the orphan count: without that, every generated
dossier would come out daily in an ERROR with its key.

## And it does not look at what has just been uploaded

A freshly written file may be between the `put` and the `commit` of its row.
Without the grace margin, every sweep would catch the ones being born.

The grace is PER FILE, and the first version was not: it skipped the WHOLE sweep
if any row was recent, which in a system with use means the job never runs.
Green and doing nothing, which is the worst state for a watchdog.

## The two directions, and the second is the one that hurts

- **Orphan**: file with no row. It takes up space and gets paid for, nobody sees
  it. Annoying.
- **Ghost**: row with no file. The screen shows a document that on being pressed
  is not there. THAT has already happened in this project —the local store lived
  in the container's ephemeral `/tmp` and a recreation took away sketches and two
  real PDFs— and it was detected nowhere: it was found by opening the screen.

A ghost does not fix itself, so this sweep does not try to fix it either; it
names it, with its key, so somebody can decide whether to restore it or delete
the row. Both go to ERROR: they are not noise, they are data that is missing.

## TWO stores, and each one's cross is different (issue #131)

This job swept a single bucket —the documents one, `GCS_BUCKET`— and the catalog
photos live in another, `CATALOG_BUCKET`, that nobody looked at. It was not a
theoretical gap: on replacing a photo, the back office uploads the new one,
points the record at it and *then* tries to delete the previous one; if that
delete fails it is left with an orphan and only writes `catalog_image_orphan`.
That decision is the correct one —better a reported orphan than a record with no
photo— but it leans on somebody picking up afterwards, and there was nobody.

**The cross CANNOT be reused as it is, and that is why they are two functions
and not one with a parameter.** The only thing they share is the shape of the
question:

|                        | documents                         | catalog                           |
|------------------------|-----------------------------------|-----------------------------------|
| truth in the database  | the `stored_objects` view, via    | the `equipment_models`            |
|                        | `app_platform_stored_objects()`   | `.image_path`, `.model_source_path`|
|                        |                                   | and `.model_path` columns (#273)  |
| why that door          | 4 tables with FORCE: with no      | REFERENCE data table, no RLS      |
|                        | function the owner reads ZERO     | (`relrowsecurity = f`), the owner |
|                        | rows (migration 0052)             | reads it directly                 |
| cross key              | the key, and that is enough       | the key **and the model**: a      |
|                        |                                   | ghost is fixed on ITS record      |
| ephemerals             | the dossier, and they get deleted | **none**: nothing is deleted here |

The last row is the rule above applied to this bucket: in the catalog there is
no file this system writes with a lifetime decided in advance, so the catalog
sweep **only reports**. It is not only a code decision: **the worker has had its
own account since issue #130** (`aerset-worker@`, before that it borrowed the
API's) and its permissions were granted by measuring these two halves, not by
copying the role next door — list the four buckets, delete ONLY in the documents
ones. A delete here would also be a 403, and now it is because we decided it
that way and not because the borrowed credential was missing the permission. The
split is in `infra/gcp/storage.sh`; what each verb needs and why, in
`infra/kustomize/base/worker/serviceaccount.yaml`.

**A store that does not answer cannot leave the other unswept.** Each half
carries its own `try`, and both start BEFORE building the store. Building it is
exactly where this whole job blew up for five days (issue #128:
`google-cloud-storage` was missing and the exception came out without having
looked at anything). With a single store that was noisy; with two it would also
be incorrect, because the one that does work would be left unswept over
somebody else's failure.

## THE GARBAGE REPORT: it deletes nothing and it keeps the SERIES (wave 82)

§7.1 of `docs/decisiones/borrado-dossier.md`, and the sentence that motivates it is
its own: «hoy el barrido escribe `storage_orphans_found` y nadie puede decir si
sube». A log line at ERROR answers «how many tonight» and cannot answer «more than
last week», which is the only question a person can act on — one orphan is
céntimos, an orphan count that climbs is a delete path that is broken.

So this sweep now also writes, into the same `job_runs.detail` it has written since
migration 0025:

- **`clases`**, per CLASS of object and per store: what is on disk, what the
  database claims, orphans, ghosts, ephemerals deleted and the bytes. The class
  comes from the KEY (`kind_of_key`) and never from `stored_objects.kind`, for the
  reason written at that function: an orphan has no row, so the view's column
  cannot name the very thing this report is about.
- **`bytes_en_base` and `bytes_fantasmas`.** They are the only bytes that can be
  published honestly: `Storage.list_keys()` answers key → date, so the bucket
  cannot say how big an orphan is, and the interesting half is anyway the ghost's —
  bytes a screen is promising and that are not there.
- **`estudios_vacios`**, through the 0126 door, because «what is in this system
  that nobody can reach» is the same question one scale up. `-1`, never `0`, when
  the door is not there.
- **`huerfanos_claves`**, since wave **83a**: the orphan KEYS themselves, grouped by
  class and capped at `ORPHAN_KEYS_KEPT` per class, with whatever did not fit counted
  in `omitidas`. Until then this `detail` carried only counts, so `/almacen` could say
  «four orphans in `legacy`» and not WHICH four — and a screen that cannot name a key
  cannot offer to delete one, which is the §7 frontier this sweep's header is about.
  **The ten keys 82a's series is read through do not move**, and neither does the
  twenty-key ERROR line: a mail is not the place for a list that can be two hundred
  long.

**No new table**, and there did not need to be one: `job_runs` IS the series, it
carries no RLS (`relrowsecurity = f`, `relforcerowsecurity = f`, read on
2026-09-13) and the panel already reads it directly for the last pass.

**And no sibling job**, measured: the tally is Python over two dictionaries this
pass already holds, so it costs no I/O; a `garbage_report` of its own would list the
whole bucket a second time every day, which is the expensive half of this sweep.

The verdict is `report_storage`'s and it is asymmetric: a GHOST closes the row in
`error`, an ORPHAN does not. The argument is at that function, and it is
`corpus_health`'s own written exception for `extra` applied one bucket over — a red
light the documented remedy cannot turn off is a light people learn to ignore.

## And the vocabulary is the same in both

A catalog ghost comes out where the document ones come out —
`storage_ghosts_found`— with a `store` field saying which store it is talking
about. And besides, one by one, as `catalog_image_ghost`: it is the word issue
#129 put in the back office for the SAME fact discovered by the other route
(somebody opens the record), with the same fields, so searching that term finds
both and there is no third vocabulary to learn. The aggregate line gives the
count; the individual ones give the `model_id`, which is the only thing one can
act on — the key alone sends you hunting in the bucket for an object that is not
there.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.flight_export import ARCHIVE_LIFETIME
from aerset_domain.persistence.storage import (
    KIND_DOSSIER,
    KIND_FLIGHT_LOG,
    KIND_HISTORY_EXPORT,
    kind_of_key,
)
from aerset_worker.settings import Settings, get_settings

log = structlog.get_logger()

#: Which store each line talks about. It goes in ALL of them, the ones of the
#: sweep that already existed included: without the field, two sweeps writing
#: `storage_orphans_found` are indistinguishable in the aggregator, which is
#: exactly what is gained by using the same word for both.
DOCUMENTS = "documents"
CATALOG = "catalog"
MEDIA = "media"

#: The catalog's single class of file. A constant and not `kind_of_key`, because
#: over there the second segment is a MODEL id: asking for the class would split
#: that store by model, which is a listing of four photos and not a set of
#: classes. See `kind_of_key`'s last paragraph.
CATALOG_KIND = "catalog"

#: What the per-class tally counts, and the ORDER is the reading order: what is on
#: disk, what the database claims, what is left over each way, what was taken away.
#: One tuple so the zeros of a class that has none of something are written in one
#: place — a class present in the bucket and absent from the database has to come
#: out with `en_base: 0` and not with a missing key, or the screen's column would
#: have a hole where the answer is «ninguno».
TALLY_KEYS = (
    "en_disco",
    "en_base",
    "huerfanos",
    "fantasmas",
    "efimeros_borrados",
    "bytes_en_base",
    "bytes_fantasmas",
)

#: How many orphan KEYS one class may leave in `job_runs.detail`, per pass and per
#: store. **Two hundred**, and the number is about what the SCREEN is for: `/almacen`
#: lists them so a person can press one, and a page nobody can read to the end is a
#: page where the last key is unreachable by any means. It is also the cap the ERROR
#: line next door already lives by, one order of magnitude up — `storage_orphans_found`
#: publishes twenty, which is a mail's worth and not an inventory's.
#:
#: **Per class and not per store**, so a store with one noisy class cannot crowd the
#: others out of the list: the whole reason the tally is by class is that the class is
#: what somebody acts on.
#:
#: What does NOT fit is counted rather than dropped — see `_orphan_keys`. A boolean
#: would say «there are more» and lose the number, which is the number that answers
#: «how many can I not reach from here».
ORPHAN_KEYS_KEPT = 200

#: How many empty studios the 0126 door reports when the door is NOT there.
#:
#: **-1 and never 0**, which is `notice_mail`'s convention for «this half did not
#: run» and it matters more here than there: a zero on the garbage screen reads as
#: «there are no studios nobody is inside», which is the most expensive sentence a
#: maintenance page can say (§7 bis.1 of the deletion dossier paid for it once
#: already, over the FORCE tables answering a silent zero).
STUDIOS_NOT_COUNTED = -1

#: How much a freshly uploaded file is forgiven. One hour is generous for an
#: upload that takes seconds, and it avoids chasing ghosts.
GRACE = timedelta(hours=1)

#: How long a generated dossier lives. One day because the dossier is downloaded
#: on the spot and what is taken to the field is the copy on the phone, not the
#: one in the bucket; past that nobody looks at it any more and regenerating it
#: is a button. Careful with reading it as a guarantee: this sweep runs ONCE a
#: day, so a dossier lives between 24 and 48 hours. It is a ceiling, not an exact
#: term, and it is enough for what is needed, which is that they do not pile up.
DOSSIER_LIFETIME = timedelta(hours=24)

#: How long each ephemeral class lives, BY KIND. Issue **#248**, and the mapping
#: exists because the third class does not share the dossier's deadline and
#: pretending it did would have been the quietest possible way to break it.
#:
#: A field dossier is downloaded on the spot and what goes to the field is the
#: copy on the phone, so a day is generous. A history export is asked for when
#: somebody is leaving the product or taking a backup — a Friday request opened on
#: Monday — and its number lives in `flight_export.ARCHIVE_LIFETIME`, beside the
#: refusal that quotes it to a person and the worker that stamps `expires_at`. A
#: deadline written in three places is three deadlines.
#:
#: A DJI `.txt` keeps the dossier's day and that is not laziness: the job deletes
#: it in a `finally`, so anything this sweep still finds is a delete that failed,
#: and ADR-026 says that file is not stored. A day is already the second floor.
#:
#: An ephemeral kind with no entry here falls back to `DOSSIER_LIFETIME`, which
#: is the SHORTEST of the three: a class somebody adds to `EPHEMERAL_KINDS` and
#: forgets to give a term is swept sooner than intended, which is visible, rather
#: than kept for a week, which is not.
LIFETIMES: dict[str, timedelta] = {
    KIND_DOSSIER: DOSSIER_LIFETIME,
    KIND_FLIGHT_LOG: DOSSIER_LIFETIME,
    KIND_HISTORY_EXPORT: ARCHIVE_LIFETIME,
}


def lifetime_of(key: str) -> timedelta:
    """How long the object at this key is allowed to live.

    The kind is the SECOND segment of a tenant key — `is_ephemeral_key` is what
    guarantees this is one before it is asked — and it lives in one function so
    the sweep never spells the shape of a key out for itself.
    """
    return LIFETIMES.get(key.split("/")[1], DOSSIER_LIFETIME)


class GhostsFound(RuntimeError):
    """What closes `job_runs` as `error` so the watchdog has something to read.

    It carries the whole tally in `.detail`, and that is not decoration: see
    `report_storage` and `recording.recorded`. Without it, going red would throw
    away the very series this job now exists to keep.
    """

    def __init__(self, message: str, detail: dict[str, Any]) -> None:
        super().__init__(message)
        self.detail = detail


def _empty_tally() -> dict[str, int]:
    """A class's row, all zeros. `TALLY_KEYS` decides what a row has."""
    return dict.fromkeys(TALLY_KEYS, 0)


def _bump(tally: dict[str, dict[str, int]], kind: str, field: str, by: int = 1) -> None:
    """Add to one cell, creating the class's row if this is the first time it is seen.

    The classes are DATA and not an enumeration: the store holds keys written by
    four waves of this product, `KIND_LEGACY` among them, and a fixed list here
    would silently drop the class nobody thought of — which is the class most
    worth counting.
    """
    tally.setdefault(kind, _empty_tally())[field] += by


def _orphan_keys(orphans: list[str], of_class) -> dict[str, dict]:
    """The orphan keys of one store, grouped by class and capped per class.

    `{clase: {"claves": [...], "omitidas": n}}`, and the shape is the decision:

    - **Grouped by CLASS**, because that is the unit `/almacen` paints and the unit a
      person acts on. A flat list would make the screen re-derive the class, which is
      the second implementation of `kind_of_key` this file exists to avoid.
    - **`omitidas` and not `truncated: true`.** The two say the same thing about
      whether the list is whole and only one of them says how much is missing, which
      is exactly what a person needs in order to know that pressing every button on
      the screen will not empty the class. Zero means «this class is complete here».
    - **It is NOT folded into `clases`.** That map's rows are the tally — seven integer
      cells, `TALLY_KEYS` — and a reader that prints them as a table would have to
      learn to skip a list. The keys are a second fact about the same class and they
      travel as a second map, prefixed per store like every other flat key of this
      `detail`.

    `of_class` is passed in rather than imported here because the two stores answer it
    differently: the documents store asks the KEY (`kind_of_key`) and the catalog has
    ONE class by constant, since over there the second segment is a model id. The same
    split `_sweep_catalog`'s header argues for the tally.
    """
    grouped: dict[str, dict] = {}
    for key in orphans:
        row = grouped.setdefault(of_class(key), {"claves": [], "omitidas": 0})
        if len(row["claves"]) < ORPHAN_KEYS_KEPT:
            row["claves"].append(key)
        else:
            row["omitidas"] += 1
    return grouped


#: The 0126 door, written once. A constant so a test can point it at a function
#: that is not there and see what a database without that migration produces —
#: which is the only way to assert `STUDIOS_NOT_COUNTED` without deleting a door.
EMPTY_STUDIOS_SQL = "SELECT count(*) FROM app_platform_empty_studios()"


async def _empty_studios(factory: async_sessionmaker) -> int:
    """How many studios nobody is inside, through the 0126 door.

    **Through the door and never a query**, for the reason that door exists: the
    tables that answer «does it hold anything» carry FORCE, so asked directly they
    answer zero rows and no error (§7 bis.1 of the deletion dossier). Here the same
    `count(*)` `metrics.py` publishes as `growth.empty_studios`, so the screen that
    reads the series and the screen that reads the platform cannot disagree about
    how many there are.

    It rides with the storage sweep and is not a job of its own because it is the
    same question at another scale —what is in this system that nobody can reach—
    and because a second daily job for one `count(*)` is a row in `job_runs` whose
    whole content is that it happened.

    `STUDIOS_NOT_COUNTED` when the door is not there or does not answer: never a
    zero. See that constant.
    """
    try:
        async with factory() as session:
            return int((await session.execute(text(EMPTY_STUDIOS_SQL))).scalar_one())
    except Exception:
        # Not `exception`: on a database without 0126 this is a missing migration
        # and not an incident, and a traceback a day would teach people to skip the
        # line that matters. The number says it did not run.
        log.warning("storage_sweep_empty_studios_unavailable", hint="¿migración 0126?")
        return STUDIOS_NOT_COUNTED


async def sweep_storage(factory: async_sessionmaker) -> dict[str, Any]:
    """Cross BOTH stores with the database and record what is left over.

    Returns the count so whoever calls it can decide. Of what it finds it
    deletes NOTHING except the expired ephemerals of the documents store
    —derivatives this system wrote and knows how to regenerate—; see the
    module's header.

    One single job and not two scheduled ones, because it is ONE decision
    («cross what there is with what the database says») applied to two places,
    and separating them would invite one of the two to be left unscheduled
    without it showing. What IS separated is the failure: the catalog goes
    second and with its own `try`, so a bucket that does not answer cannot leave
    the other unswept.

    **It counts and it never raises.** The verdict is `report_storage`'s, which is
    what the scheduler runs; keeping them apart is what lets the four properties
    this file pins be asserted over a returned dictionary instead of over an
    exception.
    """
    documents = await _sweep_documents(factory)
    catalog = await _sweep_catalog(factory)
    # The MEDIA half (ADR-060, issue #383): third store, its own `try`, and the
    # one that RECONCILES — it adds each studio's bytes up from the listing and
    # writes the reading beside the ledger. See `_sweep_media`.
    media = await _sweep_media(factory)
    # Flattened with a prefix and not nested: `detail` is `jsonb` and the count
    # exists to be aggregated (`detail->>'huerfanos'`), as `job_runs` has done
    # since migration 0025. The documents keys stay where they were so as not to
    # break that read.
    #
    # **`clases` is the one nested value and the exception is argued.** The two
    # STORES are a fixed pair, so a prefix enumerates them; the CLASSES are data —
    # a key written by a wave that has not happened yet has a class nobody here can
    # spell — and flattening them into `huerfanos_documentos` would ask every
    # reader to know the list in advance. `jsonb` addresses a map perfectly well
    # (`detail -> 'clases' -> 'documentos' ->> 'huerfanos'`).
    return {
        **documents,
        **{f"catalogo_{k}": v for k, v in catalog.items()},
        **{f"media_{k}": v for k, v in media.items()},
        "estudios_vacios": await _empty_studios(factory),
    }


async def report_storage(factory: async_sessionmaker) -> dict[str, Any]:
    """The garbage report: `sweep_storage`'s numbers, plus the red light.

    This is what the scheduler runs under the id `storage_sweep`, so the series in
    `job_runs` is the same series it has been since migration 0025 — a second job
    id would have started the history over on the day the history became the point.

    ## A GHOST goes red. An ORPHAN does not, and that is the decision

    §7 of the deletion dossier asks for `corpus_health`'s shape: count, and close
    in `error` when there is something to look at. What it does not say is which of
    the two leftovers that is, and the answer is not symmetric:

    - **A ghost is a row promising a file that is not there.** A person meets it as
      a broken download, it does not resolve itself, and the remedy —restore the
      object or delete the row— clears the light. That is «something to look at».
    - **An orphan is a file with no row.** It costs céntimos, nobody sees it, and
      its remedy is a person with `gsutil` on a bucket this worker deliberately
      cannot delete from (the IAM tie of issue #130). §6.10 of the dossier records
      a standing population of them that the 0125 view can now SEE and that nothing
      is going to remove, so making them red would light a lamp the documented
      remedy cannot turn off — which is the exception `corpus_health`'s own header
      writes down for `extra`, one bucket over. A light people learn to ignore
      costs the ghosts their alarm.

    What answers «¿suben los huérfanos?», which is the question §7 actually asked,
    is the SERIES — and that is what this job now writes.

    ## Going red must not cost the series, and until this wave it did

    Measured on 2026-09-13 in the local ledger, BEFORE the fix: **every one of the
    15 `error` rows of `job_runs` carried `detail` NULL**, `corpus_health`'s thirteen
    included, because `recording.recorded` passed no detail on the exception path. A
    report that went red that way would be a report with no numbers on exactly the
    days its numbers matter — the two halves §7.1 asks for, in conflict. Hence
    `GhostsFound` carries the tally and `recorded` writes the detail an exception
    brings.
    """
    counts = await sweep_storage(factory)
    ghosts = (
        int(counts.get("fantasmas", 0))
        + int(counts.get("catalogo_fantasmas", 0))
        + int(counts.get("media_fantasmas", 0))
        # A LEDGER that disagrees with its own rows is a ghost of the same family:
        # a number promising bytes that are not there (or hiding bytes that are),
        # and it is what the upload's 402 is decided with.
        + int(counts.get("media_libro_descuadrado", 0))
    )
    if ghosts:
        # The message is what the watchdog's mail quotes, so it has to be
        # actionable on its own: how many, in which store, and where the keys are.
        # The keys themselves stay in `storage_ghosts_found` — a mail is not the
        # place for a list that can be twenty long.
        raise GhostsFound(
            f"fantasmas: {counts.get('fantasmas', 0)} en «{DOCUMENTS}» y "
            f"{counts.get('catalogo_fantasmas', 0)} en «{CATALOG}», "
            f"{counts.get('media_fantasmas', 0)} en «{MEDIA}» y "
            f"{counts.get('media_libro_descuadrado', 0)} libros de almacenamiento descuadrados — "
            "filas que prometen un fichero que no está; ver storage_ghosts_found",
            counts,
        )
    return counts


async def _sweep_documents(factory: async_sessionmaker) -> dict[str, Any]:
    """The store of the tenants' documents: `GCS_BUCKET`.

    It is the original sweep, and the only one that deletes anything —the
    expired ephemerals—.

    Since wave 82 it also tallies BY CLASS (`clases`), which is what turns
    `storage_orphans_found` from a line nobody can trend into a series: the same
    pass, the same listing, the same door — the counting is Python over two
    dictionaries that are already in memory, so the tally costs no I/O at all. That
    measurement is why this went here and not into a sibling job: a second job
    would list the whole bucket a second time every day, which is the expensive
    half of this sweep (63 a 320 ms of the local passes, and a paginated LIST in GCS).
    """
    from aerset_domain.persistence.storage import get_storage, is_ephemeral_key

    settings = get_settings()

    try:
        # `get_storage` INSIDE the `try`, and this changed on adding the catalog
        # sweep (issue #131). It was outside, so a badly configured store raised
        # here and took the WHOLE job with it — which is literally what happened
        # for five days when the worker was missing `google-cloud-storage`
        # (issue #128). With two stores that stops being merely noisy and becomes
        # incorrect: the catalog would be left unswept over a failure that is not
        # its own.
        storage = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        on_disk = await storage.list_keys()
    except Exception:
        # An unreachable store cannot bring the worker down: the other jobs go
        # on. And a sweep that does not run is an alert that does not arrive, not
        # an incorrect datum — which is the correct way to fail here.
        log.exception("storage_sweep_unreachable", store=DOCUMENTS)
        # `clases` EMPTY and not absent: the reader on the other side prints a
        # table, and a missing key would make «no pudimos mirar» look the same as
        # «no hay ninguna clase», which are the two readings this whole file exists
        # to keep apart.
        return {
            "en_disco": 0,
            "en_base": 0,
            "huerfanos": 0,
            "fantasmas": 0,
            "efimeros_borrados": 0,
            "bytes_en_base": 0,
            "bytes_fantasmas": 0,
            "clases": {},
            # EMPTY and not absent, for `clases`'s reason exactly: the reader paints a
            # list of keys, and a missing key would make «no pudimos mirar» look the
            # same as «no hay ningún huérfano».
            "huerfanos_claves": {},
        }

    now = datetime.now(UTC)

    # The ephemerals are resolved first and are left out of the cross against the
    # database: they have no row by design, so any comparison would call them
    # orphans and the daily alert would be entirely noise of our own.
    ephemerals = {c: e for c, e in on_disk.items() if is_ephemeral_key(c)}
    # The per-class tally, built as the pass goes. It starts from EVERY key on
    # disk, ephemerals included, so `clases` sums to the `en_disco` above it: a
    # breakdown whose column does not reach its own headline is a table that gets
    # distrusted once and ignored afterwards (`black_box.TenantStorage.total_bytes`
    # paid for that lesson on the screen next door).
    by_kind: dict[str, dict[str, int]] = {}
    for key in on_disk:
        _bump(by_kind, kind_of_key(key), "en_disco")
    deleted = 0
    for key, written in ephemerals.items():
        # The deadline is the KIND's since #248 and no longer one number for all
        # of them: see `LIFETIMES`. A history archive swept at the dossier's
        # twenty-four hours would be a link that dies the day after somebody was
        # told they had a week, with nothing going red anywhere.
        if written >= now - lifetime_of(key):
            continue
        try:
            await storage.delete(key)
        except Exception:
            # A delete that fails is said and it goes on: the rest of the sweep
            # holds just the same, and the file will still be here tomorrow to
            # attempt it again.
            log.exception("storage_efimero_no_borrado", store=DOCUMENTS, key=key)
            continue
        deleted += 1
        _bump(by_kind, kind_of_key(key), "efimeros_borrados")
    if deleted:
        log.info("storage_efimeros_borrados", store=DOCUMENTS, count=deleted)

    # From here on, only what can have a row.
    could_have_a_row = {c: e for c, e in on_disk.items() if c not in ephemerals}

    async with factory() as session:
        # `app_platform_stored_objects()` and not the view directly. The view is
        # `security_invoker`, so it inherits the RLS of whoever queries it — and
        # the four tables it joins carry FORCE, which applies to the owner too.
        # With no context it returned ZERO rows, that is, this sweep denounced as
        # an orphan each and every one of the bucket's files, with their keys, at
        # ERROR level. It failed towards the noisy side; the sweep next to it
        # (ghosts) failed towards the silent one. Migration 0052.
        #
        # `size_bytes` came along in wave 82 and it is the only BYTES this report
        # can honestly publish. `Storage.list_keys()` answers key → date and
        # nothing else, so the bucket cannot say how big an orphan is; widening
        # that protocol touches two backends and three applications for a figure
        # that answers no question the count does not (an orphan is acted on by
        # its key, and what decides is how many). So bytes are what the DATABASE
        # claims — and the ghost bytes are the interesting half: bytes a screen is
        # promising and that are not there.
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT storage_key, size_bytes, created_at "
                        "FROM app_platform_stored_objects()"
                    )
                )
            )
            .mappings()
            .all()
        )
    keys_in_db = {f["storage_key"] for f in rows}
    bytes_by_key = {f["storage_key"]: int(f["size_bytes"] or 0) for f in rows}
    for key, size in bytes_by_key.items():
        kind = kind_of_key(key)
        _bump(by_kind, kind, "en_base")
        _bump(by_kind, kind, "bytes_en_base", size)

    cutoff = now - GRACE
    orphans = sorted(
        key
        for key, written in could_have_a_row.items()
        if key not in keys_in_db and written < cutoff
    )
    in_flight = sum(
        1
        for key, written in could_have_a_row.items()
        if key not in keys_in_db and written >= cutoff
    )

    if in_flight:
        # It is not a problem: it is a file being born. It is said so that a
        # count that does not add up has its explanation in the same record.
        log.info("storage_sweep_in_flight", store=DOCUMENTS, count=in_flight)

    # The opposite direction: rows that promise a file that is not there. Worse
    # than an orphan, because this one IS seen —in the shape of a broken
    # download— and here no grace applies: the row exists from before its file.
    ghosts = sorted(keys_in_db - set(on_disk))
    for key in orphans:
        _bump(by_kind, kind_of_key(key), "huerfanos")
    ghost_bytes = 0
    for key in ghosts:
        kind = kind_of_key(key)
        _bump(by_kind, kind, "fantasmas")
        _bump(by_kind, kind, "bytes_fantasmas", bytes_by_key.get(key, 0))
        ghost_bytes += bytes_by_key.get(key, 0)
    if ghosts:
        log.error(
            "storage_ghosts_found",
            store=DOCUMENTS,
            count=len(ghosts),
            bytes=ghost_bytes,
            keys=ghosts[:20],
            truncated=max(0, len(ghosts) - 20),
        )

    if orphans:
        # With the keys in front: they are the ones to look at by hand before
        # deleting anything, and without them the alert is no use for acting.
        log.error(
            "storage_orphans_found",
            store=DOCUMENTS,
            count=len(orphans),
            keys=orphans[:20],
            truncated=max(0, len(orphans) - 20),
        )

    if not orphans and not ghosts:
        log.info(
            "storage_sweep_clean",
            store=DOCUMENTS,
            files=len(on_disk),
            rows=len(keys_in_db),
        )

    # The per-class line goes out too, and at INFO whatever the verdict: it is what
    # answers «which class is the leftover in» without opening the panel, and the
    # aggregate above cannot say it.
    log.info("storage_sweep_por_clase", store=DOCUMENTS, clases=by_kind)

    return {
        "en_disco": len(on_disk),
        "en_base": len(keys_in_db),
        "huerfanos": len(orphans),
        "fantasmas": len(ghosts),
        "efimeros_borrados": deleted,
        "bytes_en_base": sum(bytes_by_key.values()),
        "bytes_fantasmas": ghost_bytes,
        "clases": by_kind,
        # The keys themselves, grouped by class (wave 83a). Until now this `detail`
        # carried only COUNTS, so `/almacen` could say «there are four orphans in
        # `legacy`» and not WHICH four — and a screen that cannot name a key cannot
        # offer to delete one. The ERROR line above keeps its twenty: a mail is not
        # the place for a list that can be two hundred long.
        "huerfanos_claves": _orphan_keys(orphans, kind_of_key),
    }


#: What the catalog sweep returns when it has not been able to look. With no
#: `efimeros_borrados`: the key not existing is the way of saying that nothing is
#: deleted here, and a zero reads as «none were due today».
#:
#: With no `bytes_*` either, and for the same kind of reason: the truth over here
#: is `equipment_models.image_path`, a column with no size beside it, so this store
#: has no byte figure at all — absent, rather than a zero that would read as «four
#: photos weighing nothing».
CATALOG_NOT_LOOKED_AT: dict[str, Any] = {
    "en_disco": 0,
    "en_base": 0,
    "huerfanos": 0,
    "fantasmas": 0,
    "clases": {},
    # Empty and not absent, same as `clases`: the screen paints a list and a missing
    # key would read as «no hay ningún huérfano» rather than «no pudimos mirar».
    "huerfanos_claves": {},
}

#: The two cells of the tally the CATALOG cannot fill, set to `None` and never to
#: zero. Both stores share `TALLY_KEYS` so one reader paints both, and that shape
#: only stays honest if «this store has no size column anywhere» is said as a
#: nothing rather than as a number. A `0` there would read as photos that weigh
#: nothing, which is the same class of lie as an empty FORCE table answering «no
#: hay nada que perder».
CATALOG_HAS_NO_SIZES = ("bytes_en_base", "bytes_fantasmas")


def _same_store(settings: Settings) -> bool:
    """Do the two stores point at the same place?

    They never should: they are two different buckets in stg and in pro, and in
    local not even the same disk. But if they ever coincide over a badly set
    variable, each sweep sees the other's files with no row backing them and
    denounces them ALL —every tenant's documents, with their keys, daily and at
    ERROR level—. It is the same ending migration 0052 had and the only
    difference is that here it can be checked before looking.
    """
    if settings.storage_backend == "gcs":
        return bool(settings.gcs_bucket) and settings.gcs_bucket == settings.catalog_bucket
    return Path(settings.storage_local_dir).resolve() == Path(settings.catalog_local_dir).resolve()


#: The columns of `equipment_models` that hold a key into the CATALOG bucket.
#: Written once and read by the cross below; `test_object_keys_are_swept.py`
#: names the same three with their reason, so a fourth object column on that
#: table is a decision in two files and never a silent orphan.
CATALOG_OBJECT_COLUMNS = ("image_path", "model_source_path", "model_path")


async def _sweep_catalog(factory: async_sessionmaker) -> dict[str, Any]:
    """The store of the catalog photos: `CATALOG_BUCKET`. **It only reports.**

    There are no ephemerals here —no file in this bucket is written by this
    system with a lifetime decided in advance—, so there is no exception to
    apply to the header's rule: this sweep deletes nothing. That the worker's
    account does not have `storage.objects.delete` over this bucket is the belt
    —the delete role is bound only to the documents ones, issue #130—; this is
    the braces.

    The cross is another one and that is why this is not the sweep above with a
    parameter: the truth is not in `stored_objects` but in THREE columns of
    `equipment_models` — `image_path` (the photo, #131) and, since #273, the two
    of the 3D model (`model_source_path`, the author's file the panel stored, and
    `model_path`, the derivative the worker made) — and the key is not only the
    object's key but **the key and its record** — a catalog ghost is fixed on ONE
    model's screen, and without the `model_id` the alert sends you hunting in the
    bucket for an object that is not there. Each column keeps its own word on the
    ghost line (`catalog_image_ghost`, `catalog_model_ghost`), because the screen
    that fixes a photo is not the section that fixes a model.
    """
    from aerset_domain.persistence.storage import get_storage

    settings = get_settings()

    if settings.storage_backend == "gcs" and not settings.catalog_bucket:
        # It is not even attempted: `get_storage` would raise talking about
        # `GCS_BUCKET`, which is the other variable, and a message that names the
        # wrong variable costs the afternoon of whoever reads it.
        log.error("catalog_sweep_unconfigured", store=CATALOG, hint="falta CATALOG_BUCKET")
        return dict(CATALOG_NOT_LOOKED_AT)

    if _same_store(settings):
        log.error("catalog_sweep_same_store", store=CATALOG, bucket=settings.catalog_bucket)
        return dict(CATALOG_NOT_LOOKED_AT)

    try:
        # `get_storage` INSIDE the `try`, same as above and for the same reason:
        # if a badly configured bucket raises on being built, the whole job falls
        # over and the other store is left unswept. See the module's header.
        store = get_storage(
            settings.storage_backend,
            local_dir=settings.catalog_local_dir,
            gcs_bucket=settings.catalog_bucket,
        )
        on_disk = await store.list_keys()
    except Exception:
        log.exception("storage_sweep_unreachable", store=CATALOG)
        return dict(CATALOG_NOT_LOOKED_AT)

    async with factory() as session:
        # The table directly, and NOT an `app_platform_*`. It is not one of the
        # oversights migration 0052 fixed: `equipment_models` is REFERENCE data,
        # not tenant data — no `tenant_id`, no RLS (`relrowsecurity = f`,
        # checked) and with table SELECT for the application role and nothing
        # else (migration 0022). The worker connects as the OWNER, so it reads it
        # whole. A platform function here would be inventing a door for a room
        # with no lock.
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT id::text AS model_id, image_path, model_source_path, "
                        "model_path FROM equipment_models "
                        "WHERE image_path IS NOT NULL OR model_source_path IS NOT NULL "
                        "OR model_path IS NOT NULL"
                    )
                )
            )
            .mappings()
            .all()
        )

    # By key and not a set of keys: `build_catalog_key` mints a fresh uuid on
    # every upload, so two records should not share an object — but a copy
    # between environments made by hand can leave them sharing one, and then the
    # ghost belongs to BOTH.
    models_by_key: dict[str, list[tuple[str, str]]] = {}
    for f in rows:
        for column in CATALOG_OBJECT_COLUMNS:
            if f[column]:
                models_by_key.setdefault(f[column], []).append((f["model_id"], column))

    cutoff = datetime.now(UTC) - GRACE
    without_row = {c: e for c, e in on_disk.items() if c not in models_by_key}
    orphans = sorted(c for c, written in without_row.items() if written < cutoff)
    in_flight = len(without_row) - len(orphans)

    if in_flight:
        # The grace is needed here too, and over the same gap: the back office
        # uploads the object BEFORE pointing the record at it, so between those
        # two operations the freshly uploaded photo is literally an object with
        # no row. Without the margin, every sweep would catch the ones being
        # born.
        log.info("storage_sweep_in_flight", store=CATALOG, count=in_flight)

    # And the direction that is seen: records that promise a photo that is not
    # there. With no grace, because here the row NEVER precedes its object —
    # that order is the rule the back office applies in both directions on
    # purpose.
    ghosts = sorted(c for c in models_by_key if c not in on_disk)
    if ghosts:
        log.error(
            "storage_ghosts_found",
            store=CATALOG,
            count=len(ghosts),
            keys=ghosts[:20],
            truncated=max(0, len(ghosts) - 20),
        )
        for key in ghosts[:20]:
            for model_id, column in models_by_key[key]:
                # Issue #129's word and its same fields. There it comes out when
                # somebody opens the record; here it comes out with nobody
                # opening it, which is half of issue #131. Same fact, same name,
                # same ERROR: searching `catalog_image_ghost` finds them all. A
                # 3D model's object gets its own word (#273) with the column, so
                # the line says whether the panel lost the source or the worker's
                # derivative — two different remedies.
                if column == "image_path":
                    log.error("catalog_image_ghost", model_id=model_id, key=key)
                else:
                    log.error("catalog_model_ghost", model_id=model_id, key=key, column=column)

    if orphans:
        # They are denounced and they stay where they are. They are the ones the
        # back office already notes one by one as `catalog_image_orphan` when it
        # cannot delete the previous photo — and that note was only of use if
        # somebody read it.
        log.error(
            "storage_orphans_found",
            store=CATALOG,
            count=len(orphans),
            keys=orphans[:20],
            truncated=max(0, len(orphans) - 20),
        )

    if not orphans and not ghosts:
        log.info("storage_sweep_clean", store=CATALOG, files=len(on_disk), rows=len(models_by_key))

    # ONE class, `CATALOG_KIND`, and the map exists anyway so the reader on the
    # other side has the same shape for both stores: a screen with one code path
    # for «the classes of this store» cannot paint the catalog wrongly the day it
    # grows a second class.
    by_kind: dict[str, dict[str, Any]] = {}
    _bump(by_kind, CATALOG_KIND, "en_disco", len(on_disk))
    _bump(by_kind, CATALOG_KIND, "en_base", len(models_by_key))
    _bump(by_kind, CATALOG_KIND, "huerfanos", len(orphans))
    _bump(by_kind, CATALOG_KIND, "fantasmas", len(ghosts))
    for cell in CATALOG_HAS_NO_SIZES:
        by_kind[CATALOG_KIND][cell] = None

    return {
        "en_disco": len(on_disk),
        "en_base": len(models_by_key),
        "huerfanos": len(orphans),
        "fantasmas": len(ghosts),
        "clases": by_kind,
        # ONE class here by constant and not by key: over in this store the second
        # segment is a MODEL id, so asking the key would group by model. Same reason
        # the tally above uses `CATALOG_KIND`.
        "huerfanos_claves": _orphan_keys(orphans, lambda _key: CATALOG_KIND),
    }


#: What the media half returns when it has not been able to look. Same shape as
#: the catalog's, plus the reconciliation's two numbers.
MEDIA_NOT_LOOKED_AT: dict[str, Any] = {
    **CATALOG_NOT_LOOKED_AT,
    "reservas_caducadas": 0,
    "libro_descuadrado": 0,
    "estudios_conciliados": 0,
}


def _tenant_of(key: str) -> str | None:
    from aerset_domain.media import tenant_of_key

    return tenant_of_key(key)


async def _sweep_media(factory: async_sessionmaker) -> dict[str, Any]:
    """The MEDIA store (`MEDIA_BUCKET`, ADR-060, issue #383): sweep AND reconcile.

    Three things, in the house order:

    1. **Expired reservations** are freed through
       `app_platform_expire_media_uploads()` — rows first, `COMMIT`, then the
       half-uploaded objects they hand back are deleted. They are the ONE
       ephemeral of this store: an upload nobody finished is not a file of the
       studio's.
    2. **The cross**: the bucket listing against every key the database says
       should be there (`app_platform_media_objects()`: originals, posters and
       the objects of reservations still open). An orphan is denounced and left;
       a ghost goes red — same words and same fields as the other two halves.
    3. **The reconciliation of the LEDGER** (`tenant_storage`): per studio, the
       ledger's bytes against the rows' sum (`app_platform_storage_totals()`) —
       a difference is `media_ledger_drift` at ERROR and turns the job red,
       because the 402 of an upload is decided with that number — and the rows
       against what the bucket really holds, written back with
       `app_platform_storage_reconciled()` and logged as `media_bucket_drift` at
       WARNING when it does not square. **It reports and never corrects**: a
       drifted ledger is a fact for a person.
    """
    from aerset_domain.persistence.storage import get_storage

    settings = get_settings()
    if settings.storage_backend == "gcs" and not settings.media_bucket:
        # The library may simply not exist in this environment yet: INFO, not ERROR.
        log.info("media_sweep_unconfigured", store=MEDIA, hint="falta MEDIA_BUCKET")
        return dict(MEDIA_NOT_LOOKED_AT)
    if settings.storage_backend == "gcs" and settings.media_bucket in (
        settings.gcs_bucket,
        settings.catalog_bucket,
    ):
        log.error("media_sweep_same_store", store=MEDIA, bucket=settings.media_bucket)
        return dict(MEDIA_NOT_LOOKED_AT)

    try:
        store = get_storage(
            settings.storage_backend,
            local_dir=settings.media_local_dir,
            gcs_bucket=settings.media_bucket,
        )
        # 1 · expired reservations: rows, COMMIT, then the objects.
        async with factory() as session:
            expired = (
                (await session.execute(text("SELECT * FROM app_platform_expire_media_uploads()")))
                .scalars()
                .all()
            )
            await session.commit()
        freed = 0
        for key in expired:
            try:
                await store.delete(key)
                freed += 1
            except Exception:
                log.exception("media_upload_not_deleted", store=MEDIA, key=key)
        if expired:
            log.info("media_uploads_expired", store=MEDIA, count=len(expired), deleted=freed)

        # 2 · the cross.
        on_disk = await store.list_objects()
    except Exception:
        log.exception("storage_sweep_unreachable", store=MEDIA)
        return dict(MEDIA_NOT_LOOKED_AT)

    async with factory() as session:
        expected = (
            (await session.execute(text("SELECT * FROM app_platform_media_objects()")))
            .mappings()
            .all()
        )
        totals = (
            (await session.execute(text("SELECT * FROM app_platform_storage_totals()")))
            .mappings()
            .all()
        )

    wanted: dict[str, Any] = {r["object_key"]: r for r in expected}
    cutoff = datetime.now(UTC) - GRACE
    without_row = {k: v for k, v in on_disk.items() if k not in wanted}
    orphans = sorted(k for k, (written, _) in without_row.items() if written < cutoff)
    in_flight = len(without_row) - len(orphans)
    if in_flight:
        log.info("storage_sweep_in_flight", store=MEDIA, count=in_flight)
    # An open reservation's object is normally NOT there yet (the upload is in
    # progress or was never started): it is not a ghost.
    ghosts = sorted(
        k for k, r in wanted.items() if r["kind"] != "media_upload" and k not in on_disk
    )
    if ghosts:
        log.error(
            "storage_ghosts_found",
            store=MEDIA,
            count=len(ghosts),
            keys=ghosts[:20],
            truncated=max(0, len(ghosts) - 20),
        )
    if orphans:
        log.error(
            "storage_orphans_found",
            store=MEDIA,
            count=len(orphans),
            keys=orphans[:20],
            truncated=max(0, len(orphans) - 20),
        )
    if not orphans and not ghosts:
        log.info("storage_sweep_clean", store=MEDIA, files=len(on_disk), rows=len(wanted))

    # 3 · the reconciliation, per studio.
    bucket_bytes: dict[str, int] = {}
    bucket_objects: dict[str, int] = {}
    for key, (_, size) in on_disk.items():
        tenant = _tenant_of(key)
        if tenant is None:
            continue
        bucket_bytes[tenant] = bucket_bytes.get(tenant, 0) + size
        bucket_objects[tenant] = bucket_objects.get(tenant, 0) + 1

    drifted = 0
    reconciled = 0
    async with factory() as session:
        for t in totals:
            tenant = t["tenant_id"]
            ledger_drift = int(t["ledger_bytes"]) - int(t["rows_bytes"])
            if ledger_drift or int(t["ledger_items"]) != int(t["rows_items"]):
                drifted += 1
                log.error(
                    "media_ledger_drift",
                    store=MEDIA,
                    tenant=tenant,
                    ledger_bytes=int(t["ledger_bytes"]),
                    rows_bytes=int(t["rows_bytes"]),
                    ledger_items=int(t["ledger_items"]),
                    rows_items=int(t["rows_items"]),
                )
            on_bucket = bucket_bytes.get(tenant, 0)
            # The bucket may legitimately hold MORE than the rows while an upload
            # is open (its reservation), never less.
            bucket_drift = on_bucket - int(t["rows_bytes"])
            if bucket_drift < 0 or bucket_drift > int(t["reserved_bytes"]):
                log.warning(
                    "media_bucket_drift",
                    store=MEDIA,
                    tenant=tenant,
                    bucket_bytes=on_bucket,
                    rows_bytes=int(t["rows_bytes"]),
                    reserved_bytes=int(t["reserved_bytes"]),
                )
            reconciled += (
                await session.execute(
                    text("SELECT app_platform_storage_reconciled(:t, :b, :o, :d)"),
                    {
                        "t": tenant,
                        "b": on_bucket,
                        "o": bucket_objects.get(tenant, 0),
                        "d": ledger_drift,
                    },
                )
            ).scalar_one()
        await session.commit()

    by_kind: dict[str, dict[str, Any]] = {}
    for key in on_disk:
        kind = kind_of_key(key)
        _bump(by_kind, kind, "en_disco")
    for key, r in wanted.items():
        kind = kind_of_key(key)
        _bump(by_kind, kind, "en_base")
        _bump(by_kind, kind, "bytes_en_base", int(r["size_bytes"] or 0))
    for key in orphans:
        _bump(by_kind, kind_of_key(key), "huerfanos")
    for key in ghosts:
        _bump(by_kind, kind_of_key(key), "fantasmas")
        _bump(by_kind, kind_of_key(key), "bytes_fantasmas", int(wanted[key]["size_bytes"] or 0))

    return {
        "en_disco": len(on_disk),
        "en_base": len(wanted),
        "huerfanos": len(orphans),
        "fantasmas": len(ghosts),
        "clases": by_kind,
        "huerfanos_claves": _orphan_keys(orphans, kind_of_key),
        "reservas_caducadas": len(expired),
        "libro_descuadrado": drifted,
        "estudios_conciliados": reconciled,
    }
