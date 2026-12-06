# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the sun is, and what the light will be like, on a given day and place.

Issue #279. The question an aerial filmmaker asks while the date is still
movable: «what will the light be like at my location on my shoot day and
time?» — the golden and blue hours, where the sun sits during the slot, and
which way and how long the shadows fall. No 3D map, no provider: arithmetic.

## The algorithm is NOAA's, transcribed and not approximated

The formulas are those of the NOAA Solar Calculator (Global Monitoring
Laboratory, https://gml.noaa.gov/grad/solcalc/), which implements Jean Meeus,
*Astronomical Algorithms*: geometric mean longitude and anomaly, equation of
centre, apparent longitude, corrected obliquity, declination, equation of time,
hour angle, zenith, azimuth, and NOAA's own piecewise refraction correction. The
function names below mirror NOAA's (`calcEquationOfTime` → `_equation_of_time`)
so the transcription can be read side by side with the published JavaScript.

The one deliberate difference is that a rise, a set or any crossing is ITERATED
three times (the time found is fed back into the declination and the equation
of time) where NOAA's page iterates once. The difference is below a second; the
tests pin both against NOAA's own output.

## PURE: no clock, no I/O, no provider

The date and the coordinates are INPUTS, and so is the time zone. Nothing here
reads `now()`: «today» is the caller's business, exactly like the permit engine
(`CLAUDE.md`, hard rules). And nothing here calls anything — the whole module is
arithmetic, which is why the tests need no network and cost nothing.

## The conventions, written because every app picks its own

- **Sunrise and sunset**: the sun's CENTRE at a geometric elevation of -0.833°
  (34 arcmin of standard refraction plus 16 arcmin of semi-diameter): the upper limb touching
  a sea-level horizon. NOAA's and USNO's convention. It says nothing about the
  hill in front of the camera.
- **Civil dawn and dusk**: the centre at -6° geometric. Past civil dusk is what
  aviation calls night; the product still does NOT decide whether a flight is a
  night operation — `shoots.is_night` is set by a person (see «La luz del
  rodaje» in `CLAUDE.md`).
- **Golden hour**: the centre between -4° and +6° geometric. **Blue hour**:
  between -6° and -4°. These are the photographers' working definitions (the ones
  PhotoPills and similar tools publish), not a standard body's; they are named
  here so a disagreement of a few minutes with another app has an explanation.
