# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read a flight log's CSV to fill in the flight logbook (issue #133).

## Which formats, and why only these two

The two that are **not encrypted and depend on nobody**: the **Litchi** CSV and
the **Airdata** CSV. DJI's `.txt` is deliberately out of this module, and not
because it is hard: since version 13 of their format the records travel encrypted
with AES and the keys are requested from DJI's API with a credential from their
developer portal. That is a sign-up, terms to accept and a third party to depend
on in order to read a file that belongs to the user; it is a business decision and
it goes before the code, not after. See README, ADR-026.

## Why the parsing is ours

`open-dronelog` is AGPL-3.0 and its §13 trips on remote interaction, so serving
its interface to a tenant would force us to publish the whole of Aerset under
that licence. The argument that saves PyMuPDF in the worker —«it runs isolated,
no tenant interacts with it»— **does not stretch this far**, and that is exactly
the trap `CLAUDE.md` describes: a licence is answered by reading what it
restricts, never by repeating the sentence that worked the previous time. It was
brought up locally as a test bench to compare which fields it extracts —private
use, which the AGPL does not restrict— and not one line of its code has been read
or copied.

Nor was it needed: **a format is not an implementation.** Both CSVs are one row
per sample with the unit written in the header.

## What comes out and what does NOT

Out come: **date, start and end time, duration, maximum distance from the take-off
point, distance travelled, maximum height above take-off and the track.** It is
exactly what is typed by hand today in `/studio/vuelos`.

What does not come out, and every «no» has its reason:

- **The aircraft.** Neither of the two formats carries the unit's serial number in
  the sample CSVs, so the pilot picks it. Guessing it from the model would be
  inventing the row that decides the maintenance hours.
- **The battery** (`voltage(v)` in Litchi, `battery_percent` in Airdata). The
  flight logbook has nowhere to put it and battery health is another feature, the
  one that does need DJI's log.
- **The height above sea level.** Airdata brings
  `altitude_above_seaLevel`, but what is stored is the one above the take-off
  point, which is the one that means something in the logbook. Mixing them would
  give a figure that looks like an aeronautical altitude without being one — and
  this product does not publish figures it cannot stand behind.
- **Nothing of the original file is stored.** What stays is the SIMPLIFIED track
  (see `_for_drawing`) and the numbers; the CSV travels to no bucket. A log says
  where somebody was and at what time, so the less is stored the better — and in
  passing there is no object to sweep, no ghost to draw and no orphan to hunt.

## The traps, all measured against sample files

1. **The first rows read (0, 0).** Both exporters write samples from before there
   is a GPS lock. Taking them as good sends the track to Null Island and turns a
   400 m flight into a 5.000 km one. They are skipped.
2. **The unit rides in the header and by default it is NOT metric.** Both write
   feet and miles per hour unless the user changes the preference. Reading
   `altitude(feet)` as metres multiplies the height by 3,28.
3. **`datetime(local)` beats `datetime(utc)`, and with no local one it is flagged.**
   The asymmetry is deliberate: if we take as local something that was UTC, the
   pilot sees the wrong times and nobody tells them; the other way round they see
   the right times and a note asking them to check. A recoverable failure against
   one that is not.
4. **A date `03/04/2026` is not guessed.** With slashes and the first two
   components below 13 there is no way to know whether it is 3 April or 4 March,
   so it is refused instead of chosen. When one goes above 12, it is read.
5. **Litchi exports TWO things with a `.csv` extension**: the flight log and the
   waypoint mission. The second one is recognised and refused BY NAME, because
   «no reconocemos este fichero» in front of a Litchi CSV reads as a failure of
   ours.
6. **The distance is measured from the FIRST LOCK, not from the take-off
   button**, which is a direct consequence of trap 1: before the lock there is no
   position to subtract. Measured over both samples, the difference against the
   file's own `max_distance` column is tens of metres and always below it. The
   calculation over the coordinates is preferred anyway because it is the SAME
   source as the track that gets drawn: with two sources for one number they end
   up disagreeing and nobody knows which one they are looking at.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import datetime

