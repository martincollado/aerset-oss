# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is taken out of a flight CSV, and what is done with a crooked one (#133).

The two files in `muestras_vuelo/` are real files on disk, not strings inside the
test, and for a reason this repository has already paid for: a CSV carries a BOM,
carries `\\r\\n` and carries the unit written in the header, and none of that
survives writing it by hand inside an `assert`. The crooked cases ARE built here,
and they are built **from the good sample**, so that a crooked case is a good
sample with exactly one thing wrong.
"""

import math
import pathlib

import pytest

from aerset_domain.flightlog import (
    AIRDATA,
    LITCHI,
    MAX_ALTITUDE_M,
    MAX_BYTES,
    MAX_ROWS,
    FlightLogSummary,
    InvalidFlightLog,
    parse_flight_log,
)

MUESTRAS = pathlib.Path(__file__).parent / "muestras_vuelo"


def muestra(name: str) -> bytes:
    return (MUESTRAS / name).read_bytes()


def litchi() -> FlightLogSummary:
    return parse_flight_log(muestra("litchi_vuelo.csv"))


def airdata() -> FlightLogSummary:
    return parse_flight_log(muestra("airdata_vuelo.csv"))


def with_the_line(name: str, index: int, new_one: str) -> bytes:
    """The sample with one line changed. `index` 0 is the header."""
    lines = muestra(name).decode("utf-8").split("\r\n")
    lines[index] = new_one
    return "\r\n".join(lines).encode("utf-8")


# ---------------------------------------------------------------------------
# What does get taken out
# ---------------------------------------------------------------------------


def test_litchi_gives_date_time_duration_altitude_distance_and_track() -> None:
    r = litchi()
    assert r.source == LITCHI
    # `datetime(local)` wins over `datetime(utc)`, so the time is the one on the
    # pilot's clock (18:42) and not Greenwich's (16:42).
    assert r.started_at is not None
    assert (r.started_at.year, r.started_at.month, r.started_at.day) == (2026, 5, 14)
    assert r.started_at.hour == 18 and r.started_at.minute == 42
    assert r.times_are_utc is False
    # 24 samples every 15 s are 345 s -> 6 min when rounded.
    assert r.duration_s == 345
    assert r.duration_min == 6
    assert r.max_altitude_m == 118
    assert r.max_distance_m is not None and 250 <= r.max_distance_m <= 350
    assert r.polyline
    assert r.unread == ()


def test_airdata_is_recognised_and_warns_that_times_are_utc() -> None:
    r = airdata()
    assert r.source == AIRDATA
    assert r.started_at is not None and r.started_at.hour == 10
    # The file only brings `datetime(utc)`. Keeping quiet about it would mean
    # showing a wrong time without saying so; see trap 3 of the module.
    assert r.times_are_utc is True
    assert r.duration_s == 228
    assert r.max_altitude_m == 118
    assert r.travelled_m is not None and r.travelled_m > r.max_distance_m


def test_feet_are_not_read_as_metres() -> None:
    """The trap that multiplies the altitude by 3,28.

    It is checked by comparing the SAME flight written in feet and in metres: if
    the unit were ignored, one of the two would come out with the altitude of an
    airliner.
    """
    original = muestra("litchi_vuelo.csv").decode("utf-8")
    lines = original.split("\r\n")
    header = lines[0].replace("(feet)", "(m)").replace("(mph)", "(km/h)")
    convertidas = [header]
    for line in lines[1:]:
        if not line:
            continue
        cells = line.split(",")
        for i in (2, 3, 5, 6, 7, 9):  # the columns in feet
            cells[i] = f"{float(cells[i]) * 0.3048:.4f}"
        for i in (4, 8):  # the columns in mph
            cells[i] = f"{float(cells[i]) * 1.609344:.4f}"
        convertidas.append(",".join(cells))
    metrico = parse_flight_log("\r\n".join(convertidas).encode("utf-8"))

    imperial = litchi()
    assert metrico.max_altitude_m == imperial.max_altitude_m
    assert metrico.max_speed_kmh == imperial.max_speed_kmh


def test_samples_with_no_gps_lock_do_not_drag_the_track_to_null_island() -> None:
    """The module's first trap, and the most noticeable one: (0, 0) is Ghana.

    The Litchi sample brings two rows at zero, the way both exporters write them.
    If they counted, the maximum distance would come out in thousands of kilometres
    instead of in hundreds of metres.
    """
    r = litchi()
    assert r.sample_count == 24
    assert r.track_points == 22
    assert r.max_distance_m is not None and r.max_distance_m < 1_000


def test_the_stored_track_is_tiny_next_to_the_file() -> None:
    """The number the issue asked for: what is stored and what is summarised."""
    r = litchi()
    assert r.polyline is not None
    assert len(r.polyline) < 1024
    assert len(r.polyline) < len(muestra("litchi_vuelo.csv")) // 10


def test_a_long_track_does_not_blow_up_the_simplifier() -> None:
    """RDP is recursive and its depth is decided by the SHAPE, not by the size.

    This path is the worst case: every point deviates a little more than the
    previous one, so RDP always splits at the second-to-last one and goes down as
    far as there are points. Without decimating first this is a `RecursionError`,
    which in a route is a 500.
    """
    rows = ["latitude,longitude,altitude(m),time(millisecond),datetime(utc)"]
    for i in range(12_000):
        lat = 43.46 + i * 1e-6
        lon = -3.81 + math.copysign((i % 2) * i * 1e-9, 1)
        rows.append(f"{lat:.7f},{lon:.9f},50,{i * 100},2026-05-14 10:00:00")
    r = parse_flight_log("\n".join(rows).encode("utf-8"))
    assert r.track_points == 12_000
    assert r.polyline is not None


def test_a_csv_with_semicolons_is_read_too() -> None:
    """Excel in Spanish writes `;`. Refusing it would be refusing for nothing."""
    text = muestra("airdata_vuelo.csv").decode("utf-8").replace(",", ";")
    assert parse_flight_log(text.encode("utf-8")).source == AIRDATA


def test_the_bom_does_not_hide_the_first_column() -> None:
    conbom = b"\xef\xbb\xbf" + muestra("litchi_vuelo.csv")
    assert parse_flight_log(conbom).source == LITCHI


# ---------------------------------------------------------------------------
# The crooked ones: all of this is a 422 with a message, never a 500
# ---------------------------------------------------------------------------


def test_litchis_waypoint_mission_is_recognised_and_said_so() -> None:
    """It is also a Litchi `.csv` and it also starts with latitude,longitude."""
    with pytest.raises(InvalidFlightLog, match="misión de waypoints"):
        parse_flight_log(muestra("litchi_mision.csv"))


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b"", "vacío"),
        (b"   \n  ", "vacío"),
        # A JPEG, a ZIP or DJI's own `.txt`, which is binary.
        (b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 200, "binarios"),
        (b"nombre,apellido\nAna,Ruiz\n", "No reconocemos"),
        # Good header, not one sample underneath.
        (b"latitude,longitude,altitude(m),time(millisecond)\n", "suficientes"),
    ],
)
def test_what_is_not_a_flight_log(payload: bytes, expected: str) -> None:
    with pytest.raises(InvalidFlightLog, match=expected):
        parse_flight_log(payload)


def test_an_out_of_range_coordinate_says_which_line() -> None:
    torcido = with_the_line(
        "litchi_vuelo.csv",
        4,
        "943.462300,-3.809900,387.1,387.1,25.0,100.0,387.1,387.1,25.0,100.0,"
        "45000,2026-05-14 16:42:50,2026-05-14 18:42:50,14,5,15.8",
    )
    # Index 4 of the file is the fourth data row, i.e. line 5.
    with pytest.raises(InvalidFlightLog, match=r"línea 5.*fuera de rango"):
        parse_flight_log(torcido)


def test_an_ambiguous_date_is_not_guessed() -> None:
    """`03/04/2026` can be 3 April or 4 March. Choosing is inventing."""
    text = muestra("airdata_vuelo.csv").decode("utf-8").replace("2026-03-09 ", "03/04/2026 ")
    with pytest.raises(InvalidFlightLog, match="puede ser día/mes o mes/día"):
        parse_flight_log(text.encode("utf-8"))


def test_a_date_with_slashes_but_no_doubt_IS_read() -> None:
    """With a component above 12 there is no ambiguity to resolve."""
    text = muestra("airdata_vuelo.csv").decode("utf-8").replace("2026-03-09 ", "24/03/2026 ")
    r = parse_flight_log(text.encode("utf-8"))
    assert r.started_at is not None
    assert (r.started_at.day, r.started_at.month) == (24, 3)


def test_a_big_file_is_refused_before_looking_at_it() -> None:
    with pytest.raises(InvalidFlightLog, match="supera 20 MB"):
        parse_flight_log(b"latitude,longitude\n" + b"x" * (MAX_BYTES + 1))


def test_too_many_samples_is_more_than_one_flight() -> None:
    header = "latitude,longitude,altitude(m),time(millisecond),datetime(utc)\n"
    row = "43.46,-3.81,50,0,2026-05-14 10:00:00\n"
    with pytest.raises(InvalidFlightLog, match=r"más de 200\.000 muestras"):
        parse_flight_log((header + row * (MAX_ROWS + 2)).encode("utf-8"))


def test_a_twelve_hour_log_carries_several_flights_inside() -> None:
    rows = ["latitude,longitude,altitude(m),time(millisecond),datetime(utc)"]
    for i in range(10):
        rows.append(f"43.46,-3.81,50,{i * 5_000_000},2026-05-14 10:00:00")
    with pytest.raises(InvalidFlightLog, match="contiene más de un vuelo"):
        parse_flight_log("\n".join(rows).encode("utf-8"))


def test_an_impossible_altitude_is_refused_instead_of_entering_the_logbook() -> None:
    rows = ["latitude,longitude,altitude(m),time(millisecond),datetime(utc)"]
    for i in range(4):
        rows.append(f"43.46,-3.81,{MAX_ALTITUDE_M + 500},{i * 1000},2026-05-14 10:00:00")
    with pytest.raises(InvalidFlightLog, match="no puede ser"):
        parse_flight_log("\n".join(rows).encode("utf-8"))


# ---------------------------------------------------------------------------
# The gaps: what is missing is said, not filled in
# ---------------------------------------------------------------------------


def test_with_no_altitude_column_the_rest_still_serves() -> None:
    """«Columns that are not there» cannot be a reason to throw the file away: the
    date and the duration are half the work that is done by hand."""
    original = muestra("litchi_vuelo.csv").decode("utf-8").split("\r\n")
    outside = []
    for n, line in enumerate(original):
        if not line:
            continue
        cells = line.split(",")
        # Out go column 2 (`altitude(feet)`) and column 6 (`max_altitude(feet)`).
        outside.append(",".join(c for i, c in enumerate(cells) if i not in (2, 6)))
        assert n >= 0
    r = parse_flight_log("\r\n".join(outside).encode("utf-8"))
    assert r.max_altitude_m is None
    assert "la altura máxima" in r.unread
    assert r.duration_min == 6
    assert r.max_distance_m is not None


def test_an_unknown_unit_leaves_a_gap_but_does_not_invent_a_number() -> None:
    """An `altitude(cubits)` is not read as metres. It is said that it was not read."""
    torcido = with_the_line(
        "litchi_vuelo.csv",
        0,
        muestra("litchi_vuelo.csv")
        .decode("utf-8")
        .split("\r\n")[0]
        .replace("altitude(feet)", "altitude(cubits)", 1),
    )
    r = parse_flight_log(torcido)
    # `max_altitude(feet)` is still there and is NOT used: the altitude comes from
    # the sample column, not from the maximum the file declares.
    assert r.max_altitude_m is None
    assert "la altura máxima" in r.unread
    assert r.duration_min == 6


def test_an_unknown_speed_unit_is_named_as_unread_too() -> None:
    """The speed is one of the five figures, so it gets to say it was not read.

    Review #166, M1: with a `speed(furlongs)` header the speed came out null and
    `unread` did not mention it, while the altitude beside it did. The block on
    screen —«El fichero no traía …»— was right about four fields and silent about
    the fifth, which reads as a flight that never went fast.
    """
    torcido = with_the_line(
        "litchi_vuelo.csv",
        0,
        muestra("litchi_vuelo.csv")
        .decode("utf-8")
        .split("\r\n")[0]
        .replace("speed(mph)", "speed(furlongs)", 1),
    )
    r = parse_flight_log(torcido)
    assert r.max_speed_kmh is None
    assert "la velocidad máxima" in r.unread
    # And nothing else was lost along the way.
    assert r.max_altitude_m is not None
    assert "la altura máxima" not in r.unread


def test_with_no_coordinates_there_is_no_track_but_there_is_still_a_flight() -> None:
    rows = ["altitude(m),time(millisecond),datetime(local)"]
    for i in range(6):
        rows.append(f"{40 + i},{i * 60000},2026-05-14 18:42:0{i}")
    # With no latitude/longitude it is not recognisable as either of the two
    # formats: the file stops being a flight log and it is said that way.
    with pytest.raises(InvalidFlightLog, match="No reconocemos"):
        parse_flight_log("\n".join(rows).encode("utf-8"))
