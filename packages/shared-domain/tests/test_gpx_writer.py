# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one GPX writer, and the bytes the flight export used to produce.

Wave **69**. The phone now records the approach to a spot and the SERVER composes
the GPX (`aerset_api.community.recorded`), which meant either a second `<trkpt>`
loop or moving the one that already existed. It moved: `flight_export._write_gpx`
became a caller of `aerset_domain.gpx.write_gpx`.

## Half of this file is a refactor probe, and it is the more important half

A refactor whose only evidence is that the other tests still pass is a refactor
that changed something nobody asserted. `test_flight_export.py` reads the GPX
through `ElementTree` — deliberately, because what it is about is the CONTENT —
so it would go on passing through a changed attribute order, a lost newline, a
`<desc>` that became self-closing, or an escaping that started using `&#39;`.
Every one of those is a different file for anybody who diffs two exports of one
flight, or checksums them.

So the export of a fixed flight is pinned here as TEXT, character for character,
built from the same fixture `test_flight_export.py` uses. It was captured from
the shipping code BEFORE the writer moved and pasted in unchanged; the refactor
then had to reproduce it, and it did. If this file goes red the question is not
«update the literal», it is «which byte moved and who is reading it».

The other half is the writer's own contract, which nothing tested while it was
private to one module: what an absent `<desc>` looks like, what a missing time
does, and that the points are streamed rather than accumulated — plus, since the
recorder learnt about pauses, how a walk's LEGS become one `<trkseg>` each
without the file that has no legs changing by a character.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from aerset_domain import flight_export as fe
from aerset_domain import gpx
from aerset_domain.djilog import decode_replay, encode_replay

LAT = 43.4623
LON = -3.8099


def a_telemetry(points: int = 6) -> fe.Telemetry:
    """`test_flight_export.py::a_telemetry`, and it has to stay its twin.

    Through the real encoder and the real decoder for that file's reason: these
    writers read what `decode_replay` produces, and a hand-built dict would let a
    change of format pass here while breaking every export the product serves.
    """
    blob = encode_replay(
        t_ms=[i * 100 for i in range(points)],
        lat=[LAT + i * 1e-5 for i in range(points)],
        lon=[LON - i * 1e-5 for i in range(points)],
        series={
            "height": [float(i) for i in range(points)],
            "speed": [i / 2 for i in range(points)],
            "battery": [float(100 - i) for i in range(points)],
            "isPhoto": [1.0 if i == 2 else 0.0 for i in range(points)],
            "cellVoltage1": [4.1 for _ in range(points)],
        },
        sample_hz=10.0,
    )
    return fe.Telemetry(decode_replay(blob))


def an_export() -> fe.FlightExport:
    return fe.FlightExport(
        flight=fe.ExportFlight(
            id="abcdef12-1111-2222-3333-444444444444",
            flown_on=date(2026, 5, 14),
            started_at=datetime(2026, 5, 14, 10, 0, tzinfo=UTC),
            display_name="Playa de Somo",
            aircraft_name="Mini 3 Pro",
            aircraft_sn="SN-1",
            place="Somo",
            ground_elevation_m=12.0,
        ),
        telemetry=a_telemetry(),
        events=[
            fe.ExportEvent(
                t_ms=250,
                kind="warning",
                severity="serious",
                code="LowBattery",
                message="Batería baja",
            )
        ],
        photos=[fe.ExportPhoto(id="9a9a9a9a-0000-0000-0000-000000000000", t_ms=200)],
    )