from aerset_domain.errors import Coded
from aerset_domain.geotrack import MAX_RENDER_POINTS, encode_polyline, haversine_m, simplify
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal, thousands

#: 20 MB, and the number comes from measuring. Over the Airdata sample in
#: `tests/muestras_vuelo/` it works out at **134 bytes per row with 22 columns**,
#: i.e. ~6 bytes per column and row; a real Airdata export runs to about 60
#: columns, so ~370 bytes per row. Those exporters sample at 10 Hz, so a
#: 25-minute battery is ~15.000 rows and ~5,5 MB. Twenty megabytes leave room for
#: an hour and a half of recording —two or three batteries in a row recorded in
#: one go— with 3,5 times the headroom over the measured case, and still leave
#: out by tenfold the video somebody uploads by mistake. Same order as a
#: document's cap (15 MB). If it moves, it moves with new measurements.
MAX_BYTES = 20 * 1024 * 1024

#: Sample rows. At 10 Hz that is ~5,5 hours of recording, which is no longer a
#: flight. It also exists because the byte cap does not bound the work: a
#: two-column CSV fits two million rows into 20 MB.
MAX_ROWS = 200_000

#: Fewer than two samples is not a flight, it is a reading.
MIN_ROWS = 2

#: How many vertices the simplifier is handed. RDP is recursive and its depth
#: depends on the SHAPE of the path: a stroke whose deviation grows point by point
#: always splits at the second-to-last one, so with 15.000 samples it reaches
#: `RecursionError` —not an ugly result, an exception— long before finishing. It
#: is decimated uniformly down to this number BEFORE simplifying. The 4.000 are
#: ~270 times the vertices that are going to survive, so the shape that gets drawn
#: does not change; what changes is that it finishes.
MAX_POINTS_TO_SIMPLIFY = 4_000

#: A height above take-off beyond this is not a flight, it is a misread column or
#: a corrupt cell. Twelve kilometres is four times the ceiling of any commercial
#: multirotor.
MAX_ALTITUDE_M = 12_000

#: A file spanning more than this has more than one flight inside, and putting it
#: into the logbook as a single one falsifies the aircraft's maintenance hours.
MAX_DURATION_S = 12 * 3600

LITCHI = "LITCHI"
AIRDATA = "AIRDATA"

#: The names that get shown. In Spanish because they appear on the screen.
SOURCE_NAME = {LITCHI: "Litchi", AIRDATA: "Airdata"}


class InvalidFlightLog(Coded):
    """The file is no good. The message goes as it is to whoever uploaded it, so
    it is written in Spanish and says what to do, not which exception was
    raised."""


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------
#
# The header brings the unit in parentheses and **the default value of both
# exporters is imperial**. A missing factor is not assumed: the column is left
# unread and it is said which one, which is different from reading it wrong.

_LONGITUD: dict[str, float] = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "metre": 1.0,
    "metres": 1.0,
    "ft": 0.3048,
    "feet": 0.3048,
    "foot": 0.3048,
    "km": 1000.0,
    "mi": 1609.344,
    "mile": 1609.344,
    "miles": 1609.344,
}

_VELOCIDAD: dict[str, float] = {
    "m/s": 1.0,
    "ms": 1.0,
    "mps": 1.0,
    "km/h": 1 / 3.6,
    "kmh": 1 / 3.6,
    "kph": 1 / 3.6,
    "mph": 0.44704,
    "ft/s": 0.3048,
    "fts": 0.3048,
    "kn": 0.514444,
    "kt": 0.514444,
    "knots": 0.514444,
}

#: A coordinate carries no unit in either of the two formats, but some exporter
#: writes `latitude(degrees)`. Refusing over that would be refusing over nothing;
#: what is NOT accepted is a unit other than degrees, because from radians to
#: degrees there is a factor and guessing it sends the track to another country.
_GRADOS: dict[str, float] = {"": 1.0, "deg": 1.0, "degree": 1.0, "degrees": 1.0}

_TIEMPO: dict[str, float] = {
    "millisecond": 0.001,
    "milliseconds": 0.001,
    "ms": 0.001,
    "msec": 0.001,
    "s": 1.0,
    "sec": 1.0,
    "second": 1.0,
    "seconds": 1.0,
    "min": 60.0,
    "minute": 60.0,
    "minutes": 60.0,
}

