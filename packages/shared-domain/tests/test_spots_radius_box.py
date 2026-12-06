# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rectangle around a `near=` circle (issue #302) may be too wide, never too narrow.

`radius_box` exists for the planner: it is the leakproof predicate that lets
`ix_spots_lat_lon` (migration 0144) serve the `near=` path under RLS, with
`ST_DWithin` kept AFTER it for the exact answer. So the only failure that matters
is a rectangle that leaves part of the circle out — spots dropped in silence.
This file checks that on a sphere; `apps/api/tests/test_spots_index_under_rls.py`
checks it against PostGIS's own geodesic on the WGS84 spheroid.
"""

from __future__ import annotations

import math

import pytest

from aerset_domain.spots import MAX_RADIO_KM, radius_box

EARTH_KM = 6371.0088


def _destination(lat: float, lon: float, km: float, bearing: float) -> tuple[float, float]:
    """Great-circle destination on a sphere (the textbook formula)."""
    d = km / EARTH_KM
    phi, lam, theta = math.radians(lat), math.radians(lon), math.radians(bearing)
    phi2 = math.asin(math.sin(phi) * math.cos(d) + math.cos(phi) * math.sin(d) * math.cos(theta))
    lam2 = lam + math.atan2(
        math.sin(theta) * math.sin(d) * math.cos(phi),
        math.cos(d) - math.sin(phi) * math.sin(phi2),
    )
    return math.degrees(phi2), math.degrees(lam2)


@pytest.mark.parametrize("lat", [-70.0, -35.5, 0.0, 28.1, 36.0, 40.4, 43.46, 60.0, 75.0])
@pytest.mark.parametrize("km", [0.5, 10.0, 50.0, float(MAX_RADIO_KM)])
def test_every_point_of_the_circle_is_inside_the_rectangle(lat: float, km: float) -> None:
    lon = -3.7
    box = radius_box(lat, lon, km)
    assert box is not None
    for step in range(360):
        p_lat, p_lon = _destination(lat, lon, km, step)
        assert box.south <= p_lat <= box.north, (lat, km, step)
        assert box.west <= p_lon <= box.east, (lat, km, step)


def test_the_rectangle_is_not_absurdly_wide() -> None:
    """Too wide costs index entries: 150 km at Madrid is ~1,4° x ~1,8°."""
    box = radius_box(40.4168, -3.7038, 150)
    assert box is not None
    assert box.north - box.south < 2 * 150 / 110.574 * 1.05
    assert box.east - box.west < 2 * 150 / (111.32 * math.cos(math.radians(41.8))) * 1.05


@pytest.mark.parametrize(
    ("lat", "lon", "km"),
    [
        (88.5, 0.0, 150),  # reaches the pole
        (-88.5, 0.0, 150),
        (0.0, 179.5, 150),  # crosses the antimeridian
        (0.0, -179.9, 50),
    ],
)
def test_where_no_rectangle_can_contain_the_circle_there_is_none(lat, lon, km) -> None:
    """The caller then asks with `ST_DWithin` alone: exact and slower, never short."""
    assert radius_box(lat, lon, km) is None
