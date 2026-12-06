# SPDX-License-Identifier: AGPL-3.0-or-later
"""A location is an AREA OF OPERATION, not a point — the pure half (#260).

The owner, 2026-09-09: «un rodaje se hace sobre varios puntos; una localización
puede tener varios puntos o regiones y se calcula en base a eso». Until now a
location was `lat`/`lon` plus three hand-ticked boxes, which answers «what is
under this square metre». A shoot happens over hectares, and the real question is
**which published zone each part of the area falls in, and which of them is the
worst case**.

This module is the arithmetic of that question, and nothing else. Pure and
deterministic, like `flight_context.py`, `notam.py` and the permit engine: no
I/O, no clock, no network. Everything that talks to ENAIRE, to MITECO or to
PostGIS lives in `aerset_api.routes.locations`.

## It is the SAME question `flight_context` already answers, with another geometry

0107 crosses the TRACK of a flight against the UAS zones, the protected spaces
and the published limits. A polygon is that question with a surface instead of a
line, so what is reusable is reused and named here rather than copied:

- `flight_context.lowest_zone_ceiling` picks the governing ceiling, with its
  measured rule that only an AGL limit is comparable and that a ceiling ABOVE the
  general one does not become the limit. `worst_case` calls it. Writing a second
  ceiling picker would be two places able to disagree about which zone won, which
  is the failure `_zones_section` already names.
- `flight_context.ContextReason` is the vocabulary of what could not be
  established. `AreaReason` extends the same idea to a surface instead of
  re-deriving it, and the reasons that mean the same thing carry the same words.

What is NOT reused is the SEGMENT: a stretch of a flight has a beginning and an
end in time, and a polygon has neither. What replaces it is the **coverage**, the
fraction of the area that falls inside the zone, which is the same information
—how much of what I am doing is in there— for a shape that does not advance.

## COVERAGE is a fraction and never a verdict

`0.0 … 1.0`, computed by PostGIS as `ST_Area(ST_Intersection(area, zone)) /
ST_Area(area)` over `geography`, i.e. in square metres and not in square degrees.
The route measures it; this module only ever compares and orders it.

**A coverage of zero is kept and not dropped**, the same decision `_zones_section`
takes for a zone with no sample inside: the query said the polygons intersect, and
an intersection whose area rounds to nothing is a zone whose EDGE runs through the
area of operation — which is precisely the case somebody is going to walk into.

## The three boxes, and why an unrecognised zone ticks nothing

`in_ctr`, `near_aerodrome` and `in_protected_area` are what the permit engine
reads, and its contract does not move: three booleans, exactly as before. What
moves is where they come from (`ConditionsSource`).

The markers below are narrow ON PURPOSE and follow the precedent of
`spots._RESTRICTED_MARKERS`: matched case-insensitively against the zone's own
published words, and anything unrecognised ticks NO box. That is not the
dangerous direction here, and the reason is worth writing: **a box that stays
unticked hides nothing**, because every zone the area crosses is listed beside it
with its own name, its own published limits and its own message. What the box
decides is which paperwork the engine asks for; what the list decides is what the
operator reads. Guessing wrong on the first would put a form in front of somebody
for no reason and, worse, would make the boxes untrustworthy the day one of them
is right.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise
from math import asin, atan2, cos, degrees, radians, sin

from aerset_domain.flight_context import HeightLimit, lowest_zone_ceiling

# ---------------------------------------------------------------------------
# 1 · The contract, and the two vocabularies stored in the database
# ---------------------------------------------------------------------------

#: The wire contract of the assessment, in the shape `flight_context.v1` uses. It
#: travels inside the document and it is what a reader checks before trusting a
#: field name.
ASSESSMENT_CONTRACT = "location_assessment.v1"


class AreaKind(StrEnum):
    """What somebody drew. Two values, and the second is not a special case.

    A circle is STORED as a polygon —a spatial query knows nothing about circles—
    and keeps its centre and its radius beside it, because a 64-sided buffer read
    back as a circle would answer 299,7 m where somebody wrote 300, and 299,4 the
    next time it was edited. Migration 0115 holds that as two `CHECK`s.
    """

    CIRCLE = "circle"
    POLYGON = "polygon"


class ConditionsSource(StrEnum):
    """Where the three boxes of a location come from.

    A vocabulary and not a boolean pair, because there are three states and only
    one of them is new: a location nobody has drawn is still ticked by hand.
    """

    #: Somebody ticked them. Every row that existed before 0115 is this.
    MANUAL = "MANUAL"
    #: Derived from the areas by `derive_conditions`.
    MEASURED = "MEASURED"
    #: The measurement said one thing and the operator says another, with the
    #: reason written down. Migration 0115 refuses this state without one.
    OVERRIDE = "OVERRIDE"


class AreaReason(StrEnum):
    """WHY an area, or a whole assessment, is not what it would have been.

    A KEY and never a sentence, the rule `flight_context.ContextReason` writes
    down at length (#226): the words are composed at the edge, and what travels
    is the key. Values are dotted and prefixed `location_areas.` so that one read
    out of a log line a year from now names a surface.
    """

    # --- what makes an assessment answer about the POINT ---------------------
    #: The location has no area drawn, so it is assessed by its point exactly as
    #: it was before this existed. NOT a failure: it is the ordinary state of
    #: every location that already existed.
    NO_AREAS = "location_areas.no_areas"
    #: The location has neither areas nor coordinates, so there is nothing to
    #: cross with anything.
    NOT_LOCATED = "location_areas.not_located"

    # --- the sources ---------------------------------------------------------
    #: ENAIRE could not be reached, or answered with an error body. NOT «no zones»
    #: — reporting a clear sky because a query broke is the one answer this
    #: product must never give.
    ZONES_UNREACHABLE = "location_areas.zones.unreachable"
    #: The section IS available, and this is what it does not say. Measured over
    #: the whole layer on 2026-09-08 and written down in `flight_context`: ENAIRE
    #: publishes no temporal validity per zone, so what can be answered is «the
    #: zones published today».
    ZONES_PUBLISHED_TODAY = "location_areas.zones.published_today"
    #: The MITECO lookup could not be performed. NOT «no protected areas».
    PROTECTED_AREAS_UNREACHABLE = "location_areas.protected_areas.unreachable"

    # --- what a drawing can be wrong about -----------------------------------
    #: Fewer than three distinct vertices: that is a line or a point, not a
    #: surface, and PostGIS would refuse it with a message about rings.
    RING_TOO_SHORT = "location_areas.ring.too_short"
    #: The outline crosses itself. PostGIS stores it and then answers a NEGATIVE
    #: or a halved area with no error at all, which is the silent failure this
    #: check exists for.
    RING_SELF_INTERSECTS = "location_areas.ring.self_intersects"
    #: A radius outside what an operation is. See `MIN_RADIUS_M`/`MAX_RADIUS_M`.
    RADIUS_OUT_OF_RANGE = "location_areas.circle.radius_out_of_range"


#: The reasons that annotate an assessment which IS available, enumerated so a
#: caller cannot decide it case by case. Same shape and same purpose as
#: `flight_context.CAVEATS`, and crossed by the test suite in both directions.
CAVEATS: frozenset[AreaReason] = frozenset({AreaReason.ZONES_PUBLISHED_TODAY, AreaReason.NO_AREAS})


# ---------------------------------------------------------------------------
# 2 · A circle, which is a polygon this module writes down once
# ---------------------------------------------------------------------------

#: Sides of the polygon a circle is stored as.
#:
#: 64 and not 32, measured rather than chosen: the area of a regular n-gon
#: inscribed in a circle is `(n/2)·sin(2π/n)/π` of it — 32 sides lose **0,64 %**
#: of the surface and 64 lose **0,16 %**. On a 300 m circle (28,3 ha) that is
#: 1.800 m² against 450 m², and the number this feeds is a COVERAGE FRACTION
#: printed to the operator. 128 would halve it again and double every stored
#: outline for a tenth of a percent nobody can act on.
CIRCLE_SEGMENTS = 64

#: The radius of a circle somebody draws, in metres. The floor is not a taste: a
#: 5 m circle is a point with decoration, and its coverage against any published
#: zone is either 0 or 1 with nothing in between, which is the answer a POINT
#: already gives for free. The ceiling is the open category's own visual-line-of-
#: sight ballpark; past it the drawing has stopped describing one operation.
MIN_RADIUS_M = 10.0
MAX_RADIUS_M = 20_000.0

#: Metres of the earth's radius, the same figure `flight_context._haversine_m`
#: uses. Written here rather than imported from it because that one is private
#: and this module may not reach into another's underscore.
EARTH_RADIUS_M = 6_371_000.0


def circle_ring(
    lat: float, lon: float, radius_m: float, *, segments: int = CIRCLE_SEGMENTS
) -> list[list[float]]:
    """A circle as a closed ring of `[lon, lat]` vertices.

    **LON FIRST**, which is what GeoJSON expects and what ArcGIS emits, and the
    opposite of what a mapping library wants for a point. Stated here rather than
    left to be rediscovered, because the same swap once returned zero rows from
    MITECO with no error at all.

    Walked on the SPHERE (`asin`/`atan2`) and not by dividing metres by 111.320:
    the flat approximation draws an ellipse whose east-west radius is off by
    `1/cos(lat)`, i.e. **38 % at 43,5° N** — a 300 m circle over Santander that is
    300 m north-south and 414 m east-west. Nothing about it looks wrong on a map,
    and every coverage computed from it is a different number from the one the
    operator typed.

    The ring is CLOSED (last vertex == first), which is what PostGIS and GeoJSON
    both require of a polygon ring.
    """
    angular = radius_m / EARTH_RADIUS_M
    phi, lam = radians(lat), radians(lon)
    ring: list[list[float]] = []
    for i in range(segments):
        bearing = 2 * 3.141592653589793 * i / segments
        phi2 = asin(sin(phi) * cos(angular) + cos(phi) * sin(angular) * cos(bearing))
        lam2 = lam + atan2(
            sin(bearing) * sin(angular) * cos(phi),
            cos(angular) - sin(phi) * sin(phi2),
        )
        ring.append([round(degrees(lam2), 7), round(degrees(phi2), 7)])
    ring.append(list(ring[0]))
    return ring


def close_ring(ring: list[list[float]]) -> list[list[float]]:
    """The ring with its first vertex repeated at the end, if it was not already.

    An editor hands over what somebody clicked, and what somebody clicks is an
    open path: closing it is a fact about the FORMAT and not an edit of the
    drawing, so it happens once, here, and not in each of the two runtimes that
    would otherwise each have their own idea of what «closed» means.
    """
    if len(ring) >= 2 and ring[0][0] == ring[-1][0] and ring[0][1] == ring[-1][1]:
        return [list(v) for v in ring]
    return [list(v) for v in ring] + [list(ring[0])]


def _segments_cross(a: list[float], b: list[float], c: list[float], d: list[float]) -> bool:
    """Do the open segments `ab` and `cd` cross? Orientation test, no tolerance.

    Touching at a shared endpoint is NOT a crossing — consecutive sides of any
    polygon share one — so the caller skips adjacent pairs and this only has to
    answer about the general case.
    """

    def side(p: list[float], q: list[float], r: list[float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1, d2 = side(c, d, a), side(c, d, b)
    d3, d4 = side(a, b, c), side(a, b, d)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def self_intersects(ring: list[list[float]]) -> bool:
    """Whether the outline crosses itself.

    **This is checked because PostGIS does NOT refuse it.** A bow-tie polygon is
    stored happily and then `ST_Area` answers the difference of its two lobes —
    on a symmetric one, zero — and `ST_Intersection` answers about a surface
    nobody drew. No exception anywhere: the area of operation simply stops being
    the thing on the screen. `ST_IsValid` would catch it in the database, but the
    honest place to say so is the editor, before the shape is saved and while the
    person can still see which two sides are the problem.
    """
    closed = close_ring(ring)
    sides = list(pairwise(closed))
    total = len(sides)
    for i in range(total):
        for j in range(i + 1, total):
            # Adjacent sides share a vertex, and the last shares one with the
            # first: neither is a crossing.
            if j == i + 1 or (i == 0 and j == total - 1):
                continue
            if _segments_cross(*sides[i], *sides[j]):
                return True
    return False


def validate_ring(ring: list[list[float]]) -> AreaReason | None:
    """`None` when the outline is a surface this product can measure.

    Two failures and no more: too few vertices, and an outline that crosses
    itself. Everything else a polygon can be wrong about —a hole, a zero-length
    side, a duplicated vertex— either PostGIS refuses out loud or it makes no
    difference to a coverage fraction.
    """
    distinct = {(round(v[0], 9), round(v[1], 9)) for v in ring}
    if len(distinct) < 3:
        return AreaReason.RING_TOO_SHORT
    if self_intersects(ring):
        return AreaReason.RING_SELF_INTERSECTS
    return None


def validate_radius(radius_m: float | None) -> AreaReason | None:
    """`None` when the radius describes one operation. See `MIN_RADIUS_M`."""
    if radius_m is None or not (MIN_RADIUS_M <= radius_m <= MAX_RADIUS_M):
        return AreaReason.RADIUS_OUT_OF_RANGE
    return None


# ---------------------------------------------------------------------------
# 3 · What an area crosses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ZoneOverlap:
    """One published UAS zone, and HOW MUCH of the area falls inside it.

    The fields are ENAIRE's own, assembled the way `_zones_section` assembles
    them: the value, its unit and its vertical reference arrive apart, and every
    screen recomposing them its own way is how a NOTAM's feet were once read as
    metres. `lower_limit`/`upper_limit` are the assembled TEXT; `upper_m` and
    `upper_reference` are what the ceiling arithmetic reads.
    """

    name: str | None
    identifier: str | None
    #: `extendedProperties`, which is what an operator can act on, and never
    #: `type` (`COMMON`/`CUSTOMIZED`).
    kind: str | None
    reasons: str | None
    message: str | None
    authority: str | None
    lower_limit: str | None
    upper_limit: str | None
    upper_m: float | None
    upper_reference: str | None
    updated_at: str | None
    #: 0.0 … 1.0 of the area's surface. Zero is a real answer: see the header.
    coverage: float
    #: The floor, in METRES (converted from feet where ENAIRE publishes feet),
    #: and its vertical reference. What `derive_conditions` reads to store the
    #: floor of the zone that ticks a box: without it the engine fails closed and
    #: a TMA whose floor is 305 m AGL demanded coordination for a 60 m flight.
    lower_m: float | None = None
    lower_reference: str | None = None


@dataclass(frozen=True)
class ProtectedOverlap:
    """One MITECO space over the area, and how much of it is inside.

    `authority` is the useful output and the reason this exists at all:
    overflying a protected space is not forbidden, it needs THAT space's
    manager's authorisation, so WHO TO ASK is the answer. `geo.py` and
    `_protected_areas` write the same sentence about the same table.

    There is no outline here, and that is a MEASUREMENT and not an omission —
    `flight_context._protected_areas` carries the figures: 138 KB average and
    5,1 MB worst case per `ST_AsGeoJSON`.
    """

    source: str | None
    name: str | None
    designation: str | None
    designation_code: str | None
    authority: str | None
    region: str | None
    coverage: float


# ---------------------------------------------------------------------------
# 4 · The worst case, which is the answer the owner asked for
# ---------------------------------------------------------------------------

#: Zone words that mean CONTROLLED AIRSPACE around an airport, i.e. what the
#: `in_ctr` box asks about. Matched case-insensitively against the zone's own
#: published words, the precedent of `spots._RESTRICTED_MARKERS`. Narrow on
#: purpose — see the module header for why an unrecognised zone ticks nothing.
CTR_MARKERS = ("ctr", "tma", "cta", "rmz", "tmz")

#: And the words that mean an AERODROME is what is underneath. `atz` and `fiz`
#: are here and not above because they are the aerodrome's own traffic zone: the
#: box they answer is «próximo a aeródromo».
AERODROME_MARKERS = (
    "atz",
    "fiz",
    "aerodrom",
    "aeródrom",
    "aeropuert",
    "airport",
    "helipuerto",
    "heliport",
    "airfield",
)


def _mentions(overlap: ZoneOverlap, markers: tuple[str, ...]) -> bool:
    words = " ".join(part for part in (overlap.name, overlap.kind, overlap.reasons) if part).lower()
    return any(marker in words for marker in markers)


#: Vertical references under which a published floor is a height over the
#: ground, which is what `ctr_floor_m`/`aerodrome_floor_m` store and what
#: `zone_applies_at_height` compares against the shoot's ceiling.
_GROUND_REFERENCES = frozenset({"AGL", "SFC"})


def floor_over_ground(zones: list[ZoneOverlap]) -> int | None:
    """The lowest floor of these zones, in whole metres over the ground.

    `None` whenever it cannot be AFFIRMED, and `None` makes the engine fail
    closed (`zone_applies_at_height`): no zones, a zone without a published
    floor, or a floor referred to the sea (AMSL) or a flight level, which needs
    the terrain to become a height over the ground and is not converted here.
    Rounded DOWN, so the stored floor is never above the published one.
    """
    if not zones:
        return None
    floors: list[float] = []
    for zone in zones:
        reference = (zone.lower_reference or "").strip().upper()
        if zone.lower_m is None or reference not in _GROUND_REFERENCES:
            return None
        floors.append(zone.lower_m)
    return math.floor(min(floors))


@dataclass(frozen=True)
class DerivedConditions:
    """The three booleans the permit engine reads, derived from the measurement.

    **The engine's contract does not move**: it takes three booleans and it took
    three booleans before. What this type adds is only that they can now be
    ANSWERED instead of asked, and `ConditionsSource` is what says which.

    The two floors travel beside the booleans and NOT in `as_wire`: that dict is
    what is compared against the stored boxes to offer an override, and a floor
    is not a box somebody ticks.
    """

    in_ctr: bool
    near_aerodrome: bool
    in_protected_area: bool
    ctr_floor_m: int | None = None
    aerodrome_floor_m: int | None = None

    def as_wire(self) -> dict[str, bool]:
        return {
            "in_ctr": self.in_ctr,
            "near_aerodrome": self.near_aerodrome,
            "in_protected_area": self.in_protected_area,
        }

    def differs_from(self, in_ctr: bool, near_aerodrome: bool, protected: bool) -> bool:
        """Whether the measurement contradicts what is stored on the location.

        The screen needs exactly this to be able to offer the override without
        deciding anything itself.
        """
        return (self.in_ctr, self.near_aerodrome, self.in_protected_area) != (
            in_ctr,
            near_aerodrome,
            protected,
        )


def derive_conditions(
    zones: list[ZoneOverlap], protected: list[ProtectedOverlap]
) -> DerivedConditions:
    """The three boxes, from every zone every area of the location crosses.

    ANY area ticks the box for the whole location, and that is the shape of the
    question: the boxes describe the operation, and an operation one third of
    which sits inside a CTR is an operation inside a CTR. Averaging the coverage
    or demanding a majority would be inventing a threshold nobody published.

    A zone whose coverage is ZERO still ticks, for the reason the header gives:
    the query said the polygons meet, so the zone's edge runs through the area.

    Each box that ticks also carries the lowest floor of the zones that ticked
    it (`floor_over_ground`), because a zone is a volume: measured on
    2026-09-28, Ucieda sits under TMA SANTANDER from 305 m AGL and the box
    ticked with no floor, so the engine demanded CTR coordination for a flight
    capped at 60 m.
    """
    controlled = [z for z in zones if _mentions(z, CTR_MARKERS)]
    aerodrome = [z for z in zones if _mentions(z, AERODROME_MARKERS)]
    return DerivedConditions(
        in_ctr=bool(controlled),
        near_aerodrome=bool(aerodrome),
        in_protected_area=bool(protected),
        ctr_floor_m=floor_over_ground(controlled),
        aerodrome_floor_m=floor_over_ground(aerodrome),
    )


@dataclass(frozen=True)
class WorstCase:
    """The hardest thing that applies anywhere over the area.

    Two halves, and they are deliberately separate. `limit` is the CEILING, and
    it is `flight_context`'s arithmetic to the letter (only an AGL ceiling is
    comparable; a ceiling above the general limit is not a permission). `zones`
    is HOW MANY zones apply and `worst_coverage` how much of the area the most
    covering one takes, which is what says whether this is the whole operation or
    one corner of it.

    There is no verdict here and there will not be one. The product names the
    zone and publishes its limit; it does not say that anything may be done.
    """

    limit: HeightLimit
    zones: int
    worst_coverage: float
    #: The zone with the greatest coverage, by name. `None` when none apply.
    most_covering: str | None


def worst_case(zones: list[ZoneOverlap]) -> WorstCase:
    """The governing ceiling and the most covering zone, over one area or many.

    The ceiling comes from `flight_context.lowest_zone_ceiling` and NOT from a
    second implementation here: two pickers is two places able to disagree about
    which zone won, which is the failure `_zones_section` already names when it
    reads the ArcGIS answer once for two callers.
    """
    limit = lowest_zone_ceiling([(z.name, z.upper_m, z.upper_reference) for z in zones])
    if not zones:
        return WorstCase(limit, 0, 0.0, None)
    worst = max(zones, key=lambda z: z.coverage)
    return WorstCase(limit, len(zones), worst.coverage, worst.name)


# ---------------------------------------------------------------------------
# 5 · How a coverage is SAID, which is not how it is stored
# ---------------------------------------------------------------------------

#: Below this the coverage is reported as «the edge», not as a percentage.
#:
#: 0,005 = half a percent, and it exists because rounding 0,2 % to «0 %» prints
#: the one number this section must never print: a zone that DOES cross the area
#: shown as not crossing it. The band is named on the wire (`edge`) so the
#: interface says it in words instead of painting a zero.
EDGE_COVERAGE = 0.005


def coverage_band(coverage: float) -> str:
    """`edge` · `partial` · `whole`, which is what an interface can colour by.

    Three and not five: what an operator does about this changes at «it touches»,
    «part of my area» and «all of it». A finer scale would be a palette without a
    decision behind it.
    """
    if coverage >= 0.995:
        return "whole"
    if coverage < EDGE_COVERAGE:
        return "edge"
    return "partial"
