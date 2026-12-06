# SPDX-License-Identifier: AGPL-3.0-or-later
"""The visible air traffic around a shoot, read from adsb.lol (#296, study #290).

This module is PURE: it builds the request, reads the answer and decides what of
it may reach a screen. Asking, remembering and braking live in
`aerset_api.air_traffic`, the one door to `api.adsb.lol` — the split of
`buildings.py` / `cadastre.py`.

## What this layer is, and the three things it is not

It is **situational awareness**: the manned aircraft near the shoot that transmit
ADS-B and that some volunteer antenna happened to receive. It is not a traffic
information service (that term belongs to art. 11 of Reg. (EU) 2021/664 and to a
certified provider), it is not separation, and it is not complete. The study
MEASURED the third one: on 2026-09-23 adsb.lol positioned **zero** aircraft by
multilateration over the Peninsula and the Canaries (16 % in London), so an
aircraft with Mode S and no ADS-B out is not drawn even while it transmits, and
ultralights, paragliders, gliders and balloons usually carry neither
(`docs/decisiones/trafico-aereo-dossier.md`, §3.2 on branch
`docs/estudio-trafico-aereo`). **An empty answer is therefore never «no hay
tráfico»**: it is «no nos llega ninguna aeronave que emita», and the screen says
the second half out loud.

## What is kept and what is dropped — an ALLOW-list, never a deny-list

`Sighting` is built field by field from the raw item, so a field adsb.lol adds
tomorrow reaches nobody. Dropped on purpose (study §5, «Lo que NO se enseña»):

- **`r` (registration), `flight` (callsign) and `hex` (ICAO address).** The
  registration of a private light aircraft identifies a person, and the callsign
  and the 24-bit address identify the same aircraft by other means. The owner's
  decision in #296 lists what the screen shows —altitude, heading, speed, type and
  category— and none of the three is in it. Situational awareness needs WHAT is
  there and WHERE it is going, never WHO it is.
- **`squawk` and `emergency`.** Emergency semantics (7700/7600/7500) are not ours
  to interpret; a screen that printed them would be a screen someone reads as an
  alert service.
- Everything else (signal quality, MLAT/TIS-B lists, navigation modes…): not
  needed to draw a dot, so not carried.

**Nothing is stored.** Keeping positions would make a derivative database under
ODbL §4.4 and hold third-party data we do not need; the only memory is the API's
in-process cache, measured in seconds.

## The radius and the ceiling, and why each is the number it is

- **`RADIUS_KM = 15`.** A light aircraft or a helicopter at 100-120 kt covers
  15 km in about five minutes, which is the horizon a pilot about to launch can
  act on; further out the list fills with traffic that cannot reach the shoot
  before the next look. SafeSky's own query radius is «up to 20 km» (study §2),
  so 15 stays inside what any future source can serve.
- **`CEILING_FT = 10_000`, PRESSURE altitude (`alt_baro`, feet over the 1013,25
  hPa surface).** Not 5.000 ft MSL, which the study's snapshot counted: Spain has
  shoots at 1.500-2.500 m (Sierra Nevada, the Pyrenees, Gredos), and a 5.000 ft
  sea-level ceiling would hide EVERY aircraft over them — the layer would fail
  open exactly where the terrain is highest. Not AGL either: the height of an
  aircraft over the ground is the terrain under IT, not under the shoot, and we
  do not hold a terrain model (the elevation we can ask for is a counted call to
  Open-Meteo per point). FL100 is the line under which Spanish VFR traffic,
  helicopters and approaches live and above which en-route traffic cruises, so it
  drops the airliners overhead and keeps what could come down to the drone. The
  number shown is the one that arrives, labelled as pressure altitude — never
  presented as height above the drone (study §5.6).
- **Aircraft reported on the ground are dropped** (`alt_baro == "ground"`): a
  taxiing aircraft is not traffic for a drone overhead, and drawing it on an
  airfield would read as a crowd that is not flying.
- **An aircraft with no altitude at all is KEPT**, labelled «altitud
  desconocida»: it cannot be filtered, and dropping it would be deciding for the
  pilot that it is not there.

## The cache key is a snapped CELL, not the shoot's point

Many studios watching the same area must cost adsb.lol ONE call per TTL, so the
point is snapped to a `GRID_DEGREES` cell, the upstream question is asked about
the cell's centre with a radius that covers ANY point of the cell plus
`RADIUS_KM` (`UPSTREAM_RADIUS_NM`), and each shoot is filtered locally from that
superset — the shape of `zone_cache.py`, whose argument («an exact key is a cache
that never hits») applies unchanged.

## Two sources since #304, and the rule that merges them

`Sighting.source` says who reported the position: `adsb` (this module, adsb.lol)
or `ogn` (`glider_traffic.py`, the Open Glider Network: FLARM, FANET and OGN
trackers — the gliders, paragliders and light aircraft that carry no ADS-B). Both
answers are identifier-free by the time they reach `merge`, so an aircraft that
both networks hear cannot be recognised by who it is; it is recognised by WHERE
and HOW HIGH it is, and the rule leans on purpose towards drawing it twice:

- **Only powered or unknown traffic is ever merged.** A glider, a balloon, a
  parachutist, a hang glider or paraglider and a drone (`NON_POWERED`) are never
  merged, because they are exactly the traffic that flies in company — a gaggle in
  a thermal, a ridge full of paragliders, a glider on tow sixty metres behind its
  tug — and merging one of those into its neighbour HIDES an aircraft. A glider
  heard by both networks is drawn twice; that is a nuisance, and the other error
  is a hazard.
- **Both GNSS altitudes known and within `SAME_AIRCRAFT_FT` (300 ft)** — GNSS
  against GNSS (`Sighting.geometric_ft`: adsb.lol's `alt_geom`, OGN's only
  altitude), never pressure against GNSS. Measured on the recorded adsb.lol cell
  (Madrid, 2026-09-23): the pressure and GNSS altitudes of the SAME aircraft
  differed by 425 to 525 ft at 2.000-3.000 ft, so a pressure-to-GNSS comparison
  would have missed every pair. The 300 ft that remain absorb the geoid (≈50 m
  over Spain, if one network reports over the ellipsoid and the other over sea
  level) plus the receivers' own error. An aircraft with no GNSS altitude on
  either side is never merged.
- **Within `SAME_AIRCRAFT_KM` (0,3 km) plus the distance the faster of the two
  covers in the gap between the two positions' ages**, and only when that gap is
  at most `MAX_AGE_GAP_S` (10 s): two positions received twenty seconds apart are
  two instants, not two copies.
- **Greedy by distance, each sighting in at most one pair**, and the adsb.lol copy
  is the one kept: its altitude is the pressure altitude the ceiling is written
  for, and it carries the ICAO type.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

#: The one endpoint this product reads. Radius in NAUTICAL MILES, integer, ≤ 250.
POINT_URL = "https://api.adsb.lol/v2/point"
#: Where the licence and the terms were read (`info`), on 2026-09-23.
SOURCE_URL = "https://api.adsb.lol/api/openapi.json"
#: ODbL §4.3: a Produced Work used in public carries a notice that makes anyone
#: aware the content came from the database. This is that notice.
ATTRIBUTION = "© adsb.lol contributors, ODbL"
LICENCE = "ODbL 1.0"
LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"

RADIUS_KM = 15
CEILING_FT = 10_000

#: The cell of the cache key, in degrees: ~11 km north-south, 8-10 km east-west
#: over Spain. Big enough that neighbouring shoots share a call, small enough that
#: the upstream radius stays far from the 250 nm cap.
GRID_DEGREES = 0.1

KM_PER_NM = 1.852

#: `Sighting.source`: which network reported the position. The wire vocabulary.
ADSB = "adsb"
OGN = "ogn"

#: The merge rule's three numbers (see «Two sources since #304» above).
SAME_AIRCRAFT_KM = 0.3
SAME_AIRCRAFT_FT = 300
MAX_AGE_GAP_S = 10

#: ADS-B emitter categories of traffic that is NEVER merged across sources: B1
#: glider, B2 balloon, B3 parachutist, B4 hang glider / paraglider, B6 unmanned.
NON_POWERED = frozenset({"B1", "B2", "B3", "B4", "B6"})
EARTH_RADIUS_KM = 6371.0088

#: How often the browser asks, served by the API so the screen carries no copy of
#: the number. The cache TTL (`aerset_api.air_traffic.TTL_SECONDS`) is the same
#: ten seconds: one watched cell costs at most six calls a minute however many
#: people watch it.
REFRESH_SECONDS = 10

#: A key cell, as integer indices (`zone_cache.BoxKey`'s reason: a key that
#: depends on the last bit of a float sometimes misses itself).
CellKey = tuple[int, int]


def cell_of(lat: float, lon: float) -> CellKey:
    """The grid cell that CONTAINS the point."""
    return (math.floor(lat / GRID_DEGREES), math.floor(lon / GRID_DEGREES))


def cell_centre(key: CellKey) -> tuple[float, float]:
    """`(lat, lon)` of the cell's centre, rounded so no float noise travels upstream."""
    i, j = key
    return (round((i + 0.5) * GRID_DEGREES, 5), round((j + 0.5) * GRID_DEGREES, 5))


