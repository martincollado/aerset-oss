# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three honest gaps of `flight_stats.py`, now columns (58b's ask, 0109).

`travelled_m`, `max_speed_kmh` and the take-off point were all MEASURED at import
time and thrown away: the first two live in the proposal, which
`app_confirm_flight_import` nulls, and the third was recomputed by decompressing
the replay blob on every read. Migration 0109 stores them and
`routes/logbook.py::_aplica_log` fills them — one function for both halves of the
importer, so the CSV and the DJI record cannot drift.

This file is a unit test on that function and touches no database on purpose: what
can go wrong here is arithmetic and a (0, 0) taken as good, and both are visible
without one. The frontier around these columns is `flights`', which
`test_tenant_isolation.py` already walks.
"""

from __future__ import annotations

from aerset_api.routes.logbook import FlightLogRef, _aplica_log
from aerset_domain.geotrack import encode_polyline
from aerset_domain.persistence.models import Flight

#: Comillas, four points. Real enough that a sign error would show.
TRACK = [(43.3856, -4.2939), (43.3857, -4.2938), (43.3858, -4.2937), (43.3859, -4.2936)]


def _apply(**kwargs) -> Flight:
    flight = Flight()
    _aplica_log(flight, FlightLogRef(source="LITCHI", **kwargs))
    return flight


def test_the_four_columns_are_written_from_the_reference():
    flight = _apply(polyline=encode_polyline(TRACK), points=4, travelled_m=1234, max_speed_kmh=57)
    assert flight.travelled_m == 1234
    assert flight.max_speed_kmh == 57
    # The take-off point is the FIRST vertex, at the polyline's own precision
    # (1e-5 degrees, about a metre). Compared with a tolerance rather than for
    # equality, because pretending the encoding is lossless is the mistake the
    # column's own comment warns about.
    assert abs(flight.home_lat - 43.3856) < 1e-4
    assert abs(flight.home_lon - (-4.2939)) < 1e-4


def test_a_fix_at_zero_zero_is_not_a_position():
    """The samples before the GPS locked. Taken as good they put the take-off
    point in the Gulf of Guinea — the failure `flightlog.py`, `djilog` and
    `routes/replay.py` all skip, written once more here because this is a fourth
    place that reads the same track."""
    flight = _apply(polyline=encode_polyline([(0.0, 0.0), (0.0, 0.0), *TRACK]), points=6)
    assert abs(flight.home_lat - 43.3856) < 1e-4
    assert abs(flight.home_lon - (-4.2939)) < 1e-4


def test_a_track_with_no_fix_at_all_leaves_the_home_point_empty():
    """`NULL` is the honest answer and not (0, 0): a hand-typed flight has no
    track either, and the two have to look the same to whatever reads them."""
    flight = _apply(polyline=encode_polyline([(0.0, 0.0), (0.0, 0.0)]), points=2)
    assert flight.home_lat is None and flight.home_lon is None


def test_a_flight_with_no_track_gets_nothing_and_does_not_fail():
    """A CSV that brought no coordinates, and a row somebody typed."""
    flight = _apply(polyline=None, points=None)
    assert (flight.home_lat, flight.home_lon) == (None, None)
    assert (flight.travelled_m, flight.max_speed_kmh) == (None, None)


def test_the_odometer_and_the_distance_to_the_pilot_are_two_different_columns():
    """Named apart on purpose: `max_distance_m` is how far the aircraft got from
    the take-off point and `travelled_m` is the ground covered. A single column
    would have made a there-and-back flight look like a straight-line one."""
    flight = _apply(polyline=encode_polyline(TRACK), points=4, travelled_m=900, max_distance_m=120)
    assert flight.travelled_m == 900
    assert flight.max_distance_m == 120
