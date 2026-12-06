# SPDX-License-Identifier: AGPL-3.0-or-later
"""The four files a flight comes out in, and the one series that never does.

Issue **#248**, phase 6 of the black box. `aerset_domain.flight_export` writes
CSV, GPX, KML and GeoJSON out of the `replay.v1` blob — the `.txt` the record
arrived in does not exist any more — and this is what holds it to what it
promises.

## The four properties, and why each one is here

1. **The pilot's own positions never reach a file.** #243 kept that series on
   four conditions and «out of the export» is one of them. `routes/logbook.py`
   keeps it for the logbook CSV and `test_replay_routes.py` asserts it on the
   BYTES; here it is asserted one floor lower, on the type that wraps the decoded
   blob, because a promise every caller has to remember is not a promise.
2. **The CSV header does not move with the aircraft**, and the copy of
   `djilog._SERIES` this module carries is crossed in BOTH directions. A column
   added to the blob and not to the file would make the export quietly stop being
   the whole record — the exact failure `EXPORT_COLUMNS` exists against one file
   away.
3. **The coordinate order.** GeoJSON and KML write `lon, lat` and everything else
   in this repository writes `lat, lon`. It parses perfectly either way and draws
   the flight in the wrong hemisphere, so it is pinned on a coordinate whose two
   halves cannot be confused: 43,46 N is a latitude that is not a valid longitude
   sign-wise here, and -3,80 is unmistakably the other one.
4. **The elevation says which datum it is.** A number that reads as aeronautical
   without being one is worse than not having it (ADR-026), so the three
   geographic formats carry a sentence naming the datum, and it CHANGES with
   whether #244 crossed the flight.

`_SERIES` is reached by its private name on purpose: this file is the guard that
the copy did not drift, and a guard that read the public copy would be checking
the copy against itself.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime

import pytest

from aerset_domain import flight_export as fe
from aerset_domain.djilog import _SERIES, MAX_CELLS, decode_replay, encode_replay

LAT = 43.4623
LON = -3.8099


def a_telemetry(points: int = 6, *, series: dict | None = None) -> fe.Telemetry:
    """A real blob through the real encoder, decoded by the real decoder.

    Not a hand-built dict: these writers read what `decode_replay` produces, and a
    stand-in would let a change of format pass this file while breaking every
    export the product serves. Same argument `black_box.py::a_replay` makes.
    """
    columns = {
        "height": [float(i) for i in range(points)],
        "speed": [i / 2 for i in range(points)],
        "battery": [float(100 - i) for i in range(points)],
        "isPhoto": [1.0 if i == 2 else 0.0 for i in range(points)],
        "cellVoltage1": [4.1 for _ in range(points)],
    }
    columns.update(series or {})
    blob = encode_replay(
        t_ms=[i * 100 for i in range(points)],
        lat=[LAT + i * 1e-5 for i in range(points)],
        lon=[LON - i * 1e-5 for i in range(points)],
        series=columns,
        sample_hz=10.0,
    )
    return fe.Telemetry(decode_replay(blob))


def an_export(*, ground: float | None = 12.0, points: int = 6) -> fe.FlightExport:
    return fe.FlightExport(
        flight=fe.ExportFlight(
            id="abcdef12-1111-2222-3333-444444444444",
            flown_on=date(2026, 5, 14),
            started_at=datetime(2026, 5, 14, 10, 0, tzinfo=UTC),
            display_name="Playa de Somo",
            aircraft_name="Mini 3 Pro",
            aircraft_sn="SN-1",
            place="Somo",
            ground_elevation_m=ground,
        ),
        telemetry=a_telemetry(points),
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


def body(export: fe.FlightExport, fmt: str) -> str:
    return "".join(fe.write(export, fmt))


# ---------------------------------------------------------------------------
# 1 · The pilot's own positions
# ---------------------------------------------------------------------------


def test_the_pilot_series_cannot_even_be_handed_to_a_writer() -> None:
    """The guard is on the TYPE, so no writer has to remember it."""
    payload = decode_replay(
        encode_replay(t_ms=[0], lat=[LAT], lon=[LON], series={}, sample_hz=10.0)
    )
    payload["pilot"] = {"lat": [LAT], "lon": [LON]}
    with pytest.raises(fe.UnwritableExport):
        fe.Telemetry(payload)


def test_a_pilot_key_set_to_none_is_refused_too() -> None:
    """`routes/replay.py` writes `payload["pilot"] = None` for whoever may not see
    it, so accepting that shape would mean the guard passes on exactly the object
    it exists to reject — minus the day somebody stops setting it to `None`."""
    payload = decode_replay(
        encode_replay(t_ms=[0], lat=[LAT], lon=[LON], series={}, sample_hz=10.0)
    )
    payload["pilot"] = None
    with pytest.raises(fe.UnwritableExport):
        fe.Telemetry(payload)


@pytest.mark.parametrize("fmt", fe.FORMATS)
def test_no_file_carries_the_word_pilot(fmt: str) -> None:
    """On the BYTES and not on a list of fields, which is the discipline
    `test_replay_routes.py` already applies to the logbook CSV: a series smuggled
    into a description would pass a structural check."""
    text = body(an_export(), fmt).lower()
    assert "pilot" not in text
    assert "rcgps" not in text
    assert "appgps" not in text


# ---------------------------------------------------------------------------
# 2 · The CSV header
# ---------------------------------------------------------------------------


def test_the_csv_header_is_every_series_the_blob_can_carry() -> None:
    """Both directions. One of them alone is half a guard: missing a column means
    the export lost data, and carrying one the blob does not have means a column
    of blanks nobody can explain."""
    declared = tuple(s.name for s in _SERIES)
    assert declared == fe.SERIES_COLUMNS, (
        "`flight_export.SERIES_COLUMNS` is a copy of `djilog._SERIES` and it has "
        "drifted. Add the column here in the same order, or the export quietly "
        "stops being the whole record."
    )
    assert fe.MAX_CELLS == MAX_CELLS


def test_the_header_does_not_change_with_the_aircraft() -> None:
    """A Mini writes two cells and a Matrice six; the file carries six either way,
    empty where the pack has fewer. A header that changed shape per flight is a
    header no formula survives — `routes/logbook.py`'s argument for the tags cell."""
    two_cells = body(an_export(), fe.CSV).splitlines()[0]
    six = an_export()
    six = fe.FlightExport(
        flight=six.flight,
        telemetry=a_telemetry(
            6, series={f"cellVoltage{i}": [3.9] * 6 for i in range(1, MAX_CELLS + 1)}
        ),
        events=six.events,
        photos=six.photos,
    )
    assert two_cells.lstrip("﻿") == ",".join(fe.CSV_COLUMNS)
    assert body(six, fe.CSV).splitlines()[0] == two_cells