#: Captured from the shipping writer on 2026-09-10, BEFORE it moved into
#: `aerset_domain.gpx`. Not regenerated afterwards: a baseline compared against
#: itself passes whatever it says, which is the argument `SPANISH_BASELINE`
#: already makes one directory over.
FROZEN = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<gpx version="1.1" creator="Aerset" xmlns="http://www.topografix.com/GPX/1/1"'
    ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
    ' xsi:schemaLocation="http://www.topografix.com/GPX/1/1'
    ' http://www.topografix.com/GPX/1/1/gpx.xsd">\n'
    "<metadata><name>Playa de Somo</name><desc>Flight 2026-05-14 · Mini 3 Pro · Somo"
    " · 6 points. Elevation is metres above mean sea level: the height flown above"
    " the take-off point plus the terrain elevation under it.</desc>"
    "<time>2026-05-14T10:00:00Z</time></metadata>\n"
    '<wpt lat="43.4623200" lon="-3.8099200"><ele>14.0</ele>'
    "<time>2026-05-14T10:00:00.250000Z</time><name>LowBattery</name>"
    "<desc>[serious] Batería baja</desc><type>warning</type></wpt>\n"
    '<wpt lat="43.4623200" lon="-3.8099200"><ele>14.0</ele>'
    "<time>2026-05-14T10:00:00.200000Z</time><name>photo 9a9a9a9a</name>"
    "<type>photo</type></wpt>\n"
    "<trk><name>Playa de Somo</name><desc>Elevation is metres above mean sea level:"
    " the height flown above the take-off point plus the terrain elevation under"
    " it.</desc><trkseg>\n"
    '<trkpt lat="43.4623000" lon="-3.8099000"><ele>12.0</ele>'
    "<time>2026-05-14T10:00:00Z</time></trkpt>\n"
    '<trkpt lat="43.4623100" lon="-3.8099100"><ele>13.0</ele>'
    "<time>2026-05-14T10:00:00.100000Z</time></trkpt>\n"
    '<trkpt lat="43.4623200" lon="-3.8099200"><ele>14.0</ele>'
    "<time>2026-05-14T10:00:00.200000Z</time></trkpt>\n"
    '<trkpt lat="43.4623300" lon="-3.8099300"><ele>15.0</ele>'
    "<time>2026-05-14T10:00:00.300000Z</time></trkpt>\n"
    '<trkpt lat="43.4623400" lon="-3.8099400"><ele>16.0</ele>'
    "<time>2026-05-14T10:00:00.400000Z</time></trkpt>\n"
    '<trkpt lat="43.4623500" lon="-3.8099500"><ele>17.0</ele>'
    "<time>2026-05-14T10:00:00.500000Z</time></trkpt>\n"
    "</trkseg></trk>\n"
    "</gpx>\n"
)


# ---------------------------------------------------------------------------
# 1 · The flight export did not move a byte
# ---------------------------------------------------------------------------


def test_the_flight_export_gpx_is_the_one_that_was_there() -> None:
    assert "".join(fe.write(an_export(), fe.GPX)) == FROZEN


def test_the_probe_would_notice_a_moved_byte() -> None:
    """A comparison against something built the same way passes anything (#196).

    Built by hand rather than by editing the module, so it can always run: what
    is checked is that the assertion above is a comparison against a LITERAL and
    would therefore fall for a single changed character.
    """
    assert FROZEN.replace("<ele>12.0</ele>", "<ele>12</ele>") != FROZEN


# ---------------------------------------------------------------------------
# 2 · The writer's own contract, which nothing could see while it was private
# ---------------------------------------------------------------------------


def a_document(**overrides: object) -> str:
    fields: dict = {
        "title": "Subida al mirador",
        "description": "Approach track",
        "track_name": "Subida al mirador",
        "track_description": "Approach track",
        "points": [gpx.Point(lat=43.0, lon=-3.0), gpx.Point(lat=43.001, lon=-3.0)],
    }
    fields.update(overrides)
    return "".join(gpx.write_gpx(**fields))


def test_an_absent_time_omits_the_element_and_invents_no_epoch() -> None:
    """Every reader treats a missing `<time>` as «not recorded», and none of them
    treats 1970 as that."""
    assert "<time>" not in a_document()


def test_a_point_with_no_elevation_is_written_with_two_coordinates() -> None:
    """An invented zero would be drawn on the ground."""
    assert "<ele>" not in a_document()


def test_a_waypoint_with_no_description_writes_no_empty_desc() -> None:
    """`<desc></desc>` reads on a map as a note somebody blanked."""
    body = a_document(waypoints=[gpx.Waypoint(lat=43.0, lon=-3.0, name="Coche")])
    assert "<wpt" in body
    assert "<desc></desc>" not in body
    # And no `<type>` either: `None` means the element is not written at all,
    # which is not the same fact as an empty one.
    assert "<type>" not in body


def test_the_waypoints_come_before_the_track() -> None:
    """GPX's schema orders them `metadata`, `wpt*`, `rte*`, `trk*`, and a file in
    another order is refused by the strict readers and half-read by the rest."""
    body = a_document(waypoints=[gpx.Waypoint(lat=43.0, lon=-3.0, name="Coche")])
    assert body.index("<wpt") < body.index("<trk>")


