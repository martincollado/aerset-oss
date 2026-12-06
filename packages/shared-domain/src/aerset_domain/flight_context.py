# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the platform knows about a flight it did not measure — the pure half (#244).

`djilog.py` decodes what the aircraft recorded. This module is the arithmetic that
crosses that record with what the platform already computes for a point and a
window: which sampled positions fall inside a published polygon, which stretch of
the flight that is, how a flown height compares with a limit, and — above all —
**the vocabulary of what could NOT be established**.

Pure and deterministic, like `notam.py`, `flight_conditions.py` and the permit
engine: no I/O, no clock reads, no network. Everything that talks to ENAIRE, to
MITECO, to Open-Meteo or to GFZ lives in `aerset_api.routes.flight_context`.

## The section is the unit, and `available: false` is a first-class answer

Every section of the payload carries `available`, a `reason_key` and its
`sources`. That is not defensive habit, it is the whole feature: a context that
fills a hole with something plausible is worse than a short one, because the
reader cannot tell the two apart. `geo.py` already writes this rule for the
protected-area lookup — «a failed lookup returns `available: false` rather than an
empty list; reporting "no protected areas" because a query broke is the one answer
this endpoint must never give» — and here it is enumerated instead of implied.

**A reason is a KEY and never a sentence** (issue #226, the shape `notam.py` took):
this payload is STORED, so a Spanish sentence frozen into a row would be the wrong
language for whoever reads the flight sheet next year, in the one part of the
product where being unable to disagree with us is the whole cost. The words are
composed at the edge by `messages.context_reason`, and the key is what
travels into the column.

**A ready section may carry a reason too**, and that is the second half of the
same idea: `ZONES_PUBLISHED_TODAY` annotates a section that WAS consulted and
answered. Measured against the real service on 2026-09-08 — all 1.678 rows of
ENAIRE's `ZGUAS_Aero` layer have `validFrom`, `validTo`, `startDateTime`,
`endDateTime`, `startTime`, `endTime` and `limitedApplicability` EMPTY, and `day`
= `ANY` — so there is no such thing as «the zones as they were at the hour of the
flight»: what can be answered is «the zones published today», and the section has
to say which of the two it is or it is answering a question nobody asked.

## Why the step is 100 m and not 50

Measured against Copernicus DEM GLO-90 through Open-Meteo, on the slope behind
Santander, twelve samples at three spacings:

| step | distinct ground elevations |
|-----:|---------------------------:|
| 25 m | 4 of 12 |
| 50 m | 7 of 12 |
| 100 m | 11 of 12 |

At 25 m eight of twelve samples read a DEM cell a previous sample had already
read, so eight twelfths of the terrain work bought nothing. 100 m is the smallest
step at which nearly every sample lands in its own cell, and it is also the step
at which a 10 km flight fits inside the provider's own hard limit of 100
coordinates per elevation call (measured: 100 → 200, 101 → HTTP 400).

**When the cap bites the step WIDENS, and the tail is never truncated.** Cutting
at the hundredth sample would silently drop the end of a long flight — and the end
of a flight is where the battery is low and the pilot is coming home, i.e. the
half somebody is most likely to be looking for.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise
from typing import Any

from aerset_domain.scene3d import zone_name

# ---------------------------------------------------------------------------
# 1 · The version of the calculation, which is NOT the version of the wire
# ---------------------------------------------------------------------------

#: The wire and storage contract of the payload, in the shape `replay.v1` already
#: uses. It travels inside the document (`version`) and it is what a reader checks
#: before trusting a field name.
CONTEXT_CONTRACT = "flight_context.v1"


def clean_stored_zone_names(sections: dict[str, Any]) -> dict[str, Any]:
    """The stored sections with every ZONE NAME read the way `scene3d.zone_name` reads it.

    `flight_context.payload` freezes the zones' names (`zones.zones[*].name`) and the name
    of the zone that lowered the height limit (`height.limit_zone`) the day the context is
    computed, and ENAIRE's names are HTML on the zones that come from AESA's register
    (`Hospital General de La Palma <br><b>Datos NO AIP.</b>…`, 2026-10-19). Contexts
    computed before the names were cleaned would print the markup on the screen and on the
    flight sheet for ever, so both readers clean on the way OUT. Idempotent, never
    mutates its argument, and returns the same object when there is nothing to change.
    """
    out = dict(sections)
    zones = sections.get("zones")
    if isinstance(zones, dict) and isinstance(zones.get("zones"), list):
        out["zones"] = {
            **zones,
            "zones": [
                {**z, "name": zone_name(z["name"])} if isinstance(z, dict) and z.get("name") else z
                for z in zones["zones"]
            ],
        }
    height = sections.get("height")
    if isinstance(height, dict) and isinstance(height.get("limit_zone"), str):
        out["height"] = {**height, "limit_zone": zone_name(height["limit_zone"])}
    return out


#: The version of the CALCULATION, stored in its own column. It moves when what we
#: compute changes even though the field names do not — a new source, a different
#: sampling step, a corrected comparison — and it is the only thing that can tell
#: a row computed by yesterday's code from one computed by today's.
#:
#: **Two numbers and not one**, and the reason is that they answer two different
#: questions: `CONTEXT_CONTRACT` answers «can I read this document», which is a
#: client's question, and this answers «is this row still worth keeping», which is
#: ours. Folding them would mean either bumping a public contract to record an
#: internal correction, or recording nothing.
CONTEXT_VERSION = 1

# ---------------------------------------------------------------------------
# 2 · Sampling the track
# ---------------------------------------------------------------------------

#: Metres between two samples of the track. See the header for the measurement
#: that chose it over 50 and over 25.
SAMPLE_STEP_M = 100.0

#: The hard ceiling on samples, and it is the PROVIDER's and not a taste of ours:
#: Open-Meteo's elevation endpoint accepts 100 coordinates in one call and answers
#: HTTP 400 for 101 (measured 2026-09-08). One call per flight is what keeps the
#: terrain half of this free, so the cap is that number exactly.
MAX_SAMPLES = 100

#: Metres each side of the track that surveyed obstacles are looked for in.
#:
#: 500 and not `geo.py`'s 2.000, and it is measured rather than chosen: around the
#: same Santander track, a 2 km buffer returns 138 obstacles and a 500 m one
#: returns 19. `geo.py` asks about a POINT somebody is thinking of flying from, so
#: two kilometres is the neighbourhood; here the question is what stood beside a
#: path that was actually flown, and 138 rows is the list nobody finishes reading
#: that `Obstacles` already warns about.
OBSTACLE_BUFFER_M = 500

#: The general height limit of a UAS operation in the open category, in metres
#: above the surface. It is the DEFAULT of the point, used when no zone over the
#: track publishes a ceiling of its own, and it is labelled as such on the wire
#: (`limit_basis`) precisely so that nobody reads it as a verdict about this
#: flight.
DEFAULT_HEIGHT_LIMIT_M = 120.0


@dataclass(frozen=True)
class TrackSample:
    """One position of the flight, kept for the crossings.

    `index` is the position in the SAMPLED list and `point` the index in the
    original track, so a segment can be reported in both vocabularies: the screen
    scrubs on `t_ms`, and a report of «samples 3 to 7» would mean nothing to it.
    """

    index: int
    point: int
    t_ms: int | None
    lat: float
    lon: float
    #: Metres above the take-off point, never above sea level (ADR-026). `None`
    #: when the record carries no height column — a CSV import, for instance.
    height_m: float | None


def located(lat: float | None, lon: float | None) -> bool:
    """A fix at exactly (0, 0) is not a position, it is the samples before the lock.

    The same rule and the same reason as `replay.py::_located` and
    `flightlog.py`: taking them as good sends the trace to Null Island and turns a
    300 m flight into a 5.000 km one. It is repeated here rather than imported
    because this module may not depend on the API, and it is three characters.
    """
    return lat is not None and lon is not None and bool(lat or lon)


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt

    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000.0 * asin(sqrt(a))


def track_length_m(points: list[tuple[float, float]]) -> float:
    """Ground distance along the located points, in metres."""
    total = 0.0
    for (a1, b1), (a2, b2) in pairwise(points):
        total += _haversine_m(a1, b1, a2, b2)
    return total


def sample_track(
    lat: list[float | None],
    lon: list[float | None],
    *,
    t_ms: list[int] | None = None,
    height: list[float | None] | None = None,
    step_m: float = SAMPLE_STEP_M,
    max_samples: int = MAX_SAMPLES,
) -> tuple[list[TrackSample], float]:
    """The track thinned to one position every `step_m`, and the step really used.

    Returns the samples and the step, because the step is a fact about the answer:
    a caller that printed `SAMPLE_STEP_M` would be printing the request and not
    what happened. The FIRST and the LAST located points always survive — a
    context that did not include the take-off point would be answering about a
    flight that started somewhere else.

    **The widening loop, and why it is a loop and not a division.** The obvious
    shape is «if too many samples, set the step to length / max». That undershoots:
    the walk keeps a point as soon as it is `step` away from the last KEPT one, so
    on a path that doubles back the count is not a linear function of the step.
    Three doublings are enough in every case measured and the loop stops there,
    falling back to an even slice of the located points — which is the one shape
    that cannot exceed the cap, and which is why the cap is a guarantee rather
    than a hope. The provider answers HTTP 400 on 101 coordinates, so «usually
    under a hundred» is not good enough.
    """
    points = [(i, a, b) for i, (a, b) in enumerate(zip(lat, lon, strict=False)) if located(a, b)]
    if not points:
        return [], step_m

    def at(i: int) -> tuple[int | None, float | None]:
        stamp = t_ms[i] if t_ms is not None and i < len(t_ms) else None
        tall = height[i] if height is not None and i < len(height) else None
        return stamp, tall

    def walk(step: float) -> list[TrackSample]:
        kept: list[TrackSample] = []
        previous: tuple[float, float] | None = None
        for point, a, b in points:
            if previous is not None and _haversine_m(previous[0], previous[1], a, b) < step:
                continue
            stamp, tall = at(point)
            kept.append(TrackSample(len(kept), point, stamp, a, b, tall))
            previous = (a, b)
        last = points[-1]
        if kept[-1].point != last[0]:
            stamp, tall = at(last[0])
            kept.append(TrackSample(len(kept), last[0], stamp, last[1], last[2], tall))
        return kept

    used = step_m
    samples = walk(used)
    for _ in range(3):
        if len(samples) <= max_samples:
            return samples, used
        used *= len(samples) / max_samples
        samples = walk(used)
    if len(samples) <= max_samples:
        return samples, used

    # The guarantee, and it is deliberately crude: an even slice of the located
    # points cannot exceed the cap whatever the shape of the path.
    stride = max(1, (len(points) + max_samples - 1) // max_samples)
    chosen = points[::stride]
    if chosen[-1][0] != points[-1][0]:
        chosen = [*chosen[: max_samples - 1], points[-1]]
    out: list[TrackSample] = []
    for i, (point, a, b) in enumerate(chosen):
        stamp, tall = at(point)
        out.append(TrackSample(i, point, stamp, a, b, tall))
    return out, used


# ---------------------------------------------------------------------------
# 3 · Which samples are inside a published polygon, and which stretch that is
# ---------------------------------------------------------------------------


def inside_rings(lat: float, lon: float, rings: list[list[list[float]]]) -> bool:
    """Is the point inside this polygon? Ray casting, `[lon, lat]` per vertex.

    **LON FIRST**, which is what ArcGIS emits and what GeoJSON expects, and the
    opposite of what a mapping library wants for a point. Stated here rather than
    left to be rediscovered, because the same swap once returned zero rows from
    MITECO with no error at all (`geo.py::AirspaceZone.rings`).

    **Every ring counts as its own enclosure and none is treated as a hole**, and
    that is a decision with a direction. ArcGIS publishes holes as rings wound the
    other way, so honouring them means trusting a winding order this code has not
    measured on 1.678 zones; getting it wrong the other way — treating a second
    enclosure as a hole — would draw a zone as absent exactly where it is present.
    Between an over-report and an under-report of a restriction, this product
    over-reports. `geo.py::_rings` takes the same line for the same reason.
    """
    return any(_inside_one(lat, lon, ring) for ring in rings)


def _inside_one(lat: float, lon: float, ring: list[list[float]]) -> bool:
    inside = False
    count = len(ring)
    if count < 3:
        return False
    for i in range(count):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % count][0], ring[(i + 1) % count][1]
        if (y1 > lat) != (y2 > lat):
            crossing = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < crossing:
                inside = not inside
    return inside


@dataclass(frozen=True)
class Segment:
    """A stretch of the flight, in both vocabularies the readers have.

    `from_index`/`to_index` are sample positions, `from_t_ms`/`to_t_ms` the clock
    the replay scrubs on. Both, because the screen has a time cursor and the
    flight sheet has a table, and a stretch expressed in only one of them has to
    be re-derived by whoever holds the other.
    """

    from_index: int
    to_index: int
    from_t_ms: int | None
    to_t_ms: int | None


def segments_of(samples: list[TrackSample], hits: list[bool]) -> list[Segment]:
    """The runs of consecutive `True`, as stretches.

    One `Segment` per run and never one per sample: a flight that crossed a zone
    once is one stretch, and forty rows saying the same thing is a list nobody
    reads — the failure `notam.py` names as the reason it filters at all.

    A single sample inside is a stretch whose ends coincide. It is reported and not
    dropped: at a 100 m step, one sample inside a polygon is up to 200 m of flight,
    which is most of a short operation.
    """
    if len(hits) != len(samples):
        # An `IndexError` from inside `_segment` names neither list. This is the
        # shape a caller gets wrong by filtering the samples for one section and
        # not for the next, and the stretch it would report belongs to somewhere
        # else entirely.
        raise ValueError(
            f"segments_of needs one flag per sample: {len(hits)} flags, {len(samples)} samples"
        )
    out: list[Segment] = []
    start: int | None = None
    for i, hit in enumerate(hits):
        if hit and start is None:
            start = i
        elif not hit and start is not None:
            out.append(_segment(samples, start, i - 1))
            start = None
    if start is not None:
        out.append(_segment(samples, start, len(hits) - 1))
    return out


def _segment(samples: list[TrackSample], lo: int, hi: int) -> Segment:
    return Segment(lo, hi, samples[lo].t_ms, samples[hi].t_ms)


# ---------------------------------------------------------------------------
# 4 · The height, which is TWO halves and no verdict
# ---------------------------------------------------------------------------


class LimitBasis(StrEnum):
    """WHOSE limit the number beside the flown height is.

    A key the interface joins a sentence on, never a caption — the shape
    `flight_conditions.Factor` settled. There are exactly two: the general one of
    the open category, and a ceiling a UAS zone over the track publishes itself.
    A third would be this module having an opinion about somebody's operation.
    """

    #: `DEFAULT_HEIGHT_LIMIT_M`, i.e. what applies where no zone says otherwise.
    CATALOGUE = "CATALOGUE"
    #: A zone over the track publishes a lower ceiling of its own.
    ZONE = "ZONE"


@dataclass(frozen=True)
class HeightLimit:
    """The limit our catalogue says applied over this track, and whose it is."""

    metres: float
    basis: LimitBasis
    #: The zone's name when the basis is `ZONE`, `None` otherwise.
    zone: str | None = None


def lowest_zone_ceiling(
    ceilings: list[tuple[str | None, float | None, str | None]],
) -> HeightLimit:
    """The limit over the track: the lowest AGL zone ceiling, else the general one.

    Each entry is `(zone name, upper limit, its vertical reference)` as ENAIRE
    publishes them.

    **Only an AGL ceiling is comparable and the rest are ignored**, which is the
    precedent `_zone_applies` and `notam.parse_level_m_agl` both set: the flown
    height in this product is metres above the TAKE-OFF POINT, so an AMSL or
    flight-level ceiling needs the terrain elevation under the aircraft and
    converting it with a guessed ground level is not an option this codebase
    takes. Measured on the Santander track: of four zones, `TMA SANTANDER` tops out
    `4420 AMSL` and `ATZ SANTANDER` floors at `60 AMSL` — read as AGL, either would
    be a fabricated number in a sentence about somebody's flight.

    **A ceiling ABOVE the general limit does not become the limit.** `SANTANDER/Seve
    Ballesteros` publishes `900 AGL`, and answering «the limit here was 900 m»
    because a zone's volume reaches that high would use a zone's extent as a
    permission. Only a ceiling that is LOWER than the general one replaces it.
    """
    best: tuple[float, str | None] | None = None
    for name, upper, reference in ceilings:
        if upper is None or (reference or "").strip().upper() != "AGL":
            continue
        if upper <= 0 or upper >= DEFAULT_HEIGHT_LIMIT_M:
            continue
        if best is None or upper < best[0]:
            best = (float(upper), name)
    if best is None:
        return HeightLimit(DEFAULT_HEIGHT_LIMIT_M, LimitBasis.CATALOGUE)
    return HeightLimit(best[0], LimitBasis.ZONE, best[1])


def height_max_m(height: list[float | None]) -> float | None:
    """The highest value the record carries, or `None` when it carries none.

    `None` and never `0.0`: a flight whose height column is missing is not a flight
    that stayed on the ground, and a zero here would be compared against a limit
    and printed as a measurement.
    """
    values = [v for v in height if v is not None]
    return max(values) if values else None


# ---------------------------------------------------------------------------
# 5 · The vocabulary of what could not be established
# ---------------------------------------------------------------------------


class ContextReason(StrEnum):
    """WHY a section is not what it would have been — the key, never the sentence.

    They are an `enum` for the reason `notam.NotamReason` is one: it makes the
    vocabulary enumerable, so `test_flight_context.py` can cross these against the
    catalogue in both directions and go red, instead of a reason quietly rendering
    as nothing. A key with no sentence behind it is the failure that crossing
    exists to make impossible.

    **The values are dotted and prefixed `flight_context.`** because they are also
    what is stored in the row and what appears in a log line: a bare
    `enaire_unreachable` read out of `payload` a year from now names no surface.

    Two of them annotate a section that IS available (`ZONES_PUBLISHED_TODAY`,
    `AIRCRAFT_LIMIT_NOT_RECORDED`), which is why this type is not called
    `Unavailable`: the honest answer to «what does this section not tell you» is
    sometimes a caveat and not a failure.
    """

    # --- the whole crossing ------------------------------------------------
    #: The flight carries no usable position at all: no telemetry blob and no
    #: stored polyline, or every sample sitting at (0, 0).
    NO_TRACK = "flight_context.no_track"

    # --- zones -------------------------------------------------------------
    #: ENAIRE could not be reached, or answered with an error body. NOT «no zones».
    ZONES_UNREACHABLE = "flight_context.zones.unreachable"
    #: The section IS available, and this is what it does not say: ENAIRE publishes
    #: no temporal validity per zone (measured: `validFrom`, `validTo`,
    #: `startDateTime`, `endDateTime`, `startTime`, `endTime` and
    #: `limitedApplicability` empty in all 1.678 rows of the layer, `day` = `ANY`),
    #: so these are the zones published TODAY and not the ones in force at the
    #: hour of the flight.
    ZONES_PUBLISHED_TODAY = "flight_context.zones.published_today"

    # --- NOTAM -------------------------------------------------------------
    #: The feed publishes only NOTAMs still in force. Measured 2026-09-08 over the
    #: whole UAS layer: 823 NOTAMs, ZERO of them lapsed — the earliest end of
    #: validity was six minutes after the measurement. So for a flight that is
    #: over, whatever expired in between cannot be recovered from any source we
    #: have, and the list is incomplete BY CONSTRUCTION rather than by a failure.
    NOTAM_ONLY_STILL_IN_FORCE = "flight_context.notam.not_retrievable_for_past_flights"
    #: The feed could not be reached at all, which is a different fact.
    NOTAM_UNREACHABLE = "flight_context.notam.unreachable"

    # --- protected areas ---------------------------------------------------
    #: The MITECO lookup could not be performed. NOT «no protected areas».
    PROTECTED_AREAS_UNREACHABLE = "flight_context.protected_areas.unreachable"

    # --- height ------------------------------------------------------------
    #: The record carries no height column, so there is nothing to compare with a
    #: limit. A CSV import is the ordinary case.
    HEIGHT_NOT_RECORDED = "flight_context.height.not_recorded"
    #: The section IS available, and this is the half of it that is missing: the
    #: aircraft's OWN configured ceiling (`maxAllowedHeight`) and its return-home
    #: height (`goHomeHeight`) are in the DJI record and are not among the columns
    #: `djilog._SERIES` keeps, so no row of ours holds them. Reporting 120 in their
    #: place would be printing our catalogue's number under a label that says the
    #: aircraft's.
    AIRCRAFT_LIMIT_NOT_RECORDED = "flight_context.height.aircraft_limit_not_recorded"

    # --- terrain and obstacles ---------------------------------------------
    #: The elevation provider could not be reached, so AMSL floors stay
    #: undecidable — exactly as they behaved before this existed.
    TERRAIN_UNREACHABLE = "flight_context.terrain.unreachable"
    #: The studio's own limit on calls to the provider bit. It DEGRADES here and
    #: never refuses the whole context, the decision `_terrain_elevation` argues.
    TERRAIN_RATE_LIMITED = "flight_context.terrain.rate_limited"
    #: The obstacle service answered with an error. An empty list is NOT a clear
    #: sky either way — see `geo.Obstacles`.
    OBSTACLES_UNREACHABLE = "flight_context.terrain.obstacles_unreachable"

    # --- weather -----------------------------------------------------------
    #: No commercial key is configured (or the provider refused it), so the past
    #: day would be asked for on the free tier — which #182 established does not
    #: permit charging for what is served on it. Refused on the licence and not on
    #: the network.
    WEATHER_NOT_CONTRACTED = "flight_context.weather.not_contracted"
    #: The provider could not be reached, or answered with an error body.
    WEATHER_UNREACHABLE = "flight_context.weather.unreachable"
    #: The provider answered, and holds nothing YET for the hours of this flight:
    #: a recent day whose slot carries no figure at all. Recomputing later fills
    #: it in.
    WEATHER_DAY_NOT_PUBLISHED = "flight_context.weather.day_not_published"
    #: The provider answered, and this day is OLDER than the past window the
    #: forecast endpoint keeps (documented 92 days, measured about 64 on
    #: 2026-09-09): HTTP 400 naming its own range, or a slot with every column
    #: null for a day well past a week old. Recomputing will not change it; an
    #: older figure would have to come from another source (ERA5 via Copernicus).
    WEATHER_BEYOND_THE_WINDOW = "flight_context.weather.beyond_the_window"
    #: OUR OWN limit on calls to the provider bit — never the provider refusing.
    #: It DEGRADES here, exactly as `TERRAIN_RATE_LIMITED` does one section up and
    #: for the same reason: with no weather there is still a whole context, and a
    #: 429 over one figure would throw the rest of it away.
    WEATHER_RATE_LIMITED = "flight_context.weather.rate_limited"

    # --- Kp ----------------------------------------------------------------
    #: The Kp archive could not be reached.
    KP_UNREACHABLE = "flight_context.kp.unreachable"
    #: The archive answered and has no interval covering the flight.
    KP_DAY_NOT_PUBLISHED = "flight_context.kp.day_not_published"

    # --- the window --------------------------------------------------------
    #: The row has a date but no hours, so the window is the whole local day. Every
    #: NOTAM stays and the operator is told that the hours are what would narrow
    #: the list — the honest input for «we do not know when», and the same
    #: behaviour `_flight_window` already has.
    WINDOW_HOURS_NOT_RECORDED = "flight_context.window.hours_not_recorded"


#: The reasons that annotate a section which IS available. Enumerated so a caller
#: cannot decide it case by case, and crossed by the test suite: the day a caveat
#: is used to mark a section unavailable, or an unavailability is smuggled in as a
#: caveat, the two lists disagree and something goes red.
CAVEATS: frozenset[ContextReason] = frozenset(
    {
        ContextReason.ZONES_PUBLISHED_TODAY,
        ContextReason.AIRCRAFT_LIMIT_NOT_RECORDED,
        ContextReason.WINDOW_HOURS_NOT_RECORDED,
    }
)


# ---------------------------------------------------------------------------
# 6 · Where every figure came from, and when it was true
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """A provenance: a name, an addressable page and the DATE the datum was true.

    Never a bare name. `geo.py` already carries an attribution per dataset and
    `volmet.py` a `VINTAGE` beside it; what this adds is that the date is per
    SECTION and not per product, because the answer to «when was this true» is
    2026-06-08 for a zone ENAIRE last edited then and the flight's own day for the
    weather. A source without its date is an assertion, and this product does not
    make those.
    """

    name: str
    url: str | None = None
    #: ISO date or timestamp. `None` only when the source publishes none at all.
    as_of: str | None = None

    def as_wire(self) -> dict[str, str | None]:
        return {"name": self.name, "url": self.url, "as_of": self.as_of}