def test_a_column_the_record_did_not_carry_is_EMPTY_and_never_a_zero() -> None:
    """«This aircraft does not measure it» and «it measured nought» are two facts
    and a zero says the wrong one."""
    rows = body(an_export(), fe.CSV).splitlines()
    header = rows[0].lstrip("﻿").split(",")
    first = rows[1].split(",")
    assert first[header.index("altitude")] == ""
    assert first[header.index("battery")] == "100"


def test_the_flags_are_ones_and_zeros_and_not_TRUE() -> None:
    """A spreadsheet cannot sum a column of `TRUE`. The JSON wire makes the
    opposite call (`routes/replay.py::_flags_are_booleans`) and for the mirror
    reason: `1` is not `true` to a TypeScript `===`."""
    rows = body(an_export(), fe.CSV).splitlines()
    header = rows[0].lstrip("﻿").split(",")
    column = header.index("isPhoto")
    assert [row.split(",")[column] for row in rows[1:4]] == ["0", "0", "1"]


def test_the_csv_has_one_row_per_sample_and_resamples_nothing() -> None:
    """A second decimation here would make this file disagree with `track_points`
    in the logbook CSV of the same flight."""
    rows = body(an_export(points=40), fe.CSV).splitlines()
    assert len(rows) == 1 + 40