def test_what_a_person_typed_is_escaped() -> None:
    body = a_document(title="Ruta <de> Ana & Pepe", track_name="Ruta <de> Ana & Pepe")
    assert "<name>Ruta &lt;de&gt; Ana &amp; Pepe</name>" in body
    assert "<de>" not in body


def test_the_points_are_STREAMED_and_not_accumulated() -> None:
    """A generator and not a string: the route in front of it streams the answer,
    and a flight of a whole afternoon is tens of thousands of points."""
    many = [gpx.Point(lat=43.0 + i * 1e-6, lon=-3.0) for i in range(2000)]
    chunks = list(
        gpx.write_gpx(
            title="t",
            description="d",
            track_name="t",
            track_description="d",
            points=many,
        )
    )
    assert len(chunks) > 3, chunks
    assert max(len(c) for c in chunks) < gpx.CHUNK_BYTES * 2


def test_an_instant_is_written_in_zulu_and_never_in_local_time() -> None:
    moment = datetime(2026, 5, 14, 12, 0, tzinfo=UTC)
    assert gpx.instant(moment) == "2026-05-14T12:00:00Z"
    assert "+00:00" not in gpx.instant(moment)


# ---------------------------------------------------------------------------
# 3 · The legs of a walk, which is why this writer learnt a second segment
# ---------------------------------------------------------------------------
#
# `Point.leg` arrived with the phone recorder: a pause is a stretch nobody
# walked, and a track that draws it as a straight line prints the drive to the
# trailhead as part of the approach. Everything below is about the ONE decision —
# a change of value opens a segment — and about the file that has no legs at all
# still being byte for byte the file it was, which the frozen export above pins
# from the other side.


def a_walk(legs: list[int]) -> str:
    return a_document(
        points=[gpx.Point(lat=43.0 + i * 1e-4, lon=-3.0, leg=leg) for i, leg in enumerate(legs)]
    )


def test_a_document_with_no_legs_carries_exactly_one_segment() -> None:
    """The default, and the whole reason the flight export did not move a byte."""
    body = a_document()
    assert body.count("<trkseg>") == 1
    assert body.count("</trkseg>") == 1


def test_each_leg_is_its_own_trkseg() -> None:
    body = a_walk([0, 0, 1, 1, 2])
    assert body.count("<trkseg>") == 3
    assert body.count("</trkseg>") == 3
    # And the track is still ONE `<trk>`: a pause does not make a second track,
    # it makes a gap in this one.
    assert body.count("<trk>") == 1


def test_every_point_is_written_however_the_legs_fall() -> None:
    """A leg of ONE point is a segment with one `<trkpt>` in it and not a point
    that was dropped: the accuracy drop can empty a leg down to one fix, and a
    stretch whose fixes were unusable is not a stretch nobody walked."""
    body = a_walk([0, 1, 1, 2])
    assert body.count("<trkpt") == 4
    assert body.count("<trkseg>") == 3


def test_the_segments_are_closed_and_opened_in_order() -> None:
    """A `</trkseg>` that arrived before its `<trkseg>` would be a file the strict
    readers refuse, and the loose ones half-read."""
    body = a_walk([0, 1])
    depth = 0
    for token in body.replace("</trkseg>", " </trkseg> ").replace("<trkseg>", " <trkseg> ").split():
        if token == "<trkseg>":
            depth += 1
        elif token == "</trkseg>":
            depth -= 1
        assert 0 <= depth <= 1, body
    assert depth == 0, body


def test_the_writer_does_not_sort_the_legs_it_is_given() -> None:
    """A serializer that corrected its input would be deciding something it does
    not own. The refusal for a walk whose legs go backwards is
    `recorded_track.legs_out_of_order`, one layer up, where the sentence and the
    key are."""
    body = a_walk([1, 0])
    assert body.count("<trkseg>") == 2


def test_the_legs_do_not_stop_the_points_being_STREAMED() -> None:
    """The segment break is glued to the point that opens the leg, so a walk of a
    thousand pauses is not a thousand extra chunks on the wire."""
    many = [gpx.Point(lat=43.0 + i * 1e-6, lon=-3.0, leg=i // 100) for i in range(2000)]
    chunks = list(
        gpx.write_gpx(
            title="t",
            description="d",
            track_name="t",
            track_description="d",
            points=many,
        )
    )
    assert len(chunks) > 3, chunks
    assert max(len(c) for c in chunks) < gpx.CHUNK_BYTES * 2
