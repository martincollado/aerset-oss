# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Tus datos son tuyos»: the whole logbook, with telemetry, as one ZIP (#248).

The API writes a row in `history_export_jobs`; this takes it, composes the
archive, parks it in the bucket as an EPHEMERAL with a deadline, and drops a line
on the studio's bell with the address to fetch it from. `routes/flight_export.py`
is the other half and its header carries the decisions this one leans on.

## Why it is a job, and why it HAS a doorbell since #259

This header used to argue that this queue needed no doorbell: «nobody stands at a
screen for an archive of ten years of flying, so the sweep IS the mechanism». The
first half is still true and the conclusion was still wrong, because it was
written before #241 phase 3 gave this queue its second shape. A PDF of a filtered
book is composed in **83 ms**, and in staging it took **66 s** to arrive: the wait
was ours, in full, and it was the sweep.

So `listen_for_exports` below sits on `LISTEN history_export` and the API rings it
inside the transaction that writes the row — the same mechanism `dji_import`
argues for one file over, and the transactional half of that argument was never
about how long somebody waits: a `NOTIFY` sent outside the transaction can arrive
BEFORE the row commits (a pass over a queue that still looks empty) or after a
rollback (a pass for a row nobody wrote), and no ordering fixes both.

**The sweep does not disappear, it becomes the safety net**, and it stays at the
import's period (`QUEUE_SWEEP_S`) — deliberate reuse rather than a coincidence:
the number means «how long a queued row may sit», and this queue has no reason to
be answered on a different scale from the other one. The doorbell is LOSSY by
design (a notification sent while this process is restarting is gone), which is
exactly what the net is for.

## THE TRAP, and it is the same one and it is NOT in the same place

`flights`, `flight_telemetry`, `flight_events`, `flight_photos`, `flight_context`
and `notifications` are all `FORCE ROW LEVEL SECURITY`, and this worker connects
as the OWNER. A plain `SELECT` over any of them here returns **zero rows and no
error**, which for this job would mean an archive containing a header row and a
README — a green run, a bell that rings, and a customer handed an empty file that
says their logbook is empty.

**But only ONE statement here needs a definer, and it is the claim.** A queue is
claimed across every studio at once, so there is no `app.tenant_id` that could be
set before it. Everything AFTER the claim is different in kind: the row names its
studio, so the job sets `app.tenant_id` to that studio and reads its logbook as
an ordinary tenant read — which is exactly what `document_expiry` does and what
`dji_import::_notify_the_pilot` does for the notification. Reaching for a definer
per table would have been four more `SECURITY DEFINER` functions to answer a
question RLS answers by itself once the tenant is known, and CLAUDE.md's fifth
bite is precisely a definer that did not need to cross a studio.

So: `app_platform_claim_history_export()` and
`app_platform_finish_history_export(...)` cross; nothing else does.

## TWO SHAPES SINCE #241 PHASE 3, and the queue did not have to grow one

The row carries a `format` (`zip` | `pdf`) and three filters, all written by the
route into `history_export_jobs` (migration 0112). Everything above is unchanged
for a ZIP; a PDF walks the same book through the same tenant context and hands it
to `history_pdf.compose_logbook`, which is the paper and knows nothing about
queues. **The filters are read from the ROW and never recomputed**: the claim
happens minutes after the request, and a flight imported in between would
otherwise silently join an export somebody asked for with a closed range.

## What goes in, and what the archive costs

`libro-de-vuelo.csv` (every flight, every column — the same projection
`GET /v1/flights/export.csv` serves) plus, per flight that HAS telemetry, a GPX
and a GeoJSON. The formats come out of `aerset_domain.flight_export`, which the
API uses too: a format written in two places is two formats.

**One flight at a time, and the ZIP is built on disk and not in memory.** A
studio with ten years of flights is thousands of blobs; decoding them all to
measure the archive first would be the one shape this job cannot have. The
`zipfile` is written to a temporary file, streamed member by member, and read
back once to be handed to the store.

## The `pilot_blob` is not in a single SELECT of this file

Same decision the API's export takes and for the same reason: reading it and then
not writing it is one careless line away from a leak, and not asking for it is
the shape that cannot go wrong. `flight_export.Telemetry` is the second floor.

## Degradation: a failure is a ROW, never a raised job