def test_the_decimal_separator_is_a_point_and_the_file_opens_in_excel() -> None:
    text = body(an_export(), fe.CSV)
    assert text.startswith("﻿"), "no BOM: Excel opens a UTF-8 file as Latin-1"
    assert "\r\n" in text, "RFC 4180's line ending"
    assert "43.4623000" in text and "43,4623000" not in text


# ---------------------------------------------------------------------------
# 3 · The coordinate order, and the geometry
# ---------------------------------------------------------------------------


def test_geojson_writes_lon_lat_and_parses() -> None:
    document = json.loads(body(an_export(), fe.GEOJSON))
    line = document["features"][0]
    assert line["geometry"]["type"] == "LineString"
    lon, lat, *rest = line["geometry"]["coordinates"][0]
    assert lat == pytest.approx(LAT), "latitude and longitude are the wrong way round"
    assert lon == pytest.approx(LON)
    assert rest == [12.0], "elevation is the ground plus the flown height"


def test_kml_writes_lon_lat_ele() -> None:
    text = body(an_export(), fe.KML)
    root = ET.fromstring(text)
    coordinates = root.find(".//{http://www.opengis.net/kml/2.2}coordinates")
    assert coordinates is not None and coordinates.text
    lon, lat, ele = coordinates.text.split()[0].split(",")
    assert float(lat) == pytest.approx(LAT)
    assert float(lon) == pytest.approx(LON)
    assert float(ele) == pytest.approx(12.0)


def test_gpx_writes_lat_and_lon_as_attributes() -> None:
    root = ET.fromstring(body(an_export(), fe.GPX))
    ns = "{http://www.topografix.com/GPX/1/1}"
    points = root.findall(f".//{ns}trkpt")
    assert len(points) == 6
    assert float(points[0].get("lat")) == pytest.approx(LAT)
    assert float(points[0].get("lon")) == pytest.approx(LON)


def test_a_fix_at_null_island_is_not_a_position() -> None:
    """(0, 0) is the samples before the GPS locked. Taken as good, a viewer draws
    an ocean crossing nobody flew."""
    export = fe.FlightExport(
        flight=an_export().flight,
        telemetry=fe.Telemetry(
            decode_replay(
                encode_replay(
                    t_ms=[0, 100, 200],
                    lat=[0.0, 0.0, LAT],
                    lon=[0.0, 0.0, LON],
                    series={"height": [0.0, 0.0, 5.0]},
                    sample_hz=10.0,
                )
            )
        ),
    )
    root = ET.fromstring(body(export, fe.GPX))
    ns = "{http://www.topografix.com/GPX/1/1}"
    assert len(root.findall(f".//{ns}trkpt")) == 1
    assert "0.0000000" not in body(export, fe.GEOJSON)


# ---------------------------------------------------------------------------
# 4 · The elevation, and which datum it is
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", (fe.GPX, fe.KML, fe.GEOJSON))
def test_a_crossed_flight_says_its_elevation_is_above_the_sea(fmt: str) -> None:
    text = body(an_export(ground=12.0), fmt)
    assert fe.ELEVATION_IS_AMSL in text
    assert fe.ELEVATION_IS_AGL not in text


@pytest.mark.parametrize("fmt", (fe.GPX, fe.KML, fe.GEOJSON))
def test_an_uncrossed_flight_SAYS_the_height_is_over_the_take_off(fmt: str) -> None:
    """The errand's own condition, and ADR-026's rule: the number is served, and
    what it is measured from is served with it."""
    text = body(an_export(ground=None), fmt)
    assert fe.ELEVATION_IS_AGL in text
    assert fe.ELEVATION_IS_AMSL not in text


def test_the_elevation_is_the_flown_height_plus_the_ground() -> None:
    root = ET.fromstring(body(an_export(ground=100.0), fe.GPX))
    ns = "{http://www.topografix.com/GPX/1/1}"
    elevations = [float(e.text) for e in root.findall(f".//{ns}trkpt/{ns}ele")]
    assert elevations[:3] == [100.0, 101.0, 102.0]