#: What each thing is called in each exporter, already normalised (no spaces, no
#: underscores and lowercase). The list is of names, not positions: both formats
#: have moved columns between versions and neither promises an order.
_ALIAS: dict[str, tuple[str, ...]] = {
    "lat": ("latitude", "lat"),
    "lon": ("longitude", "lon", "long"),
    # Airdata calls it by what it is; Litchi calls it `altitude` and it is also
    # above the take-off point.
    "altura": ("heightabovetakeoff", "altitude", "altitudeabovetakeoff", "height"),
    "distancia": ("distance", "distancetohome", "disttohome"),
    "recorrido": ("mileage", "traveled", "travelled", "odometer"),
    "velocidad": ("speed", "horizontalspeed"),
    "t": ("time", "elapsed", "elapsedtime", "offsettime"),
}

#: Litchi's waypoint mission, which is also a `.csv` and also starts with
#: `latitude,longitude`. It is recognised by what only it has.
_MISSION_MARKERS = ("curvesize", "gimbalpitchangle", "actiontype1", "poilatitude")

#: Columns only Airdata writes.
_AIRDATA_MARKERS = (
    "heightabovetakeoff",
    "heightabovegroundatdronelocation",
    "altitudeabovesealevel",
    "flycstate",
    "flycstateraw",
    "batterypercent",
    "voltagecell1",
)


@dataclass(frozen=True)
class Column:
    index: int
    #: Factor towards the SI unit (metres, metres/second, seconds).
    factor: float


