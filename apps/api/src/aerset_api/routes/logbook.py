# SPDX-License-Identifier: AGPL-3.0-or-later
"""Flight log and maintenance log.

They live together because they pay for each other: accumulated airborne time
comes from the flight log, and it is what decides when the next service is due.
Typing hours by hand is how a maintenance book drifts from reality.

A flight does not require a shoot. Test flights, practice and going back for
missing material are real flights, and demanding an invented shoot for them is
how a log stops being filled in.

## Importing a log (issue #133)

`POST /flights/import` reads a Litchi or Airdata CSV and **returns a proposal
without writing anything**. The log says when and where; it does not say for
which shoot, with which aircraft or under which commission, so the row is still
created by a person with the same form as always, already filled in. An importer
that created rows would only fill the book with flights nobody has reviewed, and
out of that book come the hours that decide when a service is due.

**There is no plan gate and there must not be one.** `entitlements.py`'s header
has said it from the start: the flight log and the maintenance log are not
charged for in any plan, because charging for planning a legal flight pushes
people into flying unplanned. What is charged for is what grows a business or
what sends us an invoice per call, and this is neither: `csv` comes in the
standard library, there is no model, no third party and no bucket. Besides, the
member cap and the OCR one taught the same thing from the other side — a quota
that protects from no spending is decoration. What there IS is a TECHNICAL
FRONTIER (size and number of samples), the same for all four plans, which is not
a quota: it is not counted, it does not accumulate and it does not reset on the
1st.

## Importing a DJI record (issues #242 and #243)

The same route, and deliberately the same route: a pilot drops the file their
aircraft wrote and does not know which of three formats it is. What changes is
what happens after the bytes are read, and it changes for two reasons that have
nothing to do with taste.

**No consent is asked for on the upload, and that is a decision** (ADR-026's
amendment 3, 2026-09-09). The owner had the choice put to him twice — a box per
upload, or one acceptance per studio — and chose neither: you upload and we read,
full stop. What is owed to the pilot is the NOTICE, and the notice lives in
`/legal/privacidad` where a notice belongs. The risk that goes with it is DJI's
agreement asking the developer to «obtain any consents… required under applicable
laws», and it is accepted by the owner and written down in the ADR rather than
softened here. What the notice says is measured and not guessed — the record does
NOT travel to DJI, the encrypted key material it carries inside it does, and the
decryption happens here.

**It answers 202 and not 200, because the reading does not fit in a request.**
Decrypting needs a keychain from DJI (0,88 s of network measured over 34 real
imports) and the parse itself is seconds more, so the API writes a row in
`flight_import_jobs`, parks the file in the bucket as an EPHEMERAL object and
returns a job id. The two CSVs are untouched and still answer 200 with the
proposal in the same body they always did: `csv` is in the standard library,
nothing is fetched and nothing is stored, so making them asynchronous would buy
a wait and a poll for nothing.

**It still PROPOSES.** A job that finished holds a proposal and no `flights`
row; the row is created by `POST /flights/import/{job_id}/confirm`, with the same
form as always. ADR-026's consequence is unchanged and it is the one that
matters: the log knows when and where, not with which aircraft or for which
shoot, and out of that book come the hours that decide a service.

**And the provenance block is NOT accepted from the body on that route**, which
is the one place this half differs from the CSV's. `FlightLogRef` travels in
`FlightIn` because for a CSV the parse happened inside the request that is now
creating the row, so re-sending it is re-sending what the caller was just told.
Here the parse happened in the worker and its output is on the job, so taking
the track and the maxima from the request body would let a caller write a track
that no file ever measured. Same question `equipment.specs_source` answers the
same way: what asserts something about OUR reading is derived, never accepted.

## The reading starts NOW, and several records fit in one request (wave 56)

Two things changed on 2026-09-09 and neither touches what this route ANSWERS.

**The upload rings the worker's doorbell.** A `pg_notify` inside the request's
transaction, so it is delivered if and only if the `INSERT` commits; the worker
`LISTEN`s and starts reading in milliseconds instead of waiting for its sweep,
which was every five minutes and was the only thing that started an import. Why a
notification and not an HTTP call to the worker is argued in full in the header of
`apps/worker/src/aerset_worker/jobs/dji_import.py`, where the mechanism is; what
matters here is that it costs this route one statement, no new dependency and no
permission, and that a failure of it delays a reading rather than failing an
upload.

**`POST /flights/import/batch` takes several files and answers one verdict each.**
It is a route of its own and not a repeated field on this one, because this one's
two exits are two STATUS CODES and a status code cannot be per file — see that
route's docstring. This one is untouched, byte for byte, which is what
`test_flight_log_import.py` calls it directly to prove.

## Who can (issue #186 audit)

**Any member.** Logging a flight is what a pilot does on landing, and the
maintenance comes out of those hours. **The batch is the same**, and deliberately:
it is the same act eleven times, and a plan gate on the second file would be
charging for planning a legal flight, which `entitlements.py`'s header forbids.
What bounds it is a technical frontier (`MAX_FILES_PER_REQUEST`), identical on all
four plans and counted nowhere.

**And the history is not unsigned.** Removing somebody from the studio (issue
#184) does not touch one row of this: the pilot of a flight is a `crew_members`
ficha —of the studio—, not the account of whoever typed it in. A flight record
signed by somebody keeps saying who it was even if that person no longer gets in.

"""

import csv
import hashlib
import io
import re
import struct
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import httpx2
import structlog
from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text

from aerset_api import webhook_events
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.flight_sheet import FlightSheet, compose_flight_sheet
from aerset_api.refusals import (
    InvalidDjiImport,
    InvalidFlightLogUpload,
    InvalidFlightTag,
    InvalidMaintenance,
)
from aerset_api.routes._helpers import get_tenant_owned_or_404, operator_display_name
from aerset_api.routes.flight_media import forget_thumbs
from aerset_api.routes.flight_papers import sheet_extras
from aerset_domain.djilog import (
    AUTOMATIC_TAGS,
    DJI,
    MAX_TAGS_PER_FLIGHT,
    NOTIFY_CHANNEL,
    TAG_PATTERN,
    automatic_tags,
)
from aerset_domain.djilog import SOURCE_NAME as DJI_SOURCE_NAME
from aerset_domain.enums import EquipmentCategory
from aerset_domain.errors import Coded, NotFoundError, ValidationFailed
from aerset_domain.flightlog import (
    MAX_BYTES,
    SOURCE_NAME,
    InvalidFlightLog,
    parse_flight_log,
)
from aerset_domain.geotrack import decode_polyline, haversine_m
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    Equipment,
    Flight,
    FlightTag,
    Location,
    MaintenanceLog,
    Project,
    Repair,
    Shoot,
    TenantSettings,
)
from aerset_domain.persistence.storage import (
    KIND_FLIGHT_LOG,
    build_key,
    get_storage,
)
from aerset_domain.solar import spain_zone_of
from aerset_domain.webhooks import EVENT_FLIGHT_LOGGED

log = structlog.get_logger(__name__)

router = APIRouter(tags=["logbook"])

#: The sheet is printed and shown in Spain, so its stamp is local time. Same
#: reason as the flight manual's (`routes/shoots.py`): a UTC stamp on a piece of
#: paper makes whoever reads it do arithmetic.
MADRID = ZoneInfo("Europe/Madrid")

#: The name shown for each value of `flights.log_source`. The two CSVs come from
#: `flightlog.SOURCE_NAME` and the third from `djilog`, and they are joined HERE
#: rather than in either of them: `djilog.py` starts from a parser's output and
#: has never heard of Litchi, and a fourth module importing both to build one
#: dict would be a fourth place to forget one. The `CHECK` of migration 0105 —
#: which widens 0062's — is what keeps the column inside these three.
LOG_SOURCE_NAME = {**SOURCE_NAME, DJI: DJI_SOURCE_NAME}


def _minutes_between(start: time | None, end: time | None) -> int | None:
    """Airborne minutes from clock times. Returns None unless both are known;
    a flight that crosses midnight is treated as wrapping to the next day."""
    if start is None or end is None:
        return None
    s = start.hour * 60 + start.minute
    e = end.hour * 60 + end.minute
    return (e - s) if e >= s else (24 * 60 - s + e)


class FlightLogRef(BaseModel):
    """What the file measured, exactly as `POST /flights/import` returned it.

    ## Why this DOES travel in the body and `equipment.specs_source` does not

    The rule written for the inventory is that provenance is not accepted from a
    request, because it asserts something about OUR verification and feeds a legal
    verdict: with the catalogue's weight and class the permit engine decides what
    paperwork is needed. Neither of those two things holds here. `log_source` does
    not enter any rule of the engine, it crosses no tenant and the only thing it
    asserts is which file a row of SOMEBODY's book about their own flight came
    out of. The `Literal` bounds the possible values to the two we know how to
    read and the `CHECK` of 0062 is the backing in the database.

    It is set apart in an object of its own, rather than loose in `FlightIn`, so
    that the rule below can be written once and for all: **this is written on
    create and is not touched on edit**.
    """

    #: The three formats the `CHECK` of 0105 admits — 0062's two plus DJI. `DJI`
    #: is accepted here as well, and that is the rule above applied rather than an
    #: exception to it: this field enters no verdict and crosses no tenant, so the
    #: worst a caller can do with it is mislabel a row of their own book. What a
    #: caller may NOT do is send the four fields below on a DJI import — see
    #: `confirm_flight_import`, which takes them off the job instead, because
    #: THOSE are a measurement and this is a label.
    source: Literal["LITCHI", "AIRDATA", "DJI"]
    filename: str | None = None
    polyline: str | None = None
    points: int | None = None
    max_altitude_m: int | None = None
    max_distance_m: int | None = None
    #: The odometer and the top speed (migration 0109, asked for by wave 58b).
    #: Both were already in `FlightLogSummary` and in `DjiFlightSummary` under
    #: these exact names and were simply not stored — the two «huecos honestos»
    #: `flight_stats.py` names. They travel here for the same reason the four
    #: above do and under the same rule: on a CSV the parse happened inside this
    #: request, and `confirm_flight_import` still refuses the whole block from a
    #: body and takes it off the job.
    #:
    #: `travelled_m` is the GROUND COVERED sample by sample and `max_distance_m`
    #: is how far the aircraft got from the take-off point. Two different numbers,
    #: two columns, no mapping between them.
    travelled_m: int | None = None
    max_speed_kmh: int | None = None


class FlightIn(BaseModel):
    equipment_id: uuid.UUID
    flown_on: date
    shoot_id: uuid.UUID | None = None
    location_id: uuid.UUID | None = None
    place: str | None = None
    start_time: time | None = None
    end_time: time | None = None
    # Left empty, it is derived from start/end. Sent explicitly, it wins: the
    # real airborne time is often read off the battery, not the clock.
    duration_min: int | None = None
    activity: str | None = None
    pilot_name: str | None = None
    notes: str | None = None
    #: What a person calls this flight, for the replay screen (migration 0106,
    #: wave 56b). `None` is the normal state and it is not an empty name: a flight
    #: is identified by its date and its aircraft.
    #:
    #: **It rides on THIS body and not on a `PATCH` of its own**, which is the
    #: shape a rename usually takes. The reason is `update_flight`'s own contract:
    #: that route replaces the human fields wholesale, so a second, narrower route
    #: would be a second writer of the same row — and the day the two disagree
    #: about which fields «the whole flight» covers, one of them silently clears
    #: something. The cost is written where it is paid: renaming a flight means
    #: re-sending the body, which is what the studio's form already does.
    display_name: Annotated[str | None, Field(max_length=120)] = None
    #: `#rrggbb`, either case on the wire. It is LOWERCASED before it is stored, so
    #: what a screen reads back has one shape — the `CHECK` of 0106 accepts both
    #: because a colour picker emits `#FF0000` and the schema has no business
    #: having an opinion about that.
    color: Annotated[str | None, Field(pattern=r"^#[0-9a-fA-F]{6}$")] = None
    #: Only read on CREATE. See `update_flight`.
    log: FlightLogRef | None = None


class FlightTagOut(BaseModel):
    """One tag as it is read. `kind` travels because the screen needs it.

    Without it the only honest interface is one that offers «borrar» on every tag,
    including the two the importer writes — and deleting one of those is an edit
    the next import of the same record undoes, silently, which is the worst kind of
    edit a product can offer.
    """

    model_config = ConfigDict(from_attributes=True)

    tag: str
    kind: Literal["auto", "manual"]


class FlightOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_id: uuid.UUID
    shoot_id: uuid.UUID | None
    location_id: uuid.UUID | None
    flown_on: date
    place: str | None
    start_time: time | None
    end_time: time | None
    duration_min: int
    activity: str | None
    pilot_name: str | None
    notes: str | None
    created_at: datetime
    # What the file brought, `None` when the row was typed in.
    log_source: str | None = None
    log_filename: str | None = None
    track_polyline: str | None = None
    track_points: int | None = None
    max_altitude_m: int | None = None
    max_distance_m: int | None = None
    #: The battery the record named, and the row of the inventory it was matched
    #: to (migration 0108, #245).
    #:
    #: **Two fields and not one, because they answer different questions.** The
    #: serial is what the black box read and is always the truth about the flight;
    #: the id is whether that serial is a unit somebody has written down in Equipo.
    #: A serial with no id is the normal state of a pack nobody has catalogued yet,
    #: and collapsing the two would make an uncatalogued battery look like a flight
    #: flown with no battery at all.
    #:
    #: `battery_sn` is published here and not only in the export because this is the
    #: row the logbook paints: it is the datum that explains why a flight has no
    #: battery linked, and without it the screen can only say «no hay batería».
    battery_id: uuid.UUID | None = None
    battery_sn: str | None = None
    #: The labels this flight carries, automatic first (#245). Attached by
    #: `_mark_telemetry` in ONE query for the whole list, for the reason written
    #: there: a relationship would make `from_attributes` reach for the rows one
    #: flight at a time, which inside async code is a `MissingGreenlet` and not a
    #: slower query.
    tags: list[FlightTagOut] = Field(default_factory=list)
    #: Is there a `replay.v1` blob behind this row? (issue #243)
    #:
    #: A BOOLEAN and never the blob, and never a count either: the screen's only
    #: question is whether to offer the replay link, and it asks it once per row
    #: of a list that can hold ten years of flights. Publishing anything of
    #: `flight_telemetry` here would pull 38 KB out of TOAST per flight to
    #: decide whether to paint a link.
    #:
    #: **It is not derived from `log_source`**, which is the shortcut that looks
    #: right and is not: a DJI row whose telemetry somebody deleted would still
    #: say `DJI`, and the link would lead to a 404. This is one `EXISTS` and it
    #: answers the question that was asked.
    has_telemetry: bool = False
    #: What a person called this flight, and the colour they gave it (0106). `None`
    #: in both is the normal state: most rows have never been renamed.
    display_name: str | None = None
    color: str | None = None


def _human_fields(body: FlightIn) -> dict:
    """The body without the import block, which is handled separately.

    **The colour is folded to lower case HERE and nowhere else**, which is the one
    normalisation this function does. The `CHECK` of 0106 takes either case, so
    `#FF0000` and `#ff0000` are both legal rows and would be two spellings of one
    colour sitting in the same column; folding at the single door that turns a body
    into columns is what keeps that from happening without the schema having to
    refuse what a colour picker emits.
    """
    data = body.model_dump(exclude={"log"})
    if data.get("color"):
        data["color"] = data["color"].lower()
    return data


def _aplica_log(flight: Flight, log: FlightLogRef | None) -> None:
    """The provenance block. **Migration 0109 adds four columns and no path.**

    The four are `travelled_m`, `max_speed_kmh` and the take-off point — wave
    58b's three honest gaps — and they are written HERE rather than beside the
    fourteen of `_DJI_FLIGHT_COLUMNS` on purpose: this function is the single
    place both halves of the importer already pass through, so the CSV and the DJI
    record fill them with one line each instead of two paths that can drift.

    **The home point is DERIVED from the polyline and is not a fifth measurement.**
    It is the first vertex that has a position, which is the same take-off point
    `routes/replay.py` computes for the map — and the precision is the
    polyline's, 1e-5 degrees, roughly a metre. Deriving it costs nothing (the
    string is right here) and taking it from anywhere else would mean either a new
    field on the wire that a caller could lie in, or decompressing the replay blob
    in a request that has not got one yet.

    A fix at exactly (0, 0) is NOT a position, it is the samples before the GPS
    locked: `flightlog.py` and `djilog` both skip them for the track and the
    distance, and taken as good here they would put the house in the Gulf of
    Guinea. So the FIRST LOCATED vertex is taken and not simply the first.
    """
    if log is None:
        return
    flight.log_source = log.source
    flight.log_filename = log.filename
    flight.track_polyline = log.polyline
    flight.track_points = log.points
    flight.max_altitude_m = log.max_altitude_m
    flight.max_distance_m = log.max_distance_m
    flight.travelled_m = log.travelled_m
    flight.max_speed_kmh = log.max_speed_kmh
    for lat, lon in decode_polyline(log.polyline) if log.polyline else ():
        if lat or lon:
            flight.home_lat, flight.home_lon = lat, lon
            break