def _half_diagonal_km() -> float:
    """The farthest a point of ANY cell can be from its centre.

    The worst cell is at the equator, where a degree of longitude is widest, so
    this bound holds for every latitude and needs no latitude argument.
    """
    side = GRID_DEGREES * math.pi / 180 * EARTH_RADIUS_KM
    return math.hypot(side, side) / 2


#: The radius asked of adsb.lol around the cell's centre: the served radius from
#: the farthest point of the cell, in whole nautical miles, rounded UP. 13 nm with
#: the numbers above — a superset, never a shrunk circle that would drop an
#: aircraft at the edge of somebody's radius.
UPSTREAM_RADIUS_NM = math.ceil((RADIUS_KM + _half_diagonal_km()) / KM_PER_NM)


def point_url(key: CellKey) -> str:
    """The exact URL the product asks for a cell. The recorder uses it too."""
    lat, lon = cell_centre(key)
    return f"{POINT_URL}/{lat}/{lon}/{UPSTREAM_RADIUS_NM}"


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine). Metres of error at these ranges."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2, degrees from TRUE north, 0-360."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


@dataclass(frozen=True)
class Sighting:
    """One aircraft as adsb.lol reported it, with the identifiers already GONE.

    Built only by `sightings_from`, which copies an allow-list of fields. There is
    no field here that could carry a registration, a callsign or an ICAO address,
    and `test_air_traffic.py` walks this class to keep it that way.
    """

    lat: float
    lon: float
    #: Feet. Pressure altitude when `altitude_kind == "pressure"`, GNSS when
    #: `"geometric"`, `None` with `altitude_kind is None` when neither arrived.
    altitude_ft: int | None
    altitude_kind: str | None
    track_deg: float | None
    ground_speed_kt: float | None
    vertical_rate_fpm: int | None
    #: ICAO type designator (`PA28`, `EC35`) — a model, not an identity.
    type_code: str | None
    #: ADS-B emitter category (`A1` light, `A7` rotorcraft, `B1` glider…).
    category: str | None
    #: Seconds since this position was received, as of the answer.
    seen_pos_s: float | None
    on_ground: bool
    #: `ADSB` or `OGN`: the network that reported it. Never an identity.
    source: str = ADSB
    #: Feet, GNSS altitude when one arrived (adsb.lol's `alt_geom`; OGN's altitude
    #: IS one). Not shown: it exists so `merge` compares like with like (#304).
    geometric_ft: int | None = None