Same rule as `dji_import` and for a softer reason — nothing in this product
depends on the archive existing. A job that failed is a `status = 'failed'` with
a KEY from the catalogue and a bell that says so; a job that raised would take
the pass down and leave the next studio's export unstarted.
"""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import flight_export as fx
from aerset_domain import flightlog
from aerset_domain.djilog import HISTORY_EXPORT_CHANNEL, decode_replay
from aerset_domain.geotrack import decode_polyline
from aerset_domain.language import DEFAULT_LOCALE, resolve
from aerset_domain.messages import flight_export_messages, refusal
from aerset_domain.persistence.storage import KIND_HISTORY_EXPORT, build_key, get_storage
from aerset_worker.jobs import history_pdf

# The DSN surgery of the doorbell, borrowed rather than copied: it is two
# characters of string and a paragraph of reasoning about not taking a
# connection out of the shared pool, and two copies of that paragraph would
# be two answers to one question. See its docstring in `dji_import`.
from aerset_worker.jobs.dji_import import _listen_dsn
from aerset_worker.settings import get_settings

MADRID = ZoneInfo("Europe/Madrid")

log = structlog.get_logger(__name__)

#: The two doors that cross a studio. Written out rather than composed, so a grep
#: for the function name finds this caller — `dji_import`'s discipline.
_CLAIM = "SELECT * FROM app_platform_claim_history_export()"
_FINISH = (
    "SELECT app_platform_finish_history_export("
    ":id, :status, :error_code, :object_key, :size_bytes, :flights, :tracks, :expires)"
)

#: How many archives one pass composes. **Two, and it is not `dji_import`'s
#: eight.** An import is a 4 MB file and 84 ms of CPU; an archive is a studio's
#: whole logbook — every blob it owns, decoded, written twice and deflated — so
#: the unit of work is three orders of magnitude bigger. The pod is one core
#: (`infra/kustomize/base/worker/deployment.yaml`) and this job runs beside the
#: import queue somebody IS waiting for, which is the one that must not be starved.
MAX_EXPORTS_PER_RUN = 2

#: `zipfile`'s deflate level. Six for the third time in this feature and the same
#: measurement behind it: nine costs several times the CPU for low single-digit
#: percent of size, and what is being compressed is text that already deflates
#: about 4:1.
ZIP_LEVEL = 6

#: The notification's `kind`. There is no `CHECK` on that column (0099), so this
#: literal is the vocabulary — the word a screen filters on.
NOTICE_KIND = "HISTORY_EXPORT"

#: Where the bell sends whoever clicks it. The JOB and not the file: the status
#: route is what decides whether there is something to download, and a bell that
#: pointed straight at the bytes would 404 the day the archive expired — which it
#: always will, by design. **A contract with the export screen.**
#: The web streams the archive from `studio/vuelos/historico.ts` (`GET ?trabajo=`),
#: there is no `exportar` page: a notice pointing anywhere else is a 404 with a bell.
NOTICE_HREF = "/studio/vuelos/historico?trabajo={job_id}"

DONE = "done"
FAILED = "failed"

#: The two shapes, spelled the way migration 0112's `CHECK` spells them. A row
#: written before that migration reads `zip`, which is its default, so nothing
#: queued under #248 changes meaning.
FORMAT_ZIP = "zip"
FORMAT_PDF = "pdf"

#: What each shape is stored and served as. The name is the object's, inside the
#: tenant's own prefix; the name a PERSON sees is composed by the download route
#: from the row's dates, which is where the browser reads it from.
FORMAT_OBJECT: dict[str, tuple[str, str]] = {
    FORMAT_ZIP: ("aerset.zip", "application/zip"),
    FORMAT_PDF: ("libro-de-vuelo.pdf", "application/pdf"),
}

#: The three narrowings, as one clause, written ONCE and appended to the two
#: statements that walk the book. Every parameter is cast because a `NULL` bound
#: through asyncpg has no type of its own, and `:x IS NULL OR …` over an untyped
#: parameter is «could not determine data type», i.e. a job that fails for a
#: reason that has nothing to do with the export.
#:
#: **The alias is `f` in both**, which is why this can be shared at all — and why
#: a third statement that names the table differently must not borrow it.
_FILTERS = """
   AND (CAST(:since AS date) IS NULL OR f.flown_on >= CAST(:since AS date))
   AND (CAST(:until AS date) IS NULL OR f.flown_on <= CAST(:until AS date))
   AND (CAST(:pilot AS text) IS NULL OR f.pilot_name = CAST(:pilot AS text))
   AND (CAST(:aircraft AS uuid) IS NULL OR f.equipment_id = CAST(:aircraft AS uuid))
