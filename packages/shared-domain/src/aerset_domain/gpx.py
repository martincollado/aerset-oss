# SPDX-License-Identifier: AGPL-3.0-or-later
"""GPX 1.1, written in ONE place.

Two different things in this product hand somebody a `.gpx`, and until wave 69
only one of them existed:

- a flight, as one of the four files `aerset_domain.flight_export` writes, and
- the approach track of a spot, composed by the server out of what a phone
  recorded on the walk in (`aerset_api.community.recorded`).

The second one arrived with the phone recorder, and the obvious way to build it
—a second `<trkpt>` loop, a hundred lines away from this one— is the failure this
repository has already paid for twice (the token's idle window, the thumbnail
cap) and writes down every time it moves a rule into one function. A GPX written
twice is two files that agree until one of them learns something: an escape, a
namespace, the order the schema demands. So the serializer moved here and
`flight_export._write_gpx` became a caller of it — **its bytes did not change,
and `tests/test_gpx_writer.py` pins that literally** rather than trusting the
refactor.

## What this module knows, and what it deliberately does not

It knows GPX: the header, the order of the elements, the escaping and the
streaming. It knows nothing about a flight or a spot — no elevation datum, no
description, no filename — because those are decisions of the thing being
exported and not of the format. The caller hands over strings and numbers that
are already decided; the two `<time>` fields arrive **already formatted**, so
this module never turns an instant into text and there is no second opinion
about what UTC looks like.

## The order of the elements is the schema's and not a preference

`metadata`, `wpt*`, `rte*`, `trk*`. A file in another order is refused by the
strict readers and silently half-read by the rest, so the waypoints go before
the track — which is why `write_gpx` takes them as two separate arguments rather
than letting a caller interleave them.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from xml.sax.saxutils import escape

__all__ = [
    "CHUNK_BYTES",
    "COORD_DECIMALS",
    "Point",
    "Waypoint",
    "coord",
    "instant",
    "write_gpx",
]

#: How many decimals a coordinate is written with. Seven, which is what the DJI
#: blob stores (`i32` at 1e-7°, ~1,1 cm) — writing more would invent precision
#: and writing fewer would throw away what was measured. It lives here because
#: the GPX writer moved here; `flight_export` re-exports it under the same name,
#: so the CSV, the KML and the GeoJSON go on reading one number and not a second
#: copy of it.
COORD_DECIMALS = 7

#: Bytes of text a writer accumulates before yielding. One `yield` per row puts a
#: chunk header on the wire for every forty bytes of data; the number is the one
#: `routes/logbook.py::EXPORT_CHUNK` already measured for the same job.
CHUNK_BYTES = 32 * 1024


def coord(value: float) -> str:
    return f"{value:.{COORD_DECIMALS}f}"


def instant(moment: datetime) -> str:
    """One instant the way a `<time>` carries it: ISO 8601 in UTC, `Z` at the end.

    UTC and never local time: GPX's schema says `xsd:dateTime` and every reader
    expects Zulu. `flight_export._moment` is the one caller that shares it with
    three other formats — the KML, the GeoJSON and the logbook CSV write their
    timestamps the same way on purpose, so a studio that opens two files of one
    flight is not comparing two clocks.
    """
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Point:
    """One `<trkpt>`.

    `elevation` is `None` when the record carries no height at all — then the
    point is written with two coordinates and not three, which is legal and is
    the honest shape: an invented zero would be drawn on the ground.

    `time` is the ALREADY FORMATTED instant, or the empty string. Empty omits the
    element, because every reader of GPX treats a missing `<time>` as «not
    recorded» and none of them treats 1970 as that.

    `leg` is which `<trkseg>` the point belongs to, and it is the SECOND thing
    this module learnt for the phone recorder (wave 69). Somebody who records the
    approach pauses at the car, drives to the trailhead and resumes: one walk,
    two stretches, and a straight line joining them across the drive. GPX has an
    element for exactly that — a track holds several segments and every reader
    treats the gap between two of them as «not walked» — so the split is written
    into the file rather than left for whoever opens it to guess.

    It is a field of the POINT and not a second `segments=` argument, which was
    the other shape on offer, for two reasons: a caller cannot then hand over a
    list of points and a disagreeing list of legs, and the writer goes on taking
    ONE iterable, so it goes on streaming. Default `0` — a caller that knows
    nothing about legs (the flight export, which is one continuous flight) writes
    the one segment it always wrote, byte for byte.

    A CHANGE of value opens a new segment; the number itself is never written
    anywhere. Non-decreasing is the caller's business — `community/recorded.py`
    refuses a recording whose legs go backwards — because a serializer that
    sorted its input would be quietly correcting data it does not own.
    """

    lat: float
    lon: float
    elevation: float | None = None
    time: str = ""
    leg: int = 0


@dataclass(frozen=True, slots=True)
class Waypoint:
    """One `<wpt>`: a marked position with a name.

    `description` and `kind` are `None` when the element is not written at all,
    which is not the same as writing an empty one — a `<desc></desc>` reads on a
    map as a note somebody blanked rather than one that was never taken.
    """

    lat: float
    lon: float
    elevation: float | None = None
    time: str = ""
    name: str = ""
    description: str | None = None
    kind: str | None = None


def _open(tag: str, lat: float, lon: float) -> str:
    return f'<{tag} lat="{coord(lat)}" lon="{coord(lon)}">'


def _elevation(value: float | None) -> str:
    return "" if value is None else f"<ele>{value}</ele>"


def _time(value: str) -> str:
    return f"<time>{value}</time>" if value else ""


def write_gpx(
    *,
    title: str,
    description: str,
    track_name: str,
    track_description: str,
    points: Iterable[Point],
    waypoints: Iterable[Waypoint] = (),
    time: str = "",
) -> Iterator[str]:
    """One GPX 1.1 document, as a stream of text.

    A generator and not a string: the flight of a whole afternoon is tens of
    thousands of points, and the route in front of it streams the answer. The
    points are accumulated to `CHUNK_BYTES` before each `yield` for the reason
    written on that constant.

    `points` is ONE iterable however many segments come out of it: a point whose
    `leg` differs from the previous one closes the `<trkseg>` and opens the next.
    See `Point.leg`. A caller that never sets it writes one segment, which is
    what this function did before segments existed.
    """
    yield (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="Aerset" xmlns="http://www.topografix.com/GPX/1/1" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:schemaLocation="http://www.topografix.com/GPX/1/1 '
        'http://www.topografix.com/GPX/1/1/gpx.xsd">\n'
        f"<metadata><name>{escape(title)}</name>"
        f"<desc>{escape(description)}</desc>" + _time(time) + "</metadata>\n"
    )

    for waypoint in waypoints:
        yield (
            _open("wpt", waypoint.lat, waypoint.lon)
            + _elevation(waypoint.elevation)
            + _time(waypoint.time)
            + f"<name>{escape(waypoint.name)}</name>"
            + (
                ""
                if waypoint.description is None
                else f"<desc>{escape(waypoint.description)}</desc>"
            )
            + ("" if waypoint.kind is None else f"<type>{escape(waypoint.kind)}</type>")
            + "</wpt>\n"
        )

    yield f"<trk><name>{escape(track_name)}</name><desc>{escape(track_description)}</desc><trkseg>\n"

    buffer: list[str] = []
    size = 0
    leg: int | None = None
    for point in points:
        # The segment break is glued to the point that opens the new one rather
        # than yielded on its own: everything below counts bytes to decide when to
        # flush, and a piece emitted outside that count is a chunk of eleven
        # characters on the wire. `leg is None` is the FIRST point, whose segment
        # was already opened above — so a document of one leg is the document this
        # module wrote before legs existed, character for character.
        piece = "" if leg is None or point.leg == leg else "</trkseg><trkseg>\n"
        leg = point.leg
        piece += (
            _open("trkpt", point.lat, point.lon)
            + _elevation(point.elevation)
            + _time(point.time)
            + "</trkpt>\n"
        )
        buffer.append(piece)
        size += len(piece)
        if size >= CHUNK_BYTES:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)
    yield "</trkseg></trk>\n</gpx>\n"