def test_kml_switches_its_altitude_mode_with_the_datum() -> None:
    """An AMSL ribbon drawn as `relativeToGround` floats a 40 m flight 700 m over
    a valley, and `clampToGround` draws a climb as a flat line on the floor."""
    assert fe.kml_altitude_mode(an_export(ground=12.0).flight) == "absolute"
    assert fe.kml_altitude_mode(an_export(ground=None).flight) == "relativeToGround"
    assert "<altitudeMode>absolute</altitudeMode>" in body(an_export(ground=12.0), fe.KML)
    assert "clampToGround" not in body(an_export(ground=None), fe.KML)


def test_a_record_with_no_height_writes_two_coordinates_and_not_a_zero() -> None:
    """An invented zero would be drawn on the ground."""
    export = fe.FlightExport(
        flight=an_export().flight,
        telemetry=fe.Telemetry(
            decode_replay(
                encode_replay(
                    t_ms=[0, 100],
                    lat=[LAT, LAT],
                    lon=[LON, LON],
                    series={"speed": [1.0, 2.0]},
                    sample_hz=10.0,
                )
            )
        ),
    )
    document = json.loads(body(export, fe.GEOJSON))
    assert len(document["features"][0]["geometry"]["coordinates"][0]) == 2
    assert "<ele>" not in body(export, fe.GPX)


# ---------------------------------------------------------------------------
# 5 · The three things the four files agree on
# ---------------------------------------------------------------------------


def test_the_time_is_real_and_absolute() -> None:
    root = ET.fromstring(body(an_export(), fe.GPX))
    ns = "{http://www.topografix.com/GPX/1/1}"
    times = [t.text for t in root.findall(f".//{ns}trkpt/{ns}time")]
    assert times[0] == "2026-05-14T10:00:00Z"
    assert times[1].startswith("2026-05-14T10:00:00.1")


def test_a_flight_with_no_start_time_omits_the_element_and_invents_nothing() -> None:
    """Every reader of GPX treats a missing `<time>` as «not recorded», and none
    of them treats 1970 as that."""
    export = fe.FlightExport(
        flight=fe.ExportFlight(
            id="abcdef12-1111-2222-3333-444444444444",
            flown_on=date(2026, 5, 14),
            started_at=None,
        ),
        telemetry=a_telemetry(),
    )
    text = body(export, fe.GPX)
    assert "<time>" not in text
    assert "1970" not in text
    assert json.loads(body(export, fe.GEOJSON))["properties"]["started_at"] is None


@pytest.mark.parametrize("fmt", (fe.GPX, fe.KML, fe.GEOJSON))
def test_every_format_carries_the_events_and_the_photos(fmt: str) -> None:
    """Four files that answer four different questions about one flight is a lie
    by omission: somebody who exports twice finds the warning missing from one."""
    text = body(an_export(), fmt)
    assert "LowBattery" in text
    assert "9a9a9a9a" in text


def test_an_event_is_placed_at_the_nearest_sample_and_never_interpolated() -> None:
    """The blob is 10 Hz, so the nearest sample is at most 100 ms — a metre at
    cruise — and an interpolated position is a coordinate no instrument measured."""
    export = an_export()
    root = ET.fromstring(body(export, fe.GPX))
    ns = "{http://www.topografix.com/GPX/1/1}"
    marker = root.find(f".//{ns}wpt")
    assert marker is not None
    # t_ms 250 falls between samples 2 (200 ms) and 3 (300 ms): the one BEFORE.
    assert float(marker.get("lat")) == pytest.approx(LAT + 2e-5)


def test_a_photo_with_its_own_fix_keeps_it() -> None:
    """The photo's coordinates are the measurement; the track's are a neighbour's."""
    export = fe.FlightExport(
        flight=an_export().flight,
        telemetry=a_telemetry(),
        photos=[
            fe.ExportPhoto(id="7b7b7b7b-0000-0000-0000-000000000000", t_ms=0, lat=40.0, lon=-3.0)
        ],
    )
    assert "40.0000000" in body(export, fe.GPX)


