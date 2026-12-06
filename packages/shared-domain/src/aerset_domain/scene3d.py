# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot's area in three dimensions: what can be drawn, and how honestly (#292).

The 3D view extrudes three things over the terrain —the published UAS zones between
their vertical limits, OpenStreetMap's buildings and the planned operation— and
answers the same questions in text on a phone, where nothing is drawn (the owner's
rule of 2026-09-23). Everything here is arithmetic on data that arrives from
elsewhere; nothing is fetched and nothing reads the clock.

## A vertical limit has three parts, and all three decide whether it can be drawn

servAIS publishes each limit as a number, a unit and a reference, in three loose
fields (`lower`, `uom`, `lowerReference`). Measured over the whole dataset on
2026-09-23 (1.678 zones): the unit is `M` in 1.559 and **`FT` in 119** — every one
of them an RVF zone from 0 to 3.000 ft AGL, i.e. 914 m, which the product had been
printing as «3000 m» —, and the references are AGL/AGL in 1.469, **AGL/AMSL in
156**, AMSL/AMSL in 52 and AMSL/AGL in 1. So:

- **AGL** is drawn directly: MapLibre places an extrusion relative to the terrain.
- **AMSL** is converted with a terrain figure and is therefore APPROXIMATE, and the
  screen says so on every such zone. The terrain is the elevation Open-Meteo gives
  for the zone's anchor point (Copernicus GLO-90, 90 m cells); MapLibre lifts a
  whole extrusion by its own DEM at the feature's centroid, so a ceiling in metres
  above sea level comes out as a flat roof at «AMSL minus terrain» over that point —
  exact there, wrong by the slope elsewhere.
- **A flight level** (`FL`, or a `STD` reference) is a PRESSURE altitude over
  1013,25 hPa: turning it into metres needs the day's pressure, so it is never
  converted. Not drawn, and listed with that reason.
- **Anything else** (an unknown reference, a `WGS84` ellipsoidal height with no
  geoid to take it to the terrain, a missing unit) is not drawn either.

## What is drawn is CAPPED, and the cap is visual

A TMA from 305 m AGL to 7.468 m AMSL would be a translucent column seven
kilometres tall over a scene that exists to look at the first 120 m. Nothing is
drawn above `DISPLAY_CEILING_M`; a volume that goes higher is drawn to it and
flagged `capped`, and the list says where it really ends. A volume that starts
above the cap is listed and not drawn.

## What this module does NOT decide