"""


async def export_histories(factory: async_sessionmaker) -> dict[str, Any]:
    """Compose the archives that are queued. **It never raises.**

    Returns the counts so `recorded()` writes them into `job_runs.detail`, the
    same shape `import_dji_logs` returns: `hechos` is the one that says the job
    did work.

    It does NOT loop while it finds work, which is the other difference from the
    import's pass. There the loop exists because a pilot dropping eleven files
    rings once and a pass that stopped at eight would leave three to the sweep;
    here nobody rings, the sweep is the mechanism, and the next pass is sixty
    seconds away. Looping would mean one studio's ten-year archive could hold the
    only worker this product has for as long as it takes to build every other
    studio's too.
    """
    if not await _the_queue_exists(factory):
        # Said ONCE, at ERROR, and nothing is touched — `import_dji_logs`'s shape
        # for a missing binary and the same argument. The table arrives with its
        # own migration and this job is registered before it; without this guard
        # the pass raises every sixty seconds, `recorded()` writes a failed row
        # each time, and the watchdog mails about a feature that has not shipped.
        # An alarm that cries wolf on schedule is an alarm somebody silences.
        log.error("history_export_queue_missing", table="history_export_jobs")
        return {"hechos": 0, "fallidos": 0, "sin_tabla": 1}

    done = failed = 0
    for _ in range(MAX_EXPORTS_PER_RUN):
        row = await _claim(factory)
        if row is None:
            break
        if await _compose_one(factory, row):
            done += 1
        else:
            failed += 1
    return {"hechos": done, "fallidos": failed}


async def _the_queue_exists(factory: async_sessionmaker) -> bool:
    """Is `history_export_jobs` there, with its claim definer?

    Both halves, because they are two halves of one door: the table without
    `app_platform_claim_history_export` is a queue this worker connects to as the
    OWNER under `FORCE`, i.e. a `SELECT` that answers zero rows and no error — the
    trap the whole black box is built around, and the one that would leave this
    job green and doing nothing for ever.

    It is a query per pass over two catalogue tables, which is cheaper than the
    claim it guards. The day the migration lands, this answers `True` and costs
    nothing anybody can measure; the honest alternative — letting the pass raise
    — is a failed `job_runs` row every sixty seconds about a feature nobody has
    shipped yet.

    **It asks through `search_path`, which is the only honest way to ask.** The
    first version counted `information_schema.tables` in `public` plus rows in
    `pg_proc` with that `proname` and demanded exactly two — so it answered a
    different question from the one the pass asks (`_CLAIM` is UNQUALIFIED, and
    `search_path` is what resolves it), and a second copy of the function in any
    other schema made the count three and this guard say «the queue is missing»:
    the job would then be green and do nothing, which is the exact failure the
    guard was written to prevent. `to_regclass`/`to_regprocedure` resolve the same
    names the statements do, and both answer `NULL` instead of raising.
    """
    try:
        async with factory() as session:
            return bool(
                (
                    await session.execute(
                        text(
                            "SELECT to_regclass('history_export_jobs') IS NOT NULL "
                            "   AND to_regprocedure("
                            "         'app_platform_claim_history_export()'"
                            "       ) IS NOT NULL"
                        )
                    )
                ).scalar_one()
            )
    except Exception:
        log.exception("history_export_queue_unreachable")
        return False


async def _claim(factory: async_sessionmaker) -> Any | None:
    async with factory() as session:
        row = (await session.execute(text(_CLAIM))).mappings().first()
        await session.commit()
    return row if row and row.get("id") is not None else None


async def _compose_one(factory: async_sessionmaker, row: Any) -> bool:
    """One studio's archive, from the claim to the bell. Returns whether it worked.

    **Nothing escapes it.** Every exit closes the row, so a job cannot be left in
    `running` by an exception — which is the state nothing else in this system
    would ever move, because the claim only takes `queued`.
    """
    job_id = row["id"]
    tenant_id = row["tenant_id"]
    began = time.monotonic()
    settings = get_settings()
    # `.get` and not `row["format"]`: the claim returns `SETOF
    # history_export_jobs`, so the column is there as soon as 0112 is applied —
    # and a worker that starts against a database one migration behind composes
    # what #248 composed instead of raising a `KeyError` in every pass.
    fmt = row.get("format") or FORMAT_ZIP
    filters = _asked_filters(row)

    try:
        if fmt == FORMAT_PDF:
            data, flights, tracks = await _write_book(factory, tenant_id, filters)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "archive.zip"
                flights, tracks = await _write_archive(factory, tenant_id, path, filters)
                data = path.read_bytes()

        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        name, media_type = FORMAT_OBJECT[fmt]
        key = build_key(tenant_id, KIND_HISTORY_EXPORT, name)
        await store.put(key, data, media_type)
    except Exception:
        # The archive is not load-bearing, so the failure is a row with a key on
        # it and a line with a traceback — never a raise that takes the pass down
        # and leaves the next studio's export unstarted. The key is the honest
        # one: this is OUR side, always. There is no third party on this path and
        # nothing the customer uploaded can be blamed for it.
        log.exception("history_export_failed", job=str(job_id), tenant=tenant_id, format=fmt)
        await _finish(factory, job_id, status=FAILED, error_code="flight_export.failed")
        await _ring(factory, row, status=FAILED)
        return False

    expires = datetime.now(UTC) + fx.ARCHIVE_LIFETIME
    await _finish(
        factory,
        job_id,
        status=DONE,
        object_key=key,
        size_bytes=len(data),
        flights=flights,
        tracks=tracks,
        expires=expires,
    )
    log.info(
        "history_export_composed",
        job=str(job_id),
        tenant=tenant_id,
        format=fmt,
        flights=flights,
        tracks=tracks,
        bytes=len(data),
        ms=int((time.monotonic() - began) * 1000),
    )
    await _ring(factory, row, status=DONE, flights=flights, tracks=tracks)
    return True


def _narrowed(statement: str) -> str:
    """The statement with `_FILTERS` in its `{filters}` slot.

    **`str.replace` and never `str.format`**, and that is not a preference:
    `_TRACKS` carries a jsonb path written as `'{sections,terrain,available}'`,
    so formatting it raises `KeyError: 'sections,terrain,available'` — a job that
    fails on a brace inside a string literal. Found by running it.
    """
    return statement.replace("{filters}", _FILTERS)


def _asked_filters(row: Any) -> dict[str, Any]:
    """The three narrowings as the ROW carries them, ready to bind.

    Read from the claimed row and never recomputed: the request happened minutes
    ago and the book moves. `.get` for the same reason `format` uses it — a
    database one migration behind has no such columns and gets the whole book,
    which is what it asked for before 0112 existed.
    """
    return {
        "since": row.get("covers_from"),
        "until": row.get("covers_to"),
        "pilot": row.get("pilot_name"),
        "aircraft": row.get("equipment_id"),
    }


#: The BOOK, and every column of it. The projection is
#: `aerset_domain.flight_export.LOGBOOK_COLUMNS` — the copy of
#: `routes/logbook.py::EXPORT_COLUMNS` that exists because this process cannot
#: import that module — and the labels below are that tuple in that order, which
#: `test_history_export.py` crosses.
#:
#: **Every `ON` carries `tenant_id` beside the foreign key**, and here it is not
#: only the house rule: this statement walks five tables that hang off each other
#: with `app.tenant_id` set by hand, which is precisely the shape where the
#: frontier goes down with no 500, no empty answer and somebody else's rows in the
#: file. RLS is the backstop and the `WHERE` is the code.
#:
#: **OUTER joins on all five, including the aircraft**, which is a mandatory
#: foreign key — so an inner join would be equivalent today. Written this way for
#: the reason `_export_statement` gives: with an inner join a flight whose
#: aircraft is invisible for any reason disappears from the book altogether, and a
#: logbook that quietly returns fewer flights than it holds is the one failure
#: this feature cannot have.
_LOGBOOK = """
SELECT f.id                     AS flight_id,
       f.flown_on, f.start_time, f.end_time, f.duration_min, f.place, f.activity,
       f.pilot_name, f.notes, f.equipment_id,
       e.brand                  AS aircraft_brand,
       e.model                  AS aircraft_model,
       e.serial                 AS aircraft_serial,
       e.registration           AS aircraft_registration,
       f.shoot_id,
       s.scheduled_date         AS shoot_date,
       p.title                  AS project_title,
       f.location_id,
       l.name                   AS location_name,
       l.lat                    AS location_lat,
       l.lon                    AS location_lon,
       f.log_source, f.log_filename, f.track_points, f.max_altitude_m,
       f.max_distance_m, f.track_polyline, f.aircraft_name, f.aircraft_sn,
       f.battery_sn, f.camera_sn, f.rc_sn, f.app_version, f.firmware,
       f.photo_count, f.video_seconds, f.battery_id, f.battery_cycles,
       f.battery_full_capacity_mah, f.battery_designed_capacity_mah,
       f.battery_max_cell_deviation_v, f.battery_max_temperature_c,
       (SELECT string_agg(t.tag, ' ')
          FROM flight_tags t
         WHERE t.flight_id = f.id AND t.tenant_id = f.tenant_id) AS tags,
       f.created_at, f.updated_at
  FROM flights f
  LEFT JOIN equipment e ON e.id = f.equipment_id AND e.tenant_id = f.tenant_id
  LEFT JOIN shoots    s ON s.id = f.shoot_id     AND s.tenant_id = f.tenant_id
  LEFT JOIN projects  p ON p.id = s.project_id   AND p.tenant_id = f.tenant_id
  LEFT JOIN locations l ON l.id = f.location_id  AND l.tenant_id = f.tenant_id
 WHERE f.tenant_id = :t
{filters}
 ORDER BY f.flown_on, f.created_at