- **Thresholds are GEOMETRIC, samples are APPARENT.** Crossing times are solved
  on the geometric elevation (refraction is a property of the atmosphere at that
  moment, and at -4° NOAA's own refraction formula is a fit, not physics). The
  elevation reported in each sample is the refraction-corrected one, as NOAA's
  calculator shows it, because that is where the camera sees the sun.
- **Azimuth** is degrees clockwise from TRUE north (not magnetic). The shadow
  points the opposite way (`azimuth + 180°`) and its length is `1 / tan(e)` times
  the object's height — `None` whenever the sun is at or below the horizon,
  because a shadow of infinite length is not a number to print.

## The polar edge case does not happen in Spain and is guarded anyway

At these latitudes (27°-44° N) the sun always rises, always sets and always
passes +6°: the lowest solar noon in the product's territory is ~23° in Santander
at the winter solstice. But a crossing that does not exist returns `None`
instead of raising, and an interval with a missing end is left out instead of
being invented — the same fail-closed reading as everywhere else.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

#: Geometric elevation of the sun's centre at sunrise and sunset, in degrees.
SUNRISE_ELEVATION_DEG = -0.833
#: Civil twilight: dawn begins and dusk ends with the centre at this elevation.
CIVIL_TWILIGHT_ELEVATION_DEG = -6.0
#: Golden hour: from the low bound to the high bound (and back, in the evening).
GOLDEN_LOW_DEG = -4.0
GOLDEN_HIGH_DEG = 6.0
#: Blue hour: from civil twilight to the bottom of the golden hour.
BLUE_LOW_DEG = CIVIL_TWILIGHT_ELEVATION_DEG
BLUE_HIGH_DEG = GOLDEN_LOW_DEG

#: The cadence of the day's samples, in minutes. Fifteen is enough to draw the
#: arc and to read the sun inside a slot; a finer one costs payload, not truth.
SAMPLE_STEP_MINUTES = 15

#: Where the method comes from. Served to the screen so the numbers carry their
#: provenance, the way every other figure of this product does.
SOURCE = "Cálculo astronómico NOAA (Meeus) a partir de las coordenadas"
SOURCE_URL = "https://gml.noaa.gov/grad/solcalc/"

#: How many times a crossing is fed back into itself. NOAA's page does one; three
#: take the residual well below a second at these latitudes.
_ITERATIONS = 3

#: Spain, in two boxes, and they decide ONE thing: which civil time a point runs
#: on. The peninsula and the Balearics (plus Ceuta and Melilla, inside the box) run
#: on `Europe/Madrid`, the Canaries on `Atlantic/Canary`, and a point outside both
#: gets `None` — a longitude divided by fifteen is an hour nobody measured. Moved
#: here from `routes/logbook.py` (issue #279) so the logbook and the light read ONE
#: table; the logbook still calls it through `local_zone_of`.
SPAIN_ZONES: tuple[tuple[tuple[float, float], tuple[float, float], str], ...] = (
    ((35.0, 44.5), (-9.5, 4.6), "Europe/Madrid"),
    ((27.3, 29.6), (-18.4, -13.2), "Atlantic/Canary"),
)


#: Portugal runs on `Europe/Lisbon`, an hour behind Madrid, and the peninsular
#: box covers it whole — so until issue #279 a Portuguese take-off was converted
#: to Madrid time without a word. A box cannot follow a border; this one cuts out
#: everything west of -7.55° below 41.85° N, which is Portugal's western
#: two-thirds and no Spanish soil (Ayamonte, the westernmost Spanish town that
#: far south, is at -7.40°; A Guarda, at the mouth of the Miño, is at 41.90° N).
#: Portugal's eastern strip still falls inside, and that is written, not solved.
SPAIN_ZONES_EXCLUDED: tuple[tuple[tuple[float, float], tuple[float, float]], ...] = (
    ((36.8, 41.85), (-9.6, -7.55)),
)


def spain_zone_of(lat: float, lon: float) -> str | None:
    """The IANA zone a Spanish point runs on, or `None` outside both boxes."""
    for (south, north), (west, east) in SPAIN_ZONES_EXCLUDED:
        if south <= lat <= north and west <= lon <= east:
            return None
    for (south, north), (west, east), zone in SPAIN_ZONES:
        if south <= lat <= north and west <= lon <= east:
            return zone
    return None


# ───────────────────────────────────────────── NOAA, transcribed ──


def _julian_day(at: datetime) -> float:
    """Julian Day of an AWARE instant."""
    return at.timestamp() / 86400.0 + 2440587.5


def _julian_century(jd: float) -> float:
    return (jd - 2451545.0) / 36525.0


def _geom_mean_long_sun(t: float) -> float:
    return (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0


def _geom_mean_anomaly_sun(t: float) -> float:
    return 357.52911 + t * (35999.05029 - 0.0001537 * t)


def _eccentricity_earth_orbit(t: float) -> float:
    return 0.016708634 - t * (0.000042037 + 0.0000001267 * t)


def _sun_eq_of_center(t: float) -> float:
    m = math.radians(_geom_mean_anomaly_sun(t))
    return (
        math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * m) * (0.019993 - 0.000101 * t)
        + math.sin(3 * m) * 0.000289
    )


def _sun_apparent_long(t: float) -> float:
    true_long = _geom_mean_long_sun(t) + _sun_eq_of_center(t)
    omega = 125.04 - 1934.136 * t
    return true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))


def _obliquity_correction(t: float) -> float:
    seconds = 21.448 - t * (46.8150 + t * (0.00059 - t * 0.001813))
    e0 = 23.0 + (26.0 + seconds / 60.0) / 60.0
    omega = 125.04 - 1934.136 * t
    return e0 + 0.00256 * math.cos(math.radians(omega))


def _sun_declination(t: float) -> float:
    e = math.radians(_obliquity_correction(t))
    lam = math.radians(_sun_apparent_long(t))
    return math.degrees(math.asin(math.sin(e) * math.sin(lam)))


