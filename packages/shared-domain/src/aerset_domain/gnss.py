# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which navigation satellites a shoot's point sees, hour by hour, and how good the geometry is.

Issue #288. The question a pilot asks before a job in a valley, a quarry or a
street of tall buildings: «how many satellites will my aircraft have, and will
the fix be good?». Four constellations — GPS, Galileo, GLONASS and BeiDou —
counted above an elevation mask, and the geometry summarised as PDOP, HDOP and
VDOP. Optionally the terrain hides part of the sky (`HorizonProfile`).

## PURE: no clock, no I/O, no provider

Like `solar.py` and the permit engine: the instant, the point and the orbital
elements are INPUTS. The elements are fetched by the worker from CelesTrak and
stored (`gnss_elements`, migration 0143); the terrain comes through the API's
metered Open-Meteo door. This module only does arithmetic, which is why its
tests need no network.

## The chain, and whose method each link is

1. **Elements → TEME position**: `sgp4` (MIT), Brandon Rhodes's transcription
   of Vallado's reference SGP4/SDP4. CelesTrak's GP elements are MEAN elements
   fitted to that model, so they are only meaningful through it. Pinned against
   Vallado's published verification run (`tcppver.out`, deep-space case).
2. **TEME → Earth-fixed**: a rotation by the Greenwich Mean Sidereal Time of the
   IAU-82 model (`gmst_rad`, Vallado's `gstime`), the frame change Vallado's
   «Revisiting Spacetrack Report #3» (AIAA 2006-6753, Rev. 2, appendix C)
   prescribes for SGP4 output. **Two corrections are deliberately left out**:
   polar motion (≤ 0,5″, ~15 m at GNSS range) and UT1-UTC (≤ 0,9 s of Earth
   rotation). Both are below a thousandth of a degree seen from the ground, and
   carrying them would mean downloading IERS bulletins for nothing a sky plot
   can show. Pinned against the appendix C example with the tolerance that
   omission costs.
3. **Earth-fixed → azimuth/elevation**: the WGS-84 observer and the local
   east-north-up frame. The observer is on the ellipsoid (h = 0): at 20.000 km
   a hundred metres of altitude move a satellite by under 0,0003°.
4. **DOP**: the textbook least-squares geometry, **with ONE receiver clock for
   every constellation** — the definition RTKLIB's `dops()` uses (rows
   `[-cos(el)·sin(az), -cos(el)·cos(az), -sin(el), 1]`). A receiver that solves
   one clock per system would read slightly worse numbers; the choice is
   written so a disagreement with another tool has an explanation. Pinned
   against a geometry solved by hand in the test.

## What this CANNOT say, and the screen says it

- **Visible is not healthy.** The elements say where a satellite IS, not
  whether it transmits a usable signal: a satellite in maintenance, a test
  vehicle or an unhealthy one is counted the same. CelesTrak's groups are the
  «operational» lists where one exists (GPS-OPS, GLO-OPS), and the whole list
  for Galileo and BeiDou.
- **The aircraft is not a survey receiver.** Which constellations a drone
  tracks is the maker's business; we count four and the screen says so.
- **The terrain mask is a 90 m model**, sampled along a few azimuths and
  distances (`HORIZON_*`): a building, a tree line or a cliff narrower than a
  sample is invisible to it. It can only ever hide MORE sky than open-sky
  geometry, never less, so it errs towards fewer satellites.