async def _mark_telemetry(
    session: DbSession, tenant_id: str, flights: list[Flight]
) -> list[Flight]:
    """Set `has_telemetry` and `tags` on rows on their way out. TWO queries for the
    whole list, whatever its length.

    It is an attribute put on the instance rather than a column or a relationship,
    and both of those were the alternatives:

    - a **column on `flights`** would be a second place saying what
      `flight_telemetry` already says, and the day somebody deletes a blob
      without updating it the logbook offers a link to a 404 — the shape of the
      catalog photo's ghost, which this repository has already paid for;
    - a **relationship** would make Pydantic's `from_attributes` reach for the
      blob to answer a boolean, and lazily, one flight at a time.

    So it is one `IN` over the ids already fetched, which is one round trip for a
    page and none at all for an empty one.
    """
    if not flights:
        return flights
    with_telemetry = set(
        (
            await session.execute(
                text(
                    "SELECT flight_id FROM flight_telemetry "
                    "WHERE tenant_id = :t AND flight_id = ANY(:ids)"
                ),
                {"t": tenant_id, "ids": [f.id for f in flights]},
            )
        ).scalars()
    )
    # The tags, in the SAME shape and for the same reason (#245, migration 0108).
    # One `= ANY(:ids)` over the ids already fetched instead of a relationship: a
    # relationship would make `from_attributes` walk `Flight.tags` while
    # serialising, one flight at a time, and a lazy load inside async code is not a
    # slower query — it is a `MissingGreenlet`, i.e. a 500 on the logbook. It is the
    # failure `equipment.py::_releer` documents in full.
    #
    # Ordered `kind, tag`: automatic first, alphabetical inside each group, which is
    # the same order `_tags_of` returns for one flight. Two orders for one list is
    # how a screen shows the same flight's tags differently in two places.
    tags: dict[uuid.UUID, list[FlightTagOut]] = {}
    for row in (
        await session.execute(
            text(
                "SELECT flight_id, tag, kind FROM flight_tags "
                "WHERE tenant_id = :t AND flight_id = ANY(:ids) ORDER BY kind, tag"
            ),
            {"t": tenant_id, "ids": [f.id for f in flights]},
        )
    ).mappings():
        tags.setdefault(row["flight_id"], []).append(FlightTagOut(tag=row["tag"], kind=row["kind"]))

    for flight in flights:
        flight.has_telemetry = flight.id in with_telemetry
        # An empty list and not `None` for a flight with no tags: the field is
        # declared as a list on both sides of the wire, and `null` where a list is
        # expected is the shape a screen has to defend against on every read.
        flight.tags = tags.get(flight.id, [])
    return flights


@router.get("/flights", response_model=list[FlightOut])
async def list_flights(
    session: DbSession,
    principal: CurrentPrincipal,
    equipment_id: uuid.UUID | None = None,
    tag: str | None = None,
) -> list[Flight]:
    """The book, newest first, optionally narrowed to one aircraft or one tag (#245).

    **An unknown tag answers an EMPTY LIST and never a 422**, and that is the whole
    of the decision: a tag is a word somebody chose, the vocabulary is open by
    design (`kind = 'manual'`), and there is no server-side list of what exists to
    validate against. «No hay vuelos con esa etiqueta» is also the true answer for a
    tag that existed until the last flight carrying it was deleted, so refusing
    would mean inventing a distinction the database cannot make.

    The tag is not normalised here either. `flight_tags` has a `CHECK` for the
    shape and `set_flight_tags` is the only door: lower-casing a query would make
    `?tag=Rodaje` silently match `rodaje`, which reads as generosity right up to
    the day somebody wonders why their filter matches rows they did not tag.
    """
    q = select(Flight).where(Flight.tenant_id == principal.tenant_id)
    if equipment_id is not None:
        q = q.where(Flight.equipment_id == equipment_id)
    if tag is not None:
        # `EXISTS` and not a `JOIN`: a join would need a `DISTINCT` the day a flight
        # matches twice, and a `DISTINCT` over `flights` is a sort of the whole
        # book. `tenant_id` on both sides although the composite FK and the RLS
        # already forbid the crossing — the code filters, the policy is the backstop.
        q = q.where(
            select(FlightTag.id)
            .where(
                FlightTag.flight_id == Flight.id,
                FlightTag.tenant_id == principal.tenant_id,
                FlightTag.tag == tag,
            )
            .exists()
        )
    rows = await session.execute(q.order_by(Flight.flown_on.desc(), Flight.created_at.desc()))
    return await _mark_telemetry(session, principal.tenant_id, list(rows.scalars()))


# --- The tags of one flight (#245, migration 0108) ----------------------------


class FlightTagsIn(BaseModel):
    """The MANUAL tags this flight should have, as a complete list.

    A `PUT` and not a `POST`/`DELETE` pair, and the reason is what a tag editor
    is: a person opens a flight, edits a set of words and saves. With two verbs
    the screen has to compute the difference and send two requests, and a failure
    between them leaves a flight with half of somebody's edit — while the set
    itself is small enough that sending it whole costs nothing.

    **What it replaces is only the manual ones.** The automatic ones are a claim
    about what the record measured, not a person's opinion, and a body that could
    drop them would let a screen quietly un-say «este vuelo pasó de 50 km/h». See
    `set_flight_tags`.
    """

    tags: list[str] = Field(default_factory=list)


def _clean_tags(raw: list[str], *, locale: Locale) -> list[str]:
    """The words that will be stored, or the one refusal that explains why not.

    Three conditions and three keys, because there are three different ways out:
    fix the word, pick another word, or remove one first.

    Order matters and it is deliberate: the SHAPE is checked before the reserved
    names, so `«Velocidad Alta»` is told what a tag looks like rather than being
    told it is reserved — which it is not, `high_speed` is.
    """
    seen: list[str] = []
    for value in raw:
        tag = value.strip()
        if not tag or not re.match(TAG_PATTERN, tag):
            raise InvalidFlightTag(
                refusal("flight_tag.invalid", locale, tag=value.strip() or value),
                code="flight_tag.invalid",
            )
        if tag in AUTOMATIC_TAGS:
            raise InvalidFlightTag(
                refusal("flight_tag.reserved", locale, tag=tag), code="flight_tag.reserved"
            )
        if tag not in seen:
            seen.append(tag)
    # Counted AFTER the de-duplication: a body that repeats one word twenty-one
    # times has not asked for twenty-one tags, and refusing it would be counting
    # the request instead of the result.
    if len(seen) > MAX_TAGS_PER_FLIGHT:
        raise InvalidFlightTag(
            refusal("flight_tag.too_many", locale, max=MAX_TAGS_PER_FLIGHT),
            code="flight_tag.too_many",
        )
    return seen