"""

#: Which flights have a black box, and everything a track file says about the
#: flight above its points. **`pilot_blob` is not in this list**, exactly as it is
#: not in the API's export: reading it and then not writing it is one careless
#: line away from a leak, and not asking for it is the shape that cannot go wrong.
#:
#: The terrain elevation is joined from #244's stored crossing and never computed:
#: `POST /flights/{id}/context/recompute` is what talks to Open-Meteo, it is rate
#: limited and metered per tenant, and a nightly job that reached a paid provider
#: once per flight of every studio is the one thing this archive must not become.
#: A flight nobody crossed exports with the height above its take-off point and the
#: file SAYS so.
_TRACKS = """
SELECT f.id, f.flown_on, f.start_time, f.display_name, f.aircraft_name,
       f.aircraft_sn, f.place, t.blob,
       CASE WHEN c.payload #>> '{sections,terrain,available}' = 'true'
            THEN c.payload #>> '{sections,terrain,elevation_m}' END AS ground_m
  FROM flight_telemetry t
  JOIN flights f        ON f.id = t.flight_id      AND f.tenant_id = t.tenant_id
  LEFT JOIN flight_context c ON c.flight_id = t.flight_id AND c.tenant_id = t.tenant_id
 WHERE t.tenant_id = :t
{filters}
 ORDER BY f.flown_on, f.id