@dataclass(frozen=True)
class FlightLogSummary:
    """The flight exactly as the file tells it. A PROPOSAL, not a row."""

    source: str
    #: First and last sample with a timestamp. With no zone: they are the time on
    #: the clock that is going to be written into the logbook.
    started_at: datetime | None
    ended_at: datetime | None
    #: `True` when the file only brought UTC. The screen says so and asks for the
    #: times to be checked; see trap 3 in the header.
    times_are_utc: bool
    duration_min: int | None
    duration_s: int | None
    max_altitude_m: int | None
    #: From the take-off point, which is the one that matters for VLOS.
    max_distance_m: int | None
    #: The ground covered, summed sample by sample. It is the odometer, not the
    #: distance to the pilot.
    travelled_m: int | None
    max_speed_kmh: int | None
    sample_count: int
    track_points: int
    polyline: str | None
    #: What the file did not bring or could not be read, with its name in Spanish.
    #: It gets shown: an explained gap is not the same thing as a gap.
    unread: tuple[str, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------


def _normaliza(name: str) -> tuple[str, str]:
    """`"Height Above Takeoff (feet)"` -> `("heightabovetakeoff", "feet")`."""
    name = name.replace("﻿", "").strip().lower()
    unit = ""
    if (opens := name.find("(")) != -1 and name.rstrip().endswith(")"):
        unit = name[opens + 1 : name.rindex(")")]
        name = name[:opens]
    base = re.sub(r"[\s_\-]+", "", name)
    return base, re.sub(r"[\s_\-.]+", "", unit)


def _delimitador(first_line: str) -> str:
    """The comma, the semicolon or the tab, whichever appears most.

    `csv.Sniffer` is not used: with a header that brings `speed(mph)` and no
    quotes it gets it wrong and proposes the parenthesis. Counting is dumber and
    gets it right.
    """
    return max((",", ";", "\t"), key=first_line.count)


def _text(data: bytes, locale: Locale) -> str:
    if b"\x00" in data[:4096]:
        # Neither ZIP, nor JPEG, nor a DJI `.txt`, which is binary. A CSV carries
        # no null bytes, and saying it this way avoids the «no reconocemos las
        # columnas» in front of a file that is not even text.
        raise InvalidFlightLog(refusal("flight_log.not_text", locale), code="flight_log.not_text")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # A CSV exported from Excel on Windows. It is not the norm, but refusing a
        # readable file over its encoding would be refusing it over nothing.
        return data.decode("cp1252", errors="replace")


def _source(bases: set[str], locale: Locale) -> str:
    if any(m in bases for m in _MISSION_MARKERS):
        raise InvalidFlightLog(
            refusal("flight_log.litchi_waypoint_mission", locale),
            code="flight_log.litchi_waypoint_mission",
        )
    if any(m in bases for m in _AIRDATA_MARKERS):
        return AIRDATA
    # Litchi's signature is «coordinates + a clock + one of the flight columns»,
    # and the list is deliberately wide: a file that is missing `altitude` is
    # still a flight log, and ceasing to recognise it over one absent column is
    # throwing away the date and the duration —half of what gets typed by hand—
    # over a gap that can be stated.
    has_coordinates = {"latitude", "longitude"} <= bases
    has_clock = bool(bases & {"time", "datetime"})
    has_flight_column = bool(
        bases
        & {"altitude", "ascent", "height", "maxaltitude", "maxascent", "maxspeed", "maxdistance"}
    )
    if has_coordinates and has_clock and has_flight_column:
        return LITCHI
    raise InvalidFlightLog(
        refusal("flight_log.unknown_format", locale), code="flight_log.unknown_format"
    )


def _column(header: list[tuple[str, str]], field: str, factores: dict[str, float]) -> Column | None:
    """The first column that answers to `field`, with its factor to SI.

    An unknown unit returns `None` just like an absent column: the difference is
    counted in `FlightLogSummary.unread`, and in both cases the result is a gap
    said out loud, never a number in the wrong unit.
    """
    for index, (base, unit) in enumerate(header):
        if base not in _ALIAS[field]:
            continue
        factor = factores.get(unit)
        if factor is None:
            return None
        return Column(index, factor)
    return None


def _momento(header: list[tuple[str, str]]) -> tuple[int | None, bool]:
    """The date-and-time column, and whether what it brings is UTC. See trap 3."""
    local = utc = None
    for index, (base, unit) in enumerate(header):
        if base not in ("datetime", "date", "time") or not unit:
            continue
        if unit in ("local", "localtime"):
            local = index
        elif unit in ("utc", "gmt", "z"):
            utc = index
    if local is not None:
        return local, False
    if utc is not None:
        return utc, True
    for index, (base, unit) in enumerate(header):
        if base == "datetime" and not unit:
            return index, True
    return None, False


# ---------------------------------------------------------------------------
# Cells
# ---------------------------------------------------------------------------

_FORMATOS_ISO = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
)


def _date(text: str, locale: Locale) -> datetime | None:
    """A sample's timestamp, or `None` if the cell does not carry one.

    Raises when the date exists but is AMBIGUOUS (trap 4): with slashes and the
    first two numbers below 13, choosing is inventing a month.
    """
    text = text.strip().replace("Z", "").strip()
    if not text:
        return None
    for formato in _FORMATOS_ISO:
        try:
            return datetime.strptime(text, formato)
        except ValueError:
            continue
    if "/" in text:
        cabeza = text.split(" ", 1)[0].split("/")
        if len(cabeza) == 3 and cabeza[0].isdigit() and cabeza[1].isdigit():
            first_one, second = int(cabeza[0]), int(cabeza[1])
            order = None
            if first_one > 12 >= second:
                order = ("%d/%m/%Y", "%d/%m/%y")
            elif second > 12 >= first_one:
                order = ("%m/%d/%Y", "%m/%d/%y")
            if order is None:
                raise InvalidFlightLog(
                    refusal(
                        "flight_log.ambiguous_date",
                        locale,
                        text=text,
                        first=first_one,
                        second=second,
                    ),
                    code="flight_log.ambiguous_date",
                )
            for base in order:
                for clock in (" %H:%M:%S", " %H:%M:%S.%f", " %I:%M:%S %p", " %H:%M", ""):
                    try:
                        return datetime.strptime(text, base + clock)
                    except ValueError:
                        continue
    return None


