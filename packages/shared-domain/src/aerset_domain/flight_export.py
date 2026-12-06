# SPDX-License-Identifier: AGPL-3.0-or-later
"""One flight OUT of the black box, in the four formats the world reads (#248).

`open-dronelog` has an «Export» menu and a customer of a production company asks
for a track they can open in QGIS, in Google Earth or in their own editor. This
module is that menu, and everything it writes comes out of **`replay.v1`** —
the blob `aerset_domain.djilog.encode_replay` wrote and `decode_replay` hands
back — because the `.txt` the record arrived in **does not exist any more**
(ADR-026: the uploaded file is not stored, the delete is in a `finally`). So
there is nothing to re-parse and nothing to pass through: the four writers below
read the same arrays the replay screen reads.

`dji-log-parser` (MIT) ships CSV, GeoJSON and KML exporters and they were read as
a REFERENCE for what each format is expected to contain. Not one line of them is
executed here and none could be: they start from the decrypted record.

## Why it is in `shared-domain` and not in the route

Two applications compose these files. The API answers
`GET /v1/flights/{id}/export.{csv|gpx|kml|geojson}` in the request, and the
worker puts one GPX and one GeoJSON per flight inside the history ZIP. A format
written in two places is two formats: the day somebody adds a column to the CSV
the ZIP quietly stops carrying it, with nothing going red. It is the same
argument `decode_replay` makes for living beside `encode_replay`.

## The FOUR are one shape, and `write()` is the door

Every writer is a generator of `str` and none of them ever holds the whole file:
a 4.323-point flight is ~39 CSV columns x 4.323 rows, and a studio's ZIP is fifty
of those. The route streams what it is handed and the worker feeds it to a
`zipfile` member; neither needs to know which format it is looking at.

## THE PILOT'S OWN POSITIONS ARE NOT HERE, and the guard is structural

`flight_telemetry.pilot_blob` is where the controller was — a PERSON's position,
not a machine's — and #243 kept it on four conditions, one of which is «out of
the export». `routes/logbook.py` keeps that promise for the logbook CSV and
`test_replay_routes.py` asserts it **on the bytes** of that file rather than on
its list of headers, because a series smuggled into a `notes` cell would pass a
column check.

Here the promise is kept one floor lower and it is not a convention: `Telemetry`
takes the decoded aircraft blob and **refuses to be constructed with a `pilot`
key in it**. A future caller that decoded both blobs and handed the merged dict
over gets a `ValueError` at the door rather than a GPX with two tracks in it. The
rule is one `raise` in one place, which is the shape `may_see_the_pilot_series`
already took one floor up for the same series.

**And the pilot's NAME is not here either**, which is a smaller decision worth
writing down because the logbook CSV does carry it. These four files are what an
AIRCRAFT measured, and they are the ones a studio hands to a client; the people
are in the logbook, which is the studio's own book. Keeping a name out of the
file that travels costs nothing and cannot be undone once it has travelled.

## The CSV header is FIXED, and that is the whole point of it

Every column of `_SERIES` is a column of this file, present in the record or not,
and so are the six cell voltages. A header that changed with the aircraft — two
cells on a Mini, six on a Matrice — would be a file no formula can be written
against: the same argument `routes/logbook.py` makes for putting a flight's tags
in ONE cell instead of one column per tag, and the same argument it makes for the
header being English and not moving with the reader's language. A column the
record did not carry comes out EMPTY, which is «this aircraft does not measure
it» and is not the same fact as a zero.

The copy is the price and `test_flight_export.py` is what keeps it honest: it
crosses `SERIES_COLUMNS` against `djilog`'s own tuple in both directions, so a
column added to the blob and not to this file is red before it is shipped.

## The altitude question, answered once for the four of them

`djilog` stores two heights and they are not interchangeable: `height` is above
the TAKE-OFF point and `altitude` is above sea level as the aircraft's barometer
believed it. ADR-026's rule is that a figure which reads as aeronautical without
being one is worse than not having it, so:

- the CSV carries **both, under their own names**, because a CSV is data and its
  reader can see which column they took;
- GPX, KML and GeoJSON have exactly ONE elevation slot per point, and a viewer
  will draw whatever goes in it against the ground. So what goes in is
  `height + the terrain elevation under the take-off point` when #244's crossing
  is on the row (`flight_context`'s `terrain.elevation_m`), i.e. a real AMSL
  figure, and the file says so; and when it is not, the flown height alone, with
  the file SAYING that it is height above the take-off point rather than letting
  a viewer read a 40 m flight as 40 m above the sea. The aircraft's own
  `altitude` is never used for that slot: it is the one this repository already
  decided not to publish as a figure.

## What each format carries, and why the four carry the same three things

The track, the events and the photos. It would have been easy to give the track
to GPX and the events only to KML — the errand's own words point that way — and
it would have made four files that answer four different questions about one
flight. A person who exports a flight twice, in two formats, and finds one of
them missing the warning that made them export it, has been handed a lie by
omission. So: `<wpt>` in GPX, `<Placemark>` in KML, `Point` features in GeoJSON,
and in the CSV the two flag series (`isPhoto`, `isVideo`) that mark them on the
time axis the samples already have.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from xml.sax.saxutils import escape

from aerset_domain import gpx

#: The four names, which are also the extensions in the route's path.
CSV = "csv"
GPX = "gpx"
KML = "kml"
GEOJSON = "geojson"

#: In the order they are offered. A tuple and not a set: it is what a screen
#: paints as buttons, and a set would paint them in a different order per run.
FORMATS: tuple[str, ...] = (CSV, GPX, KML, GEOJSON)

#: What each one is served as. `application/gpx+xml` is GPX's registered type and
#: `application/vnd.google-earth.kml+xml` is KML's; both are what a desktop
#: application matches on when it decides which program opens a download.
MEDIA_TYPE: dict[str, str] = {
    CSV: "text/csv; charset=utf-8",
    GPX: "application/gpx+xml; charset=utf-8",
    KML: "application/vnd.google-earth.kml+xml; charset=utf-8",
    GEOJSON: "application/geo+json; charset=utf-8",
}

#: The first four columns of the CSV: the time axis and the position.
#:
#: `t_ms` is the blob's own origin — milliseconds from the first frame, the same
#: origin `flight_events.t_ms` uses, which is what lets a reader line the two up
#: without knowing anything about clocks. `time_utc` is that instant made
#: absolute, and it is EMPTY when the flight has no start time on its row: a
#: logbook entry may carry only a date, and inventing midnight would put every
#: flight of that studio at 00:00 in whatever tool opens the file.
TRACK_COLUMNS: tuple[str, ...] = ("t_ms", "time_utc", "lat", "lon")

#: Every series `djilog._SERIES` declares, in its order. **A copy, crossed by
#: `test_flight_export.py` in both directions** — see the module header for why
#: the copy is the price and what pays for it.
SERIES_COLUMNS: tuple[str, ...] = (
    "height",
    "vpsHeight",
    "altitude",
    "speed",
    "velocityX",
    "velocityY",
    "velocityZ",
    "battery",
    "batteryVoltage",
    "batteryTemp",
    "batteryCurrent",
    "batteryFullCapacity",
    "batteryRemainedCapacity",
    "satellites",
    "rcSignal",
    "rcUplink",
    "rcDownlink",
    "pitch",
    "roll",
    "yaw",
    "gimbalPitch",
    "gimbalRoll",
    "gimbalYaw",
    "rcAileron",
    "rcElevator",
    "rcThrottle",
    "rcRudder",
    "isPhoto",
    "isVideo",
)

#: The six cell voltages. They are not in `_SERIES` because how many an aircraft
#: has is a property of the aircraft, and the blob only stores the ones that
#: exist — but the FILE carries all six, empty where the pack has fewer, for the
#: reason the header gives: a header that changes shape with the aircraft is a
#: header no formula survives.
MAX_CELLS = 6
CELL_COLUMNS: tuple[str, ...] = tuple(f"cellVoltage{i}" for i in range(1, MAX_CELLS + 1))

#: The whole header, fixed, English, in this order for ever.
CSV_COLUMNS: tuple[str, ...] = TRACK_COLUMNS + SERIES_COLUMNS + CELL_COLUMNS

#: The two series that are FLAGS and not measurements — `decode_replay` divides
#: by the scale, so they come back as `1.0`/`0.0`. They are written `1`/`0` here
#: and not `True`/`False`: a CSV is read by a spreadsheet, and `TRUE` in a column
#: of numbers is a column a formula cannot sum. `routes/replay.py` makes the
#: opposite choice for the JSON wire and for the same reason — what reads it
#: there is TypeScript, and `1` is not `true` to a `===`.
FLAG_SERIES = ("isPhoto", "isVideo")

#: How many decimals a coordinate is written with, and how many bytes a writer
#: accumulates before yielding. **Both moved to `aerset_domain.gpx` with the GPX
#: serializer and are re-exported here under the same names**, which is the shape
#: `community/tracks.py` already carries for `geotrack`: the CSV, the KML and the
#: GeoJSON go on reading `COORD_DECIMALS` and `CHUNK_BYTES` exactly as they did,
#: and there is one number rather than a second copy free to drift.
COORD_DECIMALS = gpx.COORD_DECIMALS
CHUNK_BYTES = gpx.CHUNK_BYTES


class UnwritableExport(ValueError):
    """A file that must not be composed at all.

    A `ValueError` and not a `Coded`: none of these ever reaches a person. They
    are the structural guards of this module — a pilot series inside the payload,
    a format nobody serves — and the route in front of it refuses the reachable
    conditions with a key of its own before it gets here. See
    `refusals.UnwritableExport`, which is the one a person reads.
    """


@dataclass(frozen=True, slots=True)
class ExportEvent:
    """One row of `flight_events`, on its way into a file."""

    t_ms: int
    kind: str
    severity: str
    code: str
    message: str | None = None


@dataclass(frozen=True, slots=True)
class ExportPhoto:
    """One row of `flight_photos`. **The bytes are not here** — a photo travels in
    these files as a marked position and a time, which is what a track format can
    carry. The JPEG stays behind a session at
    `GET /v1/flights/{id}/photos/{photo_id}`."""

    id: str
    t_ms: int | None = None
    lat: float | None = None
    lon: float | None = None


@dataclass(frozen=True, slots=True)
class ExportFlight:
    """What the file says about the flight, above its points.

    Deliberately NOT the whole `flights` row: what a track format has room for is
    a name, an instant and the aircraft. Everything else a person may want is in
    the logbook CSV, which is the book, and duplicating half a row here would be
    a second projection of it free to drift.

    `ground_elevation_m` is the terrain under the TAKE-OFF point, from #244's
    stored crossing (`flight_context`'s `terrain.elevation_m`). `None` means
    nobody has crossed this flight, or the crossing could not reach Open-Meteo,
    and the three geographic formats then say out loud that their elevation is
    above the take-off point. See the module header.
    """

    id: str
    flown_on: date
    started_at: datetime | None = None
    display_name: str | None = None
    aircraft_name: str | None = None
    aircraft_sn: str | None = None
    place: str | None = None
    ground_elevation_m: float | None = None

    @property
    def title(self) -> str:
        """What the file calls itself. The name a person gave the flight, and the
        date when nobody has given it one — never an empty `<name>`, which reads
        on a map as a track somebody blanked rather than one nobody renamed."""
        return self.display_name or f"{self.flown_on.isoformat()}"


@dataclass(frozen=True, slots=True)
class Telemetry:
    """The decoded `replay.v1` of ONE flight, with the pilot series kept out.

    It wraps the plain `dict` `decode_replay` returns instead of passing that
    dict around, and the reason is the one thing this type does: **the guard in
    `__post_init__`**. `routes/replay.py` composes a payload that carries the
    aircraft's arrays AND, for two people out of a studio, a `pilot` key; handing
    that object to a writer is one line of plausible code away, and the result
    would be a track of somebody's own positions inside a file made to be sent to
    a client. A promise that depends on every caller remembering it is not a
    promise.

    It refuses on the KEY and not on its truthiness: `payload["pilot"] = None` is
    what that route writes for whoever may not see the series, and accepting it
    would mean the guard passes on exactly the payload it exists to reject —
    minus the day somebody stops setting it to `None`.
    """

    payload: dict

    def __post_init__(self) -> None:
        if "pilot" in self.payload:
            raise UnwritableExport(
                "the pilot's own positions may not reach an export file: pass the "
                "aircraft's decoded blob, not the payload of GET /flights/{id}/telemetry"
            )

    @property
    def t_ms(self) -> list[int]:
        return list(self.payload.get("t_ms") or [])

    @property
    def lat(self) -> list[float]:
        return list(self.payload.get("lat") or [])

    @property
    def lon(self) -> list[float]:
        return list(self.payload.get("lon") or [])

    @property
    def series(self) -> dict[str, list[float]]:
        return dict(self.payload.get("series") or {})

    @property
    def point_count(self) -> int:
        return int(self.payload.get("point_count") or 0)


@dataclass(frozen=True, slots=True)
class FlightExport:
    """Everything one file is composed out of."""

    flight: ExportFlight
    telemetry: Telemetry
    events: list[ExportEvent] = field(default_factory=list)
    photos: list[ExportPhoto] = field(default_factory=list)


# ---------------------------------------------------------------------------
# The small conversions, in one place so four writers cannot disagree
# ---------------------------------------------------------------------------


def _located(lat: float | None, lon: float | None) -> bool:
    """A fix at exactly (0, 0) is not a position, it is the samples before the
    GPS locked. `flightlog.py`, `djilog.py` and `routes/replay.py` all skip them
    for the same reason: taken as good they send the trace to Null Island and
    turn a 300 m flight into a 5.000 km one. A file is worse than a screen here
    — a viewer will happily draw the ocean crossing and nobody can tell it was
    never flown."""
    return lat is not None and lon is not None and bool(lat or lon)


def _moment(flight: ExportFlight, t_ms: int) -> str:
    """The absolute instant of one sample, ISO 8601 in UTC, or empty.

    UTC and never local time: GPX's schema says `xsd:dateTime` and every reader
    of these four formats expects Zulu. The logbook CSV writes its own timestamps
    the same way (`routes/logbook.py::_cell`), so a studio that opens both files
    is not comparing two clocks.
    """
    if flight.started_at is None:
        return ""
    return gpx.instant(flight.started_at.astimezone(UTC) + timedelta(milliseconds=t_ms))


def _elevation(telemetry: Telemetry, index: int, ground: float | None) -> float | None:
    """What goes in the one elevation slot GPX, KML and GeoJSON have.

    The flown height plus the ground under the take-off point when #244 crossed
    this flight, i.e. a real AMSL figure; the flown height alone otherwise, which
    every one of the three formats then labels in its own description. `None`
    when the record carries no height column at all — then the point is written
    with two coordinates and not three, which is legal in all three formats and
    is the honest shape: an invented zero would be drawn on the ground.
    """
    heights = telemetry.series.get("height")
    if not heights or index >= len(heights):
        return None
    height = heights[index]
    if height is None:
        return None
    return round(height + ground, 1) if ground is not None else round(height, 1)


#: What the three geographic formats say about their elevation, in one place
#: because saying it three ways is saying it wrong twice. English, like the CSV
#: header and for the same reason: it is part of the file's structure and not
#: copy — a `<desc>` that moved with an account setting would make two exports of
#: one flight differ for no reason a reader could see.
ELEVATION_IS_AMSL = (
    "Elevation is metres above mean sea level: the height flown above the "
    "take-off point plus the terrain elevation under it."
)
ELEVATION_IS_AGL = (
    "Elevation is metres above the TAKE-OFF POINT, not above sea level: the "
    "terrain elevation under this flight is not known."
)


def elevation_note(flight: ExportFlight) -> str:
    return ELEVATION_IS_AMSL if flight.ground_elevation_m is not None else ELEVATION_IS_AGL


#: A coordinate as text. `gpx.coord`'s own name, aliased so the CSV, the KML and
#: the GeoJSON keep calling what they always called: one formatter, and the GPX
#: writer that moved out is reading the same one.
_coord = gpx.coord


def _number(value: float | None) -> str:
    """A number for a CSV cell. The decimal separator stays a POINT.

    It is the one place in this product where the Spanish comma does not win, and
    the sentence is `routes/logbook.py::_cell`'s: `packages/numbers` governs what
    a PERSON reads on a screen, and a file whose numbers change shape with the
    reader's locale cannot be read back by the tool it was exported for.

    Integers come out without a trailing `.0`. `decode_replay` divides every
    column by its scale, so a `u8` percentage arrives as `93.0` and a satellite
    count as `11.0`; writing those with a decimal point would make a whole column
    of counts look like measurements.
    """
    if value is None:
        return ""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def filename(flight: ExportFlight, fmt: str) -> str:
    """`2026-05-14-vuelo-<8 chars of the id>.gpx`.

    The DATE first so a downloads folder sorts itself, and the head of the id
    after it so two flights of one day do not overwrite each other. It is
    deliberately not the display name: that is free text a person typed, it can
    carry a slash or an accent, and a filename is the one string in this product
    that has to survive four operating systems.
    """
    if fmt not in FORMATS:
        raise UnwritableExport(f"unknown export format: {fmt!r}")
    return f"{flight.flown_on.isoformat()}-vuelo-{flight.id[:8]}.{fmt}"


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def _csv_cell(value: str) -> str:
    """RFC 4180 quoting, by hand and for one reason: this is a generator.

    `csv.writer` needs a file-like object to write into, so streaming through it
    means a `StringIO` that is drained and truncated on every chunk — which is
    what `routes/logbook.py` does, correctly, because it writes rows of a database
    cursor. Here every cell is a number or a short label produced by this module,
    so the quoting rule fits in three lines and the buffer dance disappears.
    """
    if any(ch in value for ch in ',"\r\n'):
        return '"' + value.replace('"', '""') + '"'
    return value


def _write_csv(export: FlightExport) -> Iterator[str]:
    """The samples, one row each, at the resolution the blob holds.

    **Nothing is resampled and nothing is dropped**: the blob is what the record
    measured, decimated once by the importer to the rate the aircraft wrote
    (10 Hz on the records this was built against), and a second decimation here
    would mean the number of rows in this file disagreed with `track_points` in
    the logbook CSV of the same flight.
    """
    series = export.telemetry.series
    lat = export.telemetry.lat
    lon = export.telemetry.lon
    t_ms = export.telemetry.t_ms

    # A BOM, and `\r\n`: RFC 4180's line ending and the mark without which Excel
    # opens a UTF-8 file as Latin-1. Same two bytes and same reason as the
    # logbook's export — this file is opened by the same people in the same tool.
    buffer = ["﻿", ",".join(CSV_COLUMNS), "\r\n"]
    size = sum(len(part) for part in buffer)

    columns = [series.get(name) for name in SERIES_COLUMNS + CELL_COLUMNS]
    for index, t in enumerate(t_ms):
        row = [
            str(t),
            _csv_cell(_moment(export.flight, t)),
            _coord(lat[index]) if index < len(lat) else "",
            _coord(lon[index]) if index < len(lon) else "",
        ]
        for name, values in zip(SERIES_COLUMNS + CELL_COLUMNS, columns, strict=True):
            if values is None or index >= len(values):
                row.append("")
                continue
            value = values[index]
            if name in FLAG_SERIES:
                row.append("" if value is None else str(int(bool(value))))
            else:
                row.append(_number(value))
        line = ",".join(row) + "\r\n"
        buffer.append(line)
        size += len(line)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)


# ---------------------------------------------------------------------------
# GPX
# ---------------------------------------------------------------------------


def _write_gpx(export: FlightExport) -> Iterator[str]:
    """GPX 1.1: one `<trk>` for the flight and one `<wpt>` per event and photo.

    **The serializer is not here.** It lives in `aerset_domain.gpx`, because the
    approach track of a spot is composed by the server out of what a phone
    recorded (wave 69) and writes the same format — and a GPX written in two
    places is two files that agree until one of them learns something. What stays
    here is everything that is about a FLIGHT and not about the format: which
    points are positions, what goes in the one elevation slot, and what the file
    says about itself.

    **`<time>` is real and never synthetic.** GPX's `<time>` is the instant the
    point was recorded, and a file whose times are all «now» is a file whose
    track cannot be laid beside anything else. When the flight's row carries no
    start time the element is OMITTED rather than filled with a made-up epoch:
    every reader of GPX treats a missing `<time>` as «not recorded», and none of
    them treats 1970 as that.

    The waypoints come BEFORE the track because GPX's schema orders them that way
    (`metadata`, `wpt*`, `rte*`, `trk*`) and a file in the wrong order is refused
    by the strict readers and silently half-read by the rest — which is why they
    travel to `write_gpx` as their own argument and not interleaved with the
    points.
    """
    flight = export.flight
    return gpx.write_gpx(
        title=flight.title,
        description=_description(export),
        time=_moment(flight, 0) if flight.started_at else "",
        track_name=flight.title,
        track_description=elevation_note(flight),
        waypoints=_gpx_waypoints(export),
        points=_gpx_points(export),
    )


def _gpx_waypoints(export: FlightExport) -> Iterator[gpx.Waypoint]:
    """The events and then the photos, in that order and skipping the unplaced.

    An event with no position is not skipped in the other two formats — see
    `_write_geojson`. It is skipped HERE because a GPX `<wpt>` has no shape
    without coordinates: `lat` and `lon` are required attributes, so the only
    alternatives are inventing a position or writing an invalid file.
    """
    flight = export.flight
    for event in export.events:
        point = _sample_at(export, event.t_ms)
        if point is None:
            continue
        yield gpx.Waypoint(
            lat=point[0],
            lon=point[1],
            elevation=point[2],
            time=_moment(flight, event.t_ms),
            name=event.code,
            description=_event_text(event),
            kind=event.kind,
        )

    for photo in export.photos:
        located = _photo_point(export, photo)
        if located is None:
            continue
        yield gpx.Waypoint(
            lat=located[0],
            lon=located[1],
            elevation=located[2],
            time=_moment(flight, photo.t_ms) if photo.t_ms is not None else "",
            name=_photo_name(photo),
            kind="photo",
        )


def _gpx_points(export: FlightExport) -> Iterator[gpx.Point]:
    """The samples that are positions, with the elevation the datum decided."""
    flight = export.flight
    lat, lon = export.telemetry.lat, export.telemetry.lon
    ground = flight.ground_elevation_m
    for index, t in enumerate(export.telemetry.t_ms):
        if index >= len(lat) or index >= len(lon) or not _located(lat[index], lon[index]):
            continue
        yield gpx.Point(
            lat=lat[index],
            lon=lon[index],
            elevation=_elevation(export.telemetry, index, ground),
            time=_moment(flight, t),
        )


# ---------------------------------------------------------------------------
# KML
# ---------------------------------------------------------------------------

#: How a viewer is told to read the elevation of a coordinate.
#:
#: `absolute` measures from sea level and `relativeToGround` from the terrain
#: under each point, and picking the wrong one is not cosmetic: an AMSL ribbon
#: drawn as relative floats a 40 m flight 700 m over a valley in Google Earth.
#: So the mode follows the same fork the elevation itself does — which is why the
#: two are decided in the same function and never at two call sites.
KML_ALTITUDE_MODE_AMSL = "absolute"
KML_ALTITUDE_MODE_AGL = "relativeToGround"


def kml_altitude_mode(flight: ExportFlight) -> str:
    return (
        KML_ALTITUDE_MODE_AMSL if flight.ground_elevation_m is not None else KML_ALTITUDE_MODE_AGL
    )


def _write_kml(export: FlightExport) -> Iterator[str]:
    """KML 2.2: the track as one `<LineString>`, everything else a `<Placemark>`.

    **`relativeToGround` and not `clampToGround` when the terrain is unknown.**
    Clamping would draw the flight ON the ground — a flat line where a 100 m
    climb was — which is a picture that says something false about the flight
    rather than saying less about it. Relative draws the flown height over
    whatever terrain the viewer has, which is exactly what the number means.
    """
    flight = export.flight
    mode = kml_altitude_mode(flight)
    yield (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>\n'
        f"<name>{escape(flight.title)}</name>"
        f"<description>{escape(_description(export))}</description>\n"
        # One style, referenced by every placemark: a KML that repeats an inline
        # style per point is a file a viewer parses once per marker.
        '<Style id="track"><LineStyle><color>ff2864ff</color><width>3</width></LineStyle></Style>\n'
    )

    yield (
        f"<Placemark><name>{escape(flight.title)}</name>"
        f"<description>{escape(elevation_note(flight))}</description>"
        "<styleUrl>#track</styleUrl>"
        f"<LineString><tessellate>1</tessellate><altitudeMode>{mode}</altitudeMode>"
        "<coordinates>"
    )
    lat, lon = export.telemetry.lat, export.telemetry.lon
    ground = flight.ground_elevation_m
    buffer: list[str] = []
    size = 0
    for index in range(len(export.telemetry.t_ms)):
        if index >= len(lat) or index >= len(lon) or not _located(lat[index], lon[index]):
            continue
        elevation = _elevation(export.telemetry, index, ground)
        # `lon,lat,ele` — KML's order, which is the reverse of what every other
        # part of this repository writes. It is the single most common way to
        # produce a KML that draws a flight in the Indian Ocean.
        piece = (
            f"{_coord(lon[index])},{_coord(lat[index])},{0 if elevation is None else elevation} "
        )
        buffer.append(piece)
        size += len(piece)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)
    yield "</coordinates></LineString></Placemark>\n"

    for event in export.events:
        point = _sample_at(export, event.t_ms)
        if point is None:
            continue
        yield (
            f"<Placemark><name>{escape(event.code)}</name>"
            f"<description>{escape(_event_text(event))}</description>"
            + _kml_when(flight, event.t_ms)
            + f"<Point><altitudeMode>{mode}</altitudeMode><coordinates>"
            f"{_coord(point[1])},{_coord(point[0])},{0 if point[2] is None else point[2]}"
            "</coordinates></Point></Placemark>\n"
        )

    for photo in export.photos:
        located = _photo_point(export, photo)
        if located is None:
            continue
        yield (
            f"<Placemark><name>{escape(_photo_name(photo))}</name>"
            + (_kml_when(flight, photo.t_ms) if photo.t_ms is not None else "")
            + f"<Point><altitudeMode>{mode}</altitudeMode><coordinates>"
            f"{_coord(located[1])},{_coord(located[0])},{0 if located[2] is None else located[2]}"
            "</coordinates></Point></Placemark>\n"
        )

    yield "</Document></kml>\n"


def _kml_when(flight: ExportFlight, t_ms: int) -> str:
    moment = _moment(flight, t_ms)
    return f"<TimeStamp><when>{moment}</when></TimeStamp>" if moment else ""


# ---------------------------------------------------------------------------
# GeoJSON
# ---------------------------------------------------------------------------


def _write_geojson(export: FlightExport) -> Iterator[str]:
    """RFC 7946: a `FeatureCollection` with one `LineString` and one `Point` each.

    **The positions are `[lon, lat, ele]`**, which is the RFC's order and the
    reverse of everything else this repository writes down. It is spelled out
    here and at the KML above because it is the mistake that produces a file that
    parses perfectly and draws the flight in the wrong hemisphere.

    An event with no position DOES get a feature here, with a `null` geometry —
    which RFC 7946 allows and GPX does not. Dropping it would make the GeoJSON
    the only one of the four files where a warning that fired before the GPS
    locked is missing altogether.
    """
    flight = export.flight
    ground = flight.ground_elevation_m
    yield (
        '{"type":"FeatureCollection",'
        + '"properties":'
        + json.dumps(
            {
                "flight_id": flight.id,
                "name": flight.title,
                "flown_on": flight.flown_on.isoformat(),
                "started_at": _moment(flight, 0) or None,
                "aircraft_name": flight.aircraft_name,
                "aircraft_sn": flight.aircraft_sn,
                "place": flight.place,
                "point_count": export.telemetry.point_count,
                "elevation": elevation_note(flight),
                "ground_elevation_m": ground,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + ',"features":[{"type":"Feature","properties":'
        + json.dumps(
            {"kind": "track", "name": flight.title, "elevation": elevation_note(flight)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + ',"geometry":{"type":"LineString","coordinates":['
    )

    lat, lon = export.telemetry.lat, export.telemetry.lon
    buffer: list[str] = []
    size = 0
    first = True
    for index in range(len(export.telemetry.t_ms)):
        if index >= len(lat) or index >= len(lon) or not _located(lat[index], lon[index]):
            continue
        elevation = _elevation(export.telemetry, index, ground)
        position = f"[{_coord(lon[index])},{_coord(lat[index])}"
        position += "]" if elevation is None else f",{elevation}]"
        piece = position if first else "," + position
        first = False
        buffer.append(piece)
        size += len(piece)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)
    yield "]}}"

    for event in export.events:
        point = _sample_at(export, event.t_ms)
        geometry = "null"
        if point is not None:
            elevation = point[2]
            coords = f"[{_coord(point[1])},{_coord(point[0])}"
            coords += "]" if elevation is None else f",{elevation}]"
            geometry = '{"type":"Point","coordinates":' + coords + "}"
        yield (
            ',{"type":"Feature","properties":'
            + json.dumps(
                {
                    "kind": "event",
                    "t_ms": event.t_ms,
                    "time_utc": _moment(flight, event.t_ms) or None,
                    "event_kind": event.kind,
                    "severity": event.severity,
                    "code": event.code,
                    "message": event.message,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + f',"geometry":{geometry}}}'
        )

    for photo in export.photos:
        located = _photo_point(export, photo)
        geometry = "null"
        if located is not None:
            elevation = located[2]
            coords = f"[{_coord(located[1])},{_coord(located[0])}"
            coords += "]" if elevation is None else f",{elevation}]"
            geometry = '{"type":"Point","coordinates":' + coords + "}"
        yield (
            ',{"type":"Feature","properties":'
            + json.dumps(
                {
                    "kind": "photo",
                    "photo_id": photo.id,
                    "t_ms": photo.t_ms,
                    "time_utc": _moment(flight, photo.t_ms) if photo.t_ms is not None else None,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + f',"geometry":{geometry}}}'
        )

    yield "]}"


# ---------------------------------------------------------------------------
# What the three of them share
# ---------------------------------------------------------------------------


def _description(export: FlightExport) -> str:
    """The one paragraph at the head of a GPX, a KML and a GeoJSON.

    It names the aircraft and the place because that is what tells two files of
    one studio apart in a folder, and it ends with the elevation note, which is
    the only sentence in these files that changes what a reader may conclude from
    a number.
    """
    flight = export.flight
    parts = [f"Flight {flight.flown_on.isoformat()}"]
    if flight.aircraft_name:
        parts.append(flight.aircraft_name)
    if flight.place:
        parts.append(flight.place)
    parts.append(f"{export.telemetry.point_count} points")
    return " · ".join(parts) + ". " + elevation_note(export.flight)


def _event_text(event: ExportEvent) -> str:
    """The sentence a marker carries. The severity travels WITH it and not only
    as a separate field, because GPX has nowhere else to put it: a `<wpt>` has a
    name, a description and a type, and losing «serious» would turn the one thing
    a person exports a flight to look at into an ordinary note."""
    return f"[{event.severity}] {event.message or event.code}"


def _photo_name(photo: ExportPhoto) -> str:
    return f"photo {photo.id[:8]}"


def _sample_at(export: FlightExport, t_ms: int) -> tuple[float, float, float | None] | None:
    """Where the aircraft was at a millisecond, and how high, or `None`.

    **The nearest sample at or before `t_ms`, and never an interpolation.** The
    blob is 10 Hz, so the nearest sample is at most 100 ms away — about a metre
    at cruise — and an interpolated position would be a coordinate no instrument
    measured, written into a file whose whole value is that every number in it
    came off an aircraft. It is the same rule that keeps `details.videoTime` out
    of the logbook.

    The search is linear over a list this module already holds in memory, and it
    is walked once per event rather than once per sample: a record has thousands
    of samples and, at `djilog.MAX_EVENTS`, at most five thousand events — but in
    practice tens. A bisect would be correct and would need `t_ms` to be proven
    monotonic, which is a property of the file and not of the format.
    """
    t_axis = export.telemetry.t_ms
    lat, lon = export.telemetry.lat, export.telemetry.lon
    best: int | None = None
    for index, sample in enumerate(t_axis):
        if sample > t_ms:
            break
        if index < len(lat) and index < len(lon) and _located(lat[index], lon[index]):
            best = index
    if best is None:
        return None
    return (
        lat[best],
        lon[best],
        _elevation(export.telemetry, best, export.flight.ground_elevation_m),
    )


def _photo_point(
    export: FlightExport, photo: ExportPhoto
) -> tuple[float, float, float | None] | None:
    """Where a photo was taken. Its OWN coordinates when the record carried them,
    and the track's position at its instant when it did not.

    `flight_photos` stores a `lat`/`lon` per photo and both are nullable — the
    format does not always carry them — so falling back to the track is what
    keeps a photo on the map instead of dropping it. What is NOT done is the
    reverse: a photo with its own fix is never moved to the nearest sample, even
    though that would make the file tidier, because the photo's own coordinates
    are the measurement and the track's are a neighbour's.
    """
    lat, lon = photo.lat, photo.lon
    if lat is not None and lon is not None and _located(lat, lon):
        return (lat, lon, None)
    if photo.t_ms is None:
        return None
    return _sample_at(export, photo.t_ms)


_WRITERS = {CSV: _write_csv, GPX: _write_gpx, KML: _write_kml, GEOJSON: _write_geojson}


def write(export: FlightExport, fmt: str) -> Iterator[str]:
    """One flight, in one format, as a stream of text.

    The single door, so a caller never names a writer: the route reads the format
    off the path and the ZIP job reads it off a list, and neither of them should
    be able to reach a half of this module the other cannot.
    """
    writer = _WRITERS.get(fmt)
    if writer is None:
        raise UnwritableExport(f"unknown export format: {fmt!r}")
    return writer(export)


# ---------------------------------------------------------------------------
# The whole history, as one ZIP
# ---------------------------------------------------------------------------

#: Which formats go inside the ZIP, per flight with telemetry.
#:
#: TWO and not four, and it is the only place in this module where a choice is
#: made on somebody's behalf. GPX is what every flight-planning tool, every watch
#: and every GIS reads; GeoJSON is what a browser and a script read. KML is Google
#: Earth's and a viewer that reads KML reads GPX; the per-sample CSV is the one
#: file that would DOMINATE the archive — 39 columns x thousands of rows per
#: flight, against a GPX of the same track at a fifth of the size — and the
#: studio that wants it has `GET /v1/flights/{id}/export.csv` for the flight they
#: actually want it for. A ZIP nobody can download because it is four times
#: bigger than it needs to be is not «more complete».
ZIP_FORMATS: tuple[str, ...] = (GPX, GEOJSON)

#: Where the logbook goes inside the archive. At the root and named in Spanish
#: because it is what a PERSON opens first — the same file, and the same name,
#: `GET /v1/flights/export.csv` already hands them.
ZIP_LOGBOOK = "libro-de-vuelo.csv"

#: The folder the per-flight tracks live in, so the root of the archive is the
#: book and one directory, and not two thousand files.
ZIP_TRACKS = "vuelos"

#: The plain-text note at the root. A ZIP is opened months later by somebody who
#: did not ask for it, and a folder of files with no word about what is in them
#: is what makes an export unusable rather than merely large.
ZIP_README = "LEEME.txt"


#: How long a composed archive lives in the bucket before `storage_sweep` takes
#: it away, and the number the refusal quotes when somebody asks for one that is
#: gone. It lives HERE because three files need to agree on it — the route that
#: words the refusal, the worker that stamps `expires_at`, and the sweep that
#: deletes — and a deadline written in three places is three deadlines.
#:
#: **Seven days and not the dossier's twenty-four hours**, and the difference is
#: what is on the other side. A field dossier is downloaded on the spot and what
#: goes to the field is the copy on the phone; this is asked for in the two
#: moments least like «on the spot» — leaving the product, and taking a backup —
#: so somebody who asks on a Friday and opens the mail on Monday must not find a
#: dead link, and re-running it costs a full pass over their logbook.
#:
#: It is a CEILING and not an exact term: the sweep runs once a day, so an archive
#: lives between seven and eight days. Said out loud for the reason
#: `DOSSIER_LIFETIME` says it — a term read as a guarantee is a term somebody
#: builds on.
ARCHIVE_LIFETIME_DAYS = 7
ARCHIVE_LIFETIME = timedelta(days=ARCHIVE_LIFETIME_DAYS)

#: How long a FINISHED row of `history_export_jobs` is kept — the retention §7.2 of
#: `docs/decisiones/borrado-dossier.md` asks for, and the one the dossier calls «la
#: única cola del producto sin plazo» (#155, #216). The object went at
#: `ARCHIVE_LIFETIME`; nothing retired the row, ever.
#:
#: **It is `ARCHIVE_LIFETIME_DAYS + 1`, derived and not typed, and the `+ 1` is the
#: sweep's own granularity.** Three measurements decided it, on 2026-09-13:
#:
#: 1. **It cannot be SHORTER than the object's lifetime.** The download goes through
#:    the row (`_job_or_404`), so removing the row first turns a link somebody was
#:    promised seven days of into a 404 with the archive still sitting in the bucket.
#: 2. **`ARCHIVE_LIFETIME` is a ceiling and not a term.** `storage_sweep` runs once a
#:    day, so an archive lives between seven and eight days — its own docstring says
#:    so. At exactly seven, a row could be taken while its object still had a day
#:    left; the extra day is what makes «the row never predeceases its object» true
#:    rather than nearly true.
#: 3. **It must not be LONGER, because no screen lists past exports.** Read on
#:    2026-09-13: `apps/web/src/pages/studio/vuelos/index.astro` paints the id of the
#:    job just asked for (`?historico=<id>`) and `vuelos/historico.ts` streams one by
#:    id; there is no history anywhere, in the web or in the app. The only lasting
#:    surface is the studio's bell, whose `href` is the JOB precisely so it does not
#:    point at bytes that expire — and once the object is gone that link already ends
#:    at `?historico=fallo`, with the row or without it. So a row kept longer is a
#:    link to nothing for everybody, and a filter nobody can read for us.
#:
#: A `queued` or `running` row is NOT covered by this number and must never be: it
#: is a promise still owed to somebody. What is swept is `done` and `failed`.
HISTORY_EXPORT_ROW_KEPT_DAYS = ARCHIVE_LIFETIME_DAYS + 1

#: The two states a row can be swept in. `queued` and `running` are deliberately
#: absent: a queue is not retention, and a row a worker may still claim is work owed
#: and not debris. Written as a tuple so the count and the `DELETE` cannot name
#: different states — the lesson `contact_sweep._VENCIDAS` writes down.
HISTORY_EXPORT_FINISHED = ("done", "failed")

#: The header of the book inside the archive: **a copy of
#: `routes/logbook.py::EXPORT_COLUMNS`**, and the copy is the price.
#:
#: The worker composes this file and the worker cannot import `aerset_api` —
#: that coupling is the one `persistence/storage.py`'s header says the repository
#: forbids, and the worker does not even have the dependency. So the projection
#: lives here, where both applications can reach it, and
#: `test_flight_export.py` crosses it against that tuple in BOTH directions: a
#: column added to the logbook and not to this list would make the archive quietly
#: stop being the whole book, which is exactly the hostage-taking the export
#: exists against.
#:
#: **It is the same promise and therefore the same exclusion**: the pilot's own
#: positions are the ONE thing `EXPORT_COLUMNS` deliberately leaves out, and they
#: are not here either — nor anywhere else in this module.
LOGBOOK_COLUMNS: tuple[str, ...] = (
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
    "aircraft_name",
    "aircraft_sn",
    "battery_sn",
    "camera_sn",
    "rc_sn",
    "app_version",
    "firmware",
    "photo_count",
    "video_seconds",
    "battery_id",
    "battery_cycles",
    "battery_full_capacity_mah",
    "battery_designed_capacity_mah",
    "battery_max_cell_deviation_v",
    "battery_max_temperature_c",
    "tags",
    "created_at",
    "updated_at",
)


def logbook_csv(rows: Iterable[dict]) -> Iterator[str]:
    """The book, as CSV, out of rows shaped like `LOGBOOK_COLUMNS`.

    A generator over whatever the caller is streaming, so a studio with ten years
    of flights never has its book in one process's memory — the property
    `routes/logbook.py` buys with a server-side cursor and this one must not throw
    away by materialising it into a list.

    The BOM and the `\r\n` are the same two decisions that file already made and
    for the same reason: without the mark Excel opens a UTF-8 file as Latin-1 and
    turns every «ñ» into rubbish, in a file whose whole purpose is that the
    customer can open it.
    """
    buffer = [logbook_header()]
    size = len(buffer[0])
    for row in rows:
        line = logbook_row(row)
        buffer.append(line)
        size += len(line)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)


def logbook_header() -> str:
    """The BOM, the column names and the RFC 4180 line ending.

    It is a function and not a constant because the two callers of this projection
    reach it from two different shapes — the worker walks an ASYNC cursor and
    cannot use `logbook_csv` at all — and the header being written in two places
    is how a book gains a column in one file and not in the other.
    """
    return "\ufeff" + ",".join(LOGBOOK_COLUMNS) + "\r\n"


def logbook_row(row: dict) -> str:
    """ONE line of the book. The other half of `logbook_header`, and for the same
    caller: the worker composes the file line by line as its cursor yields."""
    return ",".join(_csv_cell(_book_cell(row.get(name))) for name in LOGBOOK_COLUMNS) + "\r\n"


def _book_cell(value: object) -> str:
    """One value of the book, in the one shape a machine can read back.

    `routes/logbook.py::_cell`, verbatim in behaviour and deliberately not
    imported: the worker cannot reach that module. Dates and times go ISO and the
    decimal point stays a POINT — the one place in this product where the Spanish
    comma does not win, because a CSV whose numbers change shape with the reader's
    locale cannot be read back by the tool it was exported for.
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    return str(value)


def zip_entries(exports: Iterable[FlightExport]) -> Iterator[tuple[str, Iterator[str]]]:
    """`(name inside the archive, its text)` for every flight handed over.

    A generator over a generator on purpose: the caller writes each member into
    the `zipfile` as it arrives, so a studio with a thousand flights never has
    two of them decoded at once. Whoever feeds this decides how many rows they
    hold — the worker streams a cursor.
    """
    for export in exports:
        for fmt in ZIP_FORMATS:
            yield f"{ZIP_TRACKS}/{filename(export.flight, fmt)}", write(export, fmt)


def zip_readme(*, flights: int, with_telemetry: int, taken_at: datetime) -> str:
    """What the archive says about itself, in Spanish and to a PERSON.

    Spanish and not English, which is the opposite call from the CSV header one
    screen away, and the two are the same rule: a column NAME is structure and
    this is copy. It is deliberately not in `messages/es.py` either — that
    catalogue is what the SERVER writes to somebody in their own language, and
    this file is composed by a worker that has no reader in front of it. The day
    a studio's ZIP has to arrive in English is the day this moves there, with the
    account's language travelling on the job's row like the import bell's does.
    """
    return (
        "TUS DATOS SON TUYOS\n"
        "===================\n\n"
        f"Exportación generada el {taken_at.date().isoformat()}.\n\n"
        f"  {ZIP_LOGBOOK}\n"
        "      Tu libro de vuelo entero, una línea por vuelo y TODAS las columnas.\n"
        "      Se abre con cualquier hoja de cálculo.\n\n"
        f"  {ZIP_TRACKS}/\n"
        f"      La traza de cada vuelo del que guardamos telemetría, en GPX y en\n"
        f"      GeoJSON. {with_telemetry} de tus {flights} vuelos la tienen: los\n"
        "      demás se apuntaron a mano o vinieron de un CSV, que no traen traza.\n\n"
        "La posición del PILOTO no está en ninguno de estos ficheros, ni cuando el\n"
        "registro la traía. Es una serie aparte y se borra aparte.\n"
    )