async def _tags_of(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list[FlightTagOut]:
    """This flight's tags, automatic first and then alphabetical.

    Automatic first because they are the ones that were measured, so they are the
    ones a person reads before their own words; alphabetical inside each group so
    the list does not reorder itself between two reads of the same flight.
    """
    rows = (
        await session.execute(
            select(FlightTag.tag, FlightTag.kind)
            .where(FlightTag.tenant_id == tenant_id, FlightTag.flight_id == flight_id)
            .order_by(FlightTag.kind, FlightTag.tag)
        )
    ).all()
    # `kind` is a plain string column; `model_validate` is what narrows it to the
    # `auto`/`manual` literal (and would reject anything else) at the boundary.
    return [FlightTagOut.model_validate({"tag": tag, "kind": kind}) for tag, kind in rows]


@router.get("/flights/{flight_id}/tags", response_model=list[FlightTagOut])
async def flight_tags(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[FlightTagOut]:
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    return await _tags_of(session, principal.tenant_id, flight_id)


@router.put("/flights/{flight_id}/tags", response_model=list[FlightTagOut])
async def set_flight_tags(
    flight_id: uuid.UUID, body: FlightTagsIn, session: DbSession, principal: CurrentPrincipal
) -> list[FlightTagOut]:
    """Replace this flight's MANUAL tags. The automatic ones are untouched.

    `DELETE` of `kind = 'manual'` and then `INSERT`, inside the request's
    transaction, so a flight is never seen with half of somebody's edit. The
    `DELETE` names the kind rather than the tags not in the body, which is the same
    result by a shorter route and, more to the point, the one that cannot get the
    set arithmetic wrong.

    Answered by READING the rows back rather than by echoing the body, the rule
    `equipment.py::_releer` writes down: what comes out is what is stored,
    including the automatic tags the caller did not send and the order this module
    chose, so the screen does not have to merge two halves of an answer.
    """
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    tags = _clean_tags(body.tags, locale=principal.locale)

    await session.execute(
        text("DELETE FROM flight_tags WHERE flight_id = :f AND tenant_id = :t AND kind = 'manual'"),
        {"f": flight_id, "t": principal.tenant_id},
    )
    for tag in tags:
        # `ON CONFLICT DO NOTHING` on `(flight_id, tag)`: the word may already be
        # there as an AUTOMATIC tag, and in that case the right outcome is that it
        # stays automatic. Without this the insert would raise on a name the
        # importer owns — after the `DELETE` had already run.
        #
        # It cannot happen through this route today, because `_clean_tags` refuses
        # the automatic names outright; it can happen the day the automatic
        # vocabulary GROWS, and then the flight simply keeps the measured version
        # of a word somebody had typed. That is the correct resolution and it is
        # written here rather than left to a future incident.
        await session.execute(
            text(
                "INSERT INTO flight_tags (tenant_id, flight_id, tag, kind) "
                "VALUES (:t, :f, :tag, 'manual') ON CONFLICT (flight_id, tag) DO NOTHING"
            ),
            {"t": principal.tenant_id, "f": flight_id, "tag": tag},
        )
    await session.flush()
    return await _tags_of(session, principal.tenant_id, flight_id)


@router.post("/flights", response_model=FlightOut, status_code=201)
async def create_flight(body: FlightIn, session: DbSession, principal: CurrentPrincipal) -> Flight:
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    data = _human_fields(body)
    if data.get("duration_min") is None:
        data["duration_min"] = _minutes_between(body.start_time, body.end_time) or 0
    flight = Flight(tenant_id=principal.tenant_id, **data)
    _aplica_log(flight, body.log)
    session.add(flight)
    await session.flush()
    await webhook_events.emit(
        session, principal.tenant_id, EVENT_FLIGHT_LOGGED, webhook_events.flight_data(flight)
    )
    return flight


@router.patch("/flights/{flight_id}", response_model=FlightOut)
async def update_flight(
    flight_id: uuid.UUID, body: FlightIn, session: DbSession, principal: CurrentPrincipal
) -> Flight:
    """Correct a logged flight. The body carries the whole flight, so the caller
    must resend every field it wants to keep.

    **What the file measured is NOT among them, and that is deliberate.** The
    track, the maxima and the format it came from say what the log recorded; a
    correction to the landing time does not change any of that, and no hand edit
    can produce a track. Letting them ride on this body would mean the common
    case — fixing a typo through a form that has no track field — silently wipes
    the only copy of it, because the CSV is not stored anywhere. Same family as
    `total_minutes_at` below: an edit must not rewrite history.
    """
    flight = await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    data = _human_fields(body)
    # Same rule as on create: an empty duration is re-derived from the clock, so
    # fixing a wrong landing time also fixes the airborne time it implies.
    if data.get("duration_min") is None:
        data["duration_min"] = _minutes_between(body.start_time, body.end_time) or 0
    for key, value in data.items():
        setattr(flight, key, value)
    await session.flush()
    # The real value and not the default: a correction to the landing time that
    # came back `has_telemetry: false` would make the replay link disappear off
    # the screen until somebody reloaded the list.
    return (await _mark_telemetry(session, principal.tenant_id, [flight]))[0]


class FlightImportOut(BaseModel):
    """The proposal. None of this is stored yet."""

    source: str
    source_name: str
    filename: str | None
    flown_on: date | None
    start_time: time | None
    end_time: time | None
    duration_min: int | None
    #: `True` when the FILE carried UTC only. It describes the file and no longer
    #: the two fields above: since issue #254 the times are moved to the zone of
    #: the take-off point when there is one to move them to, and `times_zone` is
    #: what says which zone they are in. Both are published because they answer
    #: two different questions — «what did the file carry» and «what am I
    #: reading» — and a screen that had only the first had to warn about a
    #: conversion that had already happened.
    times_are_utc: bool
    max_altitude_m: int | None
    max_distance_m: int | None
    travelled_m: int | None
    max_speed_kmh: int | None
    sample_count: int
    track_points: int
    polyline: str | None
    #: What the file did not carry, in Spanish and ready to be shown.
    no_leido: list[str]
    #: The zone `start_time` and `end_time` are expressed in, as an IANA name
    #: (issue #254). `None` means they were left as the file carried them, which
    #: with `times_are_utc` set is UTC — the state the screen has always warned
    #: about. It is published rather than assumed because «17:48» with no zone is
    #: a number a pilot cannot check, and the conversion is only defensible when
    #: the take-off point says which zone applies. See `local_zone_of`.
    times_zone: str | None = None


# --- The DJI half (issues #242 and #243) --------------------------------------

#: Job states, in the order a job walks them, and they are migration 0105's
#: vocabulary rather than this module's: the `CHECK` on `flight_import_jobs.status`
#: is what actually decides, so writing them here is transcribing a contract and
#: not choosing one.
#:
#: `confirmed` is not a synonym for `done`. It says a `flights` row already came
#: out of this record, which is what makes confirming twice a refusal instead of
#: a second flight in somebody's logbook — and a second flight would also double
#: that aircraft's accumulated hours, i.e. move the date of its next service.
JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"
JOB_CONFIRMED = "confirmed"
#: The same record, uploaded twice by the same studio (migration 0106). It is a
#: SIXTH state and not a `done` reusing the first result, because two confirmable
#: proposals for one record are two `flights` rows — which doubles that aircraft's
#: accumulated minutes and therefore moves the date of its next service. The whole
#: argument is in 0106's header.
JOB_DUPLICATE = "duplicate"

#: How many bytes of a DJI record have to be there before its header can be read.
#: `detail_offset` (8) + `detail_length` (2) + the version (1) + one more the
#: format writes and this code does not read.
_DJI_HEADER_BYTES = 12

#: Versions of the DJI record format that this product recognises AS a DJI
#: record. It is not the list of versions we can READ — that is the worker's
#: answer and it depends on a third party's keychain — it is the list of numbers
#: that identify the format at all, and it is deliberately wider than what we
#: parse: a v12 log recognised and then refused with `dji.unsupported_version`
#: tells its owner something true, while the same file falling through to the CSV
#: reader is told «no reconocemos este CSV», which is a lie about their file.
#:
#: Measured over the owner's thirty-five real records (2022-10 to 2026-05, a Mini
#: 3 Pro): **thirty-five out of thirty-five are version 14**, and the byte after
#: it is 0, 1 or 2 — four, five and twenty-six files — which is why the version
#: is read as ONE byte and not as the `u16` a first reading of the prefix
#: suggests. Reading two would have made the same format look like three
#: (14, 270 and 526).
_DJI_VERSIONS = frozenset(range(6, 33))


def looks_like_a_dji_record(data: bytes) -> bool:
    """Is this a DJI `.txt` flight record? Decided on the HEADER, never the name.

    The extension is not evidence: `.txt` is what DJI Fly writes and also what
    somebody renames a CSV to, and the two CSVs this route already reads are
    exported as `.csv` by tools that let you type any name you like. What IS
    evidence is the prefix the format starts with, and it can be read without
    decrypting anything — which matters, because everything past it is AES.

    Three conditions, all measured over the owner's thirty-five real records and
    over the three CSV samples in `packages/shared-domain/tests/muestras_vuelo/`:

    1. **A NUL byte inside the first twelve.** A CSV cannot carry one, and this
       alone separates the two families. It is the same fact `flightlog._text`
       already uses one floor down to answer «this is not a CSV» instead of «we
       do not recognise these columns».
    2. **`detail_offset` points inside the file.** A `u64` at offset 0: 809 in all
       thirty-five, and never larger than the file. A truncated upload fails this
       and falls through to the CSV reader, which is the correct place for it —
       there is no header to trust, so there is nothing to say about the format.
    3. **The version byte is one we know the format uses**, read at offset 10 as a
       `u8`. See `_DJI_VERSIONS` for why one byte and not two.

    It lives here and not in `aerset_domain.djilog` on purpose, and it is not
    the usual «the API is where the request is». That module starts from the
    OUTPUT of `dji-log` — decrypted JSON — and never sees a raw byte of the file,
    so these twelve bytes have no home there at all. This is the one place in the
    product that ever looks at them.
    """
    if len(data) < _DJI_HEADER_BYTES or b"\x00" not in data[:_DJI_HEADER_BYTES]:
        return False
    (detail_offset,) = struct.unpack_from("<Q", data, 0)
    return 0 < detail_offset <= len(data) and data[10] in _DJI_VERSIONS


class FlightImportJobOut(BaseModel):
    """What `POST /flights/import` answers for a DJI record, and what
    `GET /flights/import/{job_id}` answers every time it is asked afterwards.

    One shape for both so the screen has one thing to read: the 202 is simply the
    first of the answers, with nothing filled in yet.
    """

    job_id: uuid.UUID
    status: Literal["queued", "running", "done", "failed", "confirmed", "duplicate"]
    #: Present once the worker has read the record. Same shape as the CSV's
    #: `FlightImportOut` plus what only a DJI record brings — see
    #: `djilog.DjiFlightSummary`, which carries every field of the CSV summary by
    #: name and by meaning precisely so this screen does not learn a second one.
    proposal: dict | None = None
    #: The refusal's stable key, straight off the row. It is published as well as
    #: the sentence because a key survives a rewording and a screen may want to
    #: offer a different way out for `dji.unavailable` —which is nobody's fault
    #: and worth retrying— than for a corrupt file, which is not.
    error_code: str | None = None
    #: That key, worded, **in the READER's language**. It goes through the same
    #: catalogue as every other refusal in the product; a code with no sentence
    #: comes out as the code itself and logs at ERROR rather than raising, which
    #: is `refusal()`'s rule and the reason a status route can never 500 on one.
    error_message: str | None = None
    #: Which flight this import became (migration 0106). Filled on `confirmed`,
    #: and on a `duplicate` of a record that had ALREADY become a flight — which
    #: is what lets the screen offer the logbook entry instead of a dead end.
    flight_id: uuid.UUID | None = None
    #: On a `duplicate`, the EARLIER job this one repeats. `flight_id` and this
    #: are the two ways a duplicate can point somewhere and the `CHECK` of 0106
    #: requires one of them: the earlier job became a flight (so `flight_id`), or
    #: its proposal is still waiting to be confirmed (so this). A screen that gets
    #: `duplicate` reads `flight_id` first and falls back to this.
    duplicate_of: uuid.UUID | None = None
    #: The battery of the INVENTORY whose `serial` matches the record's
    #: `battery_sn` (migration 0108, #245). Prefilled for the confirm form exactly
    #: as the aircraft already is, so nobody types a serial the record already
    #: read.
    #:
    #: **It is resolved on every READ and is not stored on the job**, and the
    #: difference matters: the proposal is what the worker measured and cannot
    #: change, while «¿está esta batería en el inventario?» is a question about the
    #: studio's kit right now. A pilot who reads the import, registers the pack and
    #: refreshes gets the match — with a stored answer they would get a stale «no»
    #: until they re-imported the file.
    battery_id: uuid.UUID | None = None
    #: Whether that lookup found anything. Published SEPARATELY from `battery_id`
    #: because `null` has two meanings and a screen has to tell them apart: the
    #: record carried no battery serial at all, or it carried one and this studio
    #: has not registered that pack. Only the second is «date de alta la batería».
    battery_in_inventory: bool = False


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


async def _queue_a_dji_record(
    session: DbSession,
    principal: CurrentPrincipal,
    data: bytes,
    *,
    filename: str | None,
) -> FlightImportJobOut:
    """Park the record and write the job.

    **It answers with the MODEL and not with a `JSONResponse`**, which moved on
    2026-09-09 when the batch route arrived. The status code is the CALLER's: the
    single route wraps this in a 202 (a status code is the one thing
    `response_model` cannot carry) and the batch puts it inside one item of a 200,
    because a status code cannot be per file. Returning the response object made
    the batch parse its own JSON back out to reach the job id — a round trip
    through bytes to read a field this function already had.

    **Nothing is asked before the bytes any more** (ADR-026's amendment 3): the
    owner decided on 2026-09-09 that an upload is an upload, and the notice about
    what the reading does lives in `/legal/privacidad`.

    The object goes in before the row, which is the order `CLAUDE.md` records for
    the catalog photo and for the same reason: what may never exist is a row
    pointing at an object that is not there. The state this order does allow is an
    object with no row — an orphan of a few hundred kilobytes — and it is
    ephemeral by its key, so the nightly sweep removes it instead of denouncing it
    for ever.
    """
    key = build_key(principal.tenant_id, KIND_FLIGHT_LOG, filename or "record.txt")
    await _storage().put(key, data, "application/octet-stream")

    # FIVE of the six columns migration 0105 grants this role, and no seventh.
    # `status`, `proposal`, `telemetry`, `events`, `photos` and `error_code` are
    # the WORKER's, enforced by a column `GRANT` rather than by this module
    # remembering: without it the application role could write a proposal it made
    # up, and nothing downstream could tell it from one that came out of a
    # decryption. `id` is left to the column's `uuidv7()` for the same reason —
    # it is not one of the six — and comes back with `RETURNING`.
    #
    # **`consented_at` is the sixth and is no longer written.** ADR-026's
    # amendment 3 retired the consent from the upload, so every row from
    # 2026-09-09 on carries NULL there, and migration 0111 is what let it. The
    # column is kept rather than dropped, deliberately: the rows written before
    # that date DO hold a stamp, and it is the evidence that the consent this
    # product used to ask for was actually given for those files. Dropping a
    # column in the same wave that stops writing it destroys history to save
    # nothing, so it stays, nullable, and this paragraph is why.
    job_id = (
        await session.execute(
            text(
                "INSERT INTO flight_import_jobs "
                "(tenant_id, user_id, object_key, original_filename, log_sha256) "
                "VALUES (:tenant, :user, :key, :filename, :sha) "
                "RETURNING id"
            ),
            {
                "tenant": principal.tenant_id,
                "user": principal.user_id,
                "key": key,
                "filename": (filename or None),
                # The digest of the file and NOT the file: it is what lets two
                # imports of one flight be recognised as one without keeping a
                # copy of anything (0105's header, and ADR-026's rule that the
                # `.txt` is not stored).
                "sha": hashlib.sha256(data).hexdigest(),
            },
        )
    ).scalar_one()
    # **Ring the worker's doorbell.** Without this the reading starts on the next
    # sweep, and until 2026-09-09 that sweep was every five minutes: a pilot
    # waited up to five minutes for their import to BEGIN.
    #
    # `pg_notify` and NOT an HTTP call to the worker, for four reasons argued in
    # full in that job's header. The one that decides on its own is here: **this
    # rides in the request's transaction, so it is delivered if and only if the
    # INSERT commits.** An HTTP call after the INSERT is the classic dual write —
    # it can fire before the commit (waking a worker that finds nothing) or after
    # a rollback (waking it for a row that will never exist), and no ordering a
    # client can take fixes both.
    #
    # **The payload is EMPTY on purpose.** Anything that can `LISTEN` on a channel
    # reads its payload, and what this one would carry — the job id, the tenant —
    # is not needed: the listener does not process the row it was told about, it
    # claims from the queue. A doorbell says somebody is at the door, not who.
    #
    # `pg_notify` and not `NOTIFY`, because the channel name is a parameter here
    # and `NOTIFY` takes an identifier. It needs no `GRANT` and crosses no
    # permission, which matters on a table where this role deliberately has
    # `INSERT` on six columns and nothing else.
    #
    # It cannot fail on its own, and if it somehow did it must not cost the
    # upload: the row is already written and the 60 s sweep will find it. So the
    # only thing a failure changes is how long the pilot waits, and that is worth
    # a line rather than a 500.
    try:
        await session.execute(text("SELECT pg_notify(:channel, '')"), {"channel": NOTIFY_CHANNEL})
    except Exception:
        log.exception("dji_import_timbre_no_sonado", job=str(job_id))

    # WHO uploaded it is on the row (`user_id`) and not in a log line: a log
    # rotates, and an import belongs to the person who made it rather than to the
    # studio — which is what the replay's own visibility rule leans on.
    log.info(
        "dji_import_queued",
        job=str(job_id),
        tenant=principal.tenant_id,
        bytes=len(data),
    )
    return FlightImportJobOut(job_id=job_id, status=JOB_QUEUED)


@router.post(
    "/flights/import",
    response_model=FlightImportOut,
    responses={
        202: {"model": FlightImportJobOut, "description": "A DJI record, queued for the worker"},
    },
)
async def import_flight_log(
    request: Request,
    session: DbSession,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
) -> FlightImportOut | JSONResponse:
    """Read a flight record and propose a flight. **It creates no `flights` row.**

    Two files behind one address, told apart by their FIRST TWELVE BYTES and never
    by the extension somebody's exporter chose (`looks_like_a_dji_record`):

    - a **Litchi or Airdata CSV** is read here and answered **200** with the
      proposal, exactly as it has been since #133 — same body, same fields;
    - a **DJI `.txt`** goes to the bucket, gets a row in `flight_import_jobs` and
      is answered **202** with the job id. It asks for nothing first: the consent
      this route used to require was retired on 2026-09-09 by the owner
      (ADR-026's amendment 3), and the notice lives in `/legal/privacidad`.

    It is the product's route that receives a file written by a stranger, so it
    distrusts at three levels and none of them answers 500:

    1. **`Content-Length` before reading a byte.** Starlette dumps the multipart
       to a temporary file BEFORE this function exists, so waiting for `read()` to
       refuse 200 MB is writing 200 MB to disk first. The header can lie, which is
       why the other two floors are there.
    2. **A bounded read.** At most `MAX_BYTES + 1` are read: with one byte over,
       the only thing that needs knowing is already known, exactly as
       `thumbnails.py` does with somebody else's thumbnail.
    3. **The parsing**, which raises `InvalidFlightLog` with a text that goes to
       the screen as it is — in the READER's language since 2026-08-24 (issue
       #226): `principal.locale` is named at every one of the three refusal
       sites, so a person who chose English is not refused in Spanish.

    Everything that comes out of here is a 422 with a message that says what to
    do. **A CSV is not stored: no bucket, no row, no copy** (migration 0062). A
    DJI record IS parked in the bucket, because the reading happens minutes later
    in another process — and it is parked as an EPHEMERAL object under
    `KIND_FLIGHT_LOG`, so the worker deletes it whatever happens and the nightly
    sweep is the second floor rather than an accuser. ADR-026's «the file is not
    stored» survives as what it always meant: nothing keeps it.

    **The three size floors are the CSV's numbers and they are also DJI's**, on
    purpose: `djilog.MAX_BYTES` and `flightlog.MAX_BYTES` are both 20 MB, measured
    separately and landing on the same figure, so a person who uploads the wrong
    file gets one answer and not two depending on which format we thought it was.
    That is also why the guards run BEFORE the format is decided.
    """
    # The two size refusals below say the SAME thing as `flight_log.too_big` and
    # therefore come out of the same catalogue entry (issue #226). They are raised
    # here, before the parser exists, so they cannot travel as `InvalidFlightLog`
    # — but a second sentence for one fact is how the two part company, and this
    # one would part in one language only.
    too_big = refusal("flight_log.too_big", principal.locale, limit=MAX_BYTES // (1024 * 1024))

    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_BYTES + 8192:
        # +8 KB: the multipart carries its boundaries and its headers on top of
        # the file, so comparing the whole body against the file's cap would
        # refuse one that fits by a hair.
        raise InvalidFlightLogUpload(too_big, code="flight_log.too_big")

    data = await _read_within_the_cap(file, too_big)

    if looks_like_a_dji_record(data):
        queued = await _queue_a_dji_record(session, principal, data, filename=file.filename)
        # A `JSONResponse` and not the model, because a status code is the one thing
        # `response_model` cannot carry — and a returned `Response` passes through
        # FastAPI untouched, so the 202 is byte for byte what it was before this
        # route had a batch beside it.
        return JSONResponse(queued.model_dump(mode="json"), status_code=202)

    return _propose_from_a_csv(data, file.filename, principal.locale)


async def _read_within_the_cap(file: UploadFile, too_big: str) -> bytes:
    """At most `MAX_BYTES + 1` bytes of somebody else's file, then a refusal.

    Pulled out of the route so the BATCH below reads exactly the same way: two
    readers would be two caps, and the one that drifts is always the newer one.
    With a byte over the cap the only thing that needs knowing is already known,
    which is what `thumbnails.py` does with somebody else's thumbnail.
    """
    data = bytearray()
    while chunk := await file.read(256 * 1024):
        data.extend(chunk)
        if len(data) > MAX_BYTES:
            raise InvalidFlightLogUpload(too_big, code="flight_log.too_big")
    return bytes(data)


def _propose_from_a_csv(data: bytes, filename: str | None, locale: Locale) -> FlightImportOut:
    """The CSV half, byte for byte what the route answered before there was a batch.

    It takes the LOCALE and not the principal, which is the house rule for a
    cleaning function: a refusal is worded for whoever reads it, and a helper that
    reached for a principal would be a second place deciding that.
    """
    try:
        summary = parse_flight_log(data, locale=locale)
    except InvalidFlightLog as e:
        raise ValidationFailed(str(e)) from None

    started = summary.started_at
    ended = summary.ended_at
    # The zone of the TAKE-OFF POINT, when the file carried UTC and a track to
    # read it off (issue #254). It is a pure derivation — a polyline vertex and a
    # bounding box — so it stays inside this function, which the route calls with
    # NO session on purpose: the CSV half must not touch the database, and
    # `test_flight_log_import.py` passes `None` to prove it. The PLACE is the half
    # that needs a query, and it is therefore only on the DJI path, where the
    # route already has a session in its hand.
    zone_name = local_zone_of(take_off_point(summary.polyline)) if summary.times_are_utc else None
    if zone_name:
        zone = ZoneInfo(zone_name)
        started = started.astimezone(zone) if started else None
        ended = ended.astimezone(zone) if ended else None
    proposal = FlightImportOut(
        source=summary.source,
        source_name=SOURCE_NAME[summary.source],
        filename=(filename or None),
        flown_on=started.date() if started else None,
        start_time=started.time().replace(second=0, microsecond=0) if started else None,
        end_time=ended.time().replace(second=0, microsecond=0) if ended else None,
        duration_min=summary.duration_min,
        times_are_utc=summary.times_are_utc,
        times_zone=zone_name,
        max_altitude_m=summary.max_altitude_m,
        max_distance_m=summary.max_distance_m,
        travelled_m=summary.travelled_m,
        max_speed_kmh=summary.max_speed_kmh,
        sample_count=summary.sample_count,
        track_points=summary.track_points,
        polyline=summary.polyline,
        # `no_leido` is the WIRE key `apps/web/src/lib/api.ts` reads; `unread` is
        # the domain's. They are spelled apart on purpose — see `tenant.py` and
        # its operator warnings for the same seam.
        no_leido=list(summary.unread),
    )
    # The MODEL and not a `Response`, although the DJI branch returns one. FastAPI
    # serialises this through `response_model` exactly as it did before the route
    # had a second exit, so the CSV's 200 is byte for byte what it was — which is
    # what `test_flight_log_import.py` calls this function directly to prove. The
    # 202 is a `JSONResponse` because a status code is the one thing
    # `response_model` cannot carry, and a returned `Response` passes through
    # untouched.
    return proposal


# --- The prefill: what the record already knows (issue #254) ------------------
#
# The owner's finding, 2026-09-09 on stg: after reading a real record the form
# still asked for the date, the two clock times and the place — four fields the
# file had just measured or implies. Only the duration arrived filled in, and the
# reason is a seam rather than an oversight: the CSV proposal is built by
# `_propose_from_a_csv` (which derives `flown_on` and the times off `started_at`)
# while the DJI proposal is the WORKER's `asdict(summary)`, which carries
# `started_at`/`ended_at` and never the three derived fields. Two shapes, one
# screen, and the screen read the shape that did not have them.
#
# So the derivation moves HERE, to the one place both halves pass through on
# their way out, and it gains the two the neither of them had: the local zone and
# the place.
#
# **Nothing below is stored.** It is resolved on every read, exactly as the
# battery match above is, and for the same reason: «which of my locations is this»
# is a question about the studio's own data right now, and a stored answer would
# go stale the day somebody saves the location they have been flying from all
# month.

#: How near a saved Location has to be to the take-off point before it is
#: proposed as the place. Five hundred metres, and the number comes off what a
#: Location IS: a point somebody saved to describe where they shoot, not a
#: cadastral parcel. Measured against the owner's own book — the take-off points
#: of one field over a season spread by a couple of hundred metres, because a
#: pilot parks where there is room — so a tighter radius would fail to recognise
#: the same field twice, and a looser one would start naming the next village.
PLACE_RADIUS_M = 500

#: IGN's reverse geocoder. It answers the municipality (and the province) for a
#: point in Spain, which is what a «lugar de operación» wants — a street portal
#: would be a false precision for a field, and the API returns the NEAREST
#: addressable feature rather than the one you are standing on.
#:
#: **CC BY 4.0 (`scne.es`)**, and that was READ rather than recited from the PNOA
#: orthophoto beside it — this repository's own rule about licences, and here it
#: mattered: `cartociudad.es/web/portal/aviso-legal` says only «se prohíbe la
#: reproducción … sin citar su origen», which is a weaker and different claim.
#: What carries CC BY 4.0 is the CNIG's own licence
#: (`ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf`, read 2026-09-09):
#: Orden FOM/2807/2015 art. 4 puts the IGN's **productos Y SERVICIOS** de datos
#: geográficos under it, with «CC-BY 4.0 scne.es» spelled out as the abbreviated
#: attribution. So the credit shown beside the field is a licence condition and
#: not decoration.
#:
#: The ANSWER was measured too, 2026-09-09, over six points of the owner's own
#: province, urban and rural: it names `muni` for all six, and answers an empty
#: body when it is asked too fast — which is why the failure path below is «no
#: place» and never an error on the import.
CARTOCIUDAD_URL = "https://www.cartociudad.es/geocoder/api/geocoder/reverseGeocode"

#: Four seconds. The reverse geocode is a courtesy on a screen somebody is
#: watching, so a slow third party must cost the import nothing: the timeout
#: fires, the place is left empty and the field is typed by hand — which is what
#: it was before this existed.
_GEOCODE_TIMEOUT_S = 4.0

#: Points already asked about, rounded to ~11 m. A reload of `?job=<id>` re-reads
#: the same job and would otherwise ask IGN again for a point that cannot have
#: moved. Bounded so a long-lived process cannot grow it without limit; when it
#: is full it is emptied rather than evicted one by one, which is the cheap
#: behaviour and the correct one for a cache whose miss costs one HTTP call.
_GEOCODE_CACHE: dict[tuple[float, float], str | None] = {}
_GEOCODE_CACHE_MAX = 512

#: Spain's two civil times live in ONE table since issue #279 —
#: `aerset_domain.solar.SPAIN_ZONES` — because the light of a shoot day needs
#: the same answer, and two copies of a border are two borders. A take-off point
#: outside it leaves the times exactly as the record wrote them, with
#: `times_are_utc` still true, which is the warning the screen has always shown.


def take_off_point(polyline: str | None) -> tuple[float, float] | None:
    """The first LOCATED vertex of the track, or nothing.

    The same derivation `_aplica_log` writes onto `flights.home_lat`, and it is
    the same on purpose: the place proposed for the form has to be the place the
    replay draws the house on, or the two screens describe different flights.

    A fix at exactly (0, 0) is not a position, it is the samples before the GPS
    locked — taken as good it puts the take-off point in the Gulf of Guinea.
    """
    for lat, lon in decode_polyline(polyline) if polyline else ():
        if lat or lon:
            return lat, lon
    return None


def local_zone_of(point: tuple[float, float] | None) -> str | None:
    """Which IANA zone a take-off point is in, when we can say so.

    `None` is the honest answer everywhere else, and it is not a fallback to UTC:
    it means the times stay as the file wrote them and the screen keeps saying
    they are UTC. The product is sold in Spain and its two zones are the two it
    can defend; a longitude divided by fifteen is an hour nobody measured.
    """
    if point is None:
        return None
    return spain_zone_of(*point)


async def nearest_location(
    session: DbSession, tenant_id: str, point: tuple[float, float]
) -> str | None:
    """The studio's own Location nearest the take-off point, within the radius.

    Read whole and measured in Python rather than sorted in SQL, and the reason is
    the shape of the data: a studio's saved locations are tens of rows, PostGIS is
    not installed, and the alternative is arithmetic on `float8` columns inside an
    `ORDER BY` that no index would serve anyway. `haversine_m` is the same
    function the tracks are measured with, so «500 m» means here what it means on
    the replay.
    """
    rows = await session.execute(
        select(Location.name, Location.lat, Location.lon).where(
            Location.tenant_id == tenant_id,
            Location.lat.is_not(None),
            Location.lon.is_not(None),
        )
    )
    lat, lon = point
    near = [
        (haversine_m(lat, lon, row.lat, row.lon), row.name) for row in rows if row.lat or row.lon
    ]
    if not near:
        return None
    distance, name = min(near, key=lambda pair: pair[0])
    return name if distance <= PLACE_RADIUS_M else None


async def reverse_geocode(
    point: tuple[float, float], *, client: httpx2.AsyncClient | None = None
) -> str | None:
    """«Municipio (Provincia)» for a point in Spain, from IGN's CartoCiudad.

    The MUNICIPALITY and not the address the service also returns: what comes
    back is the nearest addressable feature, so for a field it is a street in the
    next village — a name that looks precise and describes somewhere the aircraft
    never was. A municipality is true at the scale a logbook needs.

    It never raises. A 204 (measured: the service answers one when it is asked
    too fast), a timeout, a shape we do not recognise and a network that is not
    there are all «no place», and the field is typed by hand as it always was. An
    import must not fail because a courtesy did.

    `client` is injectable so the tests can double the transport: this function is
    the only place in the import that touches the network, and a test suite that
    reached IGN would be a suite that fails when somebody else's service is down.
    """
    key = (round(point[0], 4), round(point[1], 4))
    if key in _GEOCODE_CACHE:
        return _GEOCODE_CACHE[key]
    params = {"lat": f"{point[0]:.6f}", "lon": f"{point[1]:.6f}", "outputformat": "json"}
    try:
        if client is None:
            async with httpx2.AsyncClient(timeout=_GEOCODE_TIMEOUT_S) as own:
                res = await own.get(CARTOCIUDAD_URL, params=params)
        else:
            res = await client.get(CARTOCIUDAD_URL, params=params)
        answer = res.json() if res.status_code == 200 and res.content else {}
    except httpx2.HTTPError, ValueError:
        # Said at INFO and not at ERROR: a third party that did not answer is not
        # a fault of this product, and a page of ERROR lines about a courtesy is
        # how the lines that matter stop being read.
        log.info("cartociudad_sin_respuesta")
        answer = {}
    place = _place_from_cartociudad(answer if isinstance(answer, dict) else {})
    if len(_GEOCODE_CACHE) >= _GEOCODE_CACHE_MAX:
        _GEOCODE_CACHE.clear()
    _GEOCODE_CACHE[key] = place
    return place


def _place_from_cartociudad(answer: dict) -> str | None:
    """The municipality, with its province when the two differ.

    `poblacion` is the fallback and not the first choice: it is the settlement of
    the nearest portal, which for a point between two villages is whichever one
    the road was numbered from. `muni` is a boundary.
    """
    muni = (answer.get("muni") or answer.get("poblacion") or "").strip()
    province = (answer.get("province") or "").strip()
    if not muni:
        return None
    return f"{muni} ({province})" if province and province != muni else muni


class Prefill(BaseModel):
    """What the record implies, ready to be written onto a proposal.

    A shape and not five return values, because both halves of the importer fill
    the same five fields and a positional tuple is how one of them ends up
    swapping two of them.
    """

    flown_on: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    times_zone: str | None = None
    place: str | None = None
    place_source: Literal["location", "cartociudad"] | None = None


async def build_prefill(
    session: DbSession,
    tenant_id: str,
    *,
    started: datetime | None,
    ended: datetime | None,
    polyline: str | None,
    client: httpx2.AsyncClient | None = None,
) -> Prefill:
    """The date, the two clock times and the place, from what the record measured.

    ## The times are converted, and only where that can be defended

    A DJI record stamps UTC (its `Custom` frames carry a Unix timestamp) and so
    does half of what the two CSVs export. Printing «15:48» for a flight somebody
    remembers at 17:48 is a form that has to be corrected in two places before it
    can be saved, so the stamp is moved to the zone of the TAKE-OFF POINT — the
    only zone the file gives any evidence for. Outside Spain's two zones nothing
    is converted and `times_zone` stays empty, which is the state the screen
    already warns about instead of a guess it cannot check.

    ## The place is a PROPOSAL and says where it came from

    The studio's own Location first, because a name somebody chose beats a name a
    service composed, and the reverse geocode only when no location is near. Both
    arrive as an editable field with `place_source` beside it, so the screen can
    say «leído del registro» for one and credit IGN for the other — which for
    CartoCiudad is a licence condition (CC BY 4.0, `scne.es`).
    """
    zone = None
    point = take_off_point(polyline)
    zone_name = local_zone_of(point)
    if zone_name:
        zone = ZoneInfo(zone_name)
    local_started = started.astimezone(zone) if started and zone else started
    local_ended = ended.astimezone(zone) if ended and zone else ended

    place: str | None = None
    source: Literal["location", "cartociudad"] | None = None
    if point is not None:
        place = await nearest_location(session, tenant_id, point)
        if place:
            source = "location"
        else:
            place = await reverse_geocode(point, client=client)
            source = "cartociudad" if place else None

    return Prefill(
        flown_on=local_started.date() if local_started else None,
        start_time=(
            local_started.time().replace(second=0, microsecond=0) if local_started else None
        ),
        end_time=local_ended.time().replace(second=0, microsecond=0) if local_ended else None,
        times_zone=zone_name,
        place=place,
        place_source=source,
    )


def _moment(value: object) -> datetime | None:
    """An ISO stamp off the worker's proposal, or nothing.

    The worker writes `started_at` and `ended_at` as strings
    (`jobs/dji_import.py::_as_json`), so what arrives here is JSON and not a
    `datetime`. A value that does not parse is treated as absent rather than
    raised on: a status route that 500s because of a malformed stamp hides the
    proposal that is otherwise perfectly readable.
    """
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def complete_the_dji_proposal(
    session: DbSession, tenant_id: str, proposal: dict, *, filename: str | None = None
) -> dict:
    """The worker's summary, finished into the shape the screen reads.

    The worker stores `asdict(summary)`: `started_at`, `ended_at`, `unread` and
    the measurements. The screen reads `FlightImportOut`'s vocabulary —
    `source_name`, `flown_on`, the two clock times, `no_leido` — which is what
    the CSV half has always answered. Both are true and neither is wrong; what was
    missing was the translation, and doing it here means one shape reaches the
    screen and one function decides what «the record already knows» means.

    A copy is returned and the row is not touched: the proposal is what the worker
    MEASURED, and `confirm_flight_import` writes `_DJI_FLIGHT_COLUMNS` out of it.
    Writing derived fields back onto it would put a zone conversion into the
    column a serial number is read from.
    """
    filled = dict(proposal)
    prefill = await build_prefill(
        session,
        tenant_id,
        started=_moment(proposal.get("started_at")),
        ended=_moment(proposal.get("ended_at")),
        polyline=proposal.get("polyline"),
    )
    filled.update(prefill.model_dump(mode="json"))
    filled.setdefault(
        "source_name", LOG_SOURCE_NAME.get(proposal.get("source", DJI), DJI_SOURCE_NAME)
    )
    filled.setdefault("filename", filename)
    # `no_leido` is the WIRE key and `unread` is the domain's, spelled apart on
    # purpose — the same seam `_propose_from_a_csv` writes down one screen up.
    filled.setdefault("no_leido", list(proposal.get("unread") or ()))
    # The AIRCRAFT, matched by serial, and it was simply not there (#254). The
    # screen has read `proposal.equipment_id` since wave 56 and the DJI half
    # never wrote it — only the battery got its lookup (0108) — so the selector
    # opened on the first drone and the row never said «encontrada por su número
    # de serie». Resolved on every READ like the battery's and for the same
    # reason: «is this airframe in the inventory?» is a question about the
    # studio's kit right now, and a stored answer would go stale the day
    # somebody registers it.
    filled["equipment_id"] = await aircraft_in_inventory(
        session, tenant_id, proposal.get("aircraft_sn")
    )
    return filled


#: How many files one request may carry. **A frontier and not a quota**, the same
#: class as the 20 MB and the 200.000 samples: nothing is counted, nothing
#: accumulates and nothing resets on the 1st, and it is identical on all four
#: plans — the flight log is free on every one of them (`entitlements.py`).
#:
#: Twenty, and the number comes off the worker rather than off a preference: one
#: pass reads `djilog.MAX_IMPORTS_PER_RUN` (8) records two at a time and loops
#: while it keeps finding work, so twenty files are three passes of one wake-up. It
#: also bounds what one request can put in the bucket at once — twenty times 20 MB
#: — which is the number that decides whether a refusal is cheap.
MAX_FILES_PER_REQUEST = 20

#: How many records the API answers about in ONE question, and it is the same
#: number for both questions a mass import asks — «how are these reads going»
#: (`flight_import_batch_status`) and «have you seen these files before»
#: (`flight_imports_already_known`).
#:
#: Sixty, and not the twenty of `MAX_FILES_PER_REQUEST`, because the two costs are
#: not comparable: uploading twenty files parks four hundred megabytes in a bucket
#: and writes twenty rows, while asking about sixty is ONE indexed read that
#: writes nothing. What bounds this is the length of a URL and of an `IN` list,
#: not the work behind it.
#:
#: It is deliberately above the thirty-five records the owner's card actually
#: holds: the number this product was measured against has to fit in one
#: question, or a screen pays a second round trip to save nothing.
MAX_JOBS_PER_QUESTION = 60

#: Failures that are NOT about the file. A record that fell over one of these
#: will read perfectly tomorrow, so remembering it as rejected would make the
#: screen refuse a good record for ever — and it is the difference between «this
#: file cannot be read» and «this could not be read just now».
#:
#: `dji.unavailable` is DJI withdrawing the key, which issue #242's F0 made a
#: design constraint rather than an incident; the other two are OURS — the bucket
#: and our own parse of the reader's output — and the screen already offers a
#: retry for both (`FlightLogImporter::failureOf`). Everything else in the `dji.`
#: family is a verdict about the BYTES: a version we do not read, too many
#: samples, coordinates outside the planet.
RETRYABLE_IMPORT_FAILURES = frozenset(
    {"dji.unavailable", "dji.storage_unavailable", "dji.unreadable_output"}
)


class FlightImportBatchItem(BaseModel):
    """What became of ONE file of a batch. Three shapes and the `kind` says which.

    A batch answers **200 with a verdict per file** and never a single status for
    all of them, and that is the whole design of this route: nine good records and
    one corrupt CSV must not come back as one refusal, because then the pilot
    re-uploads all ten and pays DJI nine times for what already worked. Partial
    success is the normal case here, so it is a shape and not an error path.

    The `filename` is what the caller sent, echoed so a screen can line the
    verdicts up against the files somebody dropped — the order of `results` is the
    order of the request, and that is a contract this model relies on.
    """

    filename: str | None = None
    #: `queued` — a DJI record, parked and with a job id (the batch equivalent of
    #: the single route's 202). `proposal` — a Litchi or Airdata CSV, read here and
    #: answered with the same body the single route gives. `refused` — this ONE
    #: file was refused, with its key and its sentence, and the others were not.
    kind: Literal["queued", "proposal", "refused"]
    job: FlightImportJobOut | None = None
    proposal: FlightImportOut | None = None
    #: The refusal's stable key and its sentence in the READER's language, exactly
    #: as the single route would have answered for this file on its own.
    error_code: str | None = None
    error_message: str | None = None


class FlightImportBatchOut(BaseModel):
    """The batch's answer: one verdict per file, plus the three counts.

    The counts are DERIVED and travel anyway, because the alternative is every
    screen deriving them and one of them getting it wrong — and what a person
    reads first after dropping twenty files is «how many went in».
    """

    results: list[FlightImportBatchItem]
    queued: int
    proposals: int
    refused: int


@router.post("/flights/import/batch", response_model=FlightImportBatchOut)
async def import_flight_logs(
    request: Request,
    session: DbSession,
    principal: CurrentPrincipal,
    files: Annotated[list[UploadFile], File()],
) -> FlightImportBatchOut:
    """Read SEVERAL flight records in one request. **It creates no `flights` row.**

    A pilot comes back from a shoot with eleven files on a card, and until now the
    only way in was eleven requests — each one waiting on the last, because the
    screen had nowhere to put a second answer.

    ## Why a route of its own and not a repeated field on `POST /flights/import`

    That route has two exits with two status codes (**200** with a proposal for a
    CSV, **202** with a job id for a DJI record), and a status code cannot be
    per-file. Teaching it a `files` list would mean either inventing a third body
    shape for the multi-file case — i.e. this model, reached through a route whose
    contract says something else — or making `file` optional, which would let a
    request with neither field through to be refused three floors down. So the
    single route is **untouched, byte for byte**, and this one is the batch's
    address. `test_flight_log_import.py` calls the single one directly to prove it.

    ## One bad file does not sink the good ones

    Every refusal that the single route raises is caught HERE, per file, and
    becomes one `refused` item with its key and its sentence. What that buys is
    the thing the whole route exists for: the nine records that were fine are
    already queued and will not be re-uploaded, so DJI is not asked twice for
    them. What it costs is that a 200 no longer means «everything worked», which
    is why the three counts ride in the body.

    **What is NOT caught is anything that is not a refusal.** A database that is
    down or a bucket that refuses is not a verdict about a file, and swallowing it
    into an item would report an outage of ours as a problem with somebody's
    record. It rises, the request fails, and nothing is half-written — every job
    row of this batch shares the request's transaction.

    ## The three guards are the single route's, and one is new

    The `Content-Length` floor, the bounded read and the parse are exactly the
    same (`_read_within_the_cap`, `_propose_from_a_csv`), so a file gets the same
    answer whichever address it arrived at. What this route adds is a cap on HOW
    MANY (`MAX_FILES_PER_REQUEST`), checked before a single byte is read: without
    it one request could park four hundred megabytes in the bucket and write four
    hundred rows before anything looked at the first file.

    ## Nothing is asked before the files

    This route used to carry one `consent` field covering the DJI records of the
    request. The owner retired it on 2026-09-09 (ADR-026's amendment 3): you
    upload and we read. The notice about what the reading does is in
    `/legal/privacidad`, and a batch of ten DJI records is now ten queued jobs.
    """
    too_big = refusal("flight_log.too_big", principal.locale, limit=MAX_BYTES // (1024 * 1024))

    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > (MAX_BYTES + 8192) * len(files):
        # The same +8 KB per file as the single route: a multipart carries its
        # boundaries and its headers on top of each file.
        raise InvalidFlightLogUpload(too_big, code="flight_log.too_big")

    if not files or len(files) > MAX_FILES_PER_REQUEST:
        # `InvalidFlightLogUpload` and not `InvalidDjiImport`, because the family
        # names the FRONTIER and not the module: this refuses an UPLOAD, and it
        # refuses it for a Litchi CSV exactly the same way it refuses it for a DJI
        # record. `test_error_codes.py` crosses the class against the prefix, so
        # getting that wrong is red rather than merely misleading.
        raise InvalidFlightLogUpload(
            refusal("flight_log.too_many_files", principal.locale, max=MAX_FILES_PER_REQUEST),
            code="flight_log.too_many_files",
        )

    results: list[FlightImportBatchItem] = []
    for file in files:
        try:
            data = await _read_within_the_cap(file, too_big)
            if looks_like_a_dji_record(data):
                queued = await _queue_a_dji_record(session, principal, data, filename=file.filename)
                results.append(
                    FlightImportBatchItem(
                        filename=file.filename,
                        kind="queued",
                        # The same object the single route answers its 202 with. It
                        # goes through `_queue_a_dji_record` and not through a second
                        # INSERT written here, because that is where the bucket, the
                        # five columns and the doorbell live — a batch that wrote its
                        # own row would be a second writer of the one table this role
                        # may barely touch.
                        job=queued,
                    )
                )
            else:
                results.append(
                    FlightImportBatchItem(
                        filename=file.filename,
                        kind="proposal",
                        proposal=_propose_from_a_csv(data, file.filename, principal.locale),
                    )
                )
        except Coded as refused:
            # A keyed refusal: this file, and only this file. The sentence is
            # already composed in the reader's language by whoever raised it.
            results.append(
                FlightImportBatchItem(
                    filename=file.filename,
                    kind="refused",
                    error_code=refused.code,
                    error_message=str(refused),
                )
            )
        except ValidationFailed as refused:
            # The CSV parser's refusal. It travels as a re-thrown SENTENCE with no
            # key — `_propose_from_a_csv` does `ValidationFailed(str(e))`, which is
            # the shape `test_error_codes.py` recognises as a forwarded refusal —
            # and that sentence is already composed in the reader's language by
            # `parse_flight_log`.
            #
            # **`flight_log.unreadable` is deliberately NOT in the catalogue**, and
            # that is why it is assigned here and never `raise`d: it exists so a
            # screen has something stable to branch on across twelve different
            # parser refusals, and giving it copy would put a second, vaguer
            # sentence next to the precise one this item already carries. The
            # sweeps see neither a raise site nor an orphan entry, which is the
            # correct answer for a key that is a discriminator and not a message.
            results.append(
                FlightImportBatchItem(
                    filename=file.filename,
                    kind="refused",
                    error_code="flight_log.unreadable",
                    error_message=str(refused),
                )
            )

    out = FlightImportBatchOut(
        results=results,
        queued=sum(1 for r in results if r.kind == "queued"),
        proposals=sum(1 for r in results if r.kind == "proposal"),
        refused=sum(1 for r in results if r.kind == "refused"),
    )
    log.info(
        "dji_import_lote",
        tenant=principal.tenant_id,
        files=len(files),
        queued=out.queued,
        proposals=out.proposals,
        refused=out.refused,
    )
    return out


#: Everything the two job routes read, in one place so the two of them cannot
#: come to disagree about what a job is. `tenant_id` rides in the `WHERE` beside
#: the id although RLS already forbids the crossing — the house rule: application
#: code filters, RLS is the backstop and not the excuse.
#:
#: The heavy columns — `telemetry`, `pilot_telemetry`, `events`, `photos` — are
#: deliberately NOT here. A status poll runs every couple of seconds while
#: somebody watches a spinner, and pulling 38 KB of blob out of TOAST to answer
#: «still running» would be the whole replay travelling on every one of them.
#: `confirm_flight_import` reads them where they are needed, in SQL, without them
#: ever reaching this process.
_JOB_COLUMNS = (
    "id, status, proposal, error_code, original_filename, user_id, flight_id, duplicate_of"
)


async def _job_or_404(session: DbSession, tenant_id: str, job_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    f"SELECT {_JOB_COLUMNS} FROM flight_import_jobs WHERE id = :id AND tenant_id = :t"
                ),
                {"id": job_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        # A 404 and never a 403: for whoever is asking, another studio's job does
        # not exist. Same answer `get_tenant_owned_or_404` gives for every other
        # row of this product, and the reason is the same — a 403 confirms the id
        # is real.
        raise NotFoundError("FlightImportJob", job_id)
    return row


def _job_out(row) -> FlightImportJobOut:
    return FlightImportJobOut(
        job_id=row["id"],
        status=row["status"],
        proposal=row["proposal"],
        error_code=row["error_code"],
        flight_id=row["flight_id"],
        duplicate_of=row["duplicate_of"],
    )


async def battery_in_inventory(
    session: DbSession, tenant_id: str, serial: str | None
) -> uuid.UUID | None:
    """The battery of this studio whose serial the record read, if it is registered.

    `category = BATTERY` **and** the serial, and the category is not decoration: a
    serial is only unique among a manufacturer's batteries, and an aircraft and a
    pack could perfectly well carry the same string. Without the category a record
    could link a flight's battery to a camera, and nothing downstream would notice
    — `routes/battery_health.py` would then serve a camera's «health».

    `serial IS NOT NULL AND serial <> ''`, and the empty string is the one worth
    writing out: the inventory form stores what somebody typed, so a row saved with
    the serial field blank can hold `''`, and `'' = ''` would match every record
    that carried no battery serial to the first such row. Refusing an empty match
    here is cheaper than a `CHECK` that would have to be argued with a form.

    `LIMIT 1` with an ORDER, and not a bare one: two rows of the same studio can
    carry the same serial (nothing forbids it, and duplicated kit does get
    registered twice), and a lookup that answered whichever row PostgreSQL felt
    like would move a flight's battery between two identical packs from read to
    read. Oldest first is arbitrary and STABLE, which is the property that matters.
    """
    if not serial or not serial.strip():
        return None
    return await session.scalar(
        select(Equipment.id)
        .where(
            Equipment.tenant_id == tenant_id,
            Equipment.category == EquipmentCategory.BATTERY,
            Equipment.serial == serial.strip(),
        )
        .order_by(Equipment.created_at, Equipment.id)
        .limit(1)
    )


async def aircraft_in_inventory(
    session: DbSession, tenant_id: str, serial: str | None
) -> uuid.UUID | None:
    """The drone of this studio whose serial the record read, if it is registered.

    The mirror of `battery_in_inventory` above, and the same three decisions for
    the same reasons: the CATEGORY is part of the question (a serial is only
    unique among one maker's aircraft, and a drone and a pack could carry the
    same string), the empty serial is refused (a row saved with the field blank
    holds `''`, and `'' = ''` matches every record that carried none), and the
    `LIMIT 1` has an ORDER because duplicated kit does get registered twice.

    The one thing it does NOT share is the shape of the answer: the battery is
    published on the job (`battery_id` + `battery_in_inventory`) and this rides
    inside the PROPOSAL, under the key the screen has always read for it
    (`equipment_id`, `FlightImportOut`'s vocabulary).

    Both drone categories, because a record does not say which of the two it is
    and the inventory form does — an FPV rig and a stabilised one are the same
    question here.
    """
    if not serial or not serial.strip():
        return None
    return await session.scalar(
        select(Equipment.id)
        .where(
            Equipment.tenant_id == tenant_id,
            Equipment.category.in_((EquipmentCategory.DRONE_FPV, EquipmentCategory.DRONE_STAB)),
            Equipment.serial == serial.strip(),
        )
        .order_by(Equipment.created_at, Equipment.id)
        .limit(1)
    )


async def _finished_job_out(
    session: DbSession, principal: CurrentPrincipal, row
) -> FlightImportJobOut:
    """One job row, finished into what a screen reads. **The only place that does it.**

    This lived inside `flight_import_status` until the grouped poll arrived, and
    pulling it out is what stops the two routes from coming to disagree about what
    a job SAYS — the drift this repository has already paid for once, with a read
    model that gated two fields differently from the list beside it.

    The three enrichments are conditional, which is what makes a grouped poll of
    thirty-five rows cheap: a `queued` or `running` job — almost every row of
    almost every tick — reads nothing extra at all.
    """
    out = _job_out(row)
    # The worker's summary, finished into the shape the screen reads (#254): the
    # date, the two clock times in the zone of the take-off point, and the place.
    # Only on `done` — a queued job has no proposal, and a failed one's holds the
    # placeholders read three lines down and nothing worth prefilling.
    if out.status == JOB_DONE and isinstance(out.proposal, dict):
        out.proposal = await complete_the_dji_proposal(
            session,
            principal.tenant_id,
            out.proposal,
            filename=row["original_filename"],
        )
    if out.error_code:
        params = (row["proposal"] or {}).get("error_params") or {}
        out.error_message = refusal(out.error_code, principal.locale, **params)
    # The inventory match (0108). Resolved here and never stored — see the two
    # fields on `FlightImportJobOut`. It costs one indexed lookup and it is what
    # lets the confirm form arrive with the pack already picked.
    serial = (row["proposal"] or {}).get("battery_sn")
    out.battery_id = await battery_in_inventory(session, principal.tenant_id, serial)
    out.battery_in_inventory = out.battery_id is not None
    return out


class FlightImportBatchStatusOut(BaseModel):
    """How SEVERAL reads are going, in one answer.

    A list and not a mapping keyed by id, for the reason every other list in this
    API is a list: a JSON object keyed by a uuid is a shape no `response_model`
    can describe, so it would travel as `dict` and neither side would be checked.

    **A job that is not found is simply absent**, and that is a decision rather
    than an omission: this is a POLL, asked once a second while somebody watches a
    progress bar, and one id that names nothing — another studio's, a stale one
    out of an address bar — must not turn the other thirty-four into an error. The
    caller already knows which ids it asked about, so an absence is answerable
    where a 404 for the whole request is not.
    """

    jobs: list[FlightImportJobOut]


@router.get("/flights/import", response_model=FlightImportBatchStatusOut)
async def flight_import_batch_status(
    session: DbSession,
    principal: CurrentPrincipal,
    jobs: Annotated[list[uuid.UUID] | None, Query()] = None,
) -> FlightImportBatchStatusOut:
    """How THIRTY-FIVE reads are going, in ONE request.

    ## The measurement this route exists for

    The importer polls every reading row once a second. With one address per job
    that is one request per row per second: a card of thirty-five records was
    **thirty-five GETs a second**, every one of them opening a session, setting the
    RLS context and reading one row — for the whole of a read that can take a
    minute. The screen was asking two thousand times what it could ask sixty times.

    So the shape moves and nothing else does: the same rows, the same finishing
    (`_finished_job_out`), the same sentences in the same language. What changes is
    that a tick is one round trip and one session.

    ## Why the ids are a REPEATED parameter and not one comma-separated string

    `?jobs=<uuid>&jobs=<uuid>` is a list FastAPI parses and VALIDATES: a garbled id
    is a 422 naming the parameter, before this function runs. Splitting a string on
    commas would put that parse here, where the only honest answer to «that is not
    a uuid» is a refusal this route would have to invent and translate.

    ## It is `GET /flights/import` and the single job is `GET /flights/import/{id}`

    Two segments and three. They cannot shadow each other — different lengths, and
    the batch's own POST is a different method — and `test_route_precedence.py`
    holds that, because the twelve-day outage this product paid for was a route
    shadowing another and nothing saying so.
    """
    asked = list(jobs or [])
    if not asked:
        # An empty question is answered and not refused: a screen whose last row
        # just settled has nothing to ask about, and making that a 422 would turn
        # the end of a good import into a red line in somebody's console.
        return FlightImportBatchStatusOut(jobs=[])
    if len(asked) > MAX_JOBS_PER_QUESTION:
        raise InvalidFlightLogUpload(
            refusal("flight_log.too_many_jobs", principal.locale, max=MAX_JOBS_PER_QUESTION),
            code="flight_log.too_many_jobs",
        )
    rows = (
        (
            await session.execute(
                text(
                    f"SELECT {_JOB_COLUMNS} FROM flight_import_jobs "
                    "WHERE id = ANY(:ids) AND tenant_id = :t"
                ),
                {"ids": asked, "t": principal.tenant_id},
            )
        )
        .mappings()
        .all()
    )
    return FlightImportBatchStatusOut(
        jobs=[await _finished_job_out(session, principal, row) for row in rows]
    )


class FlightImportKnownIn(BaseModel):
    """The digests of the files somebody is ABOUT to upload.

    Hexadecimal and lower case, checked by the pattern rather than by this route:
    a `sha256` is what `flight_import_jobs.log_sha256` holds
    (`hashlib.sha256(data).hexdigest()`), and anything else is a caller that has
    not computed one. The 422 names the field, which is the right answer for a
    shape the browser controls entirely.

    **The bytes never travel.** That is the whole point of asking by digest: the
    question «have you seen this file» is answered without the file, which is what
    saves a pilot the upload — and it is the same property migration 0105's header
    argues for storing the digest at all instead of the record.
    """

    hashes: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]]


class FlightImportKnownItem(BaseModel):
    """What this studio already knows about ONE digest."""

    #: The digest the caller asked about, echoed. The caller matches on THIS and
    #: not on the position, because the answer carries only what was found.
    sha256: str
    job_id: uuid.UUID
    status: Literal["queued", "running", "done", "failed", "confirmed", "duplicate"]
    #: **The file was refused for what it CONTAINS, and uploading it again will be
    #: refused the same way.** Derived here, from `RETRYABLE_IMPORT_FAILURES`, so
    #: that «which failures are the file's fault» is answered in one place instead
    #: of once per screen. A `failed` job whose code is retryable is published with
    #: this `false`: the screen may say so, and it must still send the file.
    blocked: bool
    error_code: str | None = None
    #: That key, worded in the READER's language, exactly as the status route
    #: words it. A screen that showed a code to a pilot would be showing our
    #: vocabulary instead of theirs.
    error_message: str | None = None
    #: The flight this record already became, when it became one. It is what turns
    #: «you already imported this» into a link instead of a dead end.
    flight_id: uuid.UUID | None = None
    #: The name the file had the first time. Shown when it differs from the one
    #: being dropped now, which is the ordinary case: a card copied twice.
    original_filename: str | None = None


class FlightImportKnownOut(BaseModel):
    """The digests this studio has seen, and nothing about the ones it has not.

    Absence is the answer for an unknown file, so a caller that dropped
    thirty-five records and gets two items back knows exactly which two.
    """

    known: list[FlightImportKnownItem]


#: How a job ranks when ONE record has been imported more than once. Lowest wins.
#:
#: A digest can name several rows — that is what a duplicate IS — and answering
#: «whichever PostgreSQL returned first» would make the same card say two
#: different things on two drops. The order is by what it tells the person who is
#: about to upload: a record that became a flight is a duplicate whatever else
#: happened to it, a read still running is worth JOINING rather than repeating,
#: and a failure ranks last precisely so one bad attempt cannot blacklist a file
#: that has also succeeded.
_KNOWN_RANK = (
    "CASE status WHEN 'confirmed' THEN 1 WHEN 'done' THEN 2 WHEN 'running' THEN 3 "
    "WHEN 'queued' THEN 4 WHEN 'duplicate' THEN 5 ELSE 6 END"
)


@router.post("/flights/import/known", response_model=FlightImportKnownOut)
async def flight_imports_already_known(
    body: FlightImportKnownIn, session: DbSession, principal: CurrentPrincipal
) -> FlightImportKnownOut:
    """Which of these files has this studio already sent us? **Asked before the upload.**

    ## What it is for, and what it is not

    A pilot drops a card in for the second time — because the first drop was
    interrupted, because half of it is new, because a card is copied before it is
    wiped. Today every one of those files travels again: twenty megabytes each,
    parked in a bucket, a row written, the worker woken, DJI asked for a keychain,
    and the answer is `duplicate`. The work was done and paid for to learn
    something the digest already knew.

    So the screen hashes each file in the browser (`crypto.subtle`) and asks here
    first. What comes back is a fact about **this studio's own jobs** and never a
    global registry: a record two different studios flew — the same card handed to
    two operators — is unknown to each of them, which is the only answer isolation
    permits and also the correct one.

    ## The «blacklist» is the jobs, and no new table

    Issue #248 asks for a list of files already rejected. There is one:
    `flight_import_jobs` keeps the digest of every record that ever arrived, its
    status and, when it failed, the key that says why. A table beside it would be a
    second truth about the same fact, and the first thing the two would disagree
    about is a record whose job was deleted with the account.

    What this route ADDS to that row is one derived field, `blocked`, and it is
    where the distinction the issue draws lives: a file refused for what it
    contains stays refused, while `dji.unavailable` is somebody else being down —
    the screen offers «subir de todas formas» over the first and simply sends the
    second.

    ## RLS is the backstop and the `WHERE` is the rule

    `tenant_id` rides in the statement although the policy already forbids the
    crossing. The house rule, and here it is load-bearing in a way it usually is
    not: this route answers a question about EXISTENCE, so a leak would not be a
    row on a screen, it would be «yes, somebody has this file» — which is exactly
    what an isolation failure looks like when nobody is looking at a table.
    """
    asked = list(dict.fromkeys(body.hashes))
    if not asked:
        return FlightImportKnownOut(known=[])
    if len(asked) > MAX_JOBS_PER_QUESTION:
        raise InvalidFlightLogUpload(
            refusal("flight_log.too_many_hashes", principal.locale, max=MAX_JOBS_PER_QUESTION),
            code="flight_log.too_many_hashes",
        )
    rows = (
        (
            await session.execute(
                text(
                    "SELECT DISTINCT ON (log_sha256) "
                    "  log_sha256, id, status, error_code, proposal, flight_id, original_filename "
                    "FROM flight_import_jobs "
                    "WHERE tenant_id = :t AND log_sha256 = ANY(:hashes) "
                    f"ORDER BY log_sha256, {_KNOWN_RANK}, created_at DESC"
                ),
                {"t": principal.tenant_id, "hashes": asked},
            )
        )
        .mappings()
        .all()
    )
    known: list[FlightImportKnownItem] = []
    for row in rows:
        code = row["error_code"]
        blocked = row["status"] == JOB_FAILED and code not in RETRYABLE_IMPORT_FAILURES
        message = None
        if code:
            params = (row["proposal"] or {}).get("error_params") or {}
            message = refusal(code, principal.locale, **params)
        known.append(
            FlightImportKnownItem(
                sha256=row["log_sha256"],
                job_id=row["id"],
                status=row["status"],
                blocked=blocked,
                error_code=code,
                error_message=message,
                flight_id=row["flight_id"],
                original_filename=row["original_filename"],
            )
        )
    log.info(
        "dji_import_conocidos",
        tenant=principal.tenant_id,
        asked=len(asked),
        known=len(known),
        blocked=sum(1 for item in known if item.blocked),
    )
    return FlightImportKnownOut(known=known)


@router.get("/flights/import/{job_id}", response_model=FlightImportJobOut)
async def flight_import_status(
    job_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> FlightImportJobOut:
    """How the reading of one record is going, **in the reader's language**.

    ## A failure is a 200 that SAYS SO, and never a 500

    Every way this can go wrong is somebody else's or ours and none of them is a
    broken request: DJI can revoke the credential «in DJI's sole discretion at any
    time» (issue #242's reading of their agreement), a record can be of a version
    we do not read yet, and our own parse can fail. All three are a job in
    `failed` with a key on it, and this route answers 200 with that key and its
    sentence. A 500 here would say the server is broken about a server that is
    working perfectly, and it would hide the one thing worth showing — which of
    the three it was, and whether trying again is worth anything.

    ## The sentence comes out of the catalogue and is never stored

    `error_code` is what the row keeps; the words are composed per request, so the
    same job answers in Spanish to one member of the studio and in English to
    another. Storing the sentence would freeze it in whatever language the worker
    happened to be running in, which is nobody's.

    **The placeholders ride in the proposal**, under `error_params`, because three
    of these keys interpolate (`dji.unsupported_version` names the version,
    `dji.too_many_samples` the cap, `dji.coordinates_out_of_range` the pair). A
    key whose holes are not filled comes out as the template with `{version}`
    visible in it and an ERROR line — ugly and honest, which is `refusal()`'s own
    rule and the reason this route cannot 500 on a key it has never seen.
    """
    row = await _job_or_404(session, principal.tenant_id, job_id)
    # The finishing is `_finished_job_out`'s and is deliberately not repeated
    # here: this route and the grouped poll answer the SAME shape, and two copies
    # of «what a job says» is one copy that stops saying it.
    return await _finished_job_out(session, principal, row)


#: Columns of `flights` that only a DJI record fills (migration 0105), written by
#: ONE statement after the row exists.
#:
#: They are set with raw SQL rather than through the ORM, and that is a decision
#: about how this FAILS: `setattr` on a model attribute that does not exist puts
#: a value on the instance, persists nothing and raises nothing, so a column
#: somebody renamed would leave every imported flight without its serial numbers
#: and without an error anywhere. An `UPDATE` naming a column that is not there
#: is an immediate, loud `UndefinedColumn`.
#:
#: The names are the PROPOSAL's as well as the column's, which is why there is no
#: mapping beside this tuple: `djilog.DjiFlightSummary` carries every one of them
#: under exactly this name, so a rename that reached one side and not the other
#: stops the flight being written instead of writing half of it.
_DJI_FLIGHT_COLUMNS = (
    "aircraft_name",
    "aircraft_sn",
    "battery_sn",
    "camera_sn",
    "rc_sn",
    "app_version",
    "firmware",
    "photo_count",
    "video_seconds",
    # What the PACK said about itself (migration 0108, #245). Same rule as the nine
    # above and the same reason it is a tuple and not a mapping: every one of these
    # is a field of `djilog.DjiFlightSummary` under exactly this name, so a rename
    # that reached one side and not the other stops the flight being written —
    # `UndefinedColumn`, loudly — instead of writing half of it.
    #
    # The two capacities are mAh already divided by the x256 fixed point of
    # `SmartBatteryStatic`; the domain divides, and it is the only thing that does.
    "battery_cycles",
    "battery_full_capacity_mah",
    "battery_designed_capacity_mah",
    "battery_max_cell_deviation_v",
    "battery_max_temperature_c",
)


async def _adopt_import_payload(
    session: DbSession, *, job_id: uuid.UUID, tenant_id: str, flight_id: uuid.UUID
) -> int:
    """Copy what the worker read from the job onto the flight, then close the job.

    **The payload waits on the JOB and not on the flight, because the flight does
    not exist yet.** `flight_telemetry` hangs off `(flight_id, tenant_id)` by a
    composite foreign key, so the worker — which finishes minutes before anybody
    confirms anything — has nowhere to put a blob keyed by a row nobody has
    created. It parks it on the job (0105's `telemetry`, `pilot_telemetry`,
    `events`, `photos`), and this is the one place that moves it.

    **Copy first, close second, and the order is the whole of it.**
    `app_confirm_flight_import` nulls those four columns in the same statement
    that marks the job `confirmed` — deliberately, so the pilot's position is not
    left in a second place waiting for a sweep to remember it. Closing first
    would therefore destroy the payload before it had been copied, and the
    failure would be SILENT: a flight with no telemetry and a job that says it
    was confirmed. Both halves ride in the request's transaction, so a failure
    anywhere takes the flight back with them.

    **Nothing is uploaded here, and that is 0105's shape rather than a shortcut.**
    The JPEGs are already in the bucket — the worker put them there and left the
    keys in `photos` — which is why `app_platform_purge_flight_imports` hands
    those keys back when it throws an unconfirmed job away. So a confirm copies
    rows and touches no object at all, and the crash window that would leave a
    row pointing at an object that is not there does not exist on this path.

    Three statements and not one `WITH`: the last two are `jsonb_to_recordset`
    over columns the job holds, and writing them together would mean one `CHECK`
    violation in one event naming the wrong statement.
    """
    await session.execute(
        text(
            "INSERT INTO flight_telemetry "
            "(flight_id, tenant_id, sample_hz, point_count, blob, pilot_blob) "
            "SELECT :flight, j.tenant_id, "
            "       (j.proposal->>'sample_hz')::numeric, "
            "       (j.proposal->>'point_count')::int, "
            "       j.telemetry, j.pilot_telemetry "
            "FROM flight_import_jobs j "
            "WHERE j.id = :job AND j.tenant_id = :t AND j.telemetry IS NOT NULL"
        ),
        {"flight": flight_id, "job": job_id, "t": tenant_id},
    )
    await session.execute(
        text(
            "INSERT INTO flight_events "
            "(flight_id, tenant_id, t_ms, kind, severity, code, message) "
            "SELECT :flight, :t, e.t_ms, e.kind, e.severity, e.code, e.message "
            "FROM flight_import_jobs j, "
            "     jsonb_to_recordset(j.events) AS e("
            "         t_ms integer, kind text, severity text, code text, message text) "
            "WHERE j.id = :job AND j.tenant_id = :t AND j.events IS NOT NULL"
        ),
        {"flight": flight_id, "job": job_id, "t": tenant_id},
    )
    await session.execute(
        text(
            "INSERT INTO flight_photos "
            "(flight_id, tenant_id, slot, t_ms, lat, lon, storage_key, size_bytes) "
            "SELECT :flight, :t, p.slot, p.t_ms, p.lat, p.lon, p.storage_key, p.size_bytes "
            "FROM flight_import_jobs j, "
            "     jsonb_to_recordset(j.photos) AS p("
            "         slot smallint, t_ms integer, lat double precision, "
            "         lon double precision, storage_key text, size_bytes integer) "
            "WHERE j.id = :job AND j.tenant_id = :t AND j.photos IS NOT NULL"
        ),
        {"flight": flight_id, "job": job_id, "t": tenant_id},
    )

    # The ONE definer the application role may execute (0105, two arguments since
    # 0106), and the only way this role can write that table at all: `UPDATE` and
    # `DELETE` on `flight_import_jobs` are revoked from it outright.
    #
    # **The second argument is the flight it just became**, and it is written by
    # the definer rather than by this session for the same reason the proposal is:
    # 0105 grants this role `INSERT` on six columns and `flight_id` is not one of
    # them, so which flight an import produced is a property of the database and
    # not a habit of this module. What it unblocks is an ACCESS rule —
    # `routes/replay.py` shows the pilot's own trace to «the author and the
    # owner», and until this column there was nothing to join — so it is passed
    # from the one place that knows the answer.
    #
    # Its row count is not decoration. It re-checks the tenant by hand —the
    # platform switch it turns on lets it see every row, so the frontier has to
    # be written INSIDE it— and it re-checks `status = 'done'`, which is what
    # makes a second confirm arriving a millisecond after the first write nothing
    # at all.
    #
    # The count is RETURNED and not refused here, so that the one sentence about
    # a job that is already confirmed has ONE raise site. Two would be two
    # conditions sharing a key, which is the failure `test_error_codes.py`
    # forbids — and they are not two conditions, they are the same one seen a
    # moment apart, exactly like `client.duplicate_name`'s prior check and its
    # unique index.
    return (
        await session.execute(
            text("SELECT app_confirm_flight_import(:job, :flight)"),
            {"job": job_id, "flight": flight_id},
        )
    ).scalar_one()


async def _write_automatic_tags(
    session: DbSession, *, flight_id: uuid.UUID, tenant_id: str, job_id: uuid.UUID
) -> None:
    """The tags the record earns by itself (migration 0108, #245).

    ## Why the facts are read out of the JOB and not out of the flight

    Because the flight does not have them yet, and one of them it will never have:
    the `flight_action` events are copied into `flight_events` by
    `_adopt_import_payload`, which runs AFTER this — and the speed the tag needs is
    `max_speed_kmh`, which lives in the proposal and in no column of `flights` (the
    logbook keeps the height and the distance, not the speed; `flight_stats` says so
    in its own note). So both come off the job, which is the row that has them.

    Ordering it after the adoption instead would have worked for the events and not
    for the speed, and it would have put a read of `flight_events` in the middle of
    a transaction that has just written it — a second source for a fact this
    function already has.

    ## `ON CONFLICT DO NOTHING`, and it is not defensive decoration

    A record can be confirmed once (`app_confirm_flight_import` refuses the second),
    but the same PHYSICAL record can arrive again as a new job after the earlier
    one's proposal was purged — the dedupe of 0106 only recognises what is still on
    the books. Two `INSERT`s of `high_speed` on one flight would then be an
    `IntegrityError` inside somebody's confirm, over a tag that is already exactly
    right.

    ## Nothing here can refuse

    A tag is a label on a flight that has just been created out of a record; if the
    rule ever produced something the `CHECK` of 0108 rejects, the right outcome is a
    loud failure in the tests and not a pilot's import dying on a word. The
    vocabulary is a closed tuple in the domain (`AUTOMATIC_TAGS`) and
    `test_flight_tags.py` crosses it against the `CHECK`'s own pattern, which is what
    makes «cannot refuse» true rather than hopeful.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT proposal, events FROM flight_import_jobs "
                    "WHERE id = :job AND tenant_id = :t"
                ),
                {"job": job_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return
    proposal = row["proposal"] or {}
    events = row["events"] or []
    codes = [
        e.get("code")
        for e in events
        if isinstance(e, dict) and e.get("kind") == "flight_action" and e.get("code")
    ]
    for tag in automatic_tags(max_speed_kmh=proposal.get("max_speed_kmh"), action_codes=codes):
        await session.execute(
            text(
                "INSERT INTO flight_tags (tenant_id, flight_id, tag, kind) "
                "VALUES (:t, :f, :tag, 'auto') ON CONFLICT (flight_id, tag) DO NOTHING"
            ),
            {"t": tenant_id, "f": flight_id, "tag": tag},
        )


@router.post("/flights/import/{job_id}/confirm", response_model=FlightOut, status_code=201)
async def confirm_flight_import(
    job_id: uuid.UUID, body: FlightIn, session: DbSession, principal: CurrentPrincipal
) -> Flight:
    """Create the flight a finished DJI import proposed. **This is the write.**

    Everything before it proposed: the upload parked a file, the worker read it
    and left a summary. The row appears here, with the same body `POST /flights`
    takes — the aircraft somebody chose, the shoot, the activity — because those
    are the four things a flight record knows nothing about and the reason
    ADR-026 refused to have an importer create rows.

    ## What the body may NOT bring, and it is the whole of `FlightLogRef`

    `body.log` is ignored on this route, and that is not an oversight: the track,
    the maxima and the format come off the JOB. For a CSV they ride in the body
    because the parse happened inside the request that is now creating the row —
    re-sending them is re-sending what the caller was just handed. Here the parse
    happened somewhere else and its output is on a row we own, so accepting them
    from the request would let a caller write a track that no file measured, into
    the one field of this product that can never be corrected (see
    `update_flight`: there is no CSV to recover it from, and there is no `.txt`
    either).

    ## Three states that are not `done`, and each gets its own sentence

    A job still being read, one that failed, and one that already produced a
    flight are three different problems with three different ways out, and one
    sentence covering all three is how the third — the one where pressing again
    would double an aircraft's accumulated hours, i.e. move the date of its next
    service — hides behind the first.
    """
    row = await _job_or_404(session, principal.tenant_id, job_id)
    status = row["status"]
    if status == JOB_CONFIRMED:
        raise InvalidDjiImport(
            refusal("dji.import_already_confirmed", principal.locale),
            code="dji.import_already_confirmed",
        )
    if status == JOB_DUPLICATE:
        # A repeat of a record this studio had already read (0106). It holds no
        # proposal — the dedupe definer emptied those columns rather than keeping
        # a second copy of somebody's position — so there is nothing here to
        # confirm.
        #
        # **Its own key and NOT `dji.import_already_confirmed`**, which is the
        # tempting reuse: those are two conditions and not one seen twice, because
        # the way out differs. An already-confirmed job sends the pilot to the
        # logbook; a duplicate sends them to whichever of the two things the
        # earlier job produced — the flight, or the proposal still waiting — and
        # the status route publishes both so the screen can pick. One key for two
        # exits is the failure `test_error_codes.py` exists to forbid.
        raise InvalidDjiImport(
            refusal("dji.import_is_a_duplicate", principal.locale),
            code="dji.import_is_a_duplicate",
        )
    if status == JOB_FAILED:
        raise InvalidDjiImport(
            refusal("dji.import_failed", principal.locale), code="dji.import_failed"
        )
    if status != JOB_DONE:
        raise InvalidDjiImport(
            refusal("dji.import_not_finished", principal.locale),
            code="dji.import_not_finished",
        )

    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    proposal = row["proposal"] or {}

    data = _human_fields(body)
    if data.get("duration_min") is None:
        data["duration_min"] = _minutes_between(body.start_time, body.end_time) or 0
    flight = Flight(tenant_id=principal.tenant_id, **data)
    # The provenance block, built from the JOB and never from the body. It is the
    # same five fields `_aplica_log` writes for a CSV, which is why it goes
    # through the same object: one shape for one fact.
    _aplica_log(
        flight,
        FlightLogRef(
            source=DJI,
            filename=row["original_filename"],
            polyline=proposal.get("polyline"),
            points=proposal.get("track_points"),
            max_altitude_m=proposal.get("max_altitude_m"),
            max_distance_m=proposal.get("max_distance_m"),
            # The two of migration 0109, off the JOB like everything else on this
            # route. `DjiFlightSummary` carries them under exactly these names, so
            # there is nothing to map — the rule `_DJI_FLIGHT_COLUMNS` writes down.
            travelled_m=proposal.get("travelled_m"),
            max_speed_kmh=proposal.get("max_speed_kmh"),
        ),
    )
    session.add(flight)
    await session.flush()
    await webhook_events.emit(
        session, principal.tenant_id, EVENT_FLIGHT_LOGGED, webhook_events.flight_data(flight)
    )

    # The battery of the inventory the record's serial matched (migration 0108).
    # It goes into the SAME statement as the fourteen columns below and not through
    # the ORM, for the reason that tuple has written down; and it is resolved HERE
    # rather than accepted from the body, exactly like the provenance block: what
    # pack flew this flight is what the record said, not what a client claims.
    battery_id = await battery_in_inventory(
        session, principal.tenant_id, proposal.get("battery_sn")
    )
    assignments = ", ".join(f"{c} = :{c}" for c in (*_DJI_FLIGHT_COLUMNS, "battery_id"))
    await session.execute(
        text(f"UPDATE flights SET {assignments} WHERE id = :id AND tenant_id = :t"),
        {
            **{c: proposal.get(c) for c in _DJI_FLIGHT_COLUMNS},
            "battery_id": battery_id,
            "id": flight.id,
            "t": principal.tenant_id,
        },
    )
    await _write_automatic_tags(
        session, flight_id=flight.id, tenant_id=principal.tenant_id, job_id=job_id
    )
    if (
        await _adopt_import_payload(
            session, job_id=job_id, tenant_id=principal.tenant_id, flight_id=flight.id
        )
        != 1
    ):
        # The same condition as the first check above, seen a moment later:
        # between reading the status and closing the job, another request
        # confirmed it. One key for one condition — see `_adopt_import_payload`.
        raise InvalidDjiImport(
            refusal("dji.import_already_confirmed", principal.locale),
            code="dji.import_already_confirmed",
        )
    await session.refresh(flight)
    # It has telemetry unless the record carried none, and the answer is read
    # back rather than assumed: what decides is whether the `INSERT ... SELECT`
    # above found a blob on the job, and the screen turns this straight into a
    # link. Assuming `True` here would offer a replay that 404s.
    return (await _mark_telemetry(session, principal.tenant_id, [flight]))[0]


# --- Getting the logbook out (issue #241) -------------------------------------
#
# **A logbook you cannot get out of is a logbook that holds you hostage**, and
# the customer who smells it first is the one who already has years of hours
# written down somewhere else. So there are two doors and they answer two
# different questions: one flight (`/sheet`, a PDF to show) and the whole book
# (`/export.csv`, the data to keep).
#
# ## Neither of them carries a plan check, and that is a DECISION
#
# `entitlements.py`'s header has said from the start that the flight log is not
# charged for in any plan, because charging to plan a legal flight pushes people
# into flying unplanned. This is the corollary for the way OUT, and it is the
# sharper half: **rationing the export of somebody's own data is exactly the
# behaviour this product differentiates itself from.** A quota here would also be
# the decoration the member cap and the OCR one already taught about from the
# other side — `csv` is in the standard library, `reportlab` is already in the
# image, there is no model, no third party and no bucket, so it would be a quota
# that protects us from no spending at all.
#
# ## And nothing that comes out of here is left anywhere
#
# The flight manual keeps an ephemeral copy in the store (`routes/shoots.py`,
# `KIND_DOSSIER`), and for a compilation of documents the tenant uploaded
# themselves that is right. **This is not that.** A logbook names people and says
# where they were at what time; a whole one is a movement record. So it follows
# the rule `flightlog.py` already keeps for the CSV coming IN — it is stored
# nowhere — and `test_logbook_export.py` guards it textually.
#
# ## RLS, and why this is the query shape that matters
#
# The export walks many rows of five tables in one statement — `flights`,
# `equipment`, `shoots`, `projects`, `locations` — and that is precisely the
# shape where the frontier goes down **without raising anything**: no 500, no
# empty answer, just somebody else's rows in the file. Every join predicate
# therefore carries `tenant_id` explicitly alongside RLS's own policy, which is
# the house rule («application code still filters by `tenant_id`; RLS is the
# backstop, not the excuse»), and `test_logbook_export.py` drives both routes
# with two studios alive at once.
#
# **`crew_members` is deliberately NOT among them**, and it is worth saying so
# because it is the table one expects to find in an export that prints a pilot's
# name. A flight does not point at a crew ficha: `flights.pilot_name` is free
# text, typed by whoever logged it, and the module header above records why —
# a flight signed by somebody keeps saying who it was even after that person
# stops being a member. So there is nothing to join, and joining `crew_members`
# «to enrich it» would silently rewrite history the first time a ficha is renamed.
#
# There is no `SECURITY DEFINER` anywhere on this path and there must not be one:
# nothing here needs to cross a tenant. A definer that does not need to cross one
# is the shape of the fifth bite CLAUDE.md records — a function running as the
# OWNER, bound by `FORCE`, answering zero rows with no error at all.


#: The whole row, and everything the row points at. **Every column**, which is
#: the requirement: the point of this file is that nothing the customer typed
#: stays behind.
#:
#: **The header is in English and does NOT change with the reader's language,
#: and that is deliberate.** It is a column NAME, not copy: somebody writes a
#: formula against `duration_min` and opens the file again six months later, so a
#: header that moved with an account setting would be a contract broken by
#: something nobody connected to it. The button that opens this file IS copy and
#: is translated; its first line is not. Same seam the repository already draws
#: between identifiers (English) and what a person reads (Spanish).
EXPORT_COLUMNS = (
    "flight_id",
    "flown_on",
    "start_time",
    "end_time",
    "duration_min",
    "place",
    "activity",
    "pilot_name",
    "notes",
    "equipment_id",
    "aircraft_brand",
    "aircraft_model",
    "aircraft_serial",
    "aircraft_registration",
    "shoot_id",
    "shoot_date",
    "project_title",
    "location_id",
    "location_name",
    "location_lat",
    "location_lon",
    "log_source",
    "log_filename",
    "track_points",
    "max_altitude_m",
    "max_distance_m",
    "track_polyline",
    # What only a DJI record brings (migration 0105, issues #242 and #243). They
    # are here because of the sentence above — «every column» — and that sentence
    # is a promise, not a description: nine columns added to `flights` and left
    # out of this file would make the export quietly stop being the whole
    # logbook, which is exactly the hostage-taking it exists against.
    #
    # **The pilot's own positions are the ONE deliberate exclusion**, and this is
    # the list that makes that statement mean something: everything the record
    # measured is here except the series #243 kept on the condition that it stay
    # out of this file. `test_replay_routes.py` asserts its absence on the BYTES.
    #
    # The dense telemetry is not a decision of the same kind: `flight_telemetry`
    # is a blob of typed arrays, and a CSV cell is not where four thousand
    # samples go. Its shape on the wire is `GET /v1/flights/{id}/telemetry`, and
    # the simplified track is already in `track_polyline` above.
    "aircraft_name",
    "aircraft_sn",
    "battery_sn",
    "camera_sn",
    "rc_sn",
    "app_version",
    "firmware",
    "photo_count",
    "video_seconds",
    # What the PACK said about itself, plus the row of the inventory it was matched
    # to (migration 0108, #245). Here for the same sentence as the nine above —
    # «every column» is a promise and not a description — and with one addition of
    # its own: `battery_id` is the only column in this file that is a CLAIM of ours
    # rather than a measurement of somebody's aircraft, so it travels beside
    # `battery_sn` and not instead of it. A studio that exports its book and reads
    # it back can see both what the record said and which pack we think that was.
    "battery_id",
    "battery_cycles",
    "battery_full_capacity_mah",
    "battery_designed_capacity_mah",
    "battery_max_cell_deviation_v",
    "battery_max_temperature_c",
    # The tags, joined by a space, oldest kind first. ONE cell and not one column
    # per tag: the vocabulary is open, so a column per tag would make the header of
    # this file depend on the contents of the book — and a formula written against
    # column 43 would break the day somebody tags a flight.
    "tags",
    "created_at",
    "updated_at",
)

#: Rows fetched per round trip from the server-side cursor. Big enough that a
#: book of thousands of flights is not thousands of round trips, small enough
#: that none of it is a copy of the whole table in memory.
EXPORT_BATCH = 500

#: Bytes of CSV that accumulate before a chunk goes out. One `yield` per row
#: would put a chunk header on the wire for every forty bytes of data.
EXPORT_CHUNK = 32 * 1024


def _export_statement(tenant_id: str):
    """The one statement the export runs.

    Everything hangs off `flights` with OUTER joins, including the aircraft —
    which is a mandatory foreign key, so an inner join would be equivalent
    today. It is not written that way on purpose: with an inner join, a row whose
    aircraft is invisible for any reason **disappears from the export
    altogether**, and a logbook that quietly returns fewer flights than it holds
    is the one failure this feature cannot have. With the outer join the flight
    is always there and it is the aircraft's columns that come out empty.

    Every `ON` carries `tenant_id` next to the foreign key. RLS already forbids
    the crossing; writing it here is the house rule, and it is what keeps the
    intent readable in the place somebody will later add a sixth table.
    """
    return (
        select(
            Flight.id,
            Flight.flown_on,
            Flight.start_time,
            Flight.end_time,
            Flight.duration_min,
            Flight.place,
            Flight.activity,
            Flight.pilot_name,
            Flight.notes,
            Flight.equipment_id,
            Equipment.brand,
            Equipment.model,
            Equipment.serial,
            Equipment.registration,
            Flight.shoot_id,
            Shoot.scheduled_date,
            Project.title,
            Flight.location_id,
            Location.name,
            Location.lat,
            Location.lon,
            Flight.log_source,
            Flight.log_filename,
            Flight.track_points,
            Flight.max_altitude_m,
            Flight.max_distance_m,
            Flight.track_polyline,
            Flight.aircraft_name,
            Flight.aircraft_sn,
            Flight.battery_sn,
            Flight.camera_sn,
            Flight.rc_sn,
            Flight.app_version,
            Flight.firmware,
            Flight.photo_count,
            Flight.video_seconds,
            Flight.battery_id,
            Flight.battery_cycles,
            Flight.battery_full_capacity_mah,
            Flight.battery_designed_capacity_mah,
            Flight.battery_max_cell_deviation_v,
            Flight.battery_max_temperature_c,
            # A correlated subquery and not a sixth `outerjoin`: the joins above are
            # all many-to-one, and a one-to-many one would multiply every flight by
            # its tags — i.e. quietly turn a book of 700 flights into 900 rows, which
            # is the one failure this export cannot have. `string_agg` keeps it one
            # row per flight, and `NULL` for a flight with no tags becomes `''`
            # through `_cell` like every other absent value.
            select(func.string_agg(FlightTag.tag, text("' '")))
            .where(
                FlightTag.flight_id == Flight.id,
                FlightTag.tenant_id == Flight.tenant_id,
            )
            .order_by(None)
            .scalar_subquery()
            .label("tags"),
            Flight.created_at,
            Flight.updated_at,
        )
        .select_from(Flight)
        .outerjoin(
            Equipment,
            (Equipment.id == Flight.equipment_id) & (Equipment.tenant_id == Flight.tenant_id),
        )
        .outerjoin(Shoot, (Shoot.id == Flight.shoot_id) & (Shoot.tenant_id == Flight.tenant_id))
        .outerjoin(
            Project, (Project.id == Shoot.project_id) & (Project.tenant_id == Flight.tenant_id)
        )
        .outerjoin(
            Location,
            (Location.id == Flight.location_id) & (Location.tenant_id == Flight.tenant_id),
        )
        .where(Flight.tenant_id == tenant_id)
        # Oldest first: a logbook is read in the order it was flown, and a file
        # that opens at the newest row is a file somebody has to sort.
        .order_by(Flight.flown_on, Flight.created_at)
    )


def _cell(value) -> str:
    """One value, in the one shape a machine can read back.

    Dates and times go ISO, and the decimal point stays a POINT. It is the one
    place in this product where the Spanish comma does not win (`packages/numbers`
    governs what a person reads on a screen, and this is not that): a CSV whose
    numbers change shape with the reader's locale is a CSV that cannot be read
    back by the tool it was exported for. The screen's own convention is
    untouched.
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    return str(value)


@router.get(
    "/flights/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
async def export_logbook(session: DbSession, principal: CurrentPrincipal) -> StreamingResponse:
    """The whole logbook, streamed as CSV. Every row, every column, no plan gate.

    **It streams over the REQUEST's session, and that is checked and not
    assumed.** FastAPI's `request_response` awaits the response *inside* the
    `AsyncExitStack` that holds the `yield` dependencies, so `get_session` is
    still open while this generator runs — which is also why `routes/agent.py`
    can persist a turn from inside its SSE stream. The RLS context travels with
    it: `set_tenant_context` issued a `SET LOCAL`, so it lives as long as that
    transaction and not one statement longer. Opening a second session here would
    mean setting the context again by hand, i.e. a second place where forgetting
    it returns zero rows with no error.

    The cursor is server-side (`session.stream` + `yield_per`), so a studio with
    ten years of flights never has its book in this process's memory. There is no
    cap on rows and there is not going to be one: it is their book.
    """
    statement = _export_statement(principal.tenant_id).execution_options(yield_per=EXPORT_BATCH)

    async def chunks() -> AsyncIterator[str]:
        buffer = io.StringIO()
        # `\r\n` and a BOM: RFC 4180's line ending, and the mark without which
        # Excel opens a UTF-8 file as Latin-1 and turns every «ñ» into rubbish —
        # in a file whose whole purpose is that the customer can open it.
        # `utf-8-sig` reads it back with no ceremony.
        buffer.write("﻿")
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(EXPORT_COLUMNS)

        def drain() -> str:
            out = buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            return out

        yield drain()
        result = await session.stream(statement)
        async for row in result:
            writer.writerow([_cell(value) for value in row])
            if buffer.tell() >= EXPORT_CHUNK:
                yield drain()
        yield drain()

    # The generation date and not the tenant's name: the file lands in somebody's
    # downloads folder next to the last one they took, and what tells them apart
    # is when they took it.
    name = f"libro-de-vuelo-{datetime.now(tz=MADRID).date().isoformat()}.csv"
    return StreamingResponse(
        chunks(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            # Without this an intermediate proxy with buffering holds the whole
            # book and delivers it in one go, which is the opposite of streaming.
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/flights/{flight_id}/sheet",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def flight_sheet(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """One flight on paper. See `aerset_api.flight_sheet` for what it says and
    —more to the point— for the line it cannot stop saying.

    **Generated here and not in the worker**, and for the same measured reason
    the flight manual is: this reads one row and four rows it points at, composes
    two passes of a two-page document and returns. There are no blobs to fetch,
    which is what dominates the manual's ~40 ms. A worker job would cost polling,
    a state and a wait, to save single-digit milliseconds. The HISTORY's PDF is a
    different question — a tenant with years of flights does not fit in a request
    — and that is why it is phase 3 of #241 and lives in the worker.
    """
    flight = await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)

    aircraft = (
        await session.execute(
            select(Equipment).where(
                Equipment.id == flight.equipment_id, Equipment.tenant_id == principal.tenant_id
            )
        )
    ).scalar_one_or_none()

    shoot = project = location = None
    if flight.shoot_id is not None:
        shoot = (
            await session.execute(
                select(Shoot).where(
                    Shoot.id == flight.shoot_id, Shoot.tenant_id == principal.tenant_id
                )
            )
        ).scalar_one_or_none()
        if shoot is not None:
            project = (
                await session.execute(
                    select(Project).where(
                        Project.id == shoot.project_id, Project.tenant_id == principal.tenant_id
                    )
                )
            ).scalar_one_or_none()
    if flight.location_id is not None:
        location = (
            await session.execute(
                select(Location).where(
                    Location.id == flight.location_id, Location.tenant_id == principal.tenant_id
                )
            )
        ).scalar_one_or_none()

    settings = await session.get(TenantSettings, principal.tenant_id)

    # --- The v2 blocks (#244, phase 3) --------------------------------------
    #
    # ONE call, and it is the whole of what this route gained: the papers as of
    # the flight's date, the height profile and the events of the record, and the
    # context row another module writes. They are resolved in
    # `routes/flight_papers.py` because the FIRST of them is a published route of
    # its own — `GET /v1/flights/{id}/papers`, which the studio's screen reads —
    # and a second resolution here would be a second answer to «what did the
    # papers say that day», free to disagree with the one on the screen the
    # operator is looking at while they wait for this PDF.
    #
    # Nothing in here can fail the download by being absent: a flight with no
    # black box gets no profile and no events, and a context nobody has computed
    # prints as «no calculado». See `flight_sheet.SHEET_LOCALE` for why those
    # sentences are worded in Spanish and not in the reader's language.
    stamp = datetime.now(tz=MADRID)
    extras = await sheet_extras(session, principal.tenant_id, flight, generated_at=stamp)

    data = FlightSheet(
        generated_at=stamp,
        flown_on=flight.flown_on,
        duration_min=flight.duration_min,
        start_time=flight.start_time.strftime("%H:%M") if flight.start_time else None,
        end_time=flight.end_time.strftime("%H:%M") if flight.end_time else None,
        aircraft=(f"{aircraft.brand or ''} {aircraft.model}".strip() if aircraft else None),
        aircraft_serial=aircraft.serial if aircraft else None,
        aircraft_registration=aircraft.registration if aircraft else None,
        pilot=flight.pilot_name,
        operator=operator_display_name(settings),
        # What the person typed wins over the location's name: `place` is where
        # they say they flew, and a ficha can be renamed afterwards.
        place=flight.place or (location.name if location else None),
        activity=flight.activity,
        notes=flight.notes,
        project=project.title if project else None,
        shoot_date=shoot.scheduled_date if shoot else None,
        max_altitude_m=flight.max_altitude_m,
        max_distance_m=flight.max_distance_m,
        track_points=flight.track_points,
        # The PDF does not translate enums: the domain's vocabulary is English
        # and what a person reads is Spanish, so the name arrives resolved.
        log_source=LOG_SOURCE_NAME.get(flight.log_source) if flight.log_source else None,
        log_filename=flight.log_filename,
        # The polyline is the ONLY copy of the geometry — the source CSV is
        # stored nowhere (migration 0062) — so it is decoded, never recomputed.
        track=tuple(decode_polyline(flight.track_polyline)) if flight.track_polyline else (),
        profile=extras.profile,
        events=extras.events,
        papers=extras.papers,
        context=extras.context,
    )
    pdf = compose_flight_sheet(data)

    name = f"hoja-de-vuelo-{flight.flown_on.isoformat()}-{flight_id.hex[:8]}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            # Never cached: this is a projection of a row somebody can correct a
            # minute later, and serving yesterday's is the failure it exists to
            # avoid. Same reason as the flight manual's.
            "Cache-Control": "no-store",
        },
    )


@router.delete("/flights/{flight_id}", status_code=204)
async def delete_flight(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """The flight, and by cascade everything hanging off it — including its OBJECTS.

    **The keys are collected BEFORE the row goes** — the embedded photos'
    (`flight_photos`) and the card's thumbnails (`flight_media`, 0155) — because
    the cascade takes their rows and afterwards nothing names the objects. Then the
    row, COMMIT, and only then the bucket: the order of chapter «El borrado,
    medido». Until 2026-10-01 the embedded photos' objects stayed behind as
    orphans the nightly sweep could only DENOUNCE, never remove.
    """
    flight = await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    found = (
        await session.execute(
            text(
                "SELECT 'flight_photos' AS kind, storage_key AS key FROM flight_photos "
                "WHERE flight_id = :f AND tenant_id = :t AND storage_key IS NOT NULL "
                "UNION ALL "
                "SELECT 'flight_media', thumb_key FROM flight_media "
                "WHERE flight_id = :f AND tenant_id = :t AND thumb_key IS NOT NULL"
            ),
            {"f": flight_id, "t": principal.tenant_id},
        )
    ).all()
    await session.delete(flight)
    if found:
        await session.commit()
        for kind in ("flight_photos", "flight_media"):
            keys = [key for k, key in found if k == kind]
            await forget_thumbs(keys, flight_id=flight_id, kind=kind)


class MaintenanceIn(BaseModel):
    equipment_id: uuid.UUID
    performed_on: date
    kind: str | None = None
    tasks: str | None = None
    next_due_date: date | None = None
    next_due_minutes: int | None = None
    performed_by: str | None = None
    released_by: str | None = None
    notes: str | None = None
    #: Which breakdown this service came out of (issue #113). NULL is the normal
    #: case: a scheduled service comes out of none.
    #:
    #: **It is the only bridge between the repair book and the threshold, and it
    #: goes in this direction on purpose.** A repair does not reset any counter on
    #: its own —changing a broken propeller is not the 100-hour service, and a
    #: counter that resets with any repair silences a service that WAS due—, but
    #: the workshop that takes the breakdown as the chance to do it does exist.
    #: That case is logged as what it is, a service, and this column says where it
    #: came from. Whoever moves `service_due` is still this row: one single writer.
    repair_id: uuid.UUID | None = None


class MaintenanceOut(MaintenanceIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    total_minutes_at: int | None
    created_at: datetime


class AircraftHours(BaseModel):
    """Accumulated airborne time and what the last service said about the next one.

    ## The breakdown by SOURCE, and why a maintenance figure needs it (#245)

    `total_minutes` is the number the service threshold is compared against, and it
    has always been one sum over `flights.duration_min` whatever wrote each row.
    That is right and does not change: **an imported flight is not a lesser
    flight**, and an aircraft that flew forty minutes accumulated forty minutes
    whether the pilot typed them on landing or the record measured them.

    What was missing is the ability to SAY so. «El registro deja de ser tecleado»
    is the claim of this phase, and a single total cannot show it — an operator
    looking at 1.240 minutes cannot tell whether the book is being filled in by
    hand or by the aircraft, and therefore cannot tell how much of the figure that
    moves their next service is a typed estimate. `from_log_min` and `typed_min`
    are that, and they add up to `total_minutes` by construction: the split is
    `log_source IS NULL`, which is the whole of «esta fila se tecleó» (0062).

    **`from_log_min` is not «DJI»**: a Litchi or Airdata CSV is a measurement too.
    Three sources under one figure because what the operator is being told is «this
    came off an instrument and not off memory», and the format is not that
    distinction.
    """

    equipment_id: uuid.UUID
    total_minutes: int
    flights: int
    #: `from_log_min + typed_min == total_minutes`, always. Two figures and not one
    #: ratio: a percentage hides how much book there is, and forty minutes of
    #: forty-one is a different statement from four hundred of four hundred and one.
    from_log_min: int = 0
    typed_min: int = 0
    #: How many of `flights` came off a record. Published beside the minutes
    #: because a row with `duration_min = 0` is a row nobody timed (see
    #: `flight_stats`'s own note) and it would otherwise be invisible in the split.
    from_log_flights: int = 0
    next_due_date: date | None = None
    next_due_minutes: int | None = None
    # True when either trigger has been reached. Both are optional, so "no data"
    # is reported as not due rather than as due — the operator sets the interval.
    service_due: bool = False
    #: Distinct firmware versions this aircraft has flown, newest sighting first
    #: (#245). It rides here and not only on `GET /v1/equipment/{id}` because this
    #: is the maintenance answer: «what was on it when those hours were flown» is
    #: the same question as «when is the next service», and two calls to answer one
    #: question is how a screen ends up showing them from different moments.
    firmware_seen: list[FirmwareSighting] = Field(default_factory=list)


class FirmwareSighting(BaseModel):
    """One firmware version, and the window of flights it was seen on.

    The version is the FLIGHT CONTROLLER's — `djilog._firmware` picks it by
    `senderType == "MC"` rather than taking the first component that announced
    itself, which would report the camera's. Only a DJI record brings it, so an
    aircraft flown with typed rows has an empty list and that is not a gap in the
    reading: it is a row nobody measured.
    """

    firmware: str
    first_seen_on: date
    last_seen_on: date
    flights: int


async def _total_minutes(
    session: DbSession, tenant_id: str, equipment_id: uuid.UUID
) -> tuple[int, int, int, int, int]:
    """The sum the threshold is compared against, and the same sum split by source.

    Returns `(total, flights, from_log, typed, from_log_flights)`. **The width is in
    the annotation and not just in the name**, and the reason is that widening it
    from two to five broke both maintenance routes at once — they unpacked
    `total, _` and got a `ValueError` at runtime, which a bare `-> tuple` cannot
    catch. They now take `total, *_`, so the next figure added here does not reach
    them at all.

    One query and four numbers: `filter` on the aggregate rather than a second
    `SELECT`, because two statements over the same rows can be two different
    moments — and «los tecleados» computed as `total - from_log` in Python would
    have been a third way of getting the same answer, which is a way for the three
    to disagree.
    """
    from_log = Flight.log_source.is_not(None)
    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Flight.duration_min), 0),
                func.count(Flight.id),
                func.coalesce(func.sum(Flight.duration_min).filter(from_log), 0),
                func.coalesce(func.sum(Flight.duration_min).filter(~from_log), 0),
                func.count(Flight.id).filter(from_log),
            ).where(Flight.tenant_id == tenant_id, Flight.equipment_id == equipment_id)
        )
    ).one()
    return int(row[0]), int(row[1]), int(row[2]), int(row[3]), int(row[4])


async def firmware_seen(
    session: DbSession, tenant_id: str, equipment_id: uuid.UUID
) -> list[FirmwareSighting]:
    """Every distinct firmware this aircraft has flown, newest sighting first.

    Grouped in the DATABASE and not in Python: an aircraft with four years of
    flights is a few thousand rows, and «distinct firmware» is four of them.

    Newest first because the question a maintenance screen asks is «what is on it
    now», and the list is read from the top. `first_seen_on` is kept beside it
    because a version that has been on the aircraft since 2022 and one installed
    last week are different facts about the same aircraft.

    It lives in this module and not in `equipment.py` although both routes publish
    it, for the reason `_helpers` states about the two routers that share
    `wind_as_number`: one query, one shape, and two copies of a `GROUP BY` drift.
    """
    rows = (
        await session.execute(
            select(
                Flight.firmware,
                func.min(Flight.flown_on),
                func.max(Flight.flown_on),
                func.count(Flight.id),
            )
            .where(
                Flight.tenant_id == tenant_id,
                Flight.equipment_id == equipment_id,
                Flight.firmware.is_not(None),
            )
            .group_by(Flight.firmware)
            .order_by(func.max(Flight.flown_on).desc(), Flight.firmware)
        )
    ).all()
    # The query already excludes NULL firmware; the filter narrows the column's
    # `str | None` type for the reader, it does not drop rows.
    return [
        FirmwareSighting(firmware=firmware, first_seen_on=first, last_seen_on=last, flights=int(n))
        for firmware, first, last, n in rows
        if firmware is not None
    ]


@router.get("/equipment/{equipment_id}/hours", response_model=AircraftHours)
async def aircraft_hours(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> AircraftHours:
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    total, count, from_log, typed, from_log_flights = await _total_minutes(
        session, principal.tenant_id, equipment_id
    )
    last = (
        await session.execute(
            select(MaintenanceLog)
            .where(
                MaintenanceLog.tenant_id == principal.tenant_id,
                MaintenanceLog.equipment_id == equipment_id,
            )
            .order_by(MaintenanceLog.performed_on.desc(), MaintenanceLog.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    due = False
    if last is not None:
        if last.next_due_date is not None and last.next_due_date <= date.today():
            due = True
        if last.next_due_minutes is not None and total >= last.next_due_minutes:
            due = True
    return AircraftHours(
        equipment_id=equipment_id,
        total_minutes=total,
        flights=count,
        from_log_min=from_log,
        typed_min=typed,
        from_log_flights=from_log_flights,
        next_due_date=last.next_due_date if last else None,
        next_due_minutes=last.next_due_minutes if last else None,
        service_due=due,
        firmware_seen=await firmware_seen(session, principal.tenant_id, equipment_id),
    )


@router.get("/equipment/{equipment_id}/maintenance", response_model=list[MaintenanceOut])
async def list_maintenance(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[MaintenanceLog]:
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    rows = await session.execute(
        select(MaintenanceLog)
        .where(
            MaintenanceLog.tenant_id == principal.tenant_id,
            MaintenanceLog.equipment_id == equipment_id,
        )
        .order_by(MaintenanceLog.performed_on.desc())
    )
    return list(rows.scalars())


async def _validate_repair(
    session: DbSession, tenant_id: str, body: MaintenanceIn, *, locale: Locale
) -> None:
    """That the breakdown this service comes out of exists, belongs to this tenant
    and —what really matters— is OF THE SAME AIRCRAFT.

    Without the last check the bridge would lie in the worst possible way: one
    drone's service could say it came out of another one's breakdown, and then the
    screen that asks «¿aquella reparación incluyó la revisión?» would stop asking
    it on the wrong aircraft. The composite foreign key stops it crossing the
    tenant; the aircraft cannot be stopped by the database without duplicating the
    column, so it is checked here.
    """
    if body.repair_id is None:
        return
    repair = await get_tenant_owned_or_404(session, Repair, tenant_id, body.repair_id)
    if repair.equipment_id != body.equipment_id:
        raise InvalidMaintenance(
            refusal("maintenance.repair_of_another_aircraft", locale),
            code="maintenance.repair_of_another_aircraft",
        )


@router.post("/maintenance", response_model=MaintenanceOut, status_code=201)
async def create_maintenance(
    body: MaintenanceIn, session: DbSession, principal: CurrentPrincipal
) -> MaintenanceLog:
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    await _validate_repair(session, principal.tenant_id, body, locale=principal.locale)
    total, *_ = await _total_minutes(session, principal.tenant_id, body.equipment_id)
    log = MaintenanceLog(tenant_id=principal.tenant_id, total_minutes_at=total, **body.model_dump())
    session.add(log)
    await session.flush()
    return log


@router.patch("/maintenance/{log_id}", response_model=MaintenanceOut)
async def update_maintenance(
    log_id: uuid.UUID, body: MaintenanceIn, session: DbSession, principal: CurrentPrincipal
) -> MaintenanceLog:
    """Correct a maintenance entry.

    `total_minutes_at` is deliberately NOT recomputed: it records the airborne
    time the aircraft had **when the service was done**, so refreshing it while
    fixing a typo would quietly rewrite history into "hours today". It is only
    recomputed when the entry is moved to a different aircraft, because then the
    stored snapshot belongs to something else.
    """
    log = await get_tenant_owned_or_404(session, MaintenanceLog, principal.tenant_id, log_id)
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    await _validate_repair(session, principal.tenant_id, body, locale=principal.locale)
    moved = log.equipment_id != body.equipment_id
    for key, value in body.model_dump().items():
        setattr(log, key, value)
    if moved:
        log.total_minutes_at, *_ = await _total_minutes(
            session, principal.tenant_id, body.equipment_id
        )
    await session.flush()
    return log


@router.delete("/maintenance/{log_id}", status_code=204)
async def delete_maintenance(
    log_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    log = (
        await session.execute(
            select(MaintenanceLog).where(
                MaintenanceLog.id == log_id, MaintenanceLog.tenant_id == principal.tenant_id
            )
        )
    ).scalar_one_or_none()
    if log is None:
        raise NotFoundError("MaintenanceLog", log_id)
    await session.delete(log)