def _equation_of_time(t: float) -> float:
    """Minutes of time between apparent and mean solar time."""
    epsilon = math.radians(_obliquity_correction(t))
    l0 = math.radians(_geom_mean_long_sun(t))
    e = _eccentricity_earth_orbit(t)
    m = math.radians(_geom_mean_anomaly_sun(t))
    y = math.tan(epsilon / 2.0) ** 2
    eq = (
        y * math.sin(2.0 * l0)
        - 2.0 * e * math.sin(m)
        + 4.0 * e * y * math.sin(m) * math.cos(2.0 * l0)
        - 0.5 * y * y * math.sin(4.0 * l0)
        - 1.25 * e * e * math.sin(2.0 * m)
    )
    return math.degrees(eq) * 4.0


def _refraction(elevation: float) -> float:
    """NOAA's atmospheric refraction correction, in degrees, for a GEOMETRIC
    elevation. Piecewise, exactly as `calcRefraction` writes it."""
    if elevation > 85.0:
        return 0.0
    te = math.tan(math.radians(elevation))
    if elevation > 5.0:
        arcsec = 58.1 / te - 0.07 / te**3 + 0.000086 / te**5
    elif elevation > -0.575:
        arcsec = 1735.0 + elevation * (
            -518.2 + elevation * (103.4 + elevation * (-12.79 + elevation * 0.711))
        )
    else:
        arcsec = -20.774 / te
    return arcsec / 3600.0


# ────────────────────────────────────────────────────── position ──


@dataclass(frozen=True)
class SunPosition:
    """The sun seen from a point at an instant."""

    #: Apparent elevation above the horizon (refraction-corrected), degrees.
    elevation_deg: float
    #: Geometric elevation, degrees — what the crossings are solved on.
    geometric_elevation_deg: float
    #: Degrees clockwise from true north.
    azimuth_deg: float

    @property
    def shadow_ratio(self) -> float | None:
        """Shadow length over object height, or `None` with the sun down."""
        return shadow_ratio(self.elevation_deg)

    @property
    def shadow_azimuth_deg(self) -> float | None:
        """Which way the shadow points, or `None` with the sun down."""
        if self.elevation_deg <= 0:
            return None
        return (self.azimuth_deg + 180.0) % 360.0


def shadow_ratio(elevation_deg: float) -> float | None:
    """`1 / tan(elevation)`: how many times its height a shadow is long.

    `None` at or below the horizon: there is no shadow to measure, and an
    infinity on a screen reads like a figure.
    """
    if elevation_deg <= 0:
        return None
    return 1.0 / math.tan(math.radians(elevation_deg))


def sun_position(at: datetime, lat: float, lon: float) -> SunPosition:
    """Where the sun is at `at` (an AWARE instant) seen from `lat`, `lon`.

    Longitude is east-positive, as everywhere in this product. A naive datetime
    is refused: an instant without a zone is an hour nobody can place.
    """
    if at.tzinfo is None:
        raise ValueError("sun_position needs an aware datetime")
    utc = at.astimezone(UTC)
    t = _julian_century(_julian_day(utc))
    eq_time = _equation_of_time(t)
    decl = math.radians(_sun_declination(t))
    minutes = utc.hour * 60.0 + utc.minute + utc.second / 60.0 + utc.microsecond / 6e7
    true_solar_time = (minutes + eq_time + 4.0 * lon) % 1440.0
    hour_angle = true_solar_time / 4.0 - 180.0
    if hour_angle < -180.0:
        hour_angle += 360.0
    lat_r = math.radians(lat)
    cos_zenith = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(
        math.radians(hour_angle)
    )
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith = math.degrees(math.acos(cos_zenith))
    az_denom = math.cos(lat_r) * math.sin(math.radians(zenith))
    if abs(az_denom) > 0.001:
        az_rad = (math.sin(lat_r) * math.cos(math.radians(zenith)) - math.sin(decl)) / az_denom
        az_rad = max(-1.0, min(1.0, az_rad))
        azimuth = 180.0 - math.degrees(math.acos(az_rad))
        if hour_angle > 0.0:
            azimuth = -azimuth
    else:
        azimuth = 180.0 if lat > 0.0 else 0.0
    azimuth %= 360.0
    geometric = 90.0 - zenith
    return SunPosition(
        elevation_deg=geometric + _refraction(geometric),
        geometric_elevation_deg=geometric,
        azimuth_deg=azimuth,
    )