- **Interference, multipath and jamming are out of scope** (study #291).

## The thresholds are OURS, not a norm's

`PDOP_CONDITIONS_ABOVE` and `MIN_SATELLITES` are the only numbers here that
turn a figure into «revisar», and neither comes from a regulation or from a
drone maker: they are round numbers of ours, written in the viability layer as
«condiciones», never as an impediment (#223).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from sgp4 import omm
from sgp4.api import SGP4_ERRORS, Satrec, jday

# ─────────────────────────────────────────────────────────── vocabulary ──


class Constellation(StrEnum):
    GPS = "GPS"
    GALILEO = "GALILEO"
    GLONASS = "GLONASS"
    BEIDOU = "BEIDOU"


#: The reading order everywhere: the table's columns, the counts, the legend.
CONSTELLATIONS: tuple[Constellation, ...] = (
    Constellation.GPS,
    Constellation.GALILEO,
    Constellation.GLONASS,
    Constellation.BEIDOU,
)

#: CelesTrak GROUP per constellation. The group IS the classification: nothing
#: is guessed from a satellite's name. GPS and GLONASS have an «operational»
#: list and it is the one taken; Galileo and BeiDou publish one list each.
CELESTRAK_GROUPS: dict[Constellation, str] = {
    Constellation.GPS: "GPS-OPS",
    Constellation.GALILEO: "GALILEO",
    Constellation.GLONASS: "GLO-OPS",
    Constellation.BEIDOU: "BEIDOU",
}

#: The query CelesTrak documents (gp-data-formats.php), on the `.org` domain —
#: the `.com` one answers 301, and CelesTrak counts every 301 against the IP.
CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php"

#: What is named next to every figure derived from the elements.
SOURCE = "Elementos orbitales GP de CelesTrak (datos de 18 SDS), propagados con SGP4"
SOURCE_URL = "https://celestrak.org/NORAD/documentation/gp-data-formats.php"

#: The OMM fields `sgp4.omm.initialize` reads. A row missing any of them is not
#: an element set, and the parser refuses it instead of inventing a zero.
OMM_FIELDS: tuple[str, ...] = (
    "OBJECT_NAME",
    "OBJECT_ID",
    "EPOCH",
    "MEAN_MOTION",
    "ECCENTRICITY",
    "INCLINATION",
    "RA_OF_ASC_NODE",
    "ARG_OF_PERICENTER",
    "MEAN_ANOMALY",
    "EPHEMERIS_TYPE",
    "CLASSIFICATION_TYPE",
    "NORAD_CAT_ID",
    "ELEMENT_SET_NO",
    "REV_AT_EPOCH",
    "BSTAR",
    "MEAN_MOTION_DOT",
    "MEAN_MOTION_DDOT",
)

# ──────────────────────────────────────────────────────────── thresholds ──

#: Elevation mask, degrees. OURS: a round number below which a satellite is not
#: counted — low signals cross the most atmosphere and the most obstacles. It is
#: not any drone maker's figure; the screen prints it.
DEFAULT_MASK_DEG = 10.0

#: Above this PDOP the viability layer says «condiciones». OURS and not a norm's
#: (see the module header): a round number, not measured on drones.
PDOP_CONDITIONS_ABOVE = 6.0

#: Below four satellites there is no three-dimensional fix to have a DOP of.
MIN_SATELLITES = 4

#: The worker downloads every twelve hours; three days without a successful
#: download is six missed runs, and the layer says «no sabemos» instead of
#: propagating week-old elements as if they were today's.
STALE_AFTER_HOURS = 72

#: How far from the elements' epoch a propagation is served. SGP4 for GNSS
#: orbits drifts slowly, but a satellite is manoeuvred, retired or added without
#: notice, and two weeks is how far ahead we are willing to speak for today's
#: constellation. OURS, like the rest.
HORIZON_DAYS = 14


# ─────────────────────────────────────────────────────────── the elements ──


@dataclass(frozen=True)
class ElementSet:
    """One satellite's GP element set, as CelesTrak publishes it in OMM form."""

    constellation: Constellation
    norad_id: int
    name: str
    epoch: datetime
    #: The OMM fields verbatim, as strings — what `sgp4.omm.initialize` reads.
    fields: dict[str, str]


def parse_epoch(value: str) -> datetime:
    """An OMM `EPOCH` (ISO 8601, UTC, no offset written) as an aware instant."""
    moment = datetime.fromisoformat(value)
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def parse_celestrak_csv(text: str, constellation: Constellation) -> list[ElementSet]:
    """CelesTrak's CSV (the default FORMAT since 2026-05-09) into element sets.

    **It refuses, it never skips.** A header without an OMM field, or a row with
    an empty one, is a `ValueError` naming it: the worker stops and a person
    looks, which is what CelesTrak's usage policy asks of a machine that gets
    something unexpected. Silently dropping a row would leave a constellation
    with fewer satellites and a DOP that looks worse for no reason anybody sees.
    """
    reader = csv.DictReader(io.StringIO(text))
    header = reader.fieldnames or []
    missing = [f for f in OMM_FIELDS if f not in header]
    if missing:
        raise ValueError(f"{constellation}: the CSV has no {', '.join(missing)} column")
    out: list[ElementSet] = []
    for n, row in enumerate(reader, start=2):
        fields = {f: (row.get(f) or "").strip() for f in OMM_FIELDS}
        empty = [f for f in OMM_FIELDS if not fields[f]]
        # `CLASSIFICATION_TYPE` and the two derivatives may legitimately be «0»
        # but never empty; an empty required field is a broken row.
        if empty:
            raise ValueError(f"{constellation}: line {n} has no {', '.join(empty)}")
        out.append(
            ElementSet(
                constellation=constellation,
                norad_id=int(fields["NORAD_CAT_ID"]),
                name=fields["OBJECT_NAME"],
                epoch=parse_epoch(fields["EPOCH"]),
                fields=fields,
            )
        )
    if not out:
        raise ValueError(f"{constellation}: the CSV carries no element set")
    return out


def satrec_of(element_set: ElementSet) -> Satrec:
    """The SGP4 satellite record of an element set (WGS-72, as SGP4 expects)."""
    sat = Satrec()
    omm.initialize(sat, element_set.fields)
    return sat


# ─────────────────────────────────────────────────────────────── frames ──

#: WGS-84, for the observer. (SGP4 itself runs on WGS-72 constants internally,
#: as the GP elements were fitted with them; the observer's datum is WGS-84.)
_WGS84_A_KM = 6378.137
_WGS84_F = 1 / 298.257223563
_WGS84_E2 = _WGS84_F * (2 - _WGS84_F)


def julian(at: datetime) -> tuple[float, float]:
    """The two-part Julian Date SGP4 takes, of an AWARE instant (read as UTC)."""
    if at.tzinfo is None:
        raise ValueError("an instant without a zone is an hour nobody can place")
    utc = at.astimezone(UTC)
    return jday(
        utc.year,
        utc.month,
        utc.day,
        utc.hour,
        utc.minute,
        utc.second + utc.microsecond / 1e6,
    )


def gmst_rad(jd_ut1: float) -> float:
    """Greenwich Mean Sidereal Time, radians — IAU-82, Vallado's `gstime`.

    The rotation between the TEME frame SGP4 answers in and the Earth. UTC is
    passed for UT1 (see the module header for why the difference is dropped).
    """
    tut1 = (jd_ut1 - 2451545.0) / 36525.0
    seconds = (
        -6.2e-6 * tut1**3
        + 0.093104 * tut1**2
        + (876600.0 * 3600.0 + 8640184.812866) * tut1
        + 67310.54841
    )
    return (seconds * (math.pi / 43200.0)) % (2.0 * math.pi)


def teme_to_ecef(r_teme: Sequence[float], jd: float, fr: float = 0.0) -> tuple[float, float, float]:
    """A TEME position (km) in the Earth-fixed frame, rotated by GMST (no polar motion)."""
    theta = gmst_rad(jd + fr)
    c, s = math.cos(theta), math.sin(theta)
    x, y, z = r_teme
    return (c * x + s * y, -s * x + c * y, z)


def geodetic_to_ecef(lat: float, lon: float, h_km: float = 0.0) -> tuple[float, float, float]:
    """WGS-84 geodetic coordinates (degrees, km above the ellipsoid) in ECEF km."""
    phi, lam = math.radians(lat), math.radians(lon)
    n = _WGS84_A_KM / math.sqrt(1 - _WGS84_E2 * math.sin(phi) ** 2)
    return (
        (n + h_km) * math.cos(phi) * math.cos(lam),
        (n + h_km) * math.cos(phi) * math.sin(lam),
        (n * (1 - _WGS84_E2) + h_km) * math.sin(phi),
    )


def look_angles(
    target_ecef: Sequence[float], lat: float, lon: float, observer_ecef: Sequence[float]
) -> tuple[float, float]:
    """Azimuth (degrees clockwise from TRUE north) and elevation of a target."""
    phi, lam = math.radians(lat), math.radians(lon)
    dx = target_ecef[0] - observer_ecef[0]
    dy = target_ecef[1] - observer_ecef[1]
    dz = target_ecef[2] - observer_ecef[2]
    east = -math.sin(lam) * dx + math.cos(lam) * dy
    north = (
        -math.sin(phi) * math.cos(lam) * dx
        - math.sin(phi) * math.sin(lam) * dy
        + math.cos(phi) * dz
    )
    up = (
        math.cos(phi) * math.cos(lam) * dx + math.cos(phi) * math.sin(lam) * dy + math.sin(phi) * dz
    )
    distance = math.sqrt(east * east + north * north + up * up)
    elevation = math.degrees(math.asin(up / distance))
    azimuth = math.degrees(math.atan2(east, north)) % 360.0
    return azimuth, elevation


# ────────────────────────────────────────────────────────────────── DOP ──


@dataclass(frozen=True)
class Dop:
    gdop: float
    pdop: float
    hdop: float
    vdop: float
    tdop: float


def _invert(matrix: list[list[float]]) -> list[list[float]] | None:
    """Gauss-Jordan with partial pivoting. `None` for a singular matrix."""
    n = len(matrix)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        p = a[col][col]
        a[col] = [v / p for v in a[col]]
        for r in range(n):
            if r != col:
                factor = a[r][col]
                if factor:
                    a[r] = [v - factor * w for v, w in zip(a[r], a[col], strict=True)]
    return [row[n:] for row in a]


def dop(directions: Iterable[tuple[float, float]]) -> Dop | None:
    """The DOPs of a set of (azimuth, elevation) directions, degrees.

    One receiver clock for every constellation, the RTKLIB `dops()` definition
    (see the module header). `None` with fewer than `MIN_SATELLITES`, or for a
    geometry so degenerate the normal matrix does not invert — «no fix», never
    an infinite number printed as if it were one.
    """
    rows: list[tuple[float, float, float, float]] = []
    for azimuth, elevation in directions:
        az, el = math.radians(azimuth), math.radians(elevation)
        rows.append(
            (-math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), -math.sin(el), 1.0)
        )
    if len(rows) < MIN_SATELLITES:
        return None
    normal = [[sum(r[i] * r[j] for r in rows) for j in range(4)] for i in range(4)]
    q = _invert(normal)
    if q is None:
        return None
    east, north, up, clock = q[0][0], q[1][1], q[2][2], q[3][3]
    if min(east, north, up, clock) <= 0:
        return None
    return Dop(
        gdop=math.sqrt(east + north + up + clock),
        pdop=math.sqrt(east + north + up),
        hdop=math.sqrt(east + north),
        vdop=math.sqrt(up),
        tdop=math.sqrt(clock),
    )


# ───────────────────────────────────────────────────────── terrain mask ──

#: The azimuths the horizon is sampled along: every 15° (24 directions).
HORIZON_AZIMUTH_STEP_DEG = 15
#: The distances, metres, out along each azimuth. The nearest starts beyond a
#: few DEM cells so the model's own noise at the take-off point (a 90 m cell
#: under a building) does not read as a wall; the farthest reaches the ridges
#: that close a valley. 24 x 4 = 96 points: ONE call to the elevation API,
#: which takes up to 100 coordinates.
HORIZON_DISTANCES_M: tuple[int, ...] = (300, 700, 1500, 3500)
#: The DEM behind Open-Meteo's elevation API: Copernicus GLO-90.
HORIZON_DEM_RESOLUTION_M = 90
#: Mean Earth radius and the standard refraction coefficient of geodesy (k =
#: 0,13), for the curvature drop of a far ridge: d²/(2R)·(1-k).
_EARTH_RADIUS_M = 6_371_000.0
_REFRACTION_K = 0.13


def destination(
    lat: float, lon: float, azimuth_deg: float, distance_m: float
) -> tuple[float, float]:
    """The point `distance_m` from (`lat`, `lon`) along `azimuth_deg`, on a sphere.

    Spherical and not ellipsoidal on purpose: the sample only has to land in
    the right 90 m cell of the DEM, and the sphere is within metres of the
    ellipsoid over a few kilometres.
    """
    phi1, lam1 = math.radians(lat), math.radians(lon)
    theta = math.radians(azimuth_deg)
    delta = distance_m / _EARTH_RADIUS_M
    phi2 = math.asin(
        math.sin(phi1) * math.cos(delta) + math.cos(phi1) * math.sin(delta) * math.cos(theta)
    )
    lam2 = lam1 + math.atan2(
        math.sin(theta) * math.sin(delta) * math.cos(phi1),
        math.cos(delta) - math.sin(phi1) * math.sin(phi2),
    )
    return math.degrees(phi2), (math.degrees(lam2) + 540.0) % 360.0 - 180.0


def horizon_samples(lat: float, lon: float) -> list[tuple[float, float]]:
    """The points to ask the DEM for: the origin FIRST, then azimuth by azimuth."""
    points = [(lat, lon)]
    for step in range(360 // HORIZON_AZIMUTH_STEP_DEG):
        azimuth = step * HORIZON_AZIMUTH_STEP_DEG
        points.extend(destination(lat, lon, azimuth, d) for d in HORIZON_DISTANCES_M)
    return points


@dataclass(frozen=True)
class HorizonProfile:
    """The terrain's horizon, degrees above the flat horizon, per azimuth bin.

    `elevations_deg[i]` is the highest terrain angle seen along the azimuth
    `i * step_deg`; a satellite is hidden when its elevation is below the bin of
    its azimuth. Negative angles (terrain falling away) are kept: they never
    hide anything, because the elevation mask is applied on top.
    """

    step_deg: int
    elevations_deg: tuple[float, ...]
    origin_m: float

    def at(self, azimuth_deg: float) -> float:
        """The horizon bin nearest `azimuth_deg`."""
        index = round((azimuth_deg % 360.0) / self.step_deg) % len(self.elevations_deg)
        return self.elevations_deg[index]


def horizon_from_elevations(elevations_m: Sequence[float | None]) -> HorizonProfile | None:
    """Build the profile from the DEM's answer to `horizon_samples`, in order.

    `None` when the origin is unknown or ANY sample is missing: a horizon with
    holes would open the sky exactly where the model did not answer, so it is
    no horizon at all and the caller falls back to open sky, saying so.
    """
    per_azimuth = len(HORIZON_DISTANCES_M)
    bins = 360 // HORIZON_AZIMUTH_STEP_DEG
    if len(elevations_m) != 1 + bins * per_azimuth:
        return None
    if any(e is None for e in elevations_m):
        return None
    origin = float(elevations_m[0])  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    out: list[float] = []
    for b in range(bins):
        best = -90.0
        for k, distance in enumerate(HORIZON_DISTANCES_M):
            ground = float(elevations_m[1 + b * per_azimuth + k])  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            drop = distance * distance / (2 * _EARTH_RADIUS_M) * (1 - _REFRACTION_K)
            best = max(best, math.degrees(math.atan2(ground - origin - drop, distance)))
        out.append(best)
    return HorizonProfile(
        step_deg=HORIZON_AZIMUTH_STEP_DEG, elevations_deg=tuple(out), origin_m=origin
    )


# ──────────────────────────────────────────────────────────── the sky ──


@dataclass(frozen=True)
class Sighting:
    """One satellite seen from the point at an instant."""

    constellation: Constellation
    norad_id: int
    name: str
    azimuth_deg: float
    elevation_deg: float
    #: Above the elevation mask but below the terrain's horizon at its azimuth.
    hidden_by_terrain: bool


@dataclass(frozen=True)
class SkyInstant:
    """What the point sees at one instant: counts per constellation and the DOP."""

    at: datetime
    #: Every satellite above the elevation mask, the hidden ones flagged.
    sightings: tuple[Sighting, ...]
    counts: dict[Constellation, int]
    hidden_by_terrain: int
    dop: Dop | None

    @property
    def total(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True)
class Constellations:
    """The propagation-ready satellites, built ONCE per request."""

    records: tuple[tuple[ElementSet, Satrec], ...]

    @classmethod
    def of(cls, element_sets: Iterable[ElementSet]) -> Constellations:
        return cls(records=tuple((e, satrec_of(e)) for e in element_sets))


def sky_at(
    at: datetime,
    lat: float,
    lon: float,
    satellites: Constellations,
    *,
    mask_deg: float = DEFAULT_MASK_DEG,
    horizon: HorizonProfile | None = None,
) -> SkyInstant:
    """The sky over (`lat`, `lon`) at `at`: who is above the mask, who the terrain hides.

    A satellite SGP4 cannot propagate (its error code is non-zero — a decayed
    orbit, a nonsensical element set) is left out, not guessed: it cannot be
    placed, so it cannot be counted.
    """
    jd, fr = julian(at)
    observer = geodetic_to_ecef(lat, lon)
    sightings: list[Sighting] = []
    for element_set, sat in satellites.records:
        error, r, _v = sat.sgp4(jd, fr)
        if error != 0 or not all(math.isfinite(c) for c in r):
            continue
        azimuth, elevation = look_angles(teme_to_ecef(r, jd, fr), lat, lon, observer)
        if elevation < mask_deg:
            continue
        hidden = horizon is not None and elevation < horizon.at(azimuth)
        sightings.append(
            Sighting(
                constellation=element_set.constellation,
                norad_id=element_set.norad_id,
                name=element_set.name,
                azimuth_deg=azimuth,
                elevation_deg=elevation,
                hidden_by_terrain=hidden,
            )
        )
    visible = [s for s in sightings if not s.hidden_by_terrain]
    counts = {c: sum(1 for s in visible if s.constellation is c) for c in CONSTELLATIONS}
    return SkyInstant(
        at=at,
        sightings=tuple(sightings),
        counts=counts,
        hidden_by_terrain=len(sightings) - len(visible),
        dop=dop((s.azimuth_deg, s.elevation_deg) for s in visible),
    )


def hours_of(
    day: date, zone: str, start: time | None = None, end: time | None = None
) -> list[datetime]:
    """The instants a day (or a slot of it) is sampled at, local and aware.

    Without a slot: every local hour of the day, stepped in UTC so the day of a
    clock change has 23 or 25 of them and never an hour that does not exist.
    With a slot: its start, every full hour inside it, and its end — the two
    ends bound what the pilot asked about. A slot that crosses midnight keeps
    the part inside this day, as `solar.window_light` does.
    """
    tz = ZoneInfo(zone)
    begin = datetime(day.year, day.month, day.day, tzinfo=tz)
    following = day + timedelta(days=1)
    midnight = datetime(following.year, following.month, following.day, tzinfo=tz)
    if start is None or end is None:
        out: list[datetime] = []
        at = begin.astimezone(UTC)
        while at < midnight.astimezone(UTC):
            out.append(at.astimezone(tz))
            at += timedelta(hours=1)
        return out
    first = datetime.combine(day, start, tzinfo=tz)
    last = midnight if end < start else datetime.combine(day, end, tzinfo=tz)
    instants = [first]
    hour = first.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while hour < last:
        instants.append(hour)
        hour += timedelta(hours=1)
    if last > first:
        instants.append(last if last < midnight else midnight - timedelta(minutes=1))
    return instants


# ─────────────────────────────────────────────────────── the elements' age ──


class ElementsState(StrEnum):
    """Whether the stored elements can speak for a date."""

    OK = "ok"
    #: No element set at all for at least one constellation.
    MISSING = "missing"
    #: The newest successful download is older than `STALE_AFTER_HOURS`.
    STALE = "stale"
    #: The date is further than `HORIZON_DAYS` from the elements' epochs.
    BEYOND_HORIZON = "beyond_horizon"


@dataclass(frozen=True)
class ElementsStatus:
    state: ElementsState
    #: The constellations with no element set, in reading order.
    missing: tuple[Constellation, ...] = ()
    #: When the newest element set was downloaded, UTC.
    fetched_at: datetime | None = None
    #: The median epoch of the element sets, UTC — «how old the orbits are».
    median_epoch: datetime | None = None


def elements_status(
    element_sets: Sequence[ElementSet],
    fetched_at: datetime | None,
    *,
    now: datetime,
    target: date,
) -> ElementsStatus:
    """Can the stored elements answer for `target`? `now` is a PARAMETER, never a clock."""
    present = {e.constellation for e in element_sets}
    missing = tuple(c for c in CONSTELLATIONS if c not in present)
    epochs = sorted(e.epoch for e in element_sets)
    median = epochs[len(epochs) // 2] if epochs else None
    if missing or fetched_at is None:
        return ElementsStatus(
            state=ElementsState.MISSING, missing=missing or CONSTELLATIONS, fetched_at=fetched_at
        )
    if now - fetched_at > timedelta(hours=STALE_AFTER_HOURS):
        return ElementsStatus(state=ElementsState.STALE, fetched_at=fetched_at, median_epoch=median)
    assert median is not None
    if abs((target - median.date()).days) > HORIZON_DAYS:
        return ElementsStatus(
            state=ElementsState.BEYOND_HORIZON, fetched_at=fetched_at, median_epoch=median
        )
    return ElementsStatus(state=ElementsState.OK, fetched_at=fetched_at, median_epoch=median)


def propagation_errors() -> dict[int, str]:
    """SGP4's own error vocabulary, for a log line that names why a satellite dropped."""
    return dict(SGP4_ERRORS)