"""

_EVENTS = (
    "SELECT t_ms, kind, severity, code, message FROM flight_events "
    "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, kind"
)
_PHOTOS = (
    "SELECT id, t_ms, lat, lon FROM flight_photos "
    "WHERE flight_id = :f AND tenant_id = :t ORDER BY slot, id"
)

#: THE BOOK AS A PERSON READS IT — the projection the PDF prints, and it is
#: deliberately NOT `_LOGBOOK`. That one is the CSV's forty-odd columns, every one
#: of them, because the CSV promises the whole book; a sheet of paper prints nine
#: and a `SELECT *` here would carry a studio's serial numbers into a document
#: that gets handed to a client.
#:
#: `travelled_m` and not `max_distance_m`: the first is the odometer and the
#: second is the distance to the pilot, and «recorrido» is the first one — the
#: distinction `models.py` already writes down beside the two columns.
#:
#: The polyline is the geometry ITSELF and not a cache of it (migration 0062
#: stores no source file), so the thumbnails cost no blob: `flight_telemetry` is
#: not in this statement at all.
_BOOK = """
SELECT f.flown_on, f.start_time, f.duration_min, f.place, f.pilot_name,
       f.travelled_m, f.max_altitude_m, f.log_source, f.track_polyline,
       e.brand, e.model, e.registration
  FROM flights f
  LEFT JOIN equipment e ON e.id = f.equipment_id AND e.tenant_id = f.tenant_id
 WHERE f.tenant_id = :t
{filters}
 ORDER BY f.flown_on, f.start_time NULLS LAST, f.created_at