# ────────────────────────────────────────────────────── crossings ──


def _utc_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _crossing_minutes(
    day: date, lat: float, lon: float, elevation_deg: float, rising: bool
) -> float | None:
    """Minutes after UTC midnight of `day` at which the centre crosses
    `elevation_deg` (geometric), rising or setting. `None` if it never does.

    NOAA's `calcSunriseSetUTC` with the 90.833° zenith made a parameter, and
    iterated: each pass re-reads the declination at the time the last one found.
    """
    jd0 = _julian_day(_utc_midnight(day))
    lat_r = math.radians(lat)
    minutes = 720.0 - 4.0 * lon
    for _ in range(_ITERATIONS):
        t = _julian_century(jd0 + minutes / 1440.0)
        eq_time = _equation_of_time(t)
        decl = math.radians(_sun_declination(t))
        denominator = math.cos(lat_r) * math.cos(decl)
        if abs(denominator) < 1e-12:
            return None
        cos_h = (math.sin(math.radians(elevation_deg)) - math.sin(lat_r) * math.sin(decl)) / (
            denominator
        )
        if cos_h < -1.0 or cos_h > 1.0:
            return None  # the sun never reaches that elevation this day
        hour_angle = math.degrees(math.acos(cos_h))
        delta = lon + hour_angle if rising else lon - hour_angle
        minutes = 720.0 - 4.0 * delta - eq_time
    return minutes


def crossing(
    day: date, lat: float, lon: float, zone: ZoneInfo, elevation_deg: float, *, rising: bool
) -> datetime | None:
    """The local instant the sun's centre crosses a geometric elevation."""
    minutes = _crossing_minutes(day, lat, lon, elevation_deg, rising)
    if minutes is None:
        return None
    return (_utc_midnight(day) + timedelta(minutes=minutes)).astimezone(zone)


def solar_noon(day: date, lat: float, lon: float, zone: ZoneInfo) -> datetime:
    """When the sun crosses the meridian (NOAA's `calcSolNoon`, iterated)."""
    jd0 = _julian_day(_utc_midnight(day))
    minutes = 720.0 - 4.0 * lon
    for _ in range(_ITERATIONS):
        minutes = 720.0 - 4.0 * lon - _equation_of_time(_julian_century(jd0 + minutes / 1440.0))
    return (_utc_midnight(day) + timedelta(minutes=minutes)).astimezone(zone)


# ────────────────────────────────────────────────────── the day ──


@dataclass(frozen=True)
class Interval:
    """A stretch of the day, local and aware at both ends.

    `part` says which half of the day it belongs to, because an interval with a
    missing end is left out and then «the first one» no longer means the morning.
    """

    start: datetime
    end: datetime
    part: str  # "morning" | "evening"


@dataclass(frozen=True)
class LightSample:
    """One sample of the day's sky, at a local instant."""

    at: datetime
    elevation_deg: float
    azimuth_deg: float
    shadow_ratio: float | None
    shadow_azimuth_deg: float | None


@dataclass(frozen=True)
class DayLight:
    """Everything the light does on one day at one point, in local time."""

    day: date
    lat: float
    lon: float
    zone: str
    sunrise: datetime | None
    sunset: datetime | None
    solar_noon: datetime
    noon_elevation_deg: float
    civil_dawn: datetime | None
    civil_dusk: datetime | None
    #: Morning first, evening second — each only when both of its ends exist.
    golden_hours: tuple[Interval, ...]
    blue_hours: tuple[Interval, ...]
    samples: tuple[LightSample, ...]


def _interval(start: datetime | None, end: datetime | None, part: str) -> tuple[Interval, ...]:
    """An interval only when BOTH ends exist: a half-known one is not invented."""
    if start is None or end is None or end <= start:
        return ()
    return (Interval(start=start, end=end, part=part),)


