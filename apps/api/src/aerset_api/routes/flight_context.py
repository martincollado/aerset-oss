# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the platform knows about a flight it did not measure (issue #244).

`routes/replay.py` serves what the aircraft MEASURED. This serves the other half:
the same flight crossed with what Aerset already computes for a point and a
window — ENAIRE's UAS zones, the NOTAM the feed still holds, MITECO's protected
spaces and their managers, the height limit of the point against the height
actually flown, the ground and the surveyed obstacles under the track, and the
weather and the planetary Kp of that day.

**It is a visor de logs' blind spot and it is the whole of phase 3**: a log viewer
shows a flight; this shows an operation.

## Two addresses, and the SECOND one is the only writer

- `GET  /v1/flights/{id}/context` reads the stored row. **404 when there is none**,
  which is the same answer `GET …/telemetry` gives for a flight with no black box
  and for the same reason: «nobody has crossed this flight yet» and «we crossed it
  and half of it could not be established» are different facts, and a 200 carrying
  eight empty sections would make the screen paint an answer where there is none.
  `lib/replay/context.ts` reads exactly that distinction — an absent envelope is
  `pending` and offers the button, a present one with `available: false` is
  `unavailable` and prints the reason.
- `POST /v1/flights/{id}/context/recompute` computes it and stores it, the first
  time included.

**One writer and not two, and the naming is the price of that.** «Recompute» also
being the first computation reads slightly off; the alternative was a GET that
reaches six external services on a cache miss, i.e. six provider calls that a
preloading browser, a crawler or a retry multiplies, and two places where the
provider limiter would have to be respected. A GET in this product does not spend
somebody else's quota.

## Why the row exists at all, and it is NOT a cache

Because one of the sources cannot be asked again, and that is measured rather than
assumed. ENAIRE's UAS NOTAM feed publishes only what is still in force: on
2026-09-08 the whole layer held **823 NOTAMs and not one of them lapsed** — the
earliest end of validity was six minutes after the measurement. So whatever was in
force during a flight and has expired since is in no source we have, and the only
way for that datum to exist tomorrow is to have written it down today. A cache can
be thrown away; this is the record of a consultation, with its date.

## The COST of one flight, measured and not estimated

Six outbound calls, of which **two are billable**:

| call | what for | measured |
|---|---|---|
| ENAIRE `ZGUAS_Aero`, polyline | the zones the track crosses | 18,5 KB · 0,35 s · 4 zones |
| ENAIRE NOTAM UAS, polyline | what the feed still holds | 15,8 KB · 0,16 s · 5 NOTAMs |
| ENAIRE obstacles, polyline + 500 m | what stood beside the track | 4,4 KB · 0,26 s · 19 obstacles |
| Open-Meteo elevation, ≤100 points | the ground under it | 1 call · `TERRAIN_ELEVATION` |
| Open-Meteo forecast, one PAST day | the weather at that hour | 1 call · `WEATHER_ARCHIVE` |
| GFZ Kp JSON, one day | the planetary Kp | 365 bytes · 0,36 s |

Plus **one** SQL query for the protected spaces, which is ours.

**The polyline is what makes it six and not six hundred.** The obvious shape is a
point query per sample — `/v1/geo/airspace` is a point endpoint — which for a
42-sample track is 42 calls to each of three services. ArcGIS accepts
`esriGeometryPolyline` with `spatialRel=esriSpatialRelIntersects`, so the whole
track goes out in one request and the per-sample question («which stretch of the
flight was inside this zone») is answered locally against the rings it returns.
That is why the zones are asked for WITH geometry here and without it in
`geo.py`: there the polygon would be bytes nobody draws, here it is the stretch.

**Neither Open-Meteo call is a loop either**, and the cap on samples is theirs and
not ours: the elevation endpoint accepts 100 coordinates and answers HTTP 400 for
101 (measured). `flight_context.MAX_SAMPLES` is that number, and the sampling step
widens rather than truncating the tail when a long flight would exceed it.

## What comes back `available: false`, and it is not a failure list

Four of them are properties of the sources and will not change by retrying:

1. **The zones are TODAY's.** ENAIRE publishes no temporal validity per zone —
   measured over all **1.678** rows of the layer: `validFrom`, `validTo`,
   `startDateTime`, `endDateTime`, `startTime`, `endTime` and `limitedApplicability`
   are empty in every one, and `day` is `ANY` in every one. The only date it
   publishes is `updateDateTime`, which is when the record was last edited. So the
   section is `available: true` **and carries a reason anyway**
   (`ZONES_PUBLISHED_TODAY`): what it answers is «the zones published today», and a
   section that did not say which of the two it is would be answering a question
   nobody asked.
2. **The NOTAM list is incomplete by construction** — the measurement above. It
   comes back `available: false` with `partial: true`, and the NOTAMs it does carry
   are the ones `assess_notam()` says covered the real window: those are verified
   true positives, because a published validity period that spans the flight is a
   fact. What is unknowable is what has lapsed, and that is exactly what the
   `available: false` says.
3. **`max_allowed_height_m` and `go_home_height_m` are always `null`.** The DJI
   record carries them and `djilog._SERIES` does not keep them, so no row of ours
   holds them. Printing our own 120 under a label that says «what the aircraft
   thought its limit was» would be inventing a measurement, so the figure stays
   null and the section says why.
