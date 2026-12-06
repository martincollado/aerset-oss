# SPDX-License-Identifier: AGPL-3.0-or-later
"""Playing a flight back: the telemetry, the events and the photos (issue #243).

Three routes that hang off a `flights` row and serve what a DJI record left
behind. They live apart from `routes/logbook.py` because they answer a different
question: the logbook is what a pilot WRITES, and this is what an aircraft
MEASURED. The logbook's own routes stay readable and this one can be reasoned
about as one surface — «who may see which of these series, and does any of it
cross a studio».

## `replay.v1`, and why the blob is decoded here rather than served raw

`flight_telemetry.blob` is not JSON. `aerset_domain.djilog.encode_replay`
writes `LLR1` + a JSON header + every column back to back in the narrowest type
that does not lose the datum, gzipped — 38 KB for the 4.323-point flight the
issue measured, against 1,6 MB of JSON. So there is nothing to pass through: the
wire format and the stored format are two different things on purpose, and this
route is the one place that turns one into the other (`decode_replay`, which
lives beside the encoder because two halves of one format written in two places
part company).

What IS avoided is the second copy: the body is composed once and gzipped once,
and the response carries `Content-Encoding: gzip` rather than leaving it to a
proxy that may or may not be there. A replay is the largest single body this API
serves and it compresses about 8:1.

## Who may see what, and the ONE series that is not everybody's

#243 decided that the pilot's own position (RCGPS/AppGPS) is kept — it is what
turns VLOS from an assertion into a measurement — and it decided the price:
**a separate blob, deletable on its own, out of the CSV export, and not visible
to the rest of the team.** That last one is enforced here, and the shape of the
rule is deliberately narrow:

- the **owner of the studio** sees it, because somebody has to be able to answer
  for what the studio holds;
- **the person who IMPORTED the record** sees it, because on almost every flight
  that position is their own, and a product that hides somebody's own trace from
  them is not protecting anybody;
- **everybody else in the same studio does not**, and the answer they get is
  `pilot: null` — the same answer a flight that never carried one gives. Not a
  403: refusing out loud would tell a colleague that this flight has a pilot
  trace and who might be in it, which is the thing being protected.

**The second of those three arrived on 2026-09-09 and until then this failed
CLOSED**, which was the safe half of the rule and is worth reading because it is
what the fix had to buy. The rule was always «the author and the owner», and the
author could not be established: `flights` has no column saying who logged a row
(the module header of `routes/logbook.py` argues, correctly, that a flight is
signed by a `crew_members` ficha and not by an account), and migration 0105's
`flight_import_jobs` — which does carry `user_id` — kept no reference to the
flight its confirmation produced, so there was nothing to join. A member who
imported their own record could not see their own trace.

**Migration 0106 is that column** (`flight_import_jobs.flight_id`), written by
`app_confirm_flight_import` in the same statement that marks the job `confirmed`,
and `may_see_the_pilot_series` is where the join happens — one function precisely
so this is one `OR` in one place rather than two conditions that can be relaxed
one at a time.

**The join is on the JOB and not on a column of `flights`, and that is the
narrowest thing that answers the question.** A `flights.created_by` would have
been the obvious shape and it is the wrong one twice over: it would contradict
what `routes/logbook.py` says a flight is signed by, and it would also say «the
author» about a row somebody typed by hand — which has no pilot trace at all, so
the widening would reach rows the rule was never about. What this asks is exactly
«did YOU import the record this trace came out of», and only an import can answer
that.

## The tenant frontier, and why it is written twice

Every statement here carries `tenant_id` in its `WHERE` beside the id, although
RLS already forbids the crossing. That is the house rule — application code
filters, RLS is the backstop and not the excuse — and it matters more here than
usual for the reason `test_logbook_export.py` gives: these are queries that walk
many rows of tables that hang off each other, which is the shape where the
frontier goes down **without raising anything**. There is no `SECURITY DEFINER`
anywhere on this path and there must not be one; nothing here needs to cross a
studio.

## Who can (issue #186 audit)

**Any member**, exactly like the logbook these rows hang off: the flight is the
studio's, and hiding from a pilot what their own aircraft measured would be
hiding the thing the feature exists to show. No plan gate either — the flight
log is free on every plan (`entitlements.py`'s header) and this is that logbook
being read, with no model, no third party and no per-call invoice.

**With ONE exception, and it is a row and not a route**: the pilot's own
position, which only the owner of the studio and the person who imported the
record see. See the section above for why it is that narrow, and for what it
looked like while the second half could not be established.

**And ONE route that is narrower than the rest**: `DELETE …/telemetry`, which
throws the whole black box away. It is the owner's, and the argument is at the
route.

## The photos are served through this router and are NOT signed

`photos[].url` points back at this API, at a route that checks the session and
the tenant before a byte moves. It is `persistence/storage.py`'s rule, written
where the keys are built — «a signed URL that outlives the check is a document
leak waiting to happen» — and a flight's embedded photos are, if anything, worse
than a document: they carry the coordinates and the second of the flight they
were taken at, in their own row. A signed URL with an expiry would still be a URL
that works for whoever holds it, with no session behind it, for as long as it
lasts; `routes/documents.py` and `routes/spots.py` both took this decision before
this file existed, and doing it differently here would be the third pattern for
one question.

**There are TWO doors onto those bytes and ONE mechanism behind them** (#246).
This one asks for a session and a studio; `routes/flight_share.py` asks for a
live token that was minted with `includes_photos` and for nothing else. What
they share is `photo_bytes`: the same `WHERE id = … AND flight_id = … AND
tenant_id = …`, the same store, the same `flight_photo_ghost` and the same 404
sentence when the object is not there. Which caller may ask is the caller's
question; what a photo IS is this file's, and two copies of that answer is one
copy that says 500 where the other says 404.
"""

