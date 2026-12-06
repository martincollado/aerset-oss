# SPDX-License-Identifier: AGPL-3.0-or-later
"""Getting a flight OUT: four formats, and the whole history as a ZIP or a PDF.

Issue #248 for the four formats and the archive; #241 phase 3 for the paper and
the filters.

Phase 6 of the black box, and the other half of what `routes/logbook.py` calls
«a logbook you cannot get out of is a logbook that holds you hostage». That file
opened two doors — one flight on paper and the whole book as CSV — and both are
about what a PILOT WROTE. These are about what an AIRCRAFT MEASURED, and the
customer who asks for them first is a client of a production company who wants
the track in their own editor.

## The formats are composed in `shared-domain` and not here

`aerset_domain.flight_export` writes the CSV, the GPX, the KML and the GeoJSON.
It is there and not here because the WORKER writes two of them too, inside the
history ZIP, and a format written in two places is two formats: the day a column
is added to one, the other quietly stops carrying it with nothing going red. Same
argument `decode_replay` makes for living beside its encoder.

What is left in this file is what a route is for: who may ask, which rows to
read, and how the bytes leave.

## Everything comes out of the BLOB, because the `.txt` is gone

ADR-026: the uploaded record is not stored — the delete is in a `finally` and
`storage_sweep` is the second floor. So there is no file to re-export and no
parser to re-run; `flight_telemetry.blob` is the record now. `dji-log-parser`'s
own CSV/GeoJSON/KML exporters (MIT) were read for what each format is expected to
contain and not one line of them could be used: they start from the decrypted
record.

## No plan gate, and that is the same DECISION `/flights/export.csv` took

`entitlements.py`'s header has said from the start that the flight log is not
charged for in any plan. This is the way out of it, and rationing the export of
somebody's own data is exactly the behaviour this product differentiates itself
from. There is no model, no third party and no bucket on this path either — the
whole cost is decompressing a blob this API already serves to the replay screen —
so a quota here would protect us from no spending at all.

## Any MEMBER, exactly like the replay these rows hang off

The flight is the studio's. The one narrowing is the one #243 decided and it is a
ROW and not a route: **the pilot's own positions are in none of these files, for
anybody, ever** — not even for the owner, who can see them on the replay screen.
That is the difference between reading a series on a screen behind a session and
writing it into a file that gets sent to a client, and it is why the guard is not
a role check here but a structural one in `flight_export.Telemetry`, which
refuses to be constructed with a pilot series in it.

**`pilot_blob` is therefore not in this file's `SELECT` at all.** Reading it and
then not writing it would be one careless line away from a leak; not asking for
it is the shape that cannot go wrong. Same reasoning as the six-column `GRANT` on
`flight_import_jobs`.

## The tenant frontier, written twice, and no `SECURITY DEFINER`

Every statement carries `tenant_id` in its `WHERE` beside the id although RLS
already forbids the crossing — the house rule, and it matters here for the reason
`test_logbook_export.py` gives: these are queries that walk rows of tables
hanging off each other, which is the shape where the frontier goes down WITHOUT
raising anything. There is no definer anywhere on this path and there must not be
one; nothing here needs to cross a studio.

## Who can (issue #186 audit)

**Any MEMBER, for the three routes that are about one flight and for the two that
ask for the whole book.** The flight is the studio's and the logbook is the
studio's; hiding from a pilot what their own aircraft measured, or rationing the
way out of a book they typed, is the behaviour this product differentiates itself
from. It is the same reading `routes/replay.py` and `/flights/export.csv` already
took, and it is the whole of the criterion here: there is no OWNER-only route in
this file and there is no plan gate on any of them.

**Two narrowings exist and neither is a role**, which is worth saying because a
reader looking for an `if principal.role` will not find one:

- **the pilot's own positions are in NO file, for anybody**, the owner included.
  That is not an access rule at all, it is a property of what an export IS — a
  file that gets sent to a client — and it is enforced structurally by
  `flight_export.Telemetry`, which refuses to be constructed with that series in
  it. A role check here would have been the wrong shape twice: it would have let
  the owner write their own positions into a file, and it would have been a fourth
  copy of `may_see_the_pilot_series`.
- **the archive is the STUDIO's**, so any member may ask for one and any member
  may download it. A colleague who can already read every flight in the book
  through `/flights` and `/flights/export.csv` gains nothing by being handed the
  same rows zipped, and making the download the owner's would have meant a studio
  where the only person who can take a backup is the one on holiday.

## THE HISTORY ZIP IS A JOB, and the reason is a studio with ten years of flights

`POST /v1/flights/history-export` writes a row and rings the worker; the worker
composes the archive, parks it in the bucket as an EPHEMERAL with a deadline and
drops a line on the bell. One flight's export streams inside the request because
it is one blob; a whole history is thousands of them, and #241 already put the
history's PDF in the worker for exactly this reason.

**The link the notification carries is served through this API after the session
is checked, and nothing is signed.** It is `persistence/storage.py`'s rule
written where the keys are built — «a signed URL that outlives the check is a
document leak waiting to happen» — and a studio's whole movement history is the
worst thing in this product to hand out as a URL that works for whoever holds it.

**The table this job lives in is `history_export_jobs`, created by migration
0110 and widened by 0112.** `HISTORY_EXPORT_SCHEMA` below is the shape this file
was written against and 0110 is what shipped it; when they disagree the migration
wins. Until it exists these routes answer 404 the way any route over a missing
row does, and their tests SKIP with the migration named rather than passing — the
discipline `black_box.py` already applies to 0105.

## AND SINCE #241 PHASE 3 THE SAME QUEUE ALSO COMPOSES A PDF

`format` and three filters ride on the row (migration 0112), so the request is
reproducible from the row that carries it: the worker claims a job minutes later,
and a job that did not write down what was asked could only compose «whatever
matches now» — a flight imported in between would silently join an export
somebody asked for with a closed range.

**There is still no plan gate and there is not going to be one.** «Tus datos son
tuyos» has no tier, and a PDF of the same rows is the same data with a different
shape.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidFlightExport
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain import flight_export as fx
from aerset_domain.djilog import HISTORY_EXPORT_CHANNEL, decode_replay
from aerset_domain.errors import NotFoundError
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Flight
from aerset_domain.persistence.storage import ObjetoAusente, get_storage

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-export"])


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


#: The stamp on a downloaded file's name is local time, like the logbook CSV's
#: and the flight manual's: a UTC date on something that lands in a downloads
#: folder makes whoever reads it do arithmetic.
MADRID = ZoneInfo("Europe/Madrid")

#: The four states a history export can be in. The same three words as
#: `flight_import_jobs` plus nothing: an export that produced an archive is
#: `done`, and there is no `duplicate` here because asking twice for your own
#: data is not a thing to refuse.
JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"

#: The two shapes a logbook can leave in (#241 phase 3, migration 0112). `zip` is
#: what #248 shipped and stays the default, so a client that knows nothing about
#: this field keeps asking for exactly what it used to.
FORMAT_ZIP = "zip"
FORMAT_PDF = "pdf"
HISTORY_FORMATS: tuple[str, ...] = (FORMAT_ZIP, FORMAT_PDF)

#: What each format is called on the way out, and the media type it leaves as.
#: The extension is part of the DOWNLOAD ROUTE and not a query parameter, because
#: a browser decides how to treat a body by the address as much as by the header,
#: and a `.zip` that answers a PDF is a file nobody can open by double-clicking.
FORMAT_MEDIA: dict[str, str] = {FORMAT_ZIP: "application/zip", FORMAT_PDF: "application/pdf"}

#: How long a composed archive lives before `storage_sweep` takes it away.
#:
#: Seven days and not the dossier's twenty-four hours, and the difference is what
#: is on the other side. A field dossier is downloaded on the spot and what goes
#: to the field is the copy on the phone; **this is somebody's whole history and
#: it is asked for in the two moments that are least like «on the spot»** —
#: leaving the product, and a backup. A person who asks on a Friday and opens the
#: mail on Monday must not find a dead link, and re-running it costs a full pass
#: over their logbook.
#:
#: It is a CEILING and not an exact term: the sweep runs once a day, so an
#: archive lives between seven and eight days. Said out loud for the same reason
#: `DOSSIER_LIFETIME` says it.
ARCHIVE_LIFETIME_DAYS = 7

#: The table the two history routes and `jobs/history_export.py` were written
#: against. It SHIPPED as migration 0110 and grew its `format` and its three
#: filter columns in 0112, so this is now a reader's map and no longer the only
#: written record of the shape — when the two disagree, the migration wins.
#:
#: It is a docstring and not a comment on purpose: a schema three files lean on
#: has to be greppable from any of them, and «the shape we assumed» is exactly
#: the thing that is remembered wrongly a month later.
HISTORY_EXPORT_SCHEMA = """
CREATE TABLE history_export_jobs (
    id           uuid PRIMARY KEY DEFAULT uuidv7(),
    tenant_id    text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
    user_id      text REFERENCES "user"(id) ON DELETE SET NULL,
    status       varchar(12) NOT NULL DEFAULT 'queued',
    object_key   varchar(300),
    size_bytes   bigint,
    flight_count integer,
    track_count  integer,
    expires_at   timestamptz,
    error_code   varchar(60),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    -- Migration 0112 (#241 phase 3): the REQUEST, so the job is reproducible
    -- from its own row. `covers_*` is the span the route RESOLVED against the
    -- book, not the one that was asked — see `HistoryExportIn`.
    format       varchar(4) NOT NULL DEFAULT 'zip',   -- CHECK IN ('zip','pdf')
    covers_from  date,
    covers_to    date,                                -- CHECK from <= to
    pilot_name   varchar(200),
    equipment_id uuid REFERENCES equipment(id) ON DELETE CASCADE
);
-- FORCE, like the four tables of 0105, plus a platform policy TO the owner so
-- the worker's definers can turn 0052's switch on. The queue is claimed across
-- every studio, so claiming it is the one thing that cannot be done by setting
-- `app.tenant_id`; everything the job reads afterwards CAN, because the row
-- names its studio (see `jobs/history_export.py`).
--   app_platform_claim_history_export()
--   app_platform_finish_history_export(id, status, error_code, key, size, flights, tracks, expires)
-- The application role gets INSERT on (tenant_id, user_id) and SELECT, and
-- nothing else: the status, the key and the counts are the worker's, enforced by
-- a column-scoped GRANT rather than by convention — 0105's discipline.
"""


def _decoded(blob: bytes) -> fx.Telemetry:
    """The aircraft's blob, and the type that refuses to hold the pilot's.

    `decode_replay` returns a plain `dict`, and `Telemetry` is what makes «the
    pilot series is not in the export» a property of the code rather than of
    everybody remembering. See its docstring.
    """
    return fx.Telemetry(decode_replay(blob))


async def _the_flight(
    session: DbSession, principal: CurrentPrincipal, flight_id: uuid.UUID
) -> Flight:
    return await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)


async def _ground_elevation(
    session: DbSession, tenant_id: str, flight_id: uuid.UUID
) -> float | None:
    """The terrain under the take-off point, from #244's stored crossing.

    **It is READ and never computed**, which is the whole reason this is one
    query and not a call to Open-Meteo: `POST /flights/{id}/context/recompute` is
    what talks to the provider, it is rate limited and it is metered per tenant
    (`terrain_elevation`, #191). An export that reached the provider would be a
    billable third-party call behind a button whose whole promise is «your data
    is yours» — and it would make downloading a file depend on somebody else's
    afternoon.

    So a flight nobody has crossed exports with the height above its take-off
    point, and the file SAYS so. That is `flight_export.ELEVATION_IS_AGL`, and it
    is the honest answer rather than a degraded one.

    `available` is checked as well as the value: #244's envelope puts a `reason_key`
    on a section that could not be consulted and leaves `elevation_m` at `null`, so
    reading the number alone would be right today and wrong the first time somebody
    stores a section with a stale figure in it.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT (payload #>> '{sections,terrain,available}') AS available, "
                    "       (payload #>> '{sections,terrain,elevation_m}') AS elevation "
                    "FROM flight_context WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None or row["available"] != "true" or row["elevation"] is None:
        return None
    try:
        return float(row["elevation"])
    except TypeError, ValueError:
        # A payload whose terrain elevation is not a number is a row somebody
        # wrote by hand or a shape that moved. It is not a reason to refuse the
        # export — the file is composed without it and says which datum it used —
        # and it IS a reason to be able to find it afterwards.
        log.warning("flight_export_terrain_not_a_number", flight=str(flight_id))
        return None


async def _events(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list[fx.ExportEvent]:
    rows = await session.execute(
        text(
            "SELECT t_ms, kind, severity, code, message FROM flight_events "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, kind"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    return [
        fx.ExportEvent(
            t_ms=r["t_ms"],
            kind=r["kind"],
            severity=r["severity"],
            code=r["code"],
            message=r["message"],
        )
        for r in rows.mappings()
    ]


async def _photos(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list[fx.ExportPhoto]:
    rows = await session.execute(
        text(
            "SELECT id, t_ms, lat, lon FROM flight_photos "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY slot, id"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    return [
        fx.ExportPhoto(
            id=str(r["id"]),
            t_ms=r["t_ms"],
            lat=float(r["lat"]) if r["lat"] is not None else None,
            lon=float(r["lon"]) if r["lon"] is not None else None,
        )
        for r in rows.mappings()
    ]


def started_at(flight: Flight) -> datetime | None:
    """The real instant of `t_ms == 0`, or `None`.

    `flights.start_time` is a wall clock the pilot wrote or the importer read, and
    it is Spanish local time like every other hour in this product — the same
    convention the flight sheet and the manual print. It is turned into UTC here
    because GPX's `<time>` and RFC 7946 both mean Zulu, and a file whose times are
    an hour and a half out in summer is a file that cannot be laid beside anybody
    else's track.

    `None` when the row carries only a date, which is the normal state of a
    hand-typed flight: `flight_export` then omits the element rather than
    inventing midnight. See its `_moment`.
    """
    if flight.start_time is None:
        return None
    return datetime.combine(flight.flown_on, flight.start_time, tzinfo=MADRID).astimezone(UTC)


async def compose(
    session: DbSession, principal: CurrentPrincipal, flight: Flight
) -> fx.FlightExport:
    """Everything one file is written out of, in four queries and no pilot blob.

    It is a function of its own and not the body of the route because the share's
    public replay reads three of the same four things (`routes/flight_share.py`),
    and two projections of one flight are two claims about what a flight is.
    """
    row = (
        (
            await session.execute(
                text(
                    # `pilot_blob` is deliberately NOT in this list — see the module
                    # header. Not asking for it is the shape that cannot go wrong.
                    "SELECT blob FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight.id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        # 404 and not an empty file, for the reason `flight_telemetry` gives one
        # route over: a flight typed by hand or imported from a CSV has no black
        # box, and that is the normal state of most of this table. An empty GPX
        # would be a download that looks like a broken export.
        raise NotFoundError("FlightTelemetry", flight.id)

    return fx.FlightExport(
        flight=fx.ExportFlight(
            id=str(flight.id),
            flown_on=flight.flown_on,
            started_at=started_at(flight),
            display_name=flight.display_name,
            aircraft_name=flight.aircraft_name,
            aircraft_sn=flight.aircraft_sn,
            place=flight.place,
            ground_elevation_m=await _ground_elevation(session, principal.tenant_id, flight.id),
        ),
        telemetry=_decoded(bytes(row["blob"])),
        events=await _events(session, principal.tenant_id, flight.id),
        photos=await _photos(session, principal.tenant_id, flight.id),
    )


def _stream(pieces: Iterator[str]) -> AsyncIterator[bytes]:
    """The synchronous generator `flight_export` hands back, as an async one.

    It is written out rather than reached for from a helper library because of
    what it must NOT do: there is no thread and no executor here. Composing a
    chunk is string formatting over lists this process already holds — measured
    at single-digit milliseconds for a 4.323-point flight — so handing it to a
    thread would cost two context switches to save nothing, and it would take the
    request's session with it, which is what actually breaks (`get_session`
    yields inside the request's `AsyncExitStack`).
    """

    async def chunks() -> AsyncIterator[bytes]:
        for piece in pieces:
            yield piece.encode()

    return chunks()


@router.get(
    "/flights/{flight_id}/export.{fmt}",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}, "application/gpx+xml": {}}}},
)
async def export_one_flight(
    flight_id: uuid.UUID, fmt: str, session: DbSession, principal: CurrentPrincipal
) -> StreamingResponse:
    """One flight as CSV, GPX, KML or GeoJSON. Streamed, no plan gate.

    **The format is a path segment and not a query parameter**, and it is not
    cosmetic: `…/export.gpx` is a URL a browser saves with the right extension and
    a desktop application opens by double-clicking, whereas `…/export?format=gpx`
    lands as a file called `export`. It is also the shape `/flights/export.csv`
    already took one file over, so a studio's two export addresses read alike.

    **An unknown extension is a 422 with a key and not a 404.** A 404 would say
    «that flight is not there», which is false and sends whoever reads it to look
    at the wrong thing; the address is right and the format is not.
    """
    if fmt not in fx.FORMATS:
        raise InvalidFlightExport(
            refusal(
                "flight_export.unknown_format",
                principal.locale,
                formats=", ".join(fx.FORMATS),
            ),
            code="flight_export.unknown_format",
        )
    flight = await _the_flight(session, principal, flight_id)
    export = await compose(session, principal, flight)

    log.info(
        "flight_exported",
        flight=str(flight_id),
        format=fmt,
        points=export.telemetry.point_count,
        events=len(export.events),
    )
    return StreamingResponse(
        _stream(fx.write(export, fmt)),
        media_type=fx.MEDIA_TYPE[fmt],
        headers={
            "Content-Disposition": f'attachment; filename="{fx.filename(export.flight, fmt)}"',
            # A movement record: where somebody was, to the second, for a whole
            # flight. `no-store` for the same reason the replay carries it, and it
            # is harder here — this body is a file, and a file in an intermediate
            # cache outlives every session that could have justified it.
            "Cache-Control": "no-store",
            # Without this a buffering proxy holds the whole file and delivers it
            # in one go, which is the opposite of streaming.
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# The whole history, as a ZIP the worker composes
# ---------------------------------------------------------------------------


class HistoryExportIn(BaseModel):
    """What a reader asks the whole book for. **Every field is optional.**

    An empty body is «the whole logbook, as a ZIP», which is exactly what #248
    served before this model existed — the shape a client written against that
    version still sends.

    ## The dates are `from_date`/`to_date` on the way in and `covers_*` on the
    ## way out, and the two names are two different facts

    What arrives here is what was ASKED, and it may be open on either side.
    What goes back is what the export COVERS, resolved against the book at the
    moment it was queued (see `request_the_history`). Spelling both `from` is how
    a screen ends up printing «del 01/01/2020» over an archive whose first flight
    is from 2023 — and `from` is a Python keyword anyway, so the alias would have
    been one more place for the wire to say something the model does not.
    """

    #: `zip` or `pdf`. Anything else is a 422 that names the two.
    format: str = FORMAT_ZIP
    #: Inclusive, both of them. `None` = open on that side.
    from_date: date | None = None
    to_date: date | None = None
    #: The pilot as the BOOK names them — `flights.pilot_name` is free text, not a
    #: crew ficha, because a flight is signed by whoever typed it. Checked against
    #: the names really in that studio's book: a filter that matches nothing is a
    #: refusal here, not an empty document.
    pilot: str | None = None
    #: One of the studio's aircraft (`equipment.id`).
    aircraft: uuid.UUID | None = None


class HistoryExportOut(BaseModel):
    """What the screen polls while the archive is being built.

    `download_url` is a path on THIS API and never a signed URL — see the module
    header. It is `None` until the job is `done`, which is what a screen branches
    on rather than comparing statuses itself.
    """

    id: uuid.UUID
    status: str
    #: `zip` or `pdf`. It rides on the answer because the screen has to be able to
    #: say WHICH export is being built while it is building — two jobs of the same
    #: book in the same bell would otherwise be indistinguishable.
    format: str = FORMAT_ZIP
    #: The span the export COVERS, resolved when it was queued. See
    #: `HistoryExportIn` for why these are not called `from`/`to`.
    covers_from: date | None = None
    covers_to: date | None = None
    #: The two narrowings, echoed back so the screen can print what was asked
    #: instead of remembering it. `None` = the whole book on that axis.
    pilot: str | None = None
    aircraft: uuid.UUID | None = None
    #: A key of the refusal catalogue when the job failed, never a sentence: the
    #: sentence is composed by `refusal()` in the reader's language. Same
    #: discipline as `flight_import_jobs.error_code`.
    error_code: str | None = None
    flight_count: int | None = None
    track_count: int | None = None
    size_bytes: int | None = None
    expires_at: datetime | None = None
    created_at: datetime | None = None
    download_url: str | None = None


#: The columns the two history routes read. Written once because three statements
#: project them and a column added to one of the three is a field the screen stops
#: receiving with nothing going red.
_JOB_COLUMNS = (
    "id, status, error_code, object_key, size_bytes, flight_count, track_count, "
    "expires_at, created_at, format, covers_from, covers_to, pilot_name, equipment_id"
)


def _job_out(row) -> HistoryExportOut:
    ready = row["status"] == JOB_DONE and row["object_key"] is not None
    fmt = row["format"]
    return HistoryExportOut(
        id=row["id"],
        status=row["status"],
        format=fmt,
        covers_from=row["covers_from"],
        covers_to=row["covers_to"],
        pilot=row["pilot_name"],
        aircraft=row["equipment_id"],
        error_code=row["error_code"],
        flight_count=row["flight_count"],
        track_count=row["track_count"],
        size_bytes=row["size_bytes"],
        expires_at=row["expires_at"],
        created_at=row["created_at"],
        # The address carries the FORMAT, so a screen does not have to compose it
        # and cannot compose it wrongly — it follows the field it is given, the
        # way `historico.ts` already does.
        download_url=(f"/v1/flights/history-export/{row['id']}/archive.{fmt}" if ready else None),
    )


async def _job_or_404(session: DbSession, tenant_id: str, job_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    f"SELECT {_JOB_COLUMNS} FROM history_export_jobs "
                    "WHERE id = :j AND tenant_id = :t"
                ),
                {"j": job_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("HistoryExport", job_id)
    return row


def _checked_format(fmt: str, locale) -> str:
    """`zip` or `pdf`, or a 422 that names the two.

    The formats are UPPERCASED in the sentence and lowercase on the wire, which is
    the same split `/flights/{id}/export.{fmt}` already lives with: what a person
    reads and what a client sends are two different strings.
    """
    if fmt not in HISTORY_FORMATS:
        raise InvalidFlightExport(
            refusal(
                "flight_export.unknown_format",
                locale,
                formats=", ".join(f.upper() for f in HISTORY_FORMATS),
            ),
            code="flight_export.unknown_format",
        )
    return fmt


async def _checked_filters(
    session: DbSession, principal: CurrentPrincipal, body: HistoryExportIn
) -> None:
    """The three narrowings, against the BOOK and not against a guess.

    **A filter that matches nothing is refused here rather than composed.** An
    export of zero flights is a download that teaches somebody the feature is
    broken, and the two ways to get one are a range that runs backwards and a name
    or an aircraft that is not in this studio — all three of which the person can
    fix in the form they just filled in, if they are told which.

    The aircraft is checked against `equipment` and the pilot against the DISTINCT
    names in `flights`: a crew ficha would be the wrong table, because
    `flights.pilot_name` is free text and a flight is signed by whoever typed it.
    Both carry `tenant_id` in the `WHERE` beside the id although RLS already
    forbids the crossing — the house rule, and here it also makes «not yours» and
    «does not exist» the same answer.
    """
    if body.from_date and body.to_date and body.from_date > body.to_date:
        raise InvalidFlightExport(
            refusal("flight_export.backwards_range", principal.locale),
            code="flight_export.backwards_range",
        )

    if body.aircraft is not None:
        known = (
            await session.execute(
                text("SELECT 1 FROM equipment WHERE id = :e AND tenant_id = :t"),
                {"e": body.aircraft, "t": principal.tenant_id},
            )
        ).scalar_one_or_none()
        if known is None:
            raise InvalidFlightExport(
                refusal("flight_export.unknown_aircraft", principal.locale),
                code="flight_export.unknown_aircraft",
            )

    if body.pilot is not None:
        flown = (
            await session.execute(
                text("SELECT 1 FROM flights WHERE tenant_id = :t AND pilot_name = :p LIMIT 1"),
                {"t": principal.tenant_id, "p": body.pilot},
            )
        ).scalar_one_or_none()
        if flown is None:
            raise InvalidFlightExport(
                refusal("flight_export.unknown_pilot", principal.locale, pilot=body.pilot),
                code="flight_export.unknown_pilot",
            )


#: The book, narrowed. Written once because the count that decides whether there
#: is anything to export and the span that names the file are the SAME question
#: asked of the same rows — two statements here would be two answers to it.
#:
#: **`CAST(:x AS t)` and never `:x::t`.** SQLAlchemy's `text()` scans for `:name`
#: itself, so `:since::date` leaves it a stray colon and PostgreSQL answers
#: «syntax error at or near ":"» — with the other four parameters bound
#: perfectly, which is what makes it look like anything but a cast. The cast is
#: needed at all because a `NULL` bound through asyncpg has no type of its own
#: and `:x IS NULL` over an untyped parameter cannot be planned.
_MATCHING_FLIGHTS = """
SELECT count(*) AS flights, min(flown_on) AS covers_from, max(flown_on) AS covers_to
  FROM flights
 WHERE tenant_id = :t
   AND (CAST(:since AS date) IS NULL OR flown_on >= CAST(:since AS date))
   AND (CAST(:until AS date) IS NULL OR flown_on <= CAST(:until AS date))
   AND (CAST(:pilot AS text) IS NULL OR pilot_name = CAST(:pilot AS text))
   AND (CAST(:aircraft AS uuid) IS NULL OR equipment_id = CAST(:aircraft AS uuid))
"""


@router.post("/flights/history-export", response_model=HistoryExportOut, status_code=202)
async def request_the_history(
    session: DbSession, principal: CurrentPrincipal, body: HistoryExportIn | None = None
) -> HistoryExportOut:
    """Ask for the whole logbook, with telemetry, as a ZIP. **202 and not 200.**

    The archive does not exist yet and the answer says so with its status code
    rather than with a field a client has to read — the same 202 `POST
    /v1/flights/import` gained when it stopped answering the flight it had built.

    ## The doorbell, and why this one HAS one now (#259)

    This paragraph used to argue the opposite — «nobody stands at a screen for
    this, so the sweep IS the mechanism» — and the argument was wrong in the half
    it did not measure. It is true that nobody watches a progress bar for a ZIP of
    ten years of flying; it is false for the shape this queue grew in #241 phase 3,
    where a PDF of a filtered book is composed in **83 ms** and the wait is
    entirely ours: measured in staging, that PDF took **66 s** to arrive. The one
    moving part that was saved is a `NOTIFY` the API already sends on the other
    queue and a `LISTEN` on a connection the worker already opens.

    So the doorbell is the mechanism here too and the 60 s sweep goes back to being
    the safety net — for a notification sent while the worker was restarting, for a
    listening connection that dropped, and for a row written by anything that is not
    this route. See `jobs/history_export.py` and the block beside the `INSERT` below
    for why it is a `NOTIFY` inside the transaction and not an HTTP call.

    ## One at a time per studio, and it is a REFUSAL

    Two archives of one book are two passes over the same telemetry, and the
    second would be composed while the first is still being written. It refuses
    and names the running one rather than silently returning it, because «here is
    the export you asked for» about a file made twenty minutes ago is the answer
    that gets acted on wrongly — somebody hands a client a stale archive believing
    it is fresh.

    ## No plan gate, and an empty book is still refused

    «Tus datos son tuyos» has no tier. What it does have is a floor: a studio with
    no flights would get an archive containing a header row and a README, which is
    a download that teaches somebody the feature is broken. That is a 422 with a
    key and a way out, not an empty ZIP.
    """
    # **The body is OPTIONAL and no body means the defaults**, which is «the whole
    # book, zipped» — literally what `POST /v1/flights/history-export` did before
    # this model existed. Declaring it required would have turned every client
    # written against #248 into a 422 the day this shipped, over a request that
    # is still perfectly well formed.
    body = body or HistoryExportIn()
    fmt = _checked_format(body.format, principal.locale)
    await _checked_filters(session, principal, body)

    matching = (
        (
            await session.execute(
                text(_MATCHING_FLIGHTS),
                {
                    "t": principal.tenant_id,
                    "since": body.from_date,
                    "until": body.to_date,
                    "pilot": body.pilot,
                    "aircraft": body.aircraft,
                },
            )
        )
        .mappings()
        .one()
    )
    flights = matching["flights"]
    if not flights:
        # Two different sentences, because they send somebody to two different
        # places: an empty book is «write a flight down», and a filter that caught
        # nothing is «widen it». One wording for both would tell an operator with
        # forty flights that their logbook is empty, which reads as data loss.
        # Written as two `raise` and not one with the key in a variable: a key
        # assembled at runtime is not a key, and `test_error_codes.py` requires
        # the literal so the pair (sentence, code) can be crossed.
        if any((body.from_date, body.to_date, body.pilot, body.aircraft)):
            raise InvalidFlightExport(
                refusal("flight_export.nothing_matches", principal.locale),
                code="flight_export.nothing_matches",
            )
        raise InvalidFlightExport(
            refusal("flight_export.nothing_to_export", principal.locale),
            code="flight_export.nothing_to_export",
        )

    running = (
        (
            await session.execute(
                text(
                    "SELECT id FROM history_export_jobs WHERE tenant_id = :t "
                    "AND status IN ('queued', 'running') ORDER BY created_at LIMIT 1"
                ),
                {"t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if running is not None:
        raise InvalidFlightExport(
            refusal("flight_export.already_running", principal.locale),
            code="flight_export.already_running",
        )

    row = (
        (
            await session.execute(
                text(
                    # TWO columns and no more, which is 0105's discipline applied
                    # here: the status, the key, the counts and the deadline are
                    # the worker's, enforced by a column-scoped `GRANT` rather than
                    # by this route being polite. Without it the application role
                    # could write a row claiming an archive that was never built.
                    "INSERT INTO history_export_jobs "
                    "  (tenant_id, user_id, format, covers_from, covers_to, "
                    "   pilot_name, equipment_id) "
                    "VALUES (:t, :u, :f, :since, :until, :pilot, :aircraft) "
                    f"RETURNING {_JOB_COLUMNS}"
                ),
                {
                    "t": principal.tenant_id,
                    "u": principal.user_id,
                    "f": fmt,
                    # **The RESOLVED span and not the one that was asked.** The
                    # count above already measured `min`/`max` over exactly the
                    # rows the worker will walk, so storing that costs nothing and
                    # buys two things: the cover prints a range that is true
                    # rather than «(sin límite)», and the download's file name is
                    # derived from two columns instead of from a second query that
                    # could answer differently a minute later.
                    "since": matching["covers_from"],
                    "until": matching["covers_to"],
                    "pilot": body.pilot,
                    "aircraft": body.aircraft,
                },
            )
        )
        .mappings()
        .one()
    )
    # **Ring the worker's doorbell**, the same one `POST /v1/flights/import` rings
    # for the other queue (0105). Without it the composition starts on the next
    # sweep, and that sweep is 60 s: measured in staging, a PDF that takes 83 ms to
    # build took 66 s to arrive.
    #
    # **It rides INSIDE the request's transaction, and that is the reason it is a
    # `NOTIFY` and not an HTTP call to the worker.** PostgreSQL delivers a
    # notification if and only if the transaction that sent it commits, so the
    # doorbell cannot ring for a row that does not exist yet — and cannot ring for
    # one that never will. Sent after the commit, from here or from a client, the
    # two failures are the classic dual write and no ordering fixes both: fire
    # early and the worker claims an empty queue and goes back to sleep for a
    # minute; fire after a rollback and it wakes for a row nobody wrote.
    #
    # The payload is EMPTY for the reason written in `logbook.py`: a doorbell says
    # somebody is at the door, not who — the listener claims from the queue rather
    # than processing the row it was told about. `pg_notify` and not `NOTIFY`
    # because the channel name is a parameter here, and it needs no `GRANT`, which
    # matters on a table where this role holds `INSERT` on seven columns and
    # nothing else.
    #
    # It cannot fail on its own, and a failure must not cost the request: the row
    # is written and the sweep will find it within the minute, so the only thing
    # that changes is how long somebody waits.
    try:
        await session.execute(
            text("SELECT pg_notify(:channel, '')"), {"channel": HISTORY_EXPORT_CHANNEL}
        )
    except Exception:
        log.exception("history_export_timbre_no_sonado", job=str(row["id"]))

    log.info("history_export_requested", job=str(row["id"]), format=fmt, flights=flights)
    return _job_out(row)


@router.get("/flights/history-export/{job_id}", response_model=HistoryExportOut)
async def history_export_status(
    job_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> HistoryExportOut:
    """Where that archive got to, and where to fetch it once it is there.

    It is polled by the screen while the job runs and it is what the bell's link
    lands on. `download_url` is `None` until there is something to download, so a
    screen branches on a field rather than on a status string it has to keep in
    step with this file.
    """
    return _job_out(await _job_or_404(session, principal.tenant_id, job_id))


def _download_name(row) -> str:
    """What lands in a downloads folder.

    The ZIP keeps the name #248 gave it —`aerset-<hoy>.zip`— because that is
    what a client already saved; the PDF is named for what it CONTAINS, which is
    the thing somebody is going to look for six months later:
    `libro-de-vuelo-<desde>-<hasta>.pdf`. The two dates are the row's own
    `covers_*`, resolved when the job was queued, so the name describes the file
    and not the day it was downloaded.

    A row written before migration 0112 has no span and falls back to the stamp,
    which is honest: it is all that row knows.
    """
    if row["format"] == FORMAT_PDF and row["covers_from"] and row["covers_to"]:
        return f"libro-de-vuelo-{row['covers_from'].isoformat()}-{row['covers_to'].isoformat()}.pdf"
    stamp = datetime.now(tz=MADRID).date().isoformat()
    return f"aerset-{stamp}.{row['format']}"


@router.get(
    "/flights/history-export/{job_id}/archive.{fmt}",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}, "application/pdf": {}}}},
)
async def download_the_history(
    job_id: uuid.UUID, fmt: str, session: DbSession, principal: CurrentPrincipal
) -> StreamingResponse:
    """The bytes. **Behind the session, and NOTHING is signed.**

    `persistence/storage.py`'s rule, written where the keys are built: a signed
    URL that outlives the check is a document leak waiting to happen. It is worse
    here than for a document — this archive is a studio's entire movement history,
    every flight, every track and every warning in one file — so what the bell
    carries is a path on this API and the session is checked before a byte moves.
    Exactly what `routes/replay.py` does for a flight's photos and what
    `routes/documents.py` did before either existed.

    **Three states are told apart and each says what to do**: not finished yet,
    failed, and expired. The third one is not an error and the sentence says so:
    the archive is ephemeral by design, `storage_sweep` took it away on the day it
    was always going to, and asking again costs a few minutes.

    A ghost — the row says `done` and the bucket does not have the object — is a
    404 with its own line at ERROR, using the same vocabulary the nightly sweep
    uses (`store`, `kind`), so one search finds the ones a sweep found and the
    ones somebody found by pressing download. It is `routes/replay.py`'s decision
    for a photo, one file over, and never an `except Exception`: a bucket falling
    over answered as «that file is gone» hides an outage behind an ordinary case.
    """
    row = await _job_or_404(session, principal.tenant_id, job_id)
    # The extension has to MATCH the job, and mismatching it is a 404 and not a
    # redirect: `archive.pdf` on a ZIP job is an address that never existed, and
    # serving the ZIP under it would hand somebody a file their operating system
    # opens with the wrong program. `_job_out` composes the right one, so no
    # screen of ours can arrive here wrong.
    if fmt != row["format"]:
        raise NotFoundError("HistoryExport", job_id)
    status = row["status"]
    if status in (JOB_QUEUED, JOB_RUNNING):
        raise InvalidFlightExport(
            refusal("flight_export.not_finished", principal.locale),
            code="flight_export.not_finished",
        )
    if status == JOB_FAILED:
        raise InvalidFlightExport(
            refusal("flight_export.failed", principal.locale),
            code="flight_export.failed",
        )
    expired = row["expires_at"] is not None and row["expires_at"] <= datetime.now(UTC)
    if row["object_key"] is None or expired:
        raise InvalidFlightExport(
            refusal("flight_export.expired", principal.locale, days=ARCHIVE_LIFETIME_DAYS),
            code="flight_export.expired",
        )

    store = _storage()
    try:
        data = await store.get(row["object_key"])
    except ObjetoAusente as exc:
        log.error(
            "history_export_ghost",
            store="documents",
            kind="history_export",
            job=str(job_id),
            key=row["object_key"],
        )
        raise InvalidFlightExport(
            refusal("flight_export.expired", principal.locale, days=ARCHIVE_LIFETIME_DAYS),
            code="flight_export.expired",
        ) from exc

    name = _download_name(row)

    async def one_piece() -> AsyncIterator[bytes]:
        # The whole archive in one chunk, and it is not a lapse: the bytes are
        # already in memory the moment `store.get` returned, so slicing them into
        # pieces would be theatre. What streaming would buy is a store that
        # streams, which neither backend does today (`Storage.get` answers
        # `bytes`) — and the day one of them does, this is the one function that
        # changes.
        yield data

    return StreamingResponse(
        one_piece(),
        media_type=FORMAT_MEDIA[row["format"]],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
        },
    )