Whether the flight is inside a zone. That verdict is `/v1/geo/airspace`'s
(`applies_at_height`, with its asymmetric terrain margin) and the operations page
prints it. Here the facts are the published limits, their conversion and whether
the take-off point falls inside the outline — never «puedes volar» (#223).
"""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

#: One international foot, by definition.
FEET_TO_METRES = 0.3048

#: The open category's ceiling, as a NUMBER for the drawing. The literal text it
#: comes from is `regime.ART_4_1_E` (Reg. (UE) 2019/947, art. 4.1.e), which the
#: route serves beside it; `test_scene3d.py` checks the two say the same number.
OPEN_CATEGORY_CEILING_M = 120

#: Half the side of the square the scene covers, metres from the take-off point.
#: 1,5 km: a VLOS operation happens within a few hundred metres, and the edge of
#: the zones and the relief around it is what makes the scene worth looking at.
SCENE_HALF_SIDE_M = 1_500

#: Nothing is drawn above this height over the terrain. A visual cap, five times
#: the open category's ceiling: tall enough to show that a zone keeps going, low
#: enough that it does not bury the operation it is drawn around.
DISPLAY_CEILING_M = 600

#: At most this many zones are served for one scene. Measured against servAIS on
#: 2026-09-23 over a ±1,5 km box: Puerta del Sol 13 zones (1.075 vertices, 228
#: once clipped to the box), Barcelona 12 (2.574 → 243), Sevilla 9, Barajas 6,
#: Santander 5, a field in Ávila and the Cares gorge 1. The cap is there so an
#: answer can never be megabytes of polygons, and passing it is said (`truncated`).
MAX_SCENE_ZONES = 60

#: A FLIGHT's scene (the replay in 3D, #303) is the square around the TAKE-OFF
#: point, wide enough for the whole recorded track plus this margin, so the zones
#: and the relief the aircraft flew past are in view and not only the ones over
#: its start.
FLIGHT_SCENE_MARGIN_M = 400

#: Never smaller than this: a flight that hovered over its take-off still gets the
#: zones and the relief of the ground around it, which is what a person reading an
#: occurrence looks at first.
FLIGHT_SCENE_MIN_HALF_SIDE_M = 1_000

#: Never larger than this. A VLOS flight stays within a few hundred metres; a
#: track that goes further than 4 km from its take-off (a BVLOS operation, or a
#: GPS glitch) still draws whole, and the answer says the zones stop at the edge
#: (`capped`). The bound keeps one answer from being a province of polygons.
FLIGHT_SCENE_MAX_HALF_SIDE_M = 4_000

#: The radius the buildings summary looks within, metres.
BUILDING_RADIUS_M = 300

#: How many of the tallest buildings the summary names.
TALLEST_BUILDINGS = 5

_EARTH_RADIUS_M = 6_371_008.8


class Reference(StrEnum):
    AGL = "AGL"
    AMSL = "AMSL"
    FLIGHT_LEVEL = "FL"
    UNKNOWN = "UNKNOWN"


_REFERENCES = {
    "AGL": Reference.AGL,
    "SFC": Reference.AGL,
    "GND": Reference.AGL,
    "AMSL": Reference.AMSL,
    "MSL": Reference.AMSL,
    "ALT": Reference.AMSL,
    "FL": Reference.FLIGHT_LEVEL,
    "STD": Reference.FLIGHT_LEVEL,
}


def normalize_reference(raw: str | None) -> Reference:
    """servAIS's reference string → one of four meanings. `WGS84` is UNKNOWN on
    purpose: an ellipsoidal height needs a geoid (~50 m in Spain) to reach the
    terrain, and we do not carry one."""
    return _REFERENCES.get((raw or "").strip().upper(), Reference.UNKNOWN)


@dataclass(frozen=True)
class VerticalLimit:
    """One published limit: as ENAIRE wrote it, and in metres when that is honest."""

    #: The number, the unit and the reference exactly as published.
    value: float | None
    unit: str | None
    reference_raw: str | None
    reference: Reference
    #: Metres over the SAME reference (AGL or AMSL). `None` for a flight level, an
    #: unknown unit or a missing value.
    metres: float | None

    @property
    def text(self) -> str | None:
        """«3000 FT AGL», the way the zone is published. Never recomposed in metres:
        the published figure is what the reader will find in ENAIRE's viewer."""
        if self.value is None:
            return None
        number = f"{self.value:g}"
        unit = (self.unit or "").strip()
        ref = (self.reference_raw or "").strip()
        return " ".join(part for part in (number, unit, ref) if part)


def vertical_limit(value: float | None, reference: str | None, uom: str | None) -> VerticalLimit:
    ref = normalize_reference(reference)
    unit = (uom or "").strip().upper()
    number = float(value) if isinstance(value, int | float) else None
    metres: float | None
    if number is None or ref is Reference.FLIGHT_LEVEL or unit == "FL":
        metres = None
        if unit == "FL":
            ref = Reference.FLIGHT_LEVEL
    elif unit == "M":
        metres = number
    elif unit == "FT":
        metres = round(number * FEET_TO_METRES, 1)
    else:
        metres = None
    return VerticalLimit(
        value=number, unit=uom, reference_raw=reference, reference=ref, metres=metres
    )


def metres_of(value: float | None, uom: str | None) -> float | None:
    """A published value in metres, keeping its reference. `None` passes through.

    The helper the AIRSPACE route uses (#292): it read `lower` as metres whatever
    the unit, so the 119 RVF zones published in feet were printed «0-3000 m AGL».
    An unknown or missing unit keeps the number as it came, which is what the
    route did before and what `_limit_of` assumes for the public map.

    **Rounded to the CENTIMETRE and not to the decimetre, because a floor is
    compared with `>`** (`engine.zone_applies_at_height`, `geo._zone_applies`,
    2026-10-19): 200 ft is 60,96 m, and at one decimal it came out as 61.0, so a
    flight planned at 61 m ("not above 61.0") would have been ruled OUT of a zone
    whose floor is at 60,96 — the open side. No zone in today's dataset hits it
    (measured on 2026-10-19: every AGL floor is a whole number of metres, and the
    only one published in feet is 0 ft), which is exactly why it is written down.
    """
    if value is None:
        return None
    return round(value * FEET_TO_METRES, 2) if (uom or "").strip().upper() == "FT" else value


# --- A zone's NAME is third-party markup -------------------------------------------

_TAG = re.compile(r"<[^<>]*>")
#: The tail ENAIRE appends to a zone it took from AESA's register instead of the AIP:
#: «<br><b>Datos NO AIP.</b>Fuente de la información: AESA.». Measured on 2026-10-19:
#: 140 of the 1.672 zones of `ZGUAS_Aero` (126 helipuertos, 14 aeródromos) carry it,
#: always at the END and always with the same shape.
_NO_AIP_TAIL = re.compile(
    r"^(?P<base>.*?)\s*\bdatos\s+no\s+aip\b\.?"
    r"(?:\s*fuente\s+de\s+la\s+informaci[oó]n\s*:?\s*(?P<source>.*?))?\s*\.?\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _plain(raw: object) -> str:
    """Markup and entities out, whitespace collapsed. Idempotent.

    Entities are decoded BEFORE the tags are looked for and the pair is repeated
    until nothing moves: `&lt;b&gt;` and `&amp;lt;b&amp;gt;` are tags too, and
    decoding last would put a `<` back after the tags were gone. Whatever bracket
    survives (an unmatched one) is dropped, so nothing served carries a `<`.
    """
    text = str(raw)
    for _ in range(4):
        before = text
        text = _TAG.sub(" ", html.unescape(text))
        if text == before:
            break
    return " ".join(text.replace("<", " ").replace(">", " ").split())


def zone_name(raw: object) -> str | None:
    """The name of a UAS zone as a PERSON reads it, or `None` when it has none.

    `ZGUAS_Aero.name` is HTML on the zones that come from AESA's register:
    «Hospital General de La Palma <br><b>Datos NO AIP.</b>Fuente de la información:
    AESA.». It is painted as text (so it is not an XSS) and therefore the map showed
    the markup literally. The tail is turned into a short suffix that keeps what it
    says — the zone is NOT in the AIP and where it comes from —: «Hospital General
    de La Palma · datos no AIP (fuente: AESA)».

    `None` and not `""` for a name that is empty once cleaned (ENAIRE publishes the
    literal `<Null>` on the ENR 5.5 zone CGLD003), so the callers' `or identifier`,
    `or "Zona UAS"` fallbacks keep working. Idempotent: serving a cleaned name again
    changes nothing, which is what lets it be applied wherever a name is read.
    """
    if raw is None:
        return None
    text = _plain(raw)
    tail = _NO_AIP_TAIL.match(text)
    if tail is not None:
        base = tail.group("base").strip(" ·-\u2013\u2014,;")
        source = (tail.group("source") or "").strip(" .")
        suffix = "datos no AIP" + (f" (fuente: {source})" if source else "")
        text = f"{base} · {suffix}" if base else suffix[0].upper() + suffix[1:]
    return text or None


class NotDrawn(StrEnum):
    FLIGHT_LEVEL = "flight_level"
    UNKNOWN_REFERENCE = "unknown_reference"
    UNKNOWN_UNIT = "unknown_unit"
    NO_LIMITS = "no_limits"
    NEEDS_TERRAIN = "needs_terrain"
    ABOVE_DISPLAY = "above_display"
    BELOW_TERRAIN = "below_terrain"


@dataclass(frozen=True)
class Volume:
    """How a zone's vertical band is drawn, in metres OVER THE TERRAIN."""

    drawn: bool
    base_m: float | None
    top_m: float | None
    #: A limit was AMSL and a terrain figure was used to place it.
    approximate: bool
    #: The real top is above `DISPLAY_CEILING_M` and the drawing stops there.
    capped: bool
    reason: NotDrawn | None


def _not_drawn(reason: NotDrawn, *, approximate: bool = False) -> Volume:
    return Volume(
        drawn=False, base_m=None, top_m=None, approximate=approximate, capped=False, reason=reason
    )


def volume(lower: VerticalLimit, upper: VerticalLimit, terrain_m: float | None) -> Volume:
    """The band between two published limits, over the terrain, or why it is not drawn."""
    for limit in (lower, upper):
        if limit.reference is Reference.FLIGHT_LEVEL:
            return _not_drawn(NotDrawn.FLIGHT_LEVEL)
    for limit in (lower, upper):
        if limit.value is None:
            return _not_drawn(NotDrawn.NO_LIMITS)
        if limit.reference is Reference.UNKNOWN:
            return _not_drawn(NotDrawn.UNKNOWN_REFERENCE)
        if limit.metres is None:
            return _not_drawn(NotDrawn.UNKNOWN_UNIT)

    approximate = Reference.AMSL in (lower.reference, upper.reference)
    if approximate and terrain_m is None:
        return _not_drawn(NotDrawn.NEEDS_TERRAIN, approximate=True)

    def over_terrain(limit: VerticalLimit) -> float:
        assert limit.metres is not None
        if limit.reference is Reference.AMSL:
            assert terrain_m is not None
            return limit.metres - terrain_m
        return limit.metres

    base = max(0.0, over_terrain(lower))
    top = over_terrain(upper)
    if top <= base:
        return _not_drawn(NotDrawn.BELOW_TERRAIN, approximate=approximate)
    if base >= DISPLAY_CEILING_M:
        return _not_drawn(NotDrawn.ABOVE_DISPLAY, approximate=approximate)
    capped = top > DISPLAY_CEILING_M
    return Volume(
        drawn=True,
        base_m=round(base, 1),
        top_m=round(min(top, DISPLAY_CEILING_M), 1),
        approximate=approximate,
        capped=capped,
        reason=None,
    )


# --- Geometry -----------------------------------------------------------------

#: `(west, south, east, north)` in degrees.
Box = tuple[float, float, float, float]
#: A ring of `[lon, lat]` points. LON FIRST, like ENAIRE and GeoJSON.
Ring = list[list[float]]


def scene_box(lat: float, lon: float, half_side_m: float = SCENE_HALF_SIDE_M) -> Box:
    """The square around the take-off point, in degrees."""
    dlat = math.degrees(half_side_m / _EARTH_RADIUS_M)
    dlon = math.degrees(half_side_m / (_EARTH_RADIUS_M * math.cos(math.radians(lat))))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def _clip_edge(points: Ring, inside, cross) -> Ring:
    out: Ring = []
    if not points:
        return out
    previous = points[-1]
    for current in points:
        if inside(current):
            if not inside(previous):
                out.append(cross(previous, current))
            out.append(current)
        elif inside(previous):
            out.append(cross(previous, current))
        previous = current
    return out


def _at_x(a: list[float], b: list[float], x: float) -> list[float]:
    t = (x - a[0]) / (b[0] - a[0])
    return [x, a[1] + t * (b[1] - a[1])]


def _at_y(a: list[float], b: list[float], y: float) -> list[float]:
    t = (y - a[1]) / (b[1] - a[1])
    return [a[0] + t * (b[0] - a[0]), y]


def clip_ring(ring: Ring, box: Box) -> Ring | None:
    """Sutherland-Hodgman against an axis-aligned box. Closed in, closed out.

    It keeps the ring's orientation, which matters: MapLibre splits a feature's
    rings into polygons and holes by their winding. `None` when less than a
    triangle is left inside the box.
    """
    west, south, east, north = box
    points = [list(p[:2]) for p in ring]
    if len(points) > 1 and points[0] == points[-1]:
        points = points[:-1]
    points = _clip_edge(points, lambda p: p[0] >= west, lambda a, b: _at_x(a, b, west))
    points = _clip_edge(points, lambda p: p[0] <= east, lambda a, b: _at_x(a, b, east))
    points = _clip_edge(points, lambda p: p[1] >= south, lambda a, b: _at_y(a, b, south))
    points = _clip_edge(points, lambda p: p[1] <= north, lambda a, b: _at_y(a, b, north))
    unique = {(round(p[0], 9), round(p[1], 9)) for p in points}
    if len(unique) < 3:
        return None
    rounded = [[round(p[0], 6), round(p[1], 6)] for p in points]
    return [*rounded, rounded[0]]


def clip_rings(rings: list[Ring], box: Box) -> list[Ring]:
    """Every ring clipped; the ones that vanish are dropped."""
    out = []
    for ring in rings:
        clipped = clip_ring(ring, box)
        if clipped is not None:
            out.append(clipped)
    return out


def ring_area(ring: Ring) -> float:
    """Signed shoelace area in square DEGREES. Only its sign and relative size are
    used (to pick the largest ring), never as a surface — see CLAUDE.md on MITECO."""
    total = 0.0
    for (x0, y0), (x1, y1) in pairwise(ring):
        total += x0 * y1 - x1 * y0
    return total / 2.0


def anchor(rings: list[Ring]) -> tuple[float, float] | None:
    """`(lon, lat)` where a zone's terrain is read: the centroid of its largest ring.

    It is where MapLibre lifts the extrusion from too (its own DEM at the
    feature's centroid, per tile), which is what makes «AMSL minus terrain here» the
    right conversion at that point and an approximation elsewhere.
    """
    if not rings:
        return None
    ring = max(rings, key=lambda r: abs(ring_area(r)))
    area = ring_area(ring)
    if abs(area) < 1e-14:
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return (sum(xs) / len(xs), sum(ys) / len(ys))
    cx = cy = 0.0
    for (x0, y0), (x1, y1) in pairwise(ring):
        cross = x0 * y1 - x1 * y0
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    return (cx / (6.0 * area), cy / (6.0 * area))


def contains(rings: list[Ring], lon: float, lat: float) -> bool:
    """Even-odd point in polygon over every ring (holes subtract, islands add)."""
    inside = False
    for ring in rings:
        for (x0, y0), (x1, y1) in pairwise(ring):
            if (y0 > lat) != (y1 > lat):
                x = x0 + (lat - y0) * (x1 - x0) / (y1 - y0)
                if x > lon:
                    inside = not inside
    return inside


def _local(lat0: float, lon0: float, lon: float, lat: float) -> tuple[float, float]:
    """Metres east and north of `(lat0, lon0)`. Equirectangular: exact enough over
    the few hundred metres it is used for (under 0,1 % at 300 m)."""
    x = math.radians(lon - lon0) * _EARTH_RADIUS_M * math.cos(math.radians(lat0))
    y = math.radians(lat - lat0) * _EARTH_RADIUS_M
    return x, y


def nearest_point(rings: list[Ring], lat: float, lon: float) -> tuple[float, float, float]:
    """`(metres, lon, lat)`: the nearest point of a polygon's outline and how far it
    is. When the point is INSIDE, the distance is 0 and the point is the point."""
    if contains(rings, lon, lat):
        return 0.0, lon, lat
    best = (math.inf, lon, lat)
    metres_per_lon = math.radians(1) * _EARTH_RADIUS_M * math.cos(math.radians(lat))
    metres_per_lat = math.radians(1) * _EARTH_RADIUS_M
    for ring in rings:
        pts = [_local(lat, lon, p[0], p[1]) for p in ring]
        for (ax, ay), (bx, by) in pairwise(pts):
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
            px, py = ax + t * dx, ay + t * dy
            d = math.hypot(px, py)
            if d < best[0]:
                best = (d, lon + px / metres_per_lon, lat + py / metres_per_lat)
    return best


def distance_m(rings: list[Ring], lat: float, lon: float) -> float:
    """Metres from a point to a polygon's outline, 0 when the point is inside."""
    return nearest_point(rings, lat, lon)[0]


# --- A recorded flight ---------------------------------------------------------


def located(lat: float | None, lon: float | None) -> bool:
    """Whether a sample carries a position. `(0, 0)` is not one: it is the samples
    before the GPS locked, which every reader of a DJI record already skips
    (`routes/replay.py::_located`, `flightlog.py`)."""
    return lat is not None and lon is not None and bool(lat or lon)


def track_extent_m(
    home_lat: float, home_lon: float, lats: list[float | None], lons: list[float | None]
) -> float:
    """The furthest a recorded track got from its take-off point, metres, flat.

    Every sample, not a decimated track: the one sample a stride would skip can be
    the furthest one, and the square is sized on it.
    """
    far = 0.0
    for lat, lon in zip(lats, lons, strict=False):
        if lat is None or lon is None or not located(lat, lon):
            continue
        x, y = _local(home_lat, home_lon, lon, lat)
        far = max(far, math.hypot(x, y))
    return far


def flight_half_side_m(extent_m: float) -> tuple[float, bool]:
    """Half the side of a flight's square, and whether the track goes beyond it.

    The track plus `FLIGHT_SCENE_MARGIN_M`, never under
    `FLIGHT_SCENE_MIN_HALF_SIDE_M` and never over `FLIGHT_SCENE_MAX_HALF_SIDE_M`.
    The track is ALWAYS drawn whole (it is the browser's, not this answer's); what
    stops at the edge of a capped square is the zones, and the screen says so.
    """
    wanted = max(FLIGHT_SCENE_MIN_HALF_SIDE_M, extent_m + FLIGHT_SCENE_MARGIN_M)
    capped = wanted > FLIGHT_SCENE_MAX_HALF_SIDE_M
    return float(min(wanted, FLIGHT_SCENE_MAX_HALF_SIDE_M)), capped


# --- Buildings ----------------------------------------------------------------


@dataclass(frozen=True)
class Building:
    """One OpenStreetMap building (or building part) as OpenMapTiles serves it."""

    #: The tile's feature id (the OSM id): what de-duplicates a building two tiles
    #: both carry in their buffer.
    id: int | None
    #: `render_height` and `render_min_height`, metres. OpenMapTiles computes the
    #: first as `ceil(COALESCE(height, levels * 3.66, 5))`: the OSM height tag, else
    #: the floors times 3,66 m, else 5 m — an ESTIMATE, and the screens say so.
    height_m: float
    min_height_m: float
    rings: list[Ring]


@dataclass(frozen=True)
class NearbyBuilding:
    height_m: float
    min_height_m: float
    distance_m: float
    #: Degrees from true north, FROM the take-off point TO the building's nearest
    #: point; `None` when the point is inside it.
    bearing_deg: float | None
    #: The building's nearest point (the take-off point itself when inside).
    lat: float
    lon: float


@dataclass(frozen=True)
class BuildingsSummary:
    radius_m: int
    #: Buildings (merged blocks, as the tile has them) within the radius.
    total: int
    nearest_m: float | None
    tallest: list[NearbyBuilding]


def summarize_buildings(
    buildings: list[Building],
    lat: float,
    lon: float,
    *,
    radius_m: int = BUILDING_RADIUS_M,
    top: int = TALLEST_BUILDINGS,
) -> BuildingsSummary:
    """The tallest buildings within `radius_m` of the point, and the nearest one.

    **Grouped by the tile's feature id**, and that does two jobs at once: a building
    that crosses a tile edge arrives clipped in both tiles with the same id, and at
    z14 OpenMapTiles MERGES neighbouring buildings of one height into a single
    feature (measured over Puerta del Sol: 206 features for 84.191 vertices), whose
    polygons can lie a kilometre apart. Per id, what is kept is its height and its
    NEAREST point — so «a 52 m building 270 m away» names where that 270 m is, not
    the middle of a block that stretches out of the radius. A building whose
    `render_height` is not positive (OpenMapTiles writes negatives for underground
    parts) is skipped. Ties in height go to the nearer one.
    """
    best: dict[object, NearbyBuilding] = {}
    for n, b in enumerate(buildings):
        if b.height_m <= 0 or not b.rings:
            continue
        d, plon, plat = nearest_point(b.rings, lat, lon)
        if d > radius_m:
            continue
        east, north = _local(lat, lon, plon, plat)
        candidate = NearbyBuilding(
            height_m=b.height_m,
            min_height_m=b.min_height_m,
            distance_m=round(d, 1),
            bearing_deg=None if d == 0 else round(math.degrees(math.atan2(east, north)) % 360, 1),
            lat=round(plat, 6),
            lon=round(plon, 6),
        )
        key: object = b.id if b.id is not None else ("anonymous", n)
        held = best.get(key)
        if held is None or (candidate.height_m, -candidate.distance_m) > (
            held.height_m,
            -held.distance_m,
        ):
            best[key] = candidate
    near = list(best.values())
    tallest = sorted(near, key=lambda n: (-n.height_m, n.distance_m))[:top]
    nearest = min((n.distance_m for n in near), default=None)
    return BuildingsSummary(radius_m=radius_m, total=len(near), nearest_m=nearest, tallest=tallest)