def test_an_event_before_the_gps_locked_survives_in_geojson_and_not_in_gpx() -> None:
    """A `<wpt>` has no shape without coordinates — `lat` and `lon` are required
    attributes — so GPX drops it rather than inventing a position or writing an
    invalid file. GeoJSON allows a null geometry, so it keeps the fact."""
    export = fe.FlightExport(
        flight=an_export().flight,
        telemetry=a_telemetry(),
        events=[fe.ExportEvent(t_ms=-50, kind="flight_mode", severity="info", code="EngineStart")],
    )
    assert "EngineStart" not in body(export, fe.GPX)
    document = json.loads(body(export, fe.GEOJSON))
    orphan = [f for f in document["features"] if f["properties"].get("code") == "EngineStart"]
    assert orphan and orphan[0]["geometry"] is None


# ---------------------------------------------------------------------------
# 6 · The shapes the outside world checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", (fe.GPX, fe.KML))
def test_the_xml_parses_and_the_accents_survive(fmt: str) -> None:
    """`Batería` in an XML that a viewer opens: an unescaped `&` or a mangled
    accent is a file that fails to open at all, which is the one failure this
    feature cannot have."""
    text = body(an_export(), fmt)
    ET.fromstring(text)
    assert "Batería" in text


def test_the_xml_escapes_what_a_person_typed() -> None:
    export = fe.FlightExport(
        flight=fe.ExportFlight(
            id="abcdef12-1111-2222-3333-444444444444",
            flown_on=date(2026, 5, 14),
            display_name="Ría & <presa>",
        ),
        telemetry=a_telemetry(),
    )
    for fmt in (fe.GPX, fe.KML):
        text = body(export, fmt)
        ET.fromstring(text)
        assert "&amp;" in text and "<presa>" not in text


def test_every_format_has_a_media_type_and_a_filename() -> None:
    export = an_export()
    for fmt in fe.FORMATS:
        assert fe.MEDIA_TYPE[fmt]
        assert fe.filename(export.flight, fmt).endswith(f".{fmt}")
    assert fe.filename(export.flight, fe.GPX).startswith("2026-05-14-vuelo-abcdef12")


def test_an_unknown_format_raises_rather_than_writing_something() -> None:
    with pytest.raises(fe.UnwritableExport):
        list(fe.write(an_export(), "shapefile"))
    with pytest.raises(fe.UnwritableExport):
        fe.filename(an_export().flight, "shapefile")


def test_the_writers_stream_rather_than_composing_the_whole_file() -> None:
    """A studio's ZIP is fifty of these at once; a writer that returned one string
    would hold every flight it has decoded."""
    for fmt in fe.FORMATS:
        pieces = list(fe.write(an_export(points=4000), fmt))
        assert len(pieces) > 1, f"{fmt} composed the whole file in memory"


# ---------------------------------------------------------------------------
# 7 · The archive
# ---------------------------------------------------------------------------


def test_the_zip_carries_two_formats_per_flight_and_says_which() -> None:
    """KML and the per-sample CSV are left out on purpose — see `ZIP_FORMATS`."""
    names = [name for name, _ in fe.zip_entries([an_export(), an_export()])]
    assert (
        names
        == [
            "vuelos/2026-05-14-vuelo-abcdef12.gpx",
            "vuelos/2026-05-14-vuelo-abcdef12.geojson",
        ]
        * 2
    )
    assert fe.CSV not in fe.ZIP_FORMATS and fe.KML not in fe.ZIP_FORMATS


def test_the_readme_says_how_many_flights_have_a_track_and_which_series_is_absent() -> None:
    """A ZIP is opened months later by somebody who did not ask for it."""
    text = fe.zip_readme(flights=50, with_telemetry=12, taken_at=datetime(2026, 9, 9, tzinfo=UTC))
    assert "12 de tus 50 vuelos" in text
    assert "piloto" in text.lower()
    assert fe.ZIP_LOGBOOK in text and fe.ZIP_TRACKS in text