"""

#: WHOSE book this is. The same three columns `routes/_helpers.py` joins into one
#: name, read here because this process cannot import that module — and read at
#: all because a paper handed to a third party has to say who it is from. Nothing
#: is invented when they are empty: the cover prints the gap.
_OPERATOR = (
    "SELECT op_legal_name, op_first_surname, op_second_surname "
    "FROM tenant_settings WHERE tenant_id = :t"
)


async def _write_book(
    factory: async_sessionmaker, tenant_id: str, filters: dict[str, Any]
) -> tuple[bytes, int, int]:
    """The logbook as a PDF. Answers (bytes, flights, flights with a track).

    **One session with `app.tenant_id` set once**, exactly like `_write_archive`
    and for the same reason: forgetting it returns zero rows and no error, which
    here is a green run handing somebody a paper that says their logbook is empty.

    **The whole book is materialised, and that is the difference from the ZIP.**
    A page count cannot be known before the last row is placed, so there is
    nothing to stream into: the composition needs the rows in memory. What that
    costs is bounded by what a row IS here — twelve columns and a polyline of at
    most 120 vertices, i.e. hundreds of bytes — against the ZIP's 40 KB blob per
    flight, which is why that one goes to disk and this one does not. Measured:
    100 flights compose in 168 ms and 153 KiB of PDF.
    """
    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
        )
        operator = (await session.execute(text(_OPERATOR), {"t": tenant_id})).mappings().first()
        rows = (
            (await session.execute(text(_narrowed(_BOOK)), {"t": tenant_id, **filters}))
            .mappings()
            .all()
        )
        # Nothing was written, so there is nothing to commit — and the rollback is
        # what drops the `SET LOCAL` with its transaction.
        await session.rollback()

    flights = tuple(_one_line(row) for row in rows)
    book = history_pdf.Logbook(
        generated_at=datetime.now(UTC).astimezone(MADRID),
        flights=flights,
        operator=_operator_name(operator),
        covers_from=filters["since"],
        covers_to=filters["until"],
        pilot_filter=filters["pilot"],
        aircraft_filter=_aircraft_name(rows, filters["aircraft"]),
    )
    return history_pdf.compose_logbook(book), len(flights), sum(1 for f in flights if f.track)


def _operator_name(settings: Any) -> str | None:
    """The account holder's legal name, or `None`.

    `routes/_helpers.py::operator_display_name`'s twin, written twice because the
    two processes cannot share it — the same reason `_started_at` is written
    twice. `None` when nothing has been filled in: inventing a name on a document
    shown to a third party is the worst thing this paper could do.
    """
    if settings is None:
        return None
    parts = (
        settings["op_legal_name"],
        settings["op_first_surname"],
        settings["op_second_surname"],
    )
    return " ".join(p for p in parts if p) or None


def _aircraft_name(rows: Any, aircraft: Any) -> str | None:
    """What the aircraft filter is CALLED, for the cover.

    Taken from the rows that are already in hand rather than from a second query
    against `equipment`: the filter matched, so every row names it, and asking
    again would be a second answer to «which aircraft is this». `None` when
    nothing was filtered — the cover prints the gap, which is its way of saying
    «all of them».
    """
    if aircraft is None or not rows:
        return None
    return _aircraft(rows[0])


def _aircraft(row: Any) -> str | None:
    """Brand, model and whatever tells one unit from another, in one string.

    The registration is what an operator uses to tell two identical drones apart,
    so it goes in when it is there. The serial number does NOT: it is on the
    aircraft and on the paperwork, and a logbook handed to a client does not need
    to carry it.
    """
    name = " ".join(p for p in (row["brand"], row["model"]) if p).strip()
    if row["registration"]:
        name = f"{name} · {row['registration']}" if name else row["registration"]
    return name or None


def _one_line(row: Any) -> history_pdf.BookFlight:
    """One row of the book, already worded. The paper does no arithmetic."""
    return history_pdf.BookFlight(
        flown_on=row["flown_on"],
        duration_min=row["duration_min"],
        start_time=row["start_time"].strftime("%H:%M") if row["start_time"] else None,
        aircraft=_aircraft(row),
        pilot=row["pilot_name"],
        place=row["place"],
        travelled_m=row["travelled_m"],
        max_altitude_m=row["max_altitude_m"],
        # `flightlog.SOURCE_NAME` turns the stored word into the exporter's own
        # name, and a source it does not carry prints AS IT WAS STORED rather than
        # as a gap: `DJI` is a brand name and needs no translating, which is why
        # that map holds two entries and not three.
        log_source=flightlog.SOURCE_NAME.get(row["log_source"], row["log_source"]),
        track=(tuple(decode_polyline(row["track_polyline"])) if row["track_polyline"] else ()),
    )


#: Bytes of CSV that accumulate before a chunk is written into the archive
#: member. The same 32 KiB `routes/logbook.py::EXPORT_CHUNK` measured: one write
#: per row would put a deflate call on the wire for every forty bytes of data.
CHUNK_BYTES = 32 * 1024

#: Rows fetched per round trip from the server-side cursor. The same 500
#: `routes/logbook.py::EXPORT_BATCH` measured for the same job: big enough that a
#: book of thousands is not thousands of round trips, small enough that none of it
#: is a copy of the whole table in memory.
BATCH = 500


async def _write_archive(
    factory: async_sessionmaker, tenant_id: str, path: Path, filters: dict[str, Any]
) -> tuple[int, int]:
    """The ZIP on disk, member by member. Answers (flights, flights with a track).

    **One session for the whole archive, with `app.tenant_id` set once.**
    `set_config(..., true)` is transaction-local, so the context lives exactly as
    long as this read and not one statement longer — and a session per flight
    would mean setting it again per flight, i.e. as many places to forget it as
    the studio has flights. Forgetting it returns zero rows and NO error, which
    for this job is a green run that hands somebody an archive saying their
    logbook is empty.

    **Two cursors and not one join**, and the reason is the blob. The book is a
    row per flight and streams; the tracks are a 40 KB blob each, so a single
    statement returning both would put every blob the studio owns in one result
    set. They are walked separately and the archive is written to DISK as it goes,
    so what this holds at any instant is one flight.
    """
    flights = 0
    tracks = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL) as archive:
        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )

            counted = 0

            async def book():
                """The rows, counted on the way past.

                The count comes from walking rather than from a `SELECT count(*)`
                because a second statement would be a second answer to «how many
                flights are in this archive», and the README prints the number: the
                one that is written down has to be the one that was written out.
                """
                nonlocal counted
                result = await session.stream(
                    text(_narrowed(_LOGBOOK)).execution_options(yield_per=BATCH),
                    {"t": tenant_id, **filters},
                )
                async for row in result.mappings():
                    counted += 1
                    yield dict(row)

            with archive.open(fx.ZIP_LOGBOOK, "w") as member:
                async for piece in _acsv(book()):
                    member.write(piece.encode())
            flights = counted

            result = await session.stream(
                text(_narrowed(_TRACKS)).execution_options(yield_per=1),
                {"t": tenant_id, **filters},
            )
            async for row in result.mappings():
                tracks += 1
                export = _one_flight(
                    row,
                    events=[
                        fx.ExportEvent(
                            t_ms=e["t_ms"],
                            kind=e["kind"],
                            severity=e["severity"],
                            code=e["code"],
                            message=e["message"],
                        )
                        for e in (
                            await session.execute(text(_EVENTS), {"f": row["id"], "t": tenant_id})
                        ).mappings()
                    ],
                    photos=[
                        fx.ExportPhoto(
                            id=str(ph["id"]),
                            t_ms=ph["t_ms"],
                            lat=float(ph["lat"]) if ph["lat"] is not None else None,
                            lon=float(ph["lon"]) if ph["lon"] is not None else None,
                        )
                        for ph in (
                            await session.execute(text(_PHOTOS), {"f": row["id"], "t": tenant_id})
                        ).mappings()
                    ],
                )
                for fmt in fx.ZIP_FORMATS:
                    name = f"{fx.ZIP_TRACKS}/{fx.filename(export.flight, fmt)}"
                    with archive.open(name, "w") as member:
                        for piece in fx.write(export, fmt):
                            member.write(piece.encode())

            # Nothing was written, so there is nothing to commit — and rolling back
            # explicitly is what releases the cursors before the archive is closed
            # and read back. It also drops the `SET LOCAL` with the transaction,
            # which is the only place that context has ever lived.
            await session.rollback()

        archive.writestr(
            fx.ZIP_README,
            fx.zip_readme(flights=flights, with_telemetry=tracks, taken_at=datetime.now(UTC)),
        )
    return flights, tracks


async def _acsv(rows):
    """The book as CSV, over an ASYNC iterator of rows.

    `flight_export.logbook_csv` takes a plain iterable because the API hands it
    one, and a domain module that knew about `async for` would be a domain module
    only one of its two callers can use. So the bridge is here, in the caller that
    holds the cursor, and it is built out of that module's `logbook_header()` and
    `logbook_row()` rather than out of string surgery on its finished file — one
    place decides how a `Decimal` is spelled in somebody's book, and it is not
    this one.

    It is a bridge and not a `list(...)`: materialising the book would throw away
    the whole point of the server-side cursor.
    """
    buffer = [fx.logbook_header()]
    size = len(buffer[0])
    async for row in rows:
        line = fx.logbook_row(row)
        buffer.append(line)
        size += len(line)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)


def _one_flight(row, *, events, photos) -> fx.FlightExport:
    """One track file's worth of a flight. The pilot's blob is not reachable here."""
    return fx.FlightExport(
        flight=fx.ExportFlight(
            id=str(row["id"]),
            flown_on=row["flown_on"],
            started_at=_started_at(row["flown_on"], row["start_time"]),
            display_name=row["display_name"],
            aircraft_name=row["aircraft_name"],
            aircraft_sn=row["aircraft_sn"],
            place=row["place"],
            ground_elevation_m=float(row["ground_m"]) if row["ground_m"] is not None else None,
        ),
        telemetry=fx.Telemetry(decode_replay(bytes(row["blob"]))),
        events=events,
        photos=photos,
    )


def _started_at(flown_on, start_time):
    """The real instant of `t_ms == 0`, in UTC, or `None`.

    `flights.start_time` is a wall clock in Spanish local time, like every other
    hour in this product. It is the same conversion `routes/flight_export.py`
    does, written twice because the two processes cannot share it without the
    worker importing the API — and `test_history_export.py` crosses the two on a
    date inside summer time, which is the only place they could disagree by an
    hour without either looking wrong.
    """
    if start_time is None:
        return None
    return datetime.combine(flown_on, start_time, tzinfo=MADRID).astimezone(UTC)


async def _finish(
    factory: async_sessionmaker,
    job_id: Any,
    *,
    status: str,
    error_code: str | None = None,
    object_key: str | None = None,
    size_bytes: int | None = None,
    flights: int | None = None,
    tracks: int | None = None,
    expires: datetime | None = None,
) -> None:
    """Close the row. **It never raises**, and that is deliberate.

    If this write fails the archive is already in the bucket, and raising would
    only turn a row stuck in `running` into a job that also reports itself broken.
    What it does instead is say so at ERROR, which is what the watchdog reads —
    `dji_import::_finish`'s decision, one queue over.

    A row left in `running` by a failure here is swept by nothing today, and that
    is said out loud rather than left as a silence: the archive it points at is
    ephemeral, so within a week it is a row promising a file that is gone. The
    honest fix is a `running` timeout in the claim definer and it belongs with the
    migration, not here.
    """
    try:
        async with factory() as session:
            await session.execute(
                text(_FINISH),
                {
                    "id": job_id,
                    "status": status,
                    "error_code": error_code,
                    "object_key": object_key,
                    "size_bytes": size_bytes,
                    "flights": flights,
                    "tracks": tracks,
                    "expires": expires,
                },
            )
            await session.commit()
    except Exception:
        log.exception("history_export_no_cerrado", job=str(job_id), status=status)


async def _ring(
    factory: async_sessionmaker,
    row: Any,
    *,
    status: str,
    flights: int = 0,
    tracks: int = 0,
) -> None:
    """One row in `notifications`, in the language of whoever asked for the archive.

    `dji_import::_notify_the_pilot`'s twin, and every one of its decisions applies
    unchanged: a bell and not a mail (mail is for what needs doing now), the
    PERSON's language rather than the panel's default (the row carries a
    `user_id`), written as the TENANT rather than through the platform switch
    (`notifications` has no platform policy, so the switch would open nothing),
    `ON CONFLICT DO NOTHING` on the dedupe key, and it never raises — the archive
    is already built by the time this runs, and losing it over a notice about it
    would be the wrong thing to lose.

    The body of a failure is the refusal's own sentence, keyed and already in both
    languages. A second wording here would be a paraphrase that drifts.
    """
    job_id = row["id"]
    tenant_id = row["tenant_id"]
    locale = DEFAULT_LOCALE
    try:
        async with factory() as session:
            if row["user_id"]:
                stored = (
                    await session.execute(
                        text('SELECT "preferredLanguage" FROM "user" WHERE id = :u'),
                        {"u": row["user_id"]},
                    )
                ).scalar_one_or_none()
                locale = resolve(stored, where="history_export_notice")

            copy = flight_export_messages(locale)
            if status == DONE:
                title = copy.ready_title
                body = copy.ready_body.format(flights=flights, tracks=tracks)
                severity = "INFO"
            else:
                title, severity = copy.failed_title, "WARN"
                body = refusal("flight_export.failed", locale)

            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )
            await session.execute(
                text(
                    """
                    INSERT INTO notifications
                        (tenant_id, kind, severity, title, body, href, dedupe_key)
                    VALUES (:tenant, :kind, :severity, :title, :body, :href, :key)
                    ON CONFLICT (tenant_id, dedupe_key) DO NOTHING
                    """
                ),
                {
                    "tenant": tenant_id,
                    "kind": NOTICE_KIND,
                    "severity": severity,
                    "title": title,
                    "body": body,
                    "href": NOTICE_HREF.format(job_id=job_id),
                    # The JOB and not the status: one line per export, so a job
                    # closed twice by a retried pass leaves one notice.
                    "key": f"history-export:{job_id}",
                },
            )
            await session.commit()
    except Exception:
        log.exception("history_export_aviso_no_escrito", job=str(job_id), status=status)


# ---------------------------------------------------------------------------
# The doorbell (issue #259)
# ---------------------------------------------------------------------------


async def listen_for_exports(
    factory: async_sessionmaker,
    run: Any,
    *,
    ready: asyncio.Event | None = None,
    channel: str = HISTORY_EXPORT_CHANNEL,
) -> None:
    """`LISTEN` on the channel and run a pass when the API rings. Never returns.

    Started once by `main.py` as a background task, beside the import's. **Same
    event loop and no second thread**: two `asyncio` tasks whose whole body is
    waiting on a socket, so what this costs is one PostgreSQL connection — the
    dedicated one `_listen_dsn` argues for, never one out of the shared pool.

    ## Why it is not the import's listener with a second channel

    `listen_for_imports` takes its pass as an argument and is generic in that; it
    is NOT generic in its channel or in its log keys, and making it so is a change
    to the file that owns the import queue. Measured rather than assumed: the
    reason there are two loops and not one is that a single connection listening
    on both channels would still need to know WHICH one rang to decide which pass
    to run — otherwise every uploaded record composes archives and every archive
    requested scans the import queue. Two tasks answer that by construction.

    ## Everything else is `listen_for_imports`'s shape on purpose

    Notifications are COALESCED (the callback only sets an event, and the loop
    clears it *before* the pass, so a ring that arrives mid-pass earns exactly one
    more); a pass that raises is logged and the loop goes round, because a listener
    that dies on the first bad minute leaves the product silently back on its sixty
    second sweep; a dropped connection is re-established after a pause, because
    asyncpg does not re-listen on its own; and `wake` starts SET, so a row written
    while this process was restarting — its notification already discarded — is
    picked up now instead of a minute from now.

    `run` is handed in rather than imported so `main.py` can pass the SAME
    `recorded(...)` wrapper the scheduled sweep uses. A doorbell pass that left no
    `job_runs` row would make the dashboard show a job doing nothing all day while
    it was doing all of the work.

    ## `channel` has a default and the default is the product's channel

    `ready` and `channel` are both there for the bench, and they earn it the same
    way. A `NOTIFY` is heard by EVERY listener on that channel in the database, so
    on a laptop the local `worker` container and a test's own listener are two
    consumers of one doorbell — measured on 2026-09-12: nine runs in twenty of
    `test_history_export.py` went red because the container won the claim and its
    store refused the write, leaving the test's row `failed`. A bench that rings a
    channel of its own is a bench that proves the doorbell instead of racing for
    it. The default keeps the product's wiring in ONE place: `main.py` names no
    channel, so nothing but a test can be listening anywhere else.
    """
    import asyncpg

    dsn = _listen_dsn(get_settings().admin_database_url)
    wake = asyncio.Event()
    wake.set()

    while True:
        connection = None
        try:
            connection = await asyncpg.connect(dsn)
            await connection.add_listener(channel, lambda *_: wake.set())
            log.info("history_export_listening", channel=channel)
            if ready is not None:
                ready.set()
            while True:
                await wake.wait()
                wake.clear()
                try:
                    await run(factory=factory)
                except Exception:
                    # The pass, and not the listener. `export_histories` never
                    # raises by itself — a failure is a row with a key on it — so
                    # what arrives here is the pass as a whole, and the answer is
                    # to say so and stay at the door.
                    log.exception("history_export_doorbell_pass_failed")
                if connection.is_closed():
                    raise ConnectionError("the listening connection is closed")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("history_export_listener_lost", channel=channel)
            # Ring it on the way back in: whatever arrived while the connection was
            # down was notified to nobody at all.
            wake.set()
            await asyncio.sleep(5)
        finally:
            if connection is not None:
                with contextlib.suppress(Exception):
                    await connection.close()