@dataclass(frozen=True)
class NearbyAircraft:
    """A sighting as seen from ONE shoot: what the screen draws."""

    sighting: Sighting
    distance_km: float
    bearing_deg: float


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _integer(value: Any) -> int | None:
    n = _number(value)
    return None if n is None else round(n)


def _text(value: Any, limit: int = 8) -> str | None:
    """A short code, trimmed. Anything longer than a type or a category is not one."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned[:limit] if cleaned else None


def sighting_from(item: Any) -> Sighting | None:
    """One raw `ac[]` item → a `Sighting`, or `None` when it cannot be drawn.

    No position means nothing to draw; that is the only reason an item is dropped
    here. The radius and the ceiling are the SHOOT's questions and live in
    `nearby`, so the cached superset keeps everything a neighbour might need.
    """
    if not isinstance(item, dict):
        return None
    lat, lon = _number(item.get("lat")), _number(item.get("lon"))
    if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return None
    baro = item.get("alt_baro")
    on_ground = isinstance(baro, str) and baro.strip().lower() == "ground"
    altitude = None if on_ground else _integer(baro)
    kind = "pressure" if altitude is not None else None
    if altitude is None and not on_ground:
        altitude = _integer(item.get("alt_geom"))
        kind = "geometric" if altitude is not None else None
    track = _number(item.get("track"))
    return Sighting(
        lat=lat,
        lon=lon,
        altitude_ft=altitude,
        altitude_kind=kind,
        track_deg=None if track is None else track % 360,
        ground_speed_kt=_number(item.get("gs")),
        vertical_rate_fpm=_integer(item.get("baro_rate")),
        type_code=_text(item.get("t")),
        category=_text(item.get("category"), limit=2),
        seen_pos_s=_number(item.get("seen_pos")),
        on_ground=on_ground,
        source=ADSB,
        geometric_ft=None if on_ground else _integer(item.get("alt_geom")),
    )


class UnreadableTraffic(ValueError):
    """The body was not the `V2Response_Model` the OpenAPI promises."""


def sightings_from(payload: Any) -> tuple[Sighting, ...]:
    """The whole `ac[]` of an answer, identifiers stripped.

    An answer with no `ac` list is UNREADABLE and raises: an empty tuple would be
    the one lie this layer must not tell, «nothing is there», produced by a
    change of shape upstream.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("ac"), list):
        raise UnreadableTraffic("no `ac` list in the answer")
    out: list[Sighting] = []
    for item in payload["ac"]:
        sighting = sighting_from(item)
        if sighting is not None:
            out.append(sighting)
    return tuple(out)