def _number(row: list[str], column: Column | None) -> float | None:
    if column is None or column.index >= len(row):
        return None
    celda = row[column.index].strip()
    if not celda:
        return None
    try:
        return float(celda) * column.factor
    except ValueError:
        # A single unreadable cell is normal halfway through a log (a gap in the
        # telemetry). What is not acceptable is that there is NONE, and that is
        # decided by the count above.
        return None


def _for_drawing(points: list[tuple[float, float]]) -> str | None:
    """The track ready to paint: decimated, simplified and encoded.

    It is decimated BEFORE simplifying because of RDP's depth —see
    `MAX_POINTS_TO_SIMPLIFY`—, and the order matters: decimating afterwards
    would not avoid the recursion that blows up.
    """
    if len(points) < 2:
        return None
    if len(points) > MAX_POINTS_TO_SIMPLIFY:
        paso = len(points) // MAX_POINTS_TO_SIMPLIFY + 1
        # The last point is kept by hand: it is where it landed, and a uniform
        # decimation eats it depending on the remainder.
        points = [*points[::paso], points[-1]]
    return encode_polyline(simplify(points, MAX_RENDER_POINTS))


# ---------------------------------------------------------------------------


def parse_flight_log(data: bytes, *, locale: Locale = DEFAULT_LOCALE) -> FlightLogSummary:
    """Reads the CSV and returns what it says. It touches nothing and raises
    nothing but `InvalidFlightLog`, whose text is what whoever uploaded the file
    sees.

    **`locale` carries a default and no route may lean on it** (issue #226). It
    is there for the doubles that call this with bytes and nothing else — the
    same shape `enforce_*` and the four cleaning functions have — and what stops
    a route quietly using it is the sweep in `test_refusal_catalogue.py`, with
    its probe. The twelve sentences are read on `/studio/vuelos`, which has been
    served in English since phase 3 of the studio.
    """
    if len(data) > MAX_BYTES:
        raise InvalidFlightLog(
            refusal("flight_log.too_big", locale, limit=MAX_BYTES // (1024 * 1024)),
            code="flight_log.too_big",
        )
    if not data.strip():
        raise InvalidFlightLog(refusal("flight_log.empty", locale), code="flight_log.empty")

    text = _text(data, locale)
    first = text.split("\n", 1)[0]
    lector = csv.reader(io.StringIO(text), delimiter=_delimitador(first))
    try:
        raw = next(lector)
    except StopIteration:
        raise InvalidFlightLog(
            refusal("flight_log.empty_after_decoding", locale),
            code="flight_log.empty_after_decoding",
        ) from None

    header = [_normaliza(c) for c in raw]
    source = _source({base for base, _ in header}, locale)

    lat_col = _column(header, "lat", _GRADOS)
    lon_col = _column(header, "lon", _GRADOS)
    altitude_column = _column(header, "altura", _LONGITUD)
    velocidad_col = _column(header, "velocidad", _VELOCIDAD)
    distancia_col = _column(header, "distancia", _LONGITUD)
    tiempo_col = _column(header, "t", _TIEMPO)
    momento_col, en_utc = _momento(header)

    points: list[tuple[float, float]] = []
    max_altitude: float | None = None
    max_velocidad: float | None = None
    max_distancia_col: float | None = None
    primer_t: float | None = None
    last_t: float | None = None
    primer_momento: datetime | None = None
    last_moment: datetime | None = None
    rows = 0

    for line_number, row in enumerate(lector, start=2):
        if not any(celda.strip() for celda in row):
            continue
        rows += 1
        if rows > MAX_ROWS:
            raise InvalidFlightLog(
                refusal("flight_log.too_many_samples", locale, max=thousands(MAX_ROWS, locale)),
                code="flight_log.too_many_samples",
            )

        lat = _number(row, lat_col)
        lon = _number(row, lon_col)
        if lat is not None and lon is not None:
            if abs(lat) > 90 or abs(lon) > 180:
                raise InvalidFlightLog(
                    refusal(
                        "flight_log.coordinates_out_of_range",
                        locale,
                        line=line_number,
                        lat=f"{lat:.4f}",
                        lon=f"{lon:.4f}",
                    ),
                    code="flight_log.coordinates_out_of_range",
                )
            # Before the GPS lock both exporters write zeros. See trap 1: taking
            # them as good sends the track to Null Island.
            if lat != 0.0 or lon != 0.0:
                points.append((lat, lon))

        if (altitude := _number(row, altitude_column)) is not None:
            max_altitude = altitude if max_altitude is None else max(max_altitude, altitude)
        if (velocidad := _number(row, velocidad_col)) is not None:
            max_velocidad = velocidad if max_velocidad is None else max(max_velocidad, velocidad)
        if (distancia := _number(row, distancia_col)) is not None:
            max_distancia_col = (
                distancia if max_distancia_col is None else max(max_distancia_col, distancia)
            )

        if (t := _number(row, tiempo_col)) is not None:
            primer_t = t if primer_t is None else primer_t
            last_t = t
        if (
            momento_col is not None
            and momento_col < len(row)
            and (momento := _date(row[momento_col], locale)) is not None
        ):
            primer_momento = momento if primer_momento is None else primer_momento
            last_moment = momento

    if rows < MIN_ROWS:
        raise InvalidFlightLog(
            refusal("flight_log.not_enough_samples", locale),
            code="flight_log.not_enough_samples",
        )

    # The duration comes from the file's own counter when there is one, because
    # that is the one that does not depend on the time zone nor on the clock being
    # adjusted halfway through the flight. The clocks are plan B.
    duracion_s: int | None = None
    if primer_t is not None and last_t is not None and last_t > primer_t:
        duracion_s = round(last_t - primer_t)
    elif primer_momento is not None and last_moment is not None:
        duracion_s = round((last_moment - primer_momento).total_seconds())
    if duracion_s is not None and duracion_s > MAX_DURATION_S:
        raise InvalidFlightLog(
            refusal("flight_log.more_than_one_flight", locale, hours=duracion_s // 3600),
            code="flight_log.more_than_one_flight",
        )

    if max_altitude is not None and max_altitude > MAX_ALTITUDE_M:
        raise InvalidFlightLog(
            refusal(
                "flight_log.impossible_altitude",
                locale,
                metres=thousands(round(max_altitude), locale),
            ),
            code="flight_log.impossible_altitude",
        )

    # The distance is calculated over the coordinates —the same source as the
    # track that gets drawn— and only falls back to the file's column when there
    # are no coordinates. With two sources for one number they end up disagreeing
    # and there is no way to know which one is being looked at.
    max_distancia: float | None = None
    recorrido: float | None = None
    if points:
        despegue = points[0]
        max_distancia = max(haversine_m(*despegue, *p) for p in points)
        recorrido = sum(haversine_m(*points[i], *points[i + 1]) for i in range(len(points) - 1))
    elif max_distancia_col is not None:
        max_distancia = max_distancia_col

    unread: list[str] = []
    if not points:
        unread.append("la traza")
    if max_altitude is None:
        unread.append("la altura máxima")
    # The speed, which was NOT in this list (review #166, M1). Five figures come
    # out of the file and only four could say they had not been read, so a header
    # of `speed(furlongs)` left `max_speed_kmh` at null and the block that exists
    # to name the gap —«El fichero no traía …»— said nothing about it. A gap that
    # is not named is indistinguishable from a flight that was slow.
    if max_velocidad is None:
        unread.append("la velocidad máxima")
    if max_distancia is None:
        unread.append("la distancia")
    if duracion_s is None:
        unread.append("la duración")
    if primer_momento is None:
        unread.append("la fecha y la hora")

    return FlightLogSummary(
        source=source,
        started_at=primer_momento,
        ended_at=last_moment,
        times_are_utc=en_utc and primer_momento is not None,
        duration_min=None if duracion_s is None else round(duracion_s / 60),
        duration_s=duracion_s,
        max_altitude_m=None if max_altitude is None else round(max_altitude),
        max_distance_m=None if max_distancia is None else round(max_distancia),
        travelled_m=None if recorrido is None else round(recorrido),
        max_speed_kmh=None if max_velocidad is None else round(max_velocidad * 3.6),
        sample_count=rows,
        track_points=len(points),
        polyline=_for_drawing(points),
        unread=tuple(unread),
    )