from __future__ import annotations

import gzip
import json
import uuid

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import StoredFileMissing
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.flight_media import forget_thumbs, media_out, media_rows
from aerset_domain.djilog import REPLAY_CONTRACT, decode_replay
from aerset_domain.enums import MemberRole
from aerset_domain.errors import NotFoundError
from aerset_domain.geotrack import haversine_m
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Flight
from aerset_domain.persistence.storage import ObjetoAusente, get_storage

log = structlog.get_logger(__name__)

router = APIRouter(tags=["replay"])

#: Compression level for the reply. Six and not nine, the same number and the
#: same reason `encode_replay` uses: measured on that replay, nine buys 1,4% of
#: size for 3,5 times the CPU — and unlike the encoder, this one runs on every
#: view rather than once per import.
GZIP_LEVEL = 6


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


async def _flight_or_404(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> Flight:
    return await get_tenant_owned_or_404(session, Flight, tenant_id, flight_id)


async def may_see_the_pilot_series(
    session: DbSession, principal: CurrentPrincipal, flight_id: uuid.UUID
) -> bool:
    """The rule in the module header, in one place so it cannot be half-applied.

    It is a function and not an inline condition because it is asked in three
    places that must never disagree — the telemetry route, which either sends the
    series or does not, the deletion route for the series alone, which is what
    makes «deletable on its own» true, and the deletion route for the whole black
    box. Two copies of an access rule is one copy that gets relaxed.

    `flight_id` was taken and NOT used until 2026-09-09 and stayed in the
    signature on purpose — «the parameter the missing half needs», so that adding
    it later would not mean touching every call site at the moment the rule is
    being WIDENED, which is the worst moment to be editing them. This is that
    later, and the foresight paid: the call sites did not move.

    **The two branches are an `OR` and the order is not cosmetic.** The role is
    already in the principal, so the owner's half costs nothing; the author's half
    is a query, and it only runs for somebody who is not the owner. On the studio
    of one person — which is nearly every studio — this is exactly as expensive as
    it was before the rule widened.

    **ADMIN is not OWNER here**, and that is the narrow reading on purpose: an
    admin can run the studio without being the person who answers for what it
    holds, and `has_at_least` would have quietly folded the two together.

    **The `tenant_id` rides in the `WHERE` even though the FK cannot cross a
    studio** (0106 writes `flight_id` only from inside `app_confirm_flight_import`,
    which checks the tenant itself). It is the house rule, and this is the one
    statement in the file where breaking it would WIDEN an access rule rather than
    return an empty list — the shape that goes wrong silently.

    **A job whose author was deleted grants NOBODY anything, and what makes that
    true is the plain `=`.** `user_id` is `ON DELETE SET NULL` (the trace outlives
    the account, which is deliberate — #184's rule that removing somebody rewrites
    nothing), so those rows carry `NULL`, and in SQL `NULL = anything` is never
    true. Written as `IS NOT DISTINCT FROM` it would still refuse every real
    principal — `Principal.user_id` is a `str` — but it would stop saying so, and
    the comparison is the whole of the guarantee. `test_replay_routes.py` pins the
    property; this comment is why the operator must not be «tidied».

    A defensive `if not principal.user_id: return False` was written here and then
    REMOVED, because it could not fire: an empty string does not match a `NULL`
    either, so the branch was a condition that always came out the same way — the
    decoration `CLAUDE.md` forbids, dressed as caution.
    """
    if principal.role == MemberRole.OWNER:
        return True
    found = (
        await session.execute(
            text(
                "SELECT 1 FROM flight_import_jobs "
                "WHERE flight_id = :f AND tenant_id = :t AND user_id = :u LIMIT 1"
            ),
            {"f": flight_id, "t": principal.tenant_id, "u": principal.user_id},
        )
    ).scalar_one_or_none()
    return found is not None


#: A fix at exactly (0, 0) is not a position, it is the samples before the GPS
#: locked. Both CSV parsers and `djilog` already skip them for the track and the
#: distance, for the reason `flightlog.py` writes down: taking them as good sends
#: the trace to Null Island and turns a 300 m flight into a 5.000 km one.
def _located(lat: float | None, lon: float | None) -> bool:
    return bool(lat or lon)


def _flight_header(flight: Flight, payload: dict) -> dict:
    """The block the screen prints above the map, `ReplayFlight` on the wire.

    **The four figures come off the ROW when the row has them, and the last two
    are computed HERE only for the flights that predate 0109.** `max_altitude_m`
    and `max_distance_m` are stored, so they are read: they are what the logbook
    lists and what the flight sheet prints, and a header that recomputed them
    could disagree with the piece of paper somebody just handed over. Since 0109
    the same holds for `travelled_m` and `max_speed_kmh` — `logbook.py` copies
    them onto the flight at import time, and the CSV export prints THOSE. A flight
    imported before that migration has NULLs there, and for it the only honest
    source left is the track itself: the SAME numbers the map is drawn from, which
    is the argument `flightlog.py` already makes for measuring the distance over
    the coordinates rather than trusting the file's own column.

    `home` is the take-off point, i.e. the first sample that HAS a position. The
    map draws the house there, so a (0, 0) taken as good would put it in the Gulf
    of Guinea and stretch the ribbon across an ocean.

    **`firmware` and `app_version` travel because they CANNOT be derived (issue
    #254).** Every other figure this screen prints it can work out from the
    series, and those two only exist on the row (migration 0105, out of the DJI
    record's own header). They are the first question anybody asks after «which
    airframe» when reading a flight for an incident — what was flying it and what
    recorded it — and no amount of telemetry answers either. `NULL` across the
    pair is the normal state: a hand-typed row and a CSV import both leave it,
    and the screen prints the dash rather than a zero.

    Nothing else was added, and that is a decision rather than an omission. The
    other candidates of #254 — the fewest satellites, the peak pack temperature,
    the steepest climb, the link losses, the returns home, the time per flight
    mode — are all IN the payload already, so putting them here would be a second
    copy of a fact the samples carry, free to disagree with the graph drawn right
    under it. They are measured in the browser (`lib/replay/analysis.ts`).
    """
    lat = payload.get("lat") or []
    lon = payload.get("lon") or []
    speeds = (payload.get("series") or {}).get("speed") or []

    home = None
    travelled = 0.0
    previous: tuple[float, float] | None = None
    for a, b in zip(lat, lon, strict=False):
        if not _located(a, b):
            continue
        if home is None:
            home = {"lat": a, "lon": b}
        if previous is not None:
            travelled += haversine_m(previous[0], previous[1], a, b)
        previous = (a, b)

    top = max((v for v in speeds if v is not None), default=None)
    return {
        "id": str(flight.id),
        "flown_on": flight.flown_on.isoformat(),
        "start_time": flight.start_time.strftime("%H:%M") if flight.start_time else None,
        "duration_min": flight.duration_min,
        "aircraft_name": flight.aircraft_name,
        "aircraft_sn": flight.aircraft_sn,
        # Above the TAKE-OFF point and never above sea level. `altitude` IS in the
        # series because the 3D map needs it to lay the ribbon over the terrain,
        # and it is deliberately not one of these figures: ADR-026's rule is that
        # a number reading as aeronautical without being one is worse than none.
        "max_altitude_m": flight.max_altitude_m,
        "max_distance_m": flight.max_distance_m,
        "travelled_m": (
            flight.travelled_m
            if flight.travelled_m is not None
            else (round(travelled) if previous is not None else None)
        ),
        "max_speed_kmh": (
            flight.max_speed_kmh
            if flight.max_speed_kmh is not None
            else (round(top * 3.6, 1) if top is not None else None)
        ),
        "home": home,
        "photo_count": flight.photo_count,
        "video_seconds": flight.video_seconds,
        # The two the series cannot answer. See the docstring.
        "firmware": flight.firmware,
        "app_version": flight.app_version,
    }


def _flight_mode(t_ms: list[int], events: list[dict]) -> dict:
    """Which mode the aircraft was in at each sample, as labels plus an index.

    **It is rebuilt from the EVENTS and is not a stored column**, because there
    is no per-sample mode in the blob: `djilog._SERIES` carries numbers, and a
    mode is a name that holds until the next one. Storing 4.323 strings to say
    what six labels and a step function say would be the thing the columnar wire
    format exists to avoid — and it would be a second copy of a fact
    `flight_events` already holds, free to drift.

    A sample before the first mode event points at label 0 rather than at
    nothing: the index is a `number[]` on the wire and a `null` in it would make
    the screen branch on every sample of the scrub. Flights start with
    `EngineStart`, so in practice there is nothing before the first mark.
    """
    marks = sorted(
        ((e["t_ms"], e["code"]) for e in events if e["kind"] == "flight_mode" and e["code"]),
        key=lambda m: m[0],
    )
    # Sorted, so the labels do not move between two readings of the same flight —
    # an index into a list built in encounter order changes meaning the day an
    # event is added.
    labels = sorted({code for _, code in marks})
    if not labels:
        return {"labels": [], "index": []}

    position = {label: i for i, label in enumerate(labels)}
    index: list[int] = []
    current = 0
    next_mark = 0
    for t in t_ms:
        while next_mark < len(marks) and marks[next_mark][0] <= t:
            current = position[marks[next_mark][1]]
            next_mark += 1
        index.append(current)
    return {"labels": labels, "index": index}


#: The two series that are FLAGS and not measurements. `djilog` stores them as
#: `u8` because that is what fits, and `decode_replay` divides by the scale, so
#: they come back as `1.0`/`0.0`. The wire contract says `boolean`, and the
#: difference is not cosmetic: a screen that asks `=== true` sees every frame as
#: «no photo» and the markers vanish, with nothing to show for it.
_FLAG_SERIES = ("isPhoto", "isVideo")


def _flags_are_booleans(series: dict) -> None:
    for name in _FLAG_SERIES:
        values = series.get(name)
        if values is not None:
            series[name] = [None if v is None else bool(v) for v in values]


@router.get(
    "/flights/{flight_id}/telemetry",
    responses={200: {"content": {"application/json": {}}}},
)
async def flight_telemetry(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """The whole `replay.v1` document for one flight, gzipped.

    **404 and not an empty document when there is no telemetry.** A flight typed
    by hand, or imported from a CSV, has none — that is the normal state of most
    of this table — and answering `{"point_count": 0}` would make the screen draw
    an empty map instead of not offering the replay at all. The two are different
    facts and the status code is where they are told apart.

    **`Cache-Control: no-store`, like the flight sheet and for a harder reason.**
    This is a movement record: where somebody was, to the second, for a whole
    flight. It is not a projection that can go stale, it is a body that must not
    be sitting in an intermediate cache at all.
    """
    flight = await _flight_or_404(session, principal.tenant_id, flight_id)

    row = (
        (
            await session.execute(
                text(
                    "SELECT sample_hz, point_count, blob, pilot_blob FROM flight_telemetry "
                    "WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("FlightTelemetry", flight_id)

    payload = decode_replay(bytes(row["blob"]))
    payload["contract"] = REPLAY_CONTRACT

    events = await _events(session, principal.tenant_id, flight_id)
    payload["events"] = events
    payload["photos"] = await _photos(session, principal.tenant_id, flight_id)
    # The files of the CARD a person matched to this flight (0155). Inside the
    # replay and not only at `GET …/media`, for `events`' reason: the screen
    # fetches one body once, and this list is small — rows and no bytes.
    payload["media"] = [
        media_out(r, flight_id) for r in await media_rows(session, principal.tenant_id, flight_id)
    ]
    payload["flight_mode"] = _flight_mode(payload.get("t_ms") or [], events)
    payload["flight"] = _flight_header(flight, payload)
    _flags_are_booleans(payload.get("series") or {})

    pilot = None
    if row["pilot_blob"] is not None and await may_see_the_pilot_series(
        session, principal, flight_id
    ):
        decoded = decode_replay(bytes(row["pilot_blob"]))
        # Only the two columns, deliberately: the pilot's blob is written by the
        # same encoder, so it also carries a `t_ms` — and publishing the whole
        # decoded object would put whatever a future column added to it on the
        # wire without anybody choosing to.
        pilot = {"lat": decoded.get("lat", []), "lon": decoded.get("lon", [])}
    payload["pilot"] = pilot

    body = gzip.compress(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(),
        compresslevel=GZIP_LEVEL,
    )
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Encoding": "gzip",
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            # It is the same body for every reader of the same studio EXCEPT for
            # the pilot series, so a cache keyed on the URL alone would serve one
            # colleague's answer to another. `no-store` already forbids that;
            # this is the belt, for the intermediary that honours one and not the
            # other.
            "Vary": "Accept-Encoding, Cookie, Authorization",
        },
    )


class EventOut(BaseModel):
    t_ms: int
    kind: str
    severity: str
    code: str
    message: str


class PhotoOut(BaseModel):
    id: uuid.UUID
    t_ms: int | None
    lat: float | None
    lon: float | None
    #: Where to fetch the JPEG. A path on this API and never a signed URL — see
    #: the module header. It is served relative so it works behind whichever
    #: hostname the web is proxying from, which is the shape the rest of the
    #: product's `href` fields already use.
    url: str


async def _events(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list[dict]:
    rows = await session.execute(
        text(
            "SELECT t_ms, kind, severity, code, message FROM flight_events "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, kind"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    return [dict(r) for r in rows.mappings()]


async def _photos(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list[dict]:
    rows = await session.execute(
        text(
            "SELECT id, t_ms, lat, lon FROM flight_photos "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms NULLS LAST, id"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    return [
        {
            "id": str(r["id"]),
            "t_ms": r["t_ms"],
            "lat": float(r["lat"]) if r["lat"] is not None else None,
            "lon": float(r["lon"]) if r["lon"] is not None else None,
            "url": f"/v1/flights/{flight_id}/photos/{r['id']}",
        }
        for r in rows.mappings()
    ]


@router.get("/flights/{flight_id}/events", response_model=list[EventOut])
async def flight_events(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[dict]:
    """The events, on their own, for the timeline beside the map.

    They are also inside `replay.v1`, and that is not duplication for its own
    sake: the replay is one large body a screen fetches once, and this is the
    small one a list, an export or a future notification wants without pulling
    four thousand samples with it. One query, one order, one shape — the row's,
    not a second projection of it.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    return await _events(session, principal.tenant_id, flight_id)


@router.get("/flights/{flight_id}/photos", response_model=list[PhotoOut])
async def flight_photos(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[dict]:
    """The photos the record carried, with when and where — and no bytes."""
    await _flight_or_404(session, principal.tenant_id, flight_id)
    return await _photos(session, principal.tenant_id, flight_id)


async def photo_bytes(
    session: DbSession,
    tenant_id: str,
    flight_id: uuid.UUID,
    photo_id: uuid.UUID,
    locale: Locale = DEFAULT_LOCALE,
) -> bytes:
    """The JPEG behind one `flight_photos` row, or a 404 with a reason.

    It is a FUNCTION and not the body of the route below because there are two
    doors onto the same bytes and there must be one mechanism behind them: this
    one, which asks for a session and a studio, and the public one in
    `routes/flight_share.py`, which asks for a live token that was minted with
    `includes_photos`. What they do NOT differ in is what happens once the row is
    found — the same key, the same store, the same sentence for a ghost — and two
    copies of that is one copy that answers 500 where the other answers 404.

    The caller establishes WHO may ask. This establishes only that the row
    belongs to the flight and to the studio, which is the frontier written twice
    everywhere in this file.
    """
    key = (
        await session.execute(
            text(
                "SELECT storage_key FROM flight_photos "
                "WHERE id = :p AND flight_id = :f AND tenant_id = :t"
            ),
            {"p": photo_id, "f": flight_id, "t": tenant_id},
        )
    ).scalar_one_or_none()
    if key is None:
        raise NotFoundError("FlightPhoto", photo_id)

    try:
        return await _storage().get(key)
    except ObjetoAusente as exc:
        # Same word, same fields and same `store` as the worker's nightly sweep
        # (`storage_orphans_found` / `storage_ghosts_found`), so one search finds
        # the ones a sweep found and the ones somebody found by opening a replay.
        log.error(
            "flight_photo_ghost",
            store="documents",
            flight=str(flight_id),
            photo=str(photo_id),
            key=key,
        )
        raise StoredFileMissing(
            refusal("stored_file.flight_photo_missing", locale),
            code="stored_file.flight_photo_missing",
        ) from exc


def photo_response(data: bytes) -> Response:
    """The JPEG, with the headers a private image gets.

    `no-store` and not a private max-age: an embedded photo carries the second of
    the flight it was taken at and the coordinates it was taken from, in its own
    row, and the module header says why none of that may sit in an intermediate
    cache. The screen that shows it holds the decoded image in the page for as
    long as the viewer is open, so re-reading is a click and not a scroll.
    """
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "Vary": "Cookie, Authorization"},
    )


@router.get(
    "/flights/{flight_id}/photos/{photo_id}",
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def flight_photo_file(
    flight_id: uuid.UUID,
    photo_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> Response:
    """The JPEG. The session and the studio are checked before a byte moves.

    **A ghost is a 404 with its own sentence and never a 500**, which is the
    decision issue #129 took for the catalog photo, #172 for the corpus and
    2026-08-14 for a tenant's own papers. The row exists and the object does not:
    that is not «we are broken», and answering 500 sends whoever reads it to look
    for a fault that is not there. `ObjetoAusente` and never an `except
    Exception`: a bucket falling over answered as «that photo is gone» hides an
    outage behind thirty-eight ordinary cases.

    The sentence is composed in the member's language (`stored_file.flight_photo_missing`,
    the i18n audit of 2026-10-31): it was a debt shared with `download_document`
    while a 404's body was a bare `HTTPException`, and both now raise
    `StoredFileMissing`, which is keyed and swept. The shared link's door
    (`routes/flight_share.py`) passes no language and answers Spanish, as every
    `/p/*` page does.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    return photo_response(
        await photo_bytes(session, principal.tenant_id, flight_id, photo_id, principal.locale)
    )


async def _forget_the_objects(keys: list[str], *, flight_id: uuid.UUID) -> None:
    """The JPEGs, after their rows. **An outage here is an orphan and not a 500.**

    Pulled out of `delete_the_black_box` when the photo routes arrived, because
    the three deletions have to fail the same way: the rows are already gone,
    which is what was asked, and answering 500 over a bucket that is down would
    say the deletion did not happen when it did. What is left behind is an object
    with no row — an orphan — and `stored_objects` (0105) names `flight_photos`,
    so the nightly sweep finds it. Said out loud all the same: a sweep tomorrow is
    not the same as a line today.

    The vocabulary is the sweep's own — `store`, `kind` — so one search finds the
    orphans a sweep found and the ones somebody made by pressing delete.
    """
    if not keys:
        return
    store = _storage()
    for key in keys:
        try:
            await store.delete(key)
        except Exception:
            # `delete` is idempotent in both backends since 2026-08-16, so what
            # arrives here is a real outage and the object is a real orphan.
            log.exception(
                "flight_photo_orphan",
                store="documents",
                kind="flight_photos",
                flight=str(flight_id),
                key=key,
            )


@router.delete("/flights/{flight_id}/photos", status_code=204)
async def delete_the_photos(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Throw away the frames the record carried, and keep everything else.

    ## The third size of «delete», and the sizes are the whole point (issue #248)

    There were two: the flight (`DELETE /v1/flights/{id}`, which takes the hours
    the maintenance book counts) and the black box (`…/telemetry`, which takes four
    thousand positions, the events and the photos with them). Neither of them is
    «I do not want the PHOTOS of this flight kept», and that is a request somebody
    makes for a reason the other two cannot serve: a frame carries a face, a plate
    or a client's site, and the track it was taken on is evidence the pilot wants.

    So the photos leave on their own. The telemetry stays, the events stay, the
    replay still plays — it simply has no thumbnails on it any more.

    ## The OWNER's, exactly like the black box

    `may_see_the_pilot_series`: the studio's owner, or the person who imported the
    record. Any member may LOOK at these photos, and that asymmetry is deliberate
    and argued at `delete_the_black_box` — reading is recoverable and this is not,
    and a colleague who cannot see the pilot trace must not be able to destroy
    what the flight left behind.

    404 and not 403 for whoever may not, for the reason this whole file gives.

    ## Idempotent, and the ORDER is what makes the 204 honest

    A flight with no photos answers 204; a flight of another studio is a 404. The
    ROWS go first and the OBJECTS second, which is the order `app_delete_account`,
    `delete_spot` and the black box already follow: what must never exist is a row
    promising an object that is not there.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    if not await may_see_the_pilot_series(session, principal, flight_id):
        raise NotFoundError("FlightPhoto", flight_id)

    # The keys BEFORE the rows are gone: afterwards there is nothing left to
    # recognise the objects by.
    keys = list(
        (
            await session.execute(
                text(
                    "SELECT storage_key FROM flight_photos "
                    "WHERE flight_id = :f AND tenant_id = :t AND storage_key IS NOT NULL"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        ).scalars()
    )
    gone = await session.execute(
        text("DELETE FROM flight_photos WHERE flight_id = :f AND tenant_id = :t RETURNING 1"),
        {"f": flight_id, "t": principal.tenant_id},
    )
    log.info(
        "flight_photos_deleted",
        flight=str(flight_id),
        photos=len(gone.all()),
        objects=len(keys),
    )
    await _forget_the_objects(keys, flight_id=flight_id)


@router.delete("/flights/{flight_id}/photos/{photo_id}", status_code=204)
async def delete_one_photo(
    flight_id: uuid.UUID,
    photo_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    """ONE frame. The finest cut there is, and the one somebody actually asks for.

    A record brings back everything the camera shot, and it is usually one of them
    that should not be kept — the shot with the neighbour in it, the one that names
    a client. Making that person delete the other eleven, or the whole black box,
    to remove one is the shape of «delete» that ends with people not deleting
    anything.

    ## A photo that is not there is a 404, and that is NOT the sibling's rule

    `DELETE …/photos` is idempotent because it names a SET, and an empty set is a
    legitimate end state. This one names one ROW, exactly as `GET …/photos/{id}`
    does, and an address that names nothing is an address that is wrong — so it
    answers the way that GET answers, with the same noun. Another studio's photo
    is the same 404, which is what makes the two indistinguishable from outside.

    Same permission as the two above, and the row and then the object, in that
    order.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    if not await may_see_the_pilot_series(session, principal, flight_id):
        raise NotFoundError("FlightPhoto", photo_id)

    key = (
        await session.execute(
            text(
                "DELETE FROM flight_photos "
                "WHERE id = :p AND flight_id = :f AND tenant_id = :t "
                "RETURNING storage_key"
            ),
            {"p": photo_id, "f": flight_id, "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if key is None:
        # Nothing was deleted, so there is nothing to say happened. The `DELETE`
        # and the existence check are ONE statement on purpose: asking first and
        # deleting afterwards is two answers about a row that can change in
        # between, and `RETURNING` gives both from one.
        raise NotFoundError("FlightPhoto", photo_id)

    log.info("flight_photo_deleted", flight=str(flight_id), photo=str(photo_id))
    await _forget_the_objects([key], flight_id=flight_id)


@router.delete("/flights/{flight_id}/telemetry", status_code=204)
async def delete_the_black_box(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Throw away what the aircraft measured, and KEEP THE FLIGHT.

    The logbook row stays: it is what the maintenance book counts hours from, so
    deleting a replay must not move the date of an aircraft's next service. What
    goes is the black box — the telemetry (both blobs), the events, the photo rows
    and the JPEGs behind them.

    ## Why this exists at all, next to `DELETE /v1/flights/{id}`

    Deleting the flight already takes all of this with it, by cascade. What it also
    takes is the hours, the aircraft, the shoot and the place, which is the whole
    of what a person typed — so «I do not want four thousand positions of mine kept
    for ever» had exactly one exit, and that exit destroyed the record the pilot
    is required to keep. Those are two different intents and they now have two
    addresses.

    ## The OWNER's, and this is narrower than reading

    Any member may open a replay; only the owner may delete one. The asymmetry is
    the same one `delete_the_pilot_series` argues one floor down and it bites
    harder here: a colleague who cannot see the pilot trace could destroy the
    evidence of a VLOS distance, and the rest of the black box with it, without
    ever having been allowed to look at it. Reading is recoverable; this is not.
    **It goes through `may_see_the_pilot_series`** rather than a fresh role check,
    so the author of the import can also delete what their own import produced —
    one rule, three call sites, and no fourth copy to relax.

    404 and not 403 for whoever may not, for the reason the whole file gives: a
    refusal confirms there is something there.

    ## Idempotent, and the ORDER is what makes the 204 honest

    A flight whose black box is already gone answers 204; a flight of another
    studio is still a 404. **The rows go first and the objects second**, which is
    the order `app_delete_account` and `delete_spot` follow and for the same
    reason: the state that must never exist is a row promising an object that is
    not there. The state this order does allow is an object with no row — an
    orphan, which the nightly sweep finds and names — and it is logged at ERROR
    with the same vocabulary that sweep uses, `store` and `kind`, so one search
    finds the ones a sweep found and the ones somebody found by pressing delete.

    A storage blackout therefore does NOT turn a 204 into a 500: the rows are gone,
    which is what was asked, and lying about that would be worse than the orphan.
    Same decision `_delete_or_orphan` took for a spot's media.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    if not await may_see_the_pilot_series(session, principal, flight_id):
        raise NotFoundError("FlightTelemetry", flight_id)

    # The photo keys BEFORE the rows are gone, because afterwards there is nothing
    # left to recognise the objects by. Same order as `app_delete_account`.
    keys = list(
        (
            await session.execute(
                text(
                    "SELECT storage_key FROM flight_photos "
                    "WHERE flight_id = :f AND tenant_id = :t AND storage_key IS NOT NULL"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        ).scalars()
    )

    # The thumbnails of the card's files too (0155): `t_ms`, a place and a
    # picture of where somebody was — «throw away what the aircraft measured»
    # cannot keep the positions it was laid over.
    thumb_keys = list(
        (
            await session.execute(
                text(
                    "SELECT thumb_key FROM flight_media "
                    "WHERE flight_id = :f AND tenant_id = :t AND thumb_key IS NOT NULL"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        ).scalars()
    )

    # Three statements and not one `WITH`: each table is its own fact, and a
    # constraint violation in one would otherwise name the wrong statement. All
    # three carry `tenant_id` beside the id — the house rule, and here the deletes
    # walk rows of tables that hang off each other, which is the shape where the
    # frontier goes down without raising anything.
    #
    # `RETURNING 1` and not `rowcount`, and it is not a preference: `rowcount` is
    # not on the type SQLAlchemy declares for `execute`, so reading it is the
    # unjustifiable attribute access `test_attribute_access.py` exists to catch —
    # the shape of the f4.4 half-rename. This counts rows the driver really
    # returned.
    # **`flight_context` is in this list since 2026-09-09 (#244), and it is not
    # bookkeeping.** That row is the record of a consultation ABOUT this track, and
    # its terrain section carries up to a hundred `lat`/`lon` samples of it. Leaving
    # it behind would mean «throw away four thousand positions of mine» kept a
    # hundred of them, which is the promise this route exists to keep broken in the
    # quietest possible way. The flight itself still stays: the logbook row is what
    # the maintenance book counts hours from.
    deleted = {}
    for table in (
        "flight_events",
        "flight_photos",
        "flight_media",
        "flight_context",
        "flight_telemetry",
    ):
        gone = await session.execute(
            text(f"DELETE FROM {table} WHERE flight_id = :f AND tenant_id = :t RETURNING 1"),
            {"f": flight_id, "t": principal.tenant_id},
        )
        deleted[table] = len(gone.all())

    log.info(
        "flight_black_box_deleted",
        flight=str(flight_id),
        events=deleted["flight_events"],
        photos=deleted["flight_photos"],
        media=deleted["flight_media"],
        context=deleted["flight_context"],
        telemetry=deleted["flight_telemetry"],
        objects=len(keys),
    )

    # The objects, through the same three lines the two photo routes use
    # (`_forget_the_objects`): a bucket that is down leaves an orphan and never a
    # 500, and the orphan is logged in the nightly sweep's own vocabulary.
    # Rows first, COMMIT, then the bucket: an object is never deleted for a row a
    # failed commit would bring back (chapter «El borrado, medido»).
    await session.commit()
    await _forget_the_objects(keys, flight_id=flight_id)
    await forget_thumbs(thumb_keys, flight_id=flight_id)


@router.delete("/flights/{flight_id}/telemetry/pilot", status_code=204)
async def delete_the_pilot_series(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Erase the pilot's own positions, and nothing else.

    This is what makes «a separate blob» a promise rather than a schema detail:
    #243 kept the series on the condition that it could be deleted on its own,
    and a column somebody has to write SQL to clear is not that.

    **Whoever may SEE it may delete it**, and no wider: the owner of the studio
    and the person who imported the record. Letting the rest of the team delete
    it would let a colleague destroy the evidence of a VLOS distance they were
    not allowed to look at — which is a worse power than reading it.

    **That sentence was written before it was true and is true since 2026-09-09.**
    Until migration 0106 there was no way to establish who imported a record, so
    `may_see_the_pilot_series` answered on the role alone and this docstring
    described a rule one branch wider than the code — the kind of drift this
    repository treats as worse than no note, because a reader leans on it.

    Idempotent: a flight whose series is already gone answers 204. A state you
    can reach twice is not the same thing as an address that is wrong, which is
    why a flight of another studio is still a 404.
    """
    await _flight_or_404(session, principal.tenant_id, flight_id)
    if not await may_see_the_pilot_series(session, principal, flight_id):
        # 404 and not 403, for the same reason the series comes back as `null`:
        # a refusal would confirm there is one.
        raise NotFoundError("FlightPilotSeries", flight_id)
    await session.execute(
        text(
            "UPDATE flight_telemetry SET pilot_blob = NULL WHERE flight_id = :f AND tenant_id = :t"
        ),
        {"f": flight_id, "t": principal.tenant_id},
    )