def nearby(sightings: tuple[Sighting, ...], lat: float, lon: float) -> list[NearbyAircraft]:
    """What of a cell's superset is within `RADIUS_KM` of this point and under the ceiling.

    Sorted by distance, nearest first — the order a pilot reads a list in.
    """
    out: list[NearbyAircraft] = []
    for s in sightings:
        if s.on_ground:
            continue
        if s.altitude_ft is not None and s.altitude_ft > CEILING_FT:
            continue
        d = distance_km(lat, lon, s.lat, s.lon)
        if d > RADIUS_KM:
            continue
        out.append(
            NearbyAircraft(
                sighting=s,
                distance_km=round(d, 2),
                bearing_deg=round(bearing_deg(lat, lon, s.lat, s.lon), 1),
            )
        )
    out.sort(key=lambda a: (a.distance_km, a.sighting.lat, a.sighting.lon))
    return out


def _merges(a: Sighting, b: Sighting, age_a: float, age_b: float) -> float | None:
    """The distance between two sightings if they are the SAME aircraft, else `None`.

    `age_a`/`age_b` are each position's age as of now (its `seen_pos_s` plus the
    age of the answer that carried it). The rule is the module docstring's.
    """
    if a.category in NON_POWERED or b.category in NON_POWERED:
        return None
    if a.geometric_ft is None or b.geometric_ft is None:
        return None
    if abs(a.geometric_ft - b.geometric_ft) > SAME_AIRCRAFT_FT:
        return None
    gap = abs(age_a - age_b)
    if gap > MAX_AGE_GAP_S:
        return None
    speed_kt = max(a.ground_speed_kt or 0.0, b.ground_speed_kt or 0.0)
    allowance = SAME_AIRCRAFT_KM + speed_kt * KM_PER_NM / 3600 * gap
    d = distance_km(a.lat, a.lon, b.lat, b.lon)
    return d if d <= allowance else None


def merge(
    adsb: list[NearbyAircraft],
    ogn: list[NearbyAircraft],
    *,
    adsb_age_s: float = 0.0,
    ogn_age_s: float = 0.0,
) -> list[NearbyAircraft]:
    """One list, nearest first, with every aircraft both networks heard drawn ONCE.

    `adsb_age_s`/`ogn_age_s` are how old each ANSWER is (a cached answer carries
    positions that were already `seen_pos_s` old when it arrived). What is dropped
    is the OGN copy of a merged pair; everything that is not merged is kept, so a
    doubt always ends in two dots and never in none.
    """

    def age(a: NearbyAircraft, answer_age: float) -> float:
        return (a.sighting.seen_pos_s or 0.0) + answer_age

    pairs: list[tuple[float, int, int]] = []
    for i, a in enumerate(adsb):
        for j, o in enumerate(ogn):
            d = _merges(a.sighting, o.sighting, age(a, adsb_age_s), age(o, ogn_age_s))
            if d is not None:
                pairs.append((d, i, j))
    pairs.sort()
    taken_a: set[int] = set()
    dropped: set[int] = set()
    for _, i, j in pairs:
        if i in taken_a or j in dropped:
            continue
        taken_a.add(i)
        dropped.add(j)
    out = list(adsb) + [o for j, o in enumerate(ogn) if j not in dropped]
    out.sort(key=lambda a: (a.distance_km, a.sighting.lat, a.sighting.lon, a.sighting.source))
    return out