def day_samples(
    day: date, lat: float, lon: float, zone: ZoneInfo, step_minutes: int = SAMPLE_STEP_MINUTES
) -> tuple[LightSample, ...]:
    """The sun every `step_minutes` over the LOCAL day.

    Stepped in UTC from local midnight to the next local midnight, so the day of
    a clock change has 23 or 25 hours of samples and never a local time that
    does not exist.
    """
    start = datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(UTC)
    following = day + timedelta(days=1)
    end = datetime(following.year, following.month, following.day, tzinfo=zone).astimezone(UTC)
    out: list[LightSample] = []
    at = start
    while at < end:
        position = sun_position(at, lat, lon)
        out.append(
            LightSample(
                at=at.astimezone(zone),
                elevation_deg=position.elevation_deg,
                azimuth_deg=position.azimuth_deg,
                shadow_ratio=position.shadow_ratio,
                shadow_azimuth_deg=position.shadow_azimuth_deg,
            )
        )
        at += timedelta(minutes=step_minutes)
    return tuple(out)


def day_light(day: date, lat: float, lon: float, zone: str) -> DayLight:
    """The light of `day` at (`lat`, `lon`), in the civil time of `zone`."""
    tz = ZoneInfo(zone)

    def at(elevation: float, rising: bool) -> datetime | None:
        return crossing(day, lat, lon, tz, elevation, rising=rising)

    noon = solar_noon(day, lat, lon, tz)
    return DayLight(
        day=day,
        lat=lat,
        lon=lon,
        zone=zone,
        sunrise=at(SUNRISE_ELEVATION_DEG, True),
        sunset=at(SUNRISE_ELEVATION_DEG, False),
        solar_noon=noon,
        noon_elevation_deg=sun_position(noon, lat, lon).elevation_deg,
        civil_dawn=at(CIVIL_TWILIGHT_ELEVATION_DEG, True),
        civil_dusk=at(CIVIL_TWILIGHT_ELEVATION_DEG, False),
        golden_hours=_interval(at(GOLDEN_LOW_DEG, True), at(GOLDEN_HIGH_DEG, True), "morning")
        + _interval(at(GOLDEN_HIGH_DEG, False), at(GOLDEN_LOW_DEG, False), "evening"),
        blue_hours=_interval(at(BLUE_LOW_DEG, True), at(BLUE_HIGH_DEG, True), "morning")
        + _interval(at(BLUE_HIGH_DEG, False), at(BLUE_LOW_DEG, False), "evening"),
        samples=day_samples(day, lat, lon, tz),
    )


# ────────────────────────────────────────────────── the shoot slot ──


@dataclass(frozen=True)
class WindowLight:
    """The light inside a shoot's slot. It INFORMS; it decides nothing.

    `ends_after_civil_dusk` is a fact about the sky, never a verdict about the
    flight: whether the operation is a night one is `shoots.is_night`, set by a
    person, and the permit engine reads that and nothing from here.
    """

    start: time
    end: time
    #: The day's samples that fall inside the slot, both ends inclusive. A slot
    #: that crosses midnight keeps the part inside this day.
    samples: tuple[LightSample, ...]
    starts_before_sunrise: bool
    ends_after_sunset: bool
    starts_before_civil_dawn: bool
    ends_after_civil_dusk: bool
    #: Golden or blue hour intervals that overlap the slot.
    golden_overlap: bool
    blue_overlap: bool


def window_light(light: DayLight, start: time, end: time) -> WindowLight:
    """The day's light narrowed to a slot given in local clock time."""
    tz = ZoneInfo(light.zone)
    begin = datetime.combine(light.day, start, tzinfo=tz)
    crosses_midnight = end < start
    finish = (
        datetime.combine(light.day + timedelta(days=1), time(0, 0), tzinfo=tz)
        if crosses_midnight
        else datetime.combine(light.day, end, tzinfo=tz)
    )

    def overlaps(intervals: tuple[Interval, ...]) -> bool:
        return any(i.start <= finish and i.end >= begin for i in intervals)

    def after(moment: datetime | None) -> bool:
        return moment is not None and finish > moment

    def before(moment: datetime | None) -> bool:
        return moment is not None and begin < moment

    return WindowLight(
        start=start,
        end=end,
        samples=tuple(s for s in light.samples if begin <= s.at <= finish),
        starts_before_sunrise=before(light.sunrise),
        ends_after_sunset=after(light.sunset),
        starts_before_civil_dawn=before(light.civil_dawn),
        ends_after_civil_dusk=crosses_midnight or after(light.civil_dusk),
        golden_overlap=overlaps(light.golden_hours),
        blue_overlap=overlaps(light.blue_hours),
    )