4. **`visibility_m` and `precipitation_probability` are always `null`.** Measured
   against the archive: unit `undefined` and 24 of 24 hours null, while
   temperature, wind, gusts, precipitation and cloud cover come back complete.
   They are forecast-only variables. The first of those two is the one weather
   threshold in this product with a regulatory anchor (`flight_conditions`'s 5 km),
   so its absence is worth saying out loud rather than rendering as a blank.

## `assess()` is NOT run over the historical weather, and that is a decision

`flight_conditions.assess()` exists to help decide whether to go out. Run over a
flight that already happened it produces «these conditions were outside the generic
envelope», which is a verdict on a flight already flown — the exact shape #223
forbids, and the shape a screen would print under a heading with somebody's name on
it. So the figures travel and the judgement does not. It is the same line
`geomagnetic.py` already draws for Kp: the measurement, its scale, and no traffic
light in front of it.

## The frontier, written twice on purpose

Every statement carries `tenant_id` in its `WHERE` beside the id although RLS
already forbids the crossing — the house rule, and it matters here for the reason
`replay.py` gives about the same tables: these are queries that walk rows of tables
hanging off each other, which is the shape where the frontier goes down **without
raising anything**. There is no `SECURITY DEFINER` on this path and there must not
be one; nothing here crosses a studio.

## Who can (issue #186 audit)

**Any member**, for reading and for recomputing, exactly like the replay these rows
hang off and the logbook under it. No plan gate: `entitlements.py` has said from its
first line that the flight logbook is free on every plan, and charging to find out
whether a flight you already made was inside a zone would be charging for the one
thing that helps somebody fly better next time.

The recompute spends provider calls, and what bounds it is the limiter that already
exists rather than a role: `_open_meteo` brakes per tenant on the two billable
calls (`WEATHER_PER_MINUTE` / `WEATHER_PER_HOUR`), which is where #88 decided the
bar belongs — at the exit, because that is what the provider counts.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, date, datetime

import httpx2
import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded

# The three point services and their attribution, plus the two helpers that hold
# rules this file must not restate: which civil time a Spanish coordinate keeps,
# and how the shoot's hours become UTC instants (including the window that runs
# past midnight). Imported and NOT copied: `_flight_window` is where the
# two-hour mistake `notam.py`'s header describes was fixed once.
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.geo import (
    ATTRIBUTION as MITECO_ATTRIBUTION,
)
from aerset_api.routes.geo import (
    ENAIRE_ATTRIBUTION,
    ENAIRE_NOTAM_URL,
    ENAIRE_OBSTACLES_URL,
    ENAIRE_VIEWER,
    ENAIRE_ZONES_URL,
    OPEN_METEO_ELEVATION_URL,
    TERRAIN_ATTRIBUTION,
    _flight_window,
    _limit_of,
    _notam_instant,
    _open_meteo,
)
from aerset_api.tenancy import TERRAIN_ELEVATION, WEATHER_ARCHIVE
from aerset_domain import flight_context as ctx
from aerset_domain.djilog import decode_replay
from aerset_domain.errors import NotFoundError
from aerset_domain.geomagnetic import storm_scale
from aerset_domain.geotrack import decode_polyline
from aerset_domain.messages import context_reason
from aerset_domain.notam import NotamRecord, assess_notam
from aerset_domain.notam_notes import notam_notes
from aerset_domain.persistence.models import Flight
from aerset_domain.scene3d import zone_name

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-context"])

#: Seconds. Generous next to `geo.py`'s 15 because this is not somebody waiting on
#: a map: it is a crossing that runs once per flight and whose answer is stored, so
#: a slow provider costs latency on one request instead of a section that will read
#: `unreachable` for ever in a row nobody recomputes.
TIMEOUT_SECONDS = 25


def _client() -> httpx2.AsyncClient:
    """The ONE place this file constructs an HTTP client.

    A named function and not `httpx2.AsyncClient(...)` inline, for a reason that is
    about the tests and is not cosmetic. `test_meteo_usage.py` had to keep a
    `_RealClient` reference at import time because substituting
    `geo.httpx2.AsyncClient` replaces the attribute on the SHARED `httpx2` module —
    so the test's own ASGI client gets replaced too, and the failure is an
    `AttributeError` on `post` in a file that never mentioned `post`. With one
    construction site there is one thing to substitute and nothing global is
    touched, which is also why the timeout can only be set in one place.
    """
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


# ---------------------------------------------------------------------------
# The Kp ARCHIVE, which is a different source from the one `geomagnetic.py` reads
# ---------------------------------------------------------------------------
#
# `aerset_api.geomagnetic` reads NOAA SWPC's `noaa-planetary-k-index.json`, and
# that endpoint is a WINDOW and not an archive: measured on 2026-09-08 it carried
# **62 three-hour records, from 2026-09-01T00:00 to 2026-09-08T18:00**, i.e. about
# 7,75 days. For a flight older than a week it publishes nothing at all, so «use
# the one we already have» was not an option and the honest exits were two: report
# the section unavailable, or find the archive.
#
# The archive exists, it is small, and its licence is explicit. GFZ Helmholtz
# Centre for Geosciences publishes the definitive Kp series since 1932 both as a
# 16,6 MB text file and as a JSON web service that answers one day in **365 bytes
# and 0,36 s** (measured), carrying `meta.license` and `meta.source` inside the
# payload and a `status` of `def`/`prel` per interval — so «definitive or
# preliminary» is a fact the response gives us rather than one we would have to
# guess. Downloading the 16 MB file per flight was never on the table.
#
# LICENCE, read before a line of this was written, the discipline of MITECO
# (ADR-013), Open-Meteo (#182) and NOAA (#240): **CC BY 4.0**, stated in the
# payload's own `meta.license` and in the header of the distributed file.
# Commercial use is allowed; attribution and the citation are the condition, so
# both travel inside the section's `sources` and are not a footer somebody may
# forget to paint.
KP_ARCHIVE_URL = "https://kp.gfz.de/app/json/"
KP_ARCHIVE_ATTRIBUTION = "Índice Kp (archivo): GFZ, Observatorio Geomagnético de Niemegk"
#: The citation CC BY 4.0 asks for, printed as the source's name asks and never
#: paraphrased: it is a bibliographic reference and a translation of one is a
#: different reference.
KP_ARCHIVE_CITATION = (
    "Matzka, J., Stolle, C., Yamazaki, Y., Bronkalla, O. & Morschhauser, A. (2021), "
    "Space Weather, doi:10.1029/2020SW002641"
)

#: The weather of a PAST day comes from the FORECAST endpoint, and not from the
#: Historical Weather API — and that is the finding that priced this section at
#: zero instead of at 70 EUR a month (issue #262, closed; decided 2026-09-09).
#:
#: **What was measured, and it decided the shape.** Open-Meteo's price list puts
#: the Historical Weather API on Professional (99 EUR/month, read from the Stripe
#: table that renders `open-meteo.com/en/pricing` on 2026-09-09) and NOT on the
#: Standard plan #182 contracted (29 EUR/month). But the forecast endpoint — the
#: product the plan does carry — accepts `start_date`/`end_date` in the PAST
#: (`past_days` is documented 0-92) and answers from the archive of its own model
#: runs. Measured the same day against `api.open-meteo.com/v1/forecast` over
#: Santander with the nine `ARCHIVE_HOURLY` variables:
#:
#: | days back | answer |
#: |---|---|
#: | 2 · 39 · 60 · 64 | 24 of 24 hours, all nine variables, real units |
#: | 66 and older | HTTP 200, the slot exists, every column `null` |
#: | 131 | HTTP 400, «out of allowed range from 2026-06-08 to 2026-09-24» |
#:
#: So the reach is **about 64 days today** against a documented 92, and a DJI log
#: is imported days after it was flown, which is inside that window nearly every
#: time. Beyond it the section says so (`WEATHER_BEYOND_THE_WINDOW`) and does not
#: pretend: the free source for older flights is ERA5 through Copernicus' CDS,
#: which answers through a queue and would be a worker job, not this request.
#:
#: **The URL is the FREE host on purpose, and it goes through `_open_meteo`**,
#: whose rewrite moves it to `customer-api.open-meteo.com` and attaches the key —
#: the same door and the same host the live forecast already uses, verified live
#: on 2026-08-14 and again on 2026-09-09 (the customer host answers the past
#: dates exactly as the free one does; without a key it answers HTTP 401 «API key
#: required»). Nothing here names `archive-api`, whose customer form was the
#: per-product host the first version of this section had to special-case.
OPEN_METEO_PAST_URL = "https://api.open-meteo.com/v1/forecast"

#: How old a day has to be before an EMPTY answer means «beyond the reach» rather
#: than «not published yet». The forecast archive holds a day the moment its
#: model runs exist, i.e. the same day; a slot that is still empty a week later
#: is one the window has already let go of, never one still on its way. The
#: figure is deliberately generous: the measured edge is ~64 days, so a wrong
#: guess here can only mislabel a day nobody will see filled in either way.
PAST_EMPTY_IS_THE_WINDOW_AFTER_DAYS = 7

#: The attribution the licence asks for, and it names the LICENCE as well as the
#: source. Open-Meteo publishes its data under **CC BY 4.0** (open-meteo.com's
#: own terms), the same condition GFZ's Kp carries two constants up. It says what
#: KIND of figure this is — the archive of the forecast models' own runs for that
#: hour, a model's reconstruction and not a station reading. The DATE travels
#: beside it in `Source.as_of`, per section, because the answer to «when was this
#: true» is the flight's own day and not the day we asked.
WEATHER_ARCHIVE_ATTRIBUTION = (
    "Meteorología de aquel día: Open-Meteo (archivo de sus modelos de previsión), CC BY 4.0"
)

#: Statuses with which the provider says «not you» rather than «not now». Read
#: apart from an ordinary failure because the SECTION says something different: a
#: key the provider does not honour is `not_contracted`, and reporting it as
#: `unreachable` would send somebody to check a service that is perfectly up.
#: Measured against the customer host with no key on 2026-09-09: HTTP 401 with
#: `{"error": true, "reason": "API key required…"}`.
_PROVIDER_REFUSES = frozenset({401, 402, 403})

#: The hourly variables asked for, and every one of them was asked for before it
#: was written down.
#:
#: Measured 2026-09-08 (the first five) and 2026-09-09 (the four #262 added), one
#: call each against `archive-api.open-meteo.com` for 2026-05-14 over Santander —
#: and **measured AGAIN on 2026-09-09 against the forecast endpoint** this section
#: now reads, for 2026-08-01 (the recorded `available.json`): all nine come back
#: **24 of 24 hours non-null with a real unit**: `°C`, `m/s`, `m/s`, `°`, `mm`,
#: `%`, `hPa`, `m/s`, `°`. No key either time, which is the one use the free host
#: still has, a laptop taking a measurement.
#:
#: The list was chosen against the reanalysis and it is kept as it was on the
#: forecast endpoint on purpose: the payloads already stored carry exactly these
#: fields with `aloft_m = 100`, and a section whose shape moved with its source
#: would have two kinds of rows under one contract version.
#:
#: **What is NOT here, and why each one is missing rather than forgotten:**
#:
#: - `visibility` and `precipitation_probability` — unit `undefined`, 24 of 24
#:   hours null. Forecast-only. Asking anyway and reporting them null would look
#:   like a lookup that half failed.
#: - **`wind_speed_80m` — the same shape, measured 2026-09-09: unit `undefined`,
#:   0 of 24 hours non-null.** ERA5 publishes wind at 10 m and at 100 m and has no
#:   80 m level; 80 m belongs to the forecast models. So the height a 120 m
#:   ceiling is bracketed by is **100 m**, which is the better of the two anyway:
#:   it is the level a drone at the top of the open category is actually in, and
#:   it is a real figure rather than an interpolation of ours between 10 and 100.
#: - `pressure_msl` — it is published and complete, and it is deliberately not
#:   asked for. Two pressures under one panel is how a figure gets compared with
#:   the wrong thing; `surface_pressure` is the pressure AT the take-off point,
#:   which is what a barometric altimeter drifts with over a flight, and the
#:   sea-level reduction is one derivation away for whoever needs QNH.
ARCHIVE_HOURLY = (
    "temperature_2m",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "precipitation",
    "cloud_cover",
    "surface_pressure",
    # What a drone at the top of the open category flies in. See above: 100 and
    # never 80, because ERA5 has no 80 m level and answers it with nulls.
    "wind_speed_100m",
    "wind_direction_100m",
)

#: The height, in metres, `wind_speed_100m` / `wind_direction_100m` are measured
#: at. Written down rather than spelled into a label, because the panel and the
#: flight sheet both say it and a number that lives in two pieces of copy is a
#: number that gets corrected in one of them.
ARCHIVE_ALOFT_M = 100


# ---------------------------------------------------------------------------
# The wire
# ---------------------------------------------------------------------------


class ContextOut(BaseModel):
    """The document, as `GET` and `POST …/recompute` both answer it.

    **`sections` is a bare `dict` and not eight typed models, and that is a
    decision.** What is stored in `flight_context.payload` is this same object, the
    browser normalises it field by field (`lib/replay/context.ts`, which trusts
    nothing) and the flight sheet reads the column directly. Eight Pydantic models
    would be a third statement of a schema that already lives in two places — the
    0107 docstring, which is the contract, and the normaliser that reads it — and
    the one thing they would buy, refusing to serve a malformed section, is what
    the two `CHECK` constraints of 0107 already refuse at the row.

    `reason` is a SENTENCE here and a KEY in the column. See `_worded`.
    """

    flight_id: uuid.UUID
    computed_at: datetime
    #: The document's contract, for a client to check before trusting field names.
    version: str
    #: The version of the CALCULATION, which is the other question — see 0107.
    calculation: int
    sections: dict[str, dict]


# ---------------------------------------------------------------------------
# Sections, composed
# ---------------------------------------------------------------------------


def _section(
    *,
    available: bool,
    reason: ctx.ContextReason | None = None,
    sources: list[ctx.Source] | None = None,
    **fields: object,
) -> dict:
    """One section of the payload: the envelope plus whatever it holds.

    The envelope is composed in ONE place so a new section cannot ship without its
    three fields — the shape `geo.py`'s `available=False` discipline takes when
    there are eight of them instead of one.

    A `reason` on an `available=True` section is legal and enumerated: see
    `flight_context.CAVEATS`, and the assertion below is what stops a failure being
    smuggled in as a caveat, which would read on screen as an answer.
    """
    if available and reason is not None and reason not in ctx.CAVEATS:
        raise ValueError(
            f"{reason} is not a caveat and cannot annotate an available section: "
            "a section that could not be consulted must say so in `available`, or "
            "the screen prints an absence as an answer"
        )
    return {
        "available": available,
        "reason_key": reason.value if reason is not None else None,
        "sources": [s.as_wire() for s in (sources or [])],
        **fields,
    }


def _worded(payload: dict, locale: str) -> dict:
    """The stored document with every `reason_key` turned into a sentence.

    **This is the frontier of #226 for this feature, and it runs at READ time and
    not at write time.** The row keeps the key, so the same row answers in Spanish
    to one member of the studio and in English to another, and a flight sheet
    printed next year is not stuck with the language of whoever pressed the button.
    A sentence frozen into the column would have been the cheaper thing to write and
    the one that cannot be undone.

    `reason_key` survives in the response beside `reason` on purpose: it is what a
    log line, a bug report and a test can be written against, and the sentence is
    not — the same split `errors.Coded` draws between a code and its words.
    """
    sections = {}
    for name, section in ctx.clean_stored_zone_names(payload.get("sections") or {}).items():
        key = section.get("reason_key")
        sections[name] = {
            **section,
            "reason": context_reason(key, locale) if key else None,
        }
    return sections


# ---------------------------------------------------------------------------
# The track
# ---------------------------------------------------------------------------


class _Track:
    """The positions of the flight and where they came from.

    `source` is `telemetry` or `polyline`, and the difference is not cosmetic: a
    DJI record brings thousands of samples and a height column, and a CSV import
    brings the 120-vertex simplified line 0062 stored and no height at all. The
    second one still answers most of this panel — zones, protected spaces, terrain,
    weather, Kp — so refusing it would have been throwing away the flights of every
    pilot who came in through Litchi or Airdata.
    """

    def __init__(self, source: str, samples: list[ctx.TrackSample], step_m: float, **extra):
        self.source = source
        self.samples = samples
        self.step_m = step_m
        self.point_count: int = extra.get("point_count", 0)
        self.length_m: float = extra.get("length_m", 0.0)
        self.height: list[float | None] = extra.get("height", [])


async def _track_of(session: AsyncSession, tenant_id: str, flight: Flight) -> _Track | None:
    """The best track this flight has, or `None` when it has none at all.

    **The telemetry first and the polyline second**, and never both: the polyline is
    a simplification OF the telemetry when both exist, so preferring it would answer
    a coarser question while a finer one was in the next column.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT blob, point_count FROM flight_telemetry "
                    "WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight.id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is not None:
        payload = decode_replay(bytes(row["blob"]))
        lat = list(payload.get("lat") or [])
        lon = list(payload.get("lon") or [])
        stamps = list(payload.get("t_ms") or [])
        # `decode_replay` is typed `dict[str, object]`, so `series` is an `object`
        # and reaching `.get` on it is the unjustifiable attribute access
        # `test_attribute_access.py` exists to catch — the shape of the f4.4
        # half-rename. Narrowed with `isinstance` and not with a `cast`: a cast
        # asserts, and what is wanted here is a CHECK, because a blob written by an
        # older encoder really can carry something else under that key.
        series = payload.get("series")
        height = list((series if isinstance(series, dict) else {}).get("height") or [])
        samples, step = ctx.sample_track(lat, lon, t_ms=stamps, height=height)
        if not samples:
            return None
        located = [(a, b) for a, b in zip(lat, lon, strict=False) if ctx.located(a, b)]
        return _Track(
            "telemetry",
            samples,
            step,
            point_count=int(row["point_count"]),
            length_m=ctx.track_length_m(located),
            height=height,
        )

    if not flight.track_polyline:
        return None
    try:
        points = decode_polyline(flight.track_polyline)
    except Exception:
        # A polyline that does not decode is a stored value we cannot stand behind,
        # and the honest answer is the same as no track at all — never a partial
        # decode, which would draw a flight that went somewhere else.
        log.warning("flight_context_polyline_unreadable", flight=str(flight.id))
        return None
    lat = [a for a, _ in points]
    lon = [b for _, b in points]
    samples, step = ctx.sample_track(lat, lon)
    if not samples:
        return None
    return _Track(
        "polyline",
        samples,
        step,
        point_count=flight.track_points or len(points),
        length_m=ctx.track_length_m(points),
        height=[],
    )


def _polyline_geometry(samples: list[ctx.TrackSample]) -> str:
    """The track as an ArcGIS polyline, `[lon, lat]` per vertex.

    LON FIRST, which is what ArcGIS emits and expects and the opposite of what a
    mapping library wants for a point — the swap that once returned zero rows from
    MITECO with no error at all.

    **A single-sample track is sent as a two-vertex path with the point repeated.**
    ArcGIS rejects a one-vertex polyline, and a hovering flight is a real flight:
    without this it would come back with no zones and nothing to say why.
    """
    path = [[s.lon, s.lat] for s in samples]
    if len(path) == 1:
        path = [path[0], path[0]]
    return json.dumps({"paths": [path], "spatialReference": {"wkid": 4326}})


def _line_query(samples: list[ctx.TrackSample], *, geometry: bool, fields: str) -> dict:
    params = {
        "geometry": _polyline_geometry(samples),
        "geometryType": "esriGeometryPolyline",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": fields,
        "returnGeometry": "true" if geometry else "false",
        "f": "json",
    }
    if geometry:
        # Not optional: without it the service projects to Web Mercator and
        # metres-from-the-origin plotted as degrees land the polygon in the Gulf of
        # Guinea. `geo.py::_point_query` writes the same sentence.
        params["outSR"] = 4326
    return params


async def _arcgis(client: httpx2.AsyncClient, url: str, params: dict) -> dict | None:
    """One ArcGIS query, or `None` on anything that is not a usable answer.

    **A missing service answers HTTP 200 with a JSON error body**, so a status code
    alone would read an outage as «nothing found» — which on this data is the one
    answer that must never be given. `geo.py` learned this on the same services.
    """
    try:
        response = await client.get(url, params=params)
        payload = response.json() or {}
    except Exception:
        # A line, always. The section it feeds will say `unreachable`, and without
        # this the only thing anybody could find out is that it did — not why. Same
        # reason `storage_sweep_unreachable` exists: a component that goes blind
        # quietly is worse than one that falls over.
        log.warning("flight_context_arcgis_unreachable", url=url, exc_info=True)
        return None
    if "error" in payload:
        log.warning("flight_context_arcgis_error_body", url=url, body=payload.get("error"))
        return None
    return payload


#: The same query, under a name another router may say out loud (issue #260).
#:
#: `routes/locations.py` crosses a POLYGON against the same ENAIRE services this
#: file crosses a TRACK against, and it needs exactly this: the 200-with-an-error-
#: body rule and the one line that says a service went dark. Re-implementing it
#: there would be a second module able to read an outage as «nothing found», which
#: is the one answer neither of them may give.
#:
#: It is an ALIAS and not a move: `_arcgis` is what this file's own six callers
#: are written against, and renaming them to widen an import is a change to the
#: half of the tree that is already proved.
arcgis_query = _arcgis


# ---------------------------------------------------------------------------
# 1 · The UAS zones the track crossed
# ---------------------------------------------------------------------------

_ZONE_FIELDS = (
    "identifier,name,type,extendedProperties,reasons,message,lower,lowerReference,"
    "upper,upperReference,uom,name_authority,updateDateTime"
)


def _zones_section(payload: dict | None, samples: list[ctx.TrackSample]) -> tuple[dict, list]:
    """The zones and, per zone, WHICH STRETCH of the flight was inside it.

    Returns the section and the raw `(name, upper, reference)` triples the height
    section needs, so the zone answer is read once. Two callers of one ArcGIS query
    that each re-derived the ceiling is two places that can disagree about which
    zone won.

    **A zone the service returned and no sample fell inside is KEPT**, with an empty
    `segments` and `samples_inside: 0`. The service says the track's line intersects
    that polygon; our sampling is every 100 m, so a zone clipped by a corner of the
    path can be a true intersection with no sample in it. Dropping it would be
    letting our own sampling step delete something ENAIRE published.
    """
    if payload is None:
        return _section(
            available=False,
            reason=ctx.ContextReason.ZONES_UNREACHABLE,
            sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)],
            zones=[],
        ), []

    zones: list[dict] = []
    ceilings: list[tuple[str | None, float | None, str | None]] = []
    newest: str | None = None
    for feature in payload.get("features", []):
        attributes = feature.get("attributes") or {}
        rings = [
            ring
            for ring in ((feature.get("geometry") or {}).get("rings") or [])
            if isinstance(ring, list) and len(ring) >= 4
        ]
        hits = [ctx.inside_rings(s.lat, s.lon, rings) for s in samples] if rings else []
        segments = ctx.segments_of(samples, hits) if hits else []
        updated = (attributes.get("updateDateTime") or "").strip() or None
        if updated and (newest is None or updated > newest):
            newest = updated
        ceilings.append(
            (
                zone_name(attributes.get("name")),
                attributes.get("upper"),
                attributes.get("upperReference"),
            )
        )
        zones.append(
            {
                "name": zone_name(attributes.get("name")),
                "identifier": attributes.get("Identifier") or attributes.get("identifier"),
                # `extendedProperties` and not `type`, which is what `geo.py` reads
                # for the same field: `type` is `COMMON`/`CUSTOMIZED` and says
                # nothing an operator can act on.
                "kind": attributes.get("extendedProperties"),
                "reasons": attributes.get("reasons"),
                "message": attributes.get("message"),
                # ASSEMBLED, not three loose fields: the value, its unit and its
                # vertical reference arrive apart, and every screen recomposing
                # them its own way is how a NOTAM's feet were once read as metres.
                "lower_limit": _limit_of(attributes, "lower"),
                "upper_limit": _limit_of(attributes, "upper"),
                "authority": (attributes.get("name_authority") or "").strip() or None,
                "updated_at": updated,
                "rings": rings,
                "segments": [vars(s) for s in segments],
                "samples_inside": sum(hits),
            }
        )

    return _section(
        available=True,
        # The caveat, always: see the module header and the measurement in it.
        reason=ctx.ContextReason.ZONES_PUBLISHED_TODAY,
        sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER, newest)],
        zones=zones,
    ), ceilings


# ---------------------------------------------------------------------------
# 2 · The NOTAM, assessed against the flight's REAL window
# ---------------------------------------------------------------------------


def _notam_section(payload: dict | None, window, computed_at: datetime) -> dict:
    """`assess_notam()` over the flight's own hours, and the honest label on top.

    The window is the FLIGHT's — its date, its start and end, its maximum flown
    height — which is the whole of what #244 asks for here: `assess_notam` has
    always taken a window, and until now the window was a plan.

    **`available` is false ALWAYS, unconditionally, and that is not a shortcut.**
    The first version of this made it conditional — «false once the window has
    closed» — and that condition would have been a claim we cannot back: the feed
    carries what is in force AT THE MOMENT OF THE QUERY, so even for a flight
    happening right now it cannot say what lapsed at ten o'clock this morning. There
    is no state of the world in which this list is known to be complete, so there is
    no branch. Measured 2026-09-08 over the whole UAS layer: 823 NOTAMs, zero
    lapsed, the earliest end of validity six minutes after the measurement.

    What is published anyway are the NOTAMs whose own validity period spans the
    window: those WERE in force, which is a fact ENAIRE's own dates carry, and
    dropping them would be throwing away what we do know because of what we do not.
    `partial` says which of the two the list is, in one boolean, for a reader that
    branches rather than reads a key.

    A window we could not place (no date, or a coordinate we cannot put in a
    timezone) means nothing may be ruled out, so nothing is assessed and the whole
    list travels with `partial` — the pre-filter behaviour `geo.py`'s `_UNASSESSED`
    reaches by the same path.
    """
    source = ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER, computed_at.date().isoformat())
    if payload is None:
        return _section(
            available=False,
            reason=ctx.ContextReason.NOTAM_UNREACHABLE,
            sources=[source],
            partial=True,
            notams=[],
        )

    kept: list[dict] = []
    for feature in payload.get("features", []):
        attributes = feature.get("attributes") or {}
        record = NotamRecord(
            notam_id=attributes.get("notamId"),
            valid_from=_notam_instant(attributes.get("itemBstr")),
            valid_to=_notam_instant(attributes.get("itemCstr")),
            schedule=attributes.get("itemD"),
            lower_text=attributes.get("itemF"),
            upper_text=attributes.get("itemG"),
        )
        verdict = assess_notam(record, window) if window is not None else None
        if verdict is not None and not verdict.applies:
            continue
        kept.append(
            {
                "notam_id": record.notam_id,
                "aerodrome": attributes.get("itemA"),
                "valid_from": attributes.get("itemBstr"),
                "valid_to": attributes.get("itemCstr"),
                "daily_schedule": record.schedule,
                "text": attributes.get("itemE"),
                "lower_text": record.lower_text,
                "upper_text": record.upper_text,
                "period": verdict.period.value if verdict else None,
                "schedule": verdict.schedule.value if verdict else None,
                "height": verdict.height.value if verdict else None,
                # Finished sentences, in the language of whoever asked. The engine
                # hands over facts and keys; these are composed at the edge, which
                # is the shape #226 gave `notam_notes`. They are composed at WRITE
                # time here and not at read time — unlike a section's `reason` —
                # because they quote item D and item F verbatim, i.e. ENAIRE's own
                # characters, and re-composing them would mean storing the whole
                # `NotamRelevance` to say the same thing.
                "notes": list(notam_notes(verdict)) if verdict else [],
            }
        )

    return _section(
        available=False,
        reason=ctx.ContextReason.NOTAM_ONLY_STILL_IN_FORCE,
        sources=[source],
        partial=True,
        notams=kept,
    )


# ---------------------------------------------------------------------------
# 3 · The protected spaces the track crossed, and who manages each one
# ---------------------------------------------------------------------------


async def _protected_areas(session: AsyncSession, samples: list[ctx.TrackSample]) -> dict:
    """MITECO's spaces over the track, in ONE query, with the stretch of each.

    **One query and not one per sample.** The samples travel as three arrays and are
    unnested into rows, so the intersection and the grouping both happen in
    PostGIS — for a 42-sample track that is one round trip instead of 42, and the
    per-sample hits come back as an array the segments are built from.

    `authority` is the useful output and the reason this section exists at all:
    overflight of a protected space is not forbidden, it needs that space's
    manager's authorisation, so WHO TO ASK is the answer. `geo.py` writes the same
    sentence about the same table.

    Fails CLOSED: any exception is `available: false`, never an empty list. The
    difference between «no space is on record over this track» and «the query
    broke» is the whole of what this section can be wrong about.

    ## There are no `rings` here, and the reason is a MEASUREMENT

    A zone comes back with its outline because ENAIRE's polygons are small — the
    four over the Santander track are 8 to 253 vertices, 18,5 KB for all four. A
    MITECO space is a different order of thing: measured over the 3.796 rows of
    `protected_areas`, the average `ST_AsGeoJSON` is **138 KB** and the largest —
    «Riberas de los Ríos Huebra Yeltes Uces y afluentes» — is **5,1 MB**.
    Simplified hard (`ST_SimplifyPreserveTopology`, 0,0005°) the biggest still
    comes to 40 KB, which is more than this whole payload (27 KB measured on a
    4.323-point flight).

    So ONE crossed space would multiply the stored document by one and a half, and
    a bad one by nearly two hundred — to draw a polygon that answers neither of
    this section's two questions: **which stretch of the flight was inside it, and
    whose authorisation that space needs.** The name and the manager answer both.
    Whoever wants the outline drawn asks the map for it at the zoom it is drawn
    at, the way `geo/public/zones` already serves a viewport, instead of freezing
    it into every flight for ever.
    """
    try:
        rows = (
            await session.execute(
                text(
                    """
                    WITH s(idx, lat, lon) AS (
                        SELECT * FROM unnest(
                            CAST(:idx AS int[]), CAST(:lat AS float8[]), CAST(:lon AS float8[])
                        )
                    )
                    SELECT a.source, a.name, a.designation, a.designation_code,
                           a.authority, a.region, a.dataset_vintage,
                           array_agg(s.idx ORDER BY s.idx) AS hits
                    FROM protected_areas a
                    JOIN s ON ST_Intersects(
                        a.geom, ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326)
                    )
                    GROUP BY a.source, a.name, a.designation, a.designation_code,
                             a.authority, a.region, a.dataset_vintage
                    ORDER BY a.source, a.name
                    """
                ),
                {
                    "idx": [s.index for s in samples],
                    "lat": [s.lat for s in samples],
                    "lon": [s.lon for s in samples],
                },
            )
        ).all()
    except Exception:
        log.exception("flight_context_protected_areas_failed")
        return _section(
            available=False,
            reason=ctx.ContextReason.PROTECTED_AREAS_UNREACHABLE,
            sources=[ctx.Source(MITECO_ATTRIBUTION)],
            areas=[],
        )

    areas = []
    vintage = rows[0][6] if rows else None
    for row in rows:
        hits = set(row[7] or [])
        flags = [s.index in hits for s in samples]
        areas.append(
            {
                "source": row[0],
                "name": row[1],
                "designation": row[2],
                "designation_code": row[3],
                "authority": row[4],
                "region": row[5],
                "segments": [vars(s) for s in ctx.segments_of(samples, flags)],
                "samples_inside": len(hits),
            }
        )
    return _section(
        available=True,
        sources=[ctx.Source(MITECO_ATTRIBUTION, as_of=vintage)],
        areas=areas,
    )


# ---------------------------------------------------------------------------
# 4 · The height: two halves in one line, and a third that is missing
# ---------------------------------------------------------------------------

#: The `flight_events.code` values `djilog` writes under `kind = 'limit_reached'`.
#: Transcribed rather than imported from the parser for the reason 0105 transcribes
#: the event vocabulary: this reads rows that were written by whatever version of
#: the parser was running that day.
_LIMIT_CODES = ("out_of_limit", "near_height_limit", "near_distance_limit")


async def _height_section(
    session: AsyncSession,
    tenant_id: str,
    flight: Flight,
    track: _Track,
    ceilings: list[tuple[str | None, float | None, str | None]],
) -> dict:
    """What our catalogue says applied, what the log measured, and the flags.

    Three numbers and NO verdict, which is the line #223 draws: the section names
    the limit and whose it is, the height flown and where it came from, and stops.
    Whether one is above the other is arithmetic the reader can do and a sentence we
    do not write.

    **`max_allowed_height_m` and `go_home_height_m` are `null` and the section says
    why.** They are in the DJI record and they are not among the columns
    `djilog._SERIES` keeps, so there is no row to read them from — measured across
    the whole tree, the only place those names appear is a synthetic frame in
    `test_djilog.py`. Reporting our own 120 under a label that says «what the
    aircraft thought» would be putting a number under the wrong heading.

    The flags that DO exist come off `flight_events`, where the parser already
    turned them into rows: `is_out_of_limit`, `is_near_height_limit` and
    `is_near_distance_limit` are events of kind `limit_reached`, one per transition,
    so the count is «how many times», which is more than the boolean the checklist
    asked for and is what the row can honestly answer.
    """
    limit = ctx.lowest_zone_ceiling(ceilings)
    flown = ctx.height_max_m(track.height)

    counts = dict.fromkeys(_LIMIT_CODES, 0)
    total = 0
    for code, number in await session.execute(
        text(
            "SELECT code, count(*) FROM flight_events "
            "WHERE flight_id = :f AND tenant_id = :t AND kind = 'limit_reached' "
            "GROUP BY code"
        ),
        {"f": flight.id, "t": tenant_id},
    ):
        total += int(number)
        if code in counts:
            counts[code] = int(number)

    sources = (
        [ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)]
        if limit.basis is ctx.LimitBasis.ZONE
        else []
    )
    return _section(
        available=flown is not None,
        # The caveat when there IS a height to talk about; the plain absence when
        # there is not. Two different facts and never one sentence for both.
        reason=(
            ctx.ContextReason.AIRCRAFT_LIMIT_NOT_RECORDED
            if flown is not None
            else ctx.ContextReason.HEIGHT_NOT_RECORDED
        ),
        sources=sources,
        limit_m=limit.metres,
        limit_basis=limit.basis.value,
        limit_zone=limit.zone,
        # Above the TAKE-OFF point and never above sea level (ADR-026). The stored
        # column is the logbook's figure and is preferred when it is there, because
        # the flight sheet prints it and a panel that recomputed it could disagree
        # with a piece of paper somebody has just been handed.
        height_max_m=float(flight.max_altitude_m) if flight.max_altitude_m is not None else flown,
        height_max_measured_m=flown,
        max_allowed_height_m=None,
        go_home_height_m=None,
        flags={
            "out_of_limit": counts["out_of_limit"] > 0,
            "near_height_limit": counts["near_height_limit"] > 0,
            "near_distance_limit": counts["near_distance_limit"] > 0,
            "limit_reached_events": total,
        },
    )


# ---------------------------------------------------------------------------
# 5 · The ground and the obstacles under the track
# ---------------------------------------------------------------------------

_OBSTACLE_FIELDS = "NOMBRE,TYPE,ELEVATION,VERTICALEXTENT,LIGHTED,MARKED"


async def _terrain(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    tenant_id: str,
    samples: list[ctx.TrackSample],
) -> tuple[dict, float | None]:
    """The ground elevation at every sample, in ONE call, plus the take-off figure.

    Through `_open_meteo` and never `client.get` directly: that wrapper is the only
    door to the provider and it is what counts the call and brakes on it (#191,
    #88). A new call site that went round it would be a billable call nobody
    counted.

    **It DEGRADES on the limiter and never refuses the context**, which is the
    decision `_terrain_elevation` argues one file over: with no elevation there is
    still a whole answer — the zones, the NOTAM, the protected spaces, the height —
    and a 429 over the ground figure would throw all of that away.

    The second value returned is the elevation under the TAKE-OFF point, which is
    the one figure `lib/replay/context.ts` reads (`elevation_m`) and the one that
    makes an AMSL floor decidable at all: the flown height is AGL from that point.
    """
    try:
        response = await _open_meteo(
            client,
            OPEN_METEO_ELEVATION_URL,
            {
                "latitude": ",".join(f"{s.lat:.6f}" for s in samples),
                "longitude": ",".join(f"{s.lon:.6f}" for s in samples),
            },
            session=session,
            tenant_id=tenant_id,
            kind=TERRAIN_ELEVATION,
        )
        payload = response.json() or {}
        if payload.get("error"):
            # The provider says WHY (`reason`), and `_open_meteo` does not look at
            # the status, so a 429 «Minutely API request limit exceeded» arrives
            # here as a body. Without both in the message the log said «error body»
            # and nothing else: a scheduled network test went red on 2026-10-20 and
            # nobody could tell a limit from an outage.
            raise ValueError(
                f"open-meteo error body (HTTP {response.status_code}): "
                f"{payload.get('reason') or 'no reason given'}"
            )
        ground = list(payload.get("elevation") or [])
        if len(ground) != len(samples):
            # A short answer is not a partial answer: pairing N elevations with M
            # samples by position would attach the wrong ground to the wrong point,
            # which is worse than having none.
            raise ValueError(f"{len(ground)} elevations for {len(samples)} samples")
    except RateExceeded:
        # Written apart although the `except` below would swallow it: degrading here
        # is a DECISION, and a decision that exists only as a side effect of an
        # `except Exception` is an oversight that has not shown its face yet.
        return _section(
            available=False,
            reason=ctx.ContextReason.TERRAIN_RATE_LIMITED,
            sources=[ctx.Source(TERRAIN_ATTRIBUTION)],
            elevation_m=None,
            samples=[],
        ), None
    except Exception as exc:
        log.warning(
            "flight_context_terrain_unreachable",
            error=f"{type(exc).__name__}: {exc}",
            exc_info=True,
        )
        return _section(
            available=False,
            reason=ctx.ContextReason.TERRAIN_UNREACHABLE,
            sources=[ctx.Source(TERRAIN_ATTRIBUTION)],
            elevation_m=None,
            samples=[],
        ), None

    rows = []
    for sample, floor in zip(samples, ground, strict=True):
        rows.append(
            {
                "index": sample.index,
                "t_ms": sample.t_ms,
                "lat": sample.lat,
                "lon": sample.lon,
                "ground_m": floor,
                "height_m": sample.height_m,
                # The flight's own AMSL ceiling at this sample, and it is DERIVED —
                # stated as such rather than served as if the aircraft had measured
                # it. `None` when the record has no height column.
                "amsl_m": (
                    round(floor + sample.height_m, 1) if sample.height_m is not None else None
                ),
            }
        )
    return _section(
        available=True,
        sources=[ctx.Source(TERRAIN_ATTRIBUTION)],
        elevation_m=ground[0],
        samples=rows,
    ), ground[0]


def _obstacles(payload: dict | None, ceiling_m: float | None) -> dict:
    """Surveyed obstacles beside the track, tallest first.

    **AN EMPTY LIST IS NOT A CLEAR SKY AND NOTHING MAY RENDER IT AS ONE.** ENAIRE
    surveys the surroundings of aerodromes plus a thin scatter of named tall
    structures; measured in `geo.Obstacles`, exactly one obstacle inside 5 km of
    rural León. That is not a safe sky, it is an unsurveyed one, and there is no
    published layer that tells the two apart.

    `above_ceiling_m` is a NUMBER and not a flag, the decision `geo.Obstacle`
    already took: at 60 m of terrain margin against a 60 m flight every tree came
    back as «reaches you», and a flag that is always on tells nobody anything.
    """
    if payload is None:
        return _section(
            available=False,
            reason=ctx.ContextReason.OBSTACLES_UNREACHABLE,
            sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)],
            buffer_m=ctx.OBSTACLE_BUFFER_M,
            total=0,
            obstacles=[],
        )
    rows = []
    for feature in payload.get("features", []):
        attributes = feature.get("attributes") or {}
        top = attributes.get("ELEVATION")
        rows.append(
            {
                "kind": (attributes.get("TYPE") or "").strip() or None,
                "name": (attributes.get("NOMBRE") or "").strip() or None,
                "top_m": round(top, 1) if top is not None else None,
                "height_m": (
                    round(attributes["VERTICALEXTENT"], 1)
                    if attributes.get("VERTICALEXTENT") is not None
                    else None
                ),
                # 0/1 in the source, and `None` stays `None`: «not surveyed» is not
                # «unlit».
                "lighted": (
                    bool(attributes["LIGHTED"]) if attributes.get("LIGHTED") is not None else None
                ),
                "marked": (
                    bool(attributes["MARKED"]) if attributes.get("MARKED") is not None else None
                ),
                "above_ceiling_m": (
                    None if (ceiling_m is None or top is None) else round(top - ceiling_m, 1)
                ),
            }
        )
    rows.sort(key=lambda o: -(o["top_m"] or 0))
    return _section(
        available=True,
        sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)],
        buffer_m=ctx.OBSTACLE_BUFFER_M,
        total=len(rows),
        obstacles=rows[: ctx.MAX_SAMPLES],
    )


# ---------------------------------------------------------------------------
# 6 · The weather of that hour, and the Kp of that day
# ---------------------------------------------------------------------------


async def _weather(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    tenant_id: str,
    *,
    lat: float,
    lon: float,
    day: date,
    start_utc: datetime | None,
) -> dict:
    """The weather of the hours of the flight, from the forecast endpoint's PAST
    window. NOT a forecast for anybody and NOT a verdict.

    ## The licence is checked BEFORE the network, and it is what can refuse this

    #182 contracted Open-Meteo's Standard plan and `geo.py` gates every call on the
    key: with a key the call goes to the customer host, and the free hosts remain
    the fallback «ONLY for a laptop with no key, where use is non-commercial by
    definition». **That sentence does not stretch to a stored row.** What this
    section writes into `flight_context.payload` is served to a paying studio for as
    long as the flight exists, which is precisely the use the free tier does not
    permit — so with no key configured the section is `available: false` on the
    LICENCE and the network is never touched. That is the Open-Meteo lesson of #182
    applied in the direction it was learned in.

    **It is the SAME product the key already pays for.** The first version of this
    section read the Historical Weather API, which the Standard plan does not
    carry, and shipped behind a switch waiting for a 99 EUR/month plan; what was
    then measured is that the forecast endpoint answers past dates itself, for
    about two months back — see `OPEN_METEO_PAST_URL` for the table. So the call
    goes out through `_open_meteo` like the live forecast does, on the same host,
    with the same key, and no plan decision stands between a studio and this
    section any more.

    ## What it says when the window does not reach

    Two answers and both are the provider ANSWERING, never failing: HTTP 400 naming
    its own range for a day too old (or too far ahead), and HTTP 200 with the slot
    present and every column `null` for a day the window has let go of. For a PAST
    day both mean the same thing, `beyond_the_window`, and the sentence says how
    far back the window reaches and where the older figure would have to come
    from. The empty-column shape is also what a day still on its way looks like,
    so for a RECENT day it stays `day_not_published`
    (`PAST_EMPTY_IS_THE_WINDOW_AFTER_DAYS` is the line between the two).

    ## What it is allowed to say

    The figures, their units and their date. `flight_conditions.assess()` is NOT run
    over them: it exists to help decide whether to go out, and over a flight already
    flown its output is a verdict on that flight — see the module header.

    `summary` is `null` on purpose and not for lack of copy: a sentence composed
    here would carry numbers formatted on the server, and the one place that knows a
    Spanish decimal takes a comma is `@numbers`, in the browser (#178).

    ## The day asked for is the UTC day of the START, not `flown_on`

    `flown_on` is the LOCAL date and the archive is asked with `timezone=UTC`, so a
    flight that took off at 00:30 in a `+02:00` summer would be asked for a UTC day
    that does not contain its own hour: the section would come back available, with
    twenty-four hours in it, and the scalar would be `hours[0]` — a figure from the
    wrong day served under the flight's own date. One call either way; the date is
    just derived from the instant the window already computed. `flown_on` remains
    the fallback for a flight with no hours recorded, where there is no instant to
    derive from and the local day is the only thing anybody knows.
    """
    # The UTC calendar day the flight STARTED in. See the docstring: the local date
    # and the UTC date are not the same day for a flight near midnight, and the
    # archive is asked in UTC.
    archive_day = start_utc.date() if start_utc is not None else day
    source = ctx.Source(
        WEATHER_ARCHIVE_ATTRIBUTION, "https://open-meteo.com/", archive_day.isoformat()
    )
    empty = {
        "wind_ms": None,
        "gusts_ms": None,
        "wind_direction_deg": None,
        "temperature_c": None,
        "precipitation_mm": None,
        "cloud_cover_pct": None,
        "pressure_hpa": None,
        # What a drone at the top of the open category is actually in. 100 m and
        # never 80 — see `ARCHIVE_HOURLY` for the measurement that chose it.
        "wind_ms_aloft": None,
        "wind_direction_deg_aloft": None,
        "aloft_m": ARCHIVE_ALOFT_M,
        # Measured absent from the archive — see `ARCHIVE_HOURLY`. They are in the
        # shape because the panel reads them, and they are null because the archive
        # publishes them for no hour of any past day, not because a call failed.
        "visibility_m": None,
        "precipitation_probability": None,
        "summary": None,
        "at": None,
        "hours": [],
    }

    def not_contracted() -> dict:
        return _section(
            available=False,
            reason=ctx.ContextReason.WEATHER_NOT_CONTRACTED,
            sources=[source],
            **empty,
        )

    def not_held(*, empty_slot: bool) -> dict:
        """`beyond_the_window` or `day_not_published`, by how old the day is."""
        age = (date.today() - archive_day).days
        too_old = age > PAST_EMPTY_IS_THE_WINDOW_AFTER_DAYS if empty_slot else age > 0
        return _section(
            available=False,
            reason=(
                ctx.ContextReason.WEATHER_BEYOND_THE_WINDOW
                if too_old
                else ctx.ContextReason.WEATHER_DAY_NOT_PUBLISHED
            ),
            sources=[source],
            **empty,
        )

    # ONE condition, and it is the licence: the free hosts do not permit what is
    # done with a stored datum. The plan carries the product — see
    # `OPEN_METEO_PAST_URL` for the measurement that retired the second condition.
    if not get_settings().open_meteo_api_key:
        return not_contracted()

    try:
        response = await _open_meteo(
            client,
            OPEN_METEO_PAST_URL,
            {
                "latitude": lat,
                "longitude": lon,
                "start_date": archive_day.isoformat(),
                "end_date": archive_day.isoformat(),
                "hourly": ",".join(ARCHIVE_HOURLY),
                "wind_speed_unit": "ms",
                "timezone": "UTC",
            },
            session=session,
            tenant_id=tenant_id,
            kind=WEATHER_ARCHIVE,
        )
        # BEFORE the body, because these three are the provider saying «not you»:
        # an answer that reads like an outage where the real fact is a plan is the
        # misdiagnosis this whole section is built to avoid.
        if response.status_code in _PROVIDER_REFUSES:
            log.warning(
                "flight_context_weather_not_on_the_plan",
                status=response.status_code,
                hint="the key was refused for the forecast endpoint's past window",
            )
            return not_contracted()
        payload = response.json() or {}
        # A 400 from a request WE build is the provider saying it has nothing for
        # this input, and it is not an outage. Measured 2026-09-09 against the
        # forecast endpoint for a day 131 days back: HTTP 400 with `{"error":
        # true, "reason": "Parameter 'start_date' is out of allowed range from
        # 2026-06-08 to 2026-09-24"}` — a window of about three months back and
        # sixteen days ahead. Reading that as `unreachable` would send whoever
        # debugs it to check a service that is answering perfectly and precisely.
        #
        # The whole request is fixed except the date and the coordinates, so a 400
        # can only be about those; the provider's own `reason` goes to the log so a
        # genuinely malformed call is still visible rather than filed as no data.
        if response.status_code == 400:
            log.info(
                "flight_context_weather_day_out_of_range",
                day=archive_day.isoformat(),
                reason=(payload.get("reason") if isinstance(payload, dict) else None),
            )
            return not_held(empty_slot=False)
        if payload.get("error"):
            raise ValueError(payload.get("reason") or "open-meteo error body")
        hourly = payload.get("hourly") or {}
        stamps = list(hourly.get("time") or [])
        if not stamps:
            log.info("flight_context_weather_no_hours", day=archive_day.isoformat())
            return not_held(empty_slot=True)
    except RateExceeded:
        # Written apart although the `except` below would swallow it, for the same
        # reason `_terrain` writes it apart: degrading here is a DECISION, and a
        # decision that exists only as a side effect of an `except Exception` is an
        # oversight that has not shown its face yet. The provider is up, the plan
        # carries the product, and what said no is OUR OWN limiter on calls to
        # Open-Meteo (`WEATHER_PER_MINUTE` / `WEATHER_PER_HOUR`, inside the single
        # door) — so reporting it as `unreachable` would blame a third party for a
        # brake of ours, which is exactly the misdiagnosis this section refuses to
        # make in the other direction about the plan.
        #
        # It degrades and never refuses the whole context: with no weather there is
        # still the whole of the rest, and `recompute` is a button somebody can
        # press again a minute later.
        log.warning("flight_context_weather_rate_limited")
        return _section(
            available=False,
            reason=ctx.ContextReason.WEATHER_RATE_LIMITED,
            sources=[source],
            **empty,
        )
    except Exception:
        log.warning("flight_context_weather_unreachable", exc_info=True)
        return _section(
            available=False,
            reason=ctx.ContextReason.WEATHER_UNREACHABLE,
            sources=[source],
            **empty,
        )

    def column(name: str) -> list:
        return list(hourly.get(name) or [])

    hours = []
    for i, stamp in enumerate(stamps):

        def value(name: str, position: int = i) -> object:
            values = column(name)
            return values[position] if position < len(values) else None

        hours.append(
            {
                "at": stamp,
                "wind_ms": value("wind_speed_10m"),
                "gusts_ms": value("wind_gusts_10m"),
                "wind_direction_deg": value("wind_direction_10m"),
                "temperature_c": value("temperature_2m"),
                "precipitation_mm": value("precipitation"),
                "cloud_cover_pct": value("cloud_cover"),
                "pressure_hpa": value("surface_pressure"),
                "wind_ms_aloft": value("wind_speed_100m"),
                "wind_direction_deg_aloft": value("wind_direction_100m"),
            }
        )

    # The hour the flight STARTED, and the scalars are that hour and not a maximum
    # over the window. A maximum labelled `wind_ms` would be a different quantity
    # from the one `/v1/geo/weather` publishes under the same name, and two fields
    # with one name is how a figure gets compared with the wrong thing. Every hour
    # the day carries is in `hours` for whoever wants the other reading.
    chosen = hours[0]
    if start_utc is not None:
        wanted = start_utc.strftime("%Y-%m-%dT%H:00")
        chosen = next((h for h in hours if h["at"] == wanted), hours[0])

    # An hour whose every figure is null is an hour the provider published a slot
    # for and no figure behind — measured as the shape of a day the window has let
    # go of (66 days back and older, 2026-09-09), and also the shape of a day still
    # on its way. Serving it as `available` would paint eight dashes under a
    # heading that says the flight's own hour, which reads as a lookup that half
    # failed. Which of the two it is depends on how old the day is, and the reason
    # says it.
    if all(chosen[name] is None for name in chosen if name != "at"):
        log.info("flight_context_weather_hour_is_empty", at=chosen["at"])
        return not_held(empty_slot=True)

    return _section(
        available=True,
        sources=[source],
        **{**empty, **chosen, "at": chosen["at"], "hours": hours},
    )


async def _kp(client: httpx2.AsyncClient, *, day: date, start_utc: datetime | None) -> dict:
    """The planetary Kp of that day, from the GFZ archive. No verdict, by rule.

    NOAA's product is a window and not an archive — measured at 62 three-hour
    records, about 7,75 days — so a flight older than a week has nothing there. This
    reads GFZ's JSON service instead, which answers one day in 365 bytes and carries
    its own licence and a `def`/`prel` status per interval.

    **`scale` is a LOOKUP of NOAA's published G scale and never a judgement**, and
    `None` below Kp 5 means «that scale does not start here» and never «conditions
    were fine». `geomagnetic.py`'s header is the authority for both sentences, and
    nothing here interprets the number: at Spanish latitudes the threshold at which
    consumer GNSS degrades is not something this product has measured.
    """
    source = ctx.Source(KP_ARCHIVE_ATTRIBUTION, "https://kp.gfz.de/", day.isoformat())
    citation = ctx.Source(KP_ARCHIVE_CITATION, "https://doi.org/10.1029/2020SW002641")
    try:
        response = await client.get(
            KP_ARCHIVE_URL,
            params={
                "start": f"{day.isoformat()}T00:00:00Z",
                "end": f"{day.isoformat()}T23:59:59Z",
                "index": "Kp",
            },
        )
        payload = response.json() or {}
        values = list(payload.get("Kp") or [])
        stamps = list(payload.get("datetime") or [])
        statuses = list(payload.get("status") or [])
        if not values or not stamps:
            raise LookupError("no intervals")
    except LookupError:
        return _section(
            available=False,
            reason=ctx.ContextReason.KP_DAY_NOT_PUBLISHED,
            sources=[source, citation],
            kp=None,
            at=None,
            status=None,
            scale=None,
        )
    except Exception:
        log.warning("flight_context_kp_unreachable", exc_info=True)
        return _section(
            available=False,
            reason=ctx.ContextReason.KP_UNREACHABLE,
            sources=[source, citation],
            kp=None,
            at=None,
            status=None,
            scale=None,
        )

    # The three-hour interval that CONTAINS the start of the flight. Kp is defined
    # on the interval, so picking the nearest published instant instead would report
    # a neighbouring interval as if it were this one.
    position = 0
    if start_utc is not None:
        position = min(max(start_utc.hour // 3, 0), len(values) - 1)
    kp = values[position]
    # GFZ writes `-1.000` for a missing value (its own file header says so). It is
    # not a quiet magnetic field and it must never be served as one — the rule
    # `latest_kp` states in one line: never invent a Kp and never fall back to zero.
    if kp is None or float(kp) < 0:
        return _section(
            available=False,
            reason=ctx.ContextReason.KP_DAY_NOT_PUBLISHED,
            sources=[source, citation],
            kp=None,
            at=None,
            status=None,
            scale=None,
        )
    stamp = stamps[position] if position < len(stamps) else None
    return _section(
        available=True,
        sources=[source, citation],
        kp=float(kp),
        # `HH:MM` and not the ISO instant, because that is what the panel prints —
        # the DATE is already the flight's and repeating it beside a Kp would be
        # the same fact twice on one line. The instant travels whole in `at_utc`
        # for whoever needs to know which side of midnight UTC it fell on, which
        # for an evening flight in Spain is the previous day.
        at=stamp[11:16] if stamp and len(stamp) >= 16 else None,
        at_utc=stamp,
        status=statuses[position] if position < len(statuses) else None,
        scale=storm_scale(float(kp)),
    )


# ---------------------------------------------------------------------------
# 7 · The window, which is what everything above was evaluated over
# ---------------------------------------------------------------------------


def _window_section(flight: Flight, window) -> dict:
    """The flight's own date and hours, and the instants they became.

    This is the section the flight sheet reads to say what the rest of the document
    is ABOUT, so it carries both the local clock a person typed and the UTC instants
    the NOTAM comparison actually used. One without the other is a stretch somebody
    has to convert again, and converting it again is the two-hour mistake
    `notam.py`'s header is written about.

    A row with a date and no hours is `available: true` with a caveat: the window is
    then the whole local day, which keeps essentially every NOTAM and is the honest
    input for «we do not know when». Saying it out loud is what turns that from a
    silent widening into something the operator can fix by typing two times.
    """
    recorded = flight.start_time is not None or flight.end_time is not None
    return _section(
        available=True,
        reason=None if recorded else ctx.ContextReason.WINDOW_HOURS_NOT_RECORDED,
        date=flight.flown_on.isoformat(),
        start=flight.start_time.strftime("%H:%M") if flight.start_time else None,
        end=flight.end_time.strftime("%H:%M") if flight.end_time else None,
        duration_min=flight.duration_min,
        start_utc=window.start.isoformat() if window is not None else None,
        end_utc=window.end.isoformat() if window is not None else None,
        max_height_m_agl=window.max_height_m_agl if window is not None else None,
    )


# ---------------------------------------------------------------------------
# The crossing
# ---------------------------------------------------------------------------


async def _compute(
    session: AsyncSession, principal: CurrentPrincipal, flight: Flight
) -> tuple[dict, dict]:
    """Every section of one flight's context. Returns `(payload, measurements)`.

    The measurements are for the log line and not for the payload: how many samples,
    how many external calls, how long. A cost written in a docstring rots; a cost in
    a log line with a `request_id` beside it is the one that can be looked up next
    month.
    """
    began = datetime.now(UTC)
    track = await _track_of(session, principal.tenant_id, flight)

    if track is None:
        # No usable position. The window still answers off the row, and saying so is
        # better than a 404: «this flight has no coordinates» is a fact about the
        # flight, and a screen that showed nothing would look like a failure of ours.
        sections = {"window": _window_section(flight, None)}
        for name in ("zones", "notam", "protected_areas", "height", "terrain", "weather", "kp"):
            sections[name] = _section(available=False, reason=ctx.ContextReason.NO_TRACK)
        return {"contract": ctx.CONTEXT_CONTRACT, "sections": sections}, {
            "samples": 0,
            "calls": 0,
        }

    samples = track.samples
    home = samples[0]
    window = _flight_window(
        home.lat,
        home.lon,
        flight.flown_on.isoformat(),
        flight.start_time.strftime("%H:%M") if flight.start_time else None,
        flight.end_time.strftime("%H:%M") if flight.end_time else None,
        # The height the flight really reached, which is what makes the NOTAM floor
        # comparison about THIS flight rather than about a plan. `int` because
        # `_flight_window` types it that way for the planner that calls it.
        int(h) if (h := ctx.height_max_m(track.height)) is not None else None,
    )

    start_utc = window.start if window is not None else None
    async with _client() as client:
        # FIVE awaitables for SIX calls, and the asymmetry is the whole of a bug
        # this file shipped for about an hour.
        #
        # **The two Open-Meteo calls share the request's `AsyncSession` and may not
        # run concurrently.** `_open_meteo` counts every outbound call by doing
        # `session.add()` + `await session.flush()` in a `finally`, and an
        # `AsyncSession` is not safe for concurrent use: with both of them inside one
        # `gather`, the second flush lands while the first is still running and
        # SQLAlchemy raises `InvalidRequestError: Session is already flushing`. The
        # symptom is the worst shape available — **one of the two sections comes back
        # `unreachable` at random AND its `usage_events` row is lost**, i.e. a
        # billable call that went out and was not counted, which is precisely what
        # `_open_meteo`'s own docstring says must never happen («under-counting shows
        # up nowhere»). It was found by the WARNING line inside `_weather`'s
        # `except`, not by the failing assertion, and that is the argument for the
        # line: without it the section says «unreachable» and nothing anywhere says
        # why.
        #
        # So the two of them go in sequence, inside one coroutine, and that coroutine
        # runs alongside the four that touch no session. The cost is nil: measured at
        # 0,17 s for the elevation and 0,22 s for the archive against ENAIRE's 0,35 s,
        # so the wall clock is still the slowest provider and not the sum.
        #
        # **`return_exceptions` is deliberately NOT set**: every one of the six
        # already answers its own section on its own failures, so an exception
        # reaching here is a bug and not a provider — and swallowing it would store a
        # document with a section silently missing.
        async def _the_metered_half():
            terrain = await _terrain(client, session, principal.tenant_id, samples)
            weather = await _weather(
                client,
                session,
                principal.tenant_id,
                lat=home.lat,
                lon=home.lon,
                day=flight.flown_on,
                start_utc=start_utc,
            )
            return terrain, weather

        (
            zones_raw,
            notam_raw,
            obstacles_raw,
            ((terrain_section, ground), weather_section),
            kp_section,
        ) = await asyncio.gather(
            _arcgis(
                client,
                ENAIRE_ZONES_URL,
                _line_query(samples, geometry=True, fields=_ZONE_FIELDS),
            ),
            _arcgis(client, ENAIRE_NOTAM_URL, _line_query(samples, geometry=False, fields="*")),
            _arcgis(
                client,
                ENAIRE_OBSTACLES_URL,
                {
                    **_line_query(samples, geometry=False, fields=_OBSTACLE_FIELDS),
                    "distance": ctx.OBSTACLE_BUFFER_M,
                    "units": "esriSRUnit_Meter",
                },
            ),
            _the_metered_half(),
            _kp(client, day=flight.flown_on, start_utc=start_utc),
        )
    #: Six, and it is counted here rather than incremented at each call site: a
    #: counter somebody has to remember to bump is a counter that lies the day a
    #: seventh source is added. The `gather` above plus `_the_metered_half` is the
    #: whole list.
    calls = 6

    zones_section, ceilings = _zones_section(zones_raw, samples)
    height_section = await _height_section(session, principal.tenant_id, flight, track, ceilings)
    ceiling = None
    if ground is not None and (flown := ctx.height_max_m(track.height)) is not None:
        ceiling = ground + flown
    terrain_section["obstacles"] = _obstacles(obstacles_raw, ceiling)

    sections = {
        "window": _window_section(flight, window),
        "track": _section(
            available=True,
            source=track.source,
            point_count=track.point_count,
            sampled=len(samples),
            step_m=round(track.step_m, 1),
            length_m=round(track.length_m),
        ),
        "zones": zones_section,
        "notam": _notam_section(notam_raw, window, began),
        "protected_areas": await _protected_areas(session, samples),
        "height": height_section,
        "terrain": terrain_section,
        "weather": weather_section,
        "kp": kp_section,
    }
    return {"contract": ctx.CONTEXT_CONTRACT, "sections": sections}, {
        "samples": len(samples),
        "step_m": round(track.step_m, 1),
        "calls": calls,
        "ms": int((datetime.now(UTC) - began).total_seconds() * 1000),
    }


async def _store(
    session: AsyncSession, tenant_id: str, flight_id: uuid.UUID, payload: dict
) -> datetime:
    """Write the row and answer with the instant the DATABASE stamped on it.

    `RETURNING computed_at` and not `datetime.now()`: the response has to carry the
    same instant the column holds, and two clocks for one fact — the API's and the
    database's — part company the day one of them is a second off. It is the same
    reason `flight_events.t_ms` and the blob's `t_ms` share an origin.

    `ON CONFLICT` because recomputing is the point. `tenant_id` rides in the
    `WHERE`-equivalent of the conflict target through the policy's `WITH CHECK`,
    which is what stops an `UPDATE` moving the row to another studio.
    """
    return (
        await session.execute(
            text(
                "INSERT INTO flight_context(flight_id, tenant_id, version, payload) "
                "VALUES (:f, :t, :v, CAST(:p AS jsonb)) "
                "ON CONFLICT (flight_id) DO UPDATE "
                "   SET payload = EXCLUDED.payload, "
                "       version = EXCLUDED.version, "
                "       computed_at = now() "
                "RETURNING computed_at"
            ),
            {
                "f": flight_id,
                "t": tenant_id,
                "v": ctx.CONTEXT_VERSION,
                "p": json.dumps(payload, ensure_ascii=False),
            },
        )
    ).scalar_one()


@router.get("/flights/{flight_id}/context", response_model=ContextOut)
async def flight_context(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ContextOut:
    """The stored crossing, worded in the language of whoever asked.

    **404 and not an empty document when nobody has computed it.** See the module
    header: «pending» and «unavailable» send the reader to two different places, one
    of them a button, and only the status code can tell them apart before the body
    is read.

    No `Cache-Control` gymnastics and no `no-store`: unlike the replay this is not a
    movement record to the second — it is a list of what was published over a path —
    but it is still a tenant's own data behind a session, so it inherits whatever the
    API's own headers say and adds nothing that would let an intermediary keep it.
    """
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    row = (
        (
            await session.execute(
                text(
                    "SELECT computed_at, version, payload FROM flight_context "
                    "WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("FlightContext", flight_id)
    payload = row["payload"] or {}
    return ContextOut(
        flight_id=flight_id,
        computed_at=row["computed_at"],
        version=payload.get("contract") or ctx.CONTEXT_CONTRACT,
        calculation=row["version"],
        sections=_worded(payload, principal.locale),
    )


@router.post("/flights/{flight_id}/context/recompute", response_model=ContextOut)
async def recompute_flight_context(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ContextOut:
    """Cross this flight with the sources again, and store what came back.

    **It is also the FIRST computation**, which is the price of having one writer —
    see the module header for why a GET does not reach six providers.

    It is not idempotent and it does not pretend to be: two calls a minute apart can
    store two different documents, because the NOTAM feed is a moving window and a
    zone can have been edited in between. That is the honest behaviour of a record
    of a consultation, and `computed_at` is what says which consultation is in the
    row.

    **Nothing is deleted before something is written.** A recompute that failed
    halfway would otherwise leave a flight with no context at all where it had a
    partial one, and a partial answer with its reasons is worth more than an absence.
    The row is replaced in a single statement, so the previous document survives any
    failure up to that point.
    """
    flight = await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    payload, measured = await _compute(session, principal, flight)
    computed_at = await _store(session, principal.tenant_id, flight_id, payload)
    log.info(
        "flight_context_computed",
        flight=str(flight_id),
        calculation=ctx.CONTEXT_VERSION,
        unavailable=sorted(
            name for name, section in payload["sections"].items() if not section.get("available")
        ),
        **measured,
    )
    return ContextOut(
        flight_id=flight_id,
        computed_at=computed_at,
        version=ctx.CONTEXT_CONTRACT,
        calculation=ctx.CONTEXT_VERSION,
        sections=_worded(payload, principal.locale),
    )
