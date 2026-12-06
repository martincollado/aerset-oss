# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot in 3D (#292): the vertical limits, the geometry and the buildings.

Pure arithmetic, so no network and no database. The cases are the shapes servAIS
really publishes — measured over its 1.678 zones on 2026-09-23 — plus the ones it
does not publish today and the module refuses to guess (a flight level, an
ellipsoidal height, a missing unit).
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from aerset_domain import regime, scene3d
from aerset_domain.scene3d import NotDrawn, Reference, vertical_limit, volume

TILE = Path(__file__).parent / "fixtures" / "openfreemap" / "14_7968_6160.pbf"


# --- Vertical limits -------------------------------------------------------------


def test_feet_are_converted_and_the_published_text_is_kept() -> None:
    """The 119 RVF zones: 0 to 3.000 ft AGL, which the product used to print as metres."""
    upper = vertical_limit(3000.0, "AGL", "FT")
    assert upper.metres == pytest.approx(914.4)
    assert upper.reference is Reference.AGL
    assert upper.text == "3000 FT AGL"


def test_metres_pass_through_with_their_own_reference() -> None:
    lower = vertical_limit(60.0, "AGL", "M")
    upper = vertical_limit(1372.0, "AMSL", "M")
    assert (lower.metres, lower.reference) == (60.0, Reference.AGL)
    assert (upper.metres, upper.reference) == (1372.0, Reference.AMSL)


@pytest.mark.parametrize(
    ("value", "reference", "uom", "expected"),
    [
        (65.0, "AMSL", "FL", Reference.FLIGHT_LEVEL),  # a flight level by its unit
        (6500.0, "STD", "FT", Reference.FLIGHT_LEVEL),  # a pressure altitude by reference
        (100.0, "WGS84", "M", Reference.UNKNOWN),  # ellipsoidal: no geoid here
        (100.0, "", "M", Reference.UNKNOWN),
    ],
)
def test_what_cannot_be_placed_on_the_terrain_is_named(value, reference, uom, expected) -> None:
    assert vertical_limit(value, reference, uom).reference is expected


def test_a_flight_level_is_never_turned_into_metres() -> None:
    """It is a pressure altitude over 1013,25 hPa: metres need the day's pressure."""
    assert vertical_limit(65.0, "AMSL", "FL").metres is None
    assert vertical_limit(6500.0, "STD", "FT").metres is None


def test_an_unknown_unit_gives_no_metres() -> None:
    assert vertical_limit(100.0, "AGL", "NM").metres is None
    assert vertical_limit(100.0, "AGL", None).metres is None


def test_metres_of_is_what_the_airspace_route_now_serves() -> None:
    assert scene3d.metres_of(3000.0, "FT") == pytest.approx(914.4)
    assert scene3d.metres_of(900.0, "M") == 900.0
    assert scene3d.metres_of(None, "FT") is None
    # A missing unit keeps the number: what the route did before and what the
    # public map's `_limit_of` assumes.
    assert scene3d.metres_of(120.0, None) == 120.0


def test_metres_of_keeps_the_centimetre_because_a_floor_is_compared_with_greater_than() -> None:
    """200 ft = 60,96 m. At one decimal it was 61.0, which a flight at 61 m does not
    exceed: the zone would have been ruled out with the flight inside it."""
    assert scene3d.metres_of(200.0, "FT") == 60.96
    assert scene3d.metres_of(1000.0, "FT") == pytest.approx(304.8)


# --- Volumes -----------------------------------------------------------------------


def _band(lo, lo_ref, hi, hi_ref, uom="M"):
    return vertical_limit(lo, lo_ref, uom), vertical_limit(hi, hi_ref, uom)


def test_an_AGL_band_is_drawn_as_published() -> None:
    v = volume(*_band(60, "AGL", 305, "AGL"), terrain_m=None)
    assert v.drawn and (v.base_m, v.top_m) == (60.0, 305.0)
    assert not v.approximate and not v.capped and v.reason is None


def test_an_AMSL_limit_is_converted_with_the_terrain_and_flagged_approximate() -> None:
    """The ATZ of Cuatro Vientos: 60 m AGL to 1.372 m AMSL, over 690 m of terrain."""
    v = volume(*_band(60, "AGL", 1372, "AMSL"), terrain_m=690.0)
    assert v.drawn and v.approximate
    assert (v.base_m, v.top_m) == (60.0, 600.0)  # 682 over the terrain, capped
    assert v.capped


def test_an_AMSL_limit_without_terrain_is_not_drawn_rather_than_guessed() -> None:
    v = volume(*_band(0, "AGL", 1372, "AMSL"), terrain_m=None)
    assert not v.drawn and v.reason is NotDrawn.NEEDS_TERRAIN and v.approximate


def test_a_flight_level_band_is_listed_not_drawn() -> None:
    lower = vertical_limit(0, "AGL", "M")
    upper = vertical_limit(95, "STD", "FL")
    assert volume(lower, upper, 500.0).reason is NotDrawn.FLIGHT_LEVEL


def test_the_cap_is_visual_and_said() -> None:
    v = volume(*_band(0, "AGL", 3000, "AGL", uom="FT"), terrain_m=None)
    assert v.drawn and v.top_m == scene3d.DISPLAY_CEILING_M and v.capped


def test_a_band_that_starts_above_the_cap_is_not_drawn() -> None:
    """ENAIRE publishes 7.010-7.315 m AMSL over Barcelona: nothing of it is near a drone."""
    v = volume(*_band(7010, "AMSL", 7315, "AMSL"), terrain_m=10.0)
    assert not v.drawn and v.reason is NotDrawn.ABOVE_DISPLAY


def test_a_band_under_the_terrain_is_not_drawn() -> None:
    v = volume(*_band(0, "AMSL", 300, "AMSL"), terrain_m=640.0)
    assert not v.drawn and v.reason is NotDrawn.BELOW_TERRAIN


def test_an_AMSL_floor_below_the_terrain_starts_at_the_ground() -> None:
    v = volume(*_band(0, "AMSL", 4938, "AMSL"), terrain_m=650.0)
    assert v.drawn and v.base_m == 0.0


def test_missing_limits_are_not_drawn() -> None:
    v = volume(vertical_limit(None, "AGL", "M"), vertical_limit(120, "AGL", "M"), None)
    assert v.reason is NotDrawn.NO_LIMITS


# --- The 120 m and its article -------------------------------------------------------


def test_the_ceiling_number_is_the_one_the_article_says() -> None:
    """The drawing's number and the served quote cannot drift apart."""
    assert f"{scene3d.OPEN_CATEGORY_CEILING_M} m" in regime.ART_4_1_E.text
    assert "artículo 4, apartado 1, letra e)" in regime.ART_4_1_E.reference


# --- Geometry ----------------------------------------------------------------------

BOX = (0.0, 0.0, 1.0, 1.0)


def test_a_ring_inside_the_box_comes_out_whole_and_closed() -> None:
    ring = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8], [0.2, 0.2]]
    assert scene3d.clip_ring(ring, BOX) == ring


def test_a_ring_is_cut_at_the_edge_of_the_box() -> None:
    ring = [[-1.0, 0.25], [0.5, 0.25], [0.5, 0.75], [-1.0, 0.75], [-1.0, 0.25]]
    clipped = scene3d.clip_ring(ring, BOX)
    assert clipped is not None
    assert min(p[0] for p in clipped) == 0.0
    assert clipped[0] == clipped[-1]
    assert abs(scene3d.ring_area(clipped)) == pytest.approx(0.25)


def test_clipping_keeps_the_orientation_so_holes_stay_holes() -> None:
    """MapLibre splits rings into polygons and holes by their winding."""
    cw = [[-1.0, -1.0], [-1.0, 2.0], [2.0, 2.0], [2.0, -1.0], [-1.0, -1.0]]
    ccw = list(reversed(cw))
    assert scene3d.ring_area(cw) < 0 < scene3d.ring_area(ccw)
    clipped_cw = scene3d.clip_ring(cw, BOX)
    clipped_ccw = scene3d.clip_ring(ccw, BOX)
    assert clipped_cw is not None and clipped_ccw is not None
    assert scene3d.ring_area(clipped_cw) < 0 < scene3d.ring_area(clipped_ccw)


def test_a_ring_outside_the_box_vanishes() -> None:
    ring = [[2.0, 2.0], [3.0, 2.0], [3.0, 3.0], [2.0, 2.0]]
    assert scene3d.clip_ring(ring, BOX) is None
    assert scene3d.clip_rings([ring], BOX) == []


def test_the_anchor_is_the_centroid_of_the_largest_ring() -> None:
    big = [[0.0, 0.0], [4.0, 0.0], [4.0, 2.0], [0.0, 2.0], [0.0, 0.0]]
    small = [[10.0, 10.0], [11.0, 10.0], [11.0, 11.0], [10.0, 10.0]]
    assert scene3d.anchor([small, big]) == pytest.approx((2.0, 1.0))


def test_contains_is_even_odd_so_a_hole_is_outside() -> None:
    outer = [[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [0.0, 4.0], [0.0, 0.0]]
    hole = [[1.0, 1.0], [1.0, 3.0], [3.0, 3.0], [3.0, 1.0], [1.0, 1.0]]
    assert scene3d.contains([outer, hole], 0.5, 0.5)
    assert not scene3d.contains([outer, hole], 2.0, 2.0)


def test_the_scene_box_is_three_kilometres_a_side() -> None:
    lat, lon = 43.4623, -3.8099
    west, south, east, north = scene3d.scene_box(lat, lon)
    height_m = math.radians(north - south) * 6_371_008.8
    width_m = math.radians(east - west) * 6_371_008.8 * math.cos(math.radians(lat))
    assert height_m == pytest.approx(3_000, rel=1e-6)
    assert width_m == pytest.approx(3_000, rel=1e-6)


def test_the_distance_to_a_polygon_is_zero_inside_and_metric_outside() -> None:
    lat, lon = 40.0, -4.0
    # A 0,001° square whose west edge is 0,001° east of the point: ~85 m at 40° N.
    d_lon = 0.001
    ring = [
        [lon + d_lon, lat - 0.0005],
        [lon + 2 * d_lon, lat - 0.0005],
        [lon + 2 * d_lon, lat + 0.0005],
        [lon + d_lon, lat + 0.0005],
        [lon + d_lon, lat - 0.0005],
    ]
    expected = math.radians(d_lon) * 6_371_008.8 * math.cos(math.radians(lat))
    assert scene3d.distance_m([ring], lat, lon) == pytest.approx(expected, rel=1e-3)
    assert scene3d.distance_m([ring], lat, lon + 1.5 * d_lon) == 0.0


# --- Buildings ------------------------------------------------------------------------


def _square(lon: float, lat: float, side: float = 0.0002) -> list[list[float]]:
    return [
        [lon, lat],
        [lon + side, lat],
        [lon + side, lat + side],
        [lon, lat + side],
        [lon, lat],
    ]


def test_the_tallest_come_first_and_the_radius_is_respected() -> None:
    lat, lon = 40.0, -4.0
    near_low = scene3d.Building(1, 10.0, 0.0, [_square(lon + 0.0005, lat)])
    near_high = scene3d.Building(2, 40.0, 0.0, [_square(lon, lat + 0.001)])
    far_high = scene3d.Building(3, 90.0, 0.0, [_square(lon + 0.01, lat)])  # ~850 m
    underground = scene3d.Building(4, -3.0, 0.0, [_square(lon, lat)])
    s = scene3d.summarize_buildings([near_low, near_high, far_high, underground], lat, lon)
    assert s.total == 2
    assert [b.height_m for b in s.tallest] == [40.0, 10.0]
    assert s.nearest_m == pytest.approx(min(b.distance_m for b in s.tallest))
    # North of the point, so the bearing is ~0°; east, ~90°.
    assert s.tallest[0].bearing_deg == pytest.approx(0.0, abs=1.0)
    assert s.tallest[1].bearing_deg == pytest.approx(90.0, abs=1.0)


def test_a_building_split_across_two_tiles_counts_once_at_its_nearest_point() -> None:
    lat, lon = 40.0, -4.0
    part_far = scene3d.Building(7, 20.0, 0.0, [_square(lon + 0.002, lat)])
    part_near = scene3d.Building(7, 20.0, 0.0, [_square(lon + 0.0005, lat)])
    s = scene3d.summarize_buildings([part_far, part_near], lat, lon)
    assert s.total == 1
    assert s.tallest[0].distance_m == pytest.approx(
        scene3d.distance_m(part_near.rings, lat, lon), abs=0.1
    )


def test_standing_inside_a_building_is_distance_zero_and_no_bearing() -> None:
    lat, lon = 40.0, -4.0
    around = scene3d.Building(9, 12.0, 0.0, [_square(lon - 0.0001, lat - 0.0001)])
    [b] = scene3d.summarize_buildings([around], lat, lon).tallest
    assert b.distance_m == 0.0 and b.bearing_deg is None


def test_the_recorded_tile_gives_one_merged_block_measured_to_its_nearest_shed() -> None:
    """Three sheds merged by OpenMapTiles into one feature a kilometre and a half
    apart: the summary names ONE building and its nearest part, not the middle of
    the block."""
    from aerset_domain.vector_tile import decode_layer, to_lon_lat

    layer = decode_layer(TILE.read_bytes(), "building")
    assert layer is not None
    feature = layer.features[0]
    rings = [
        [list(to_lon_lat(p, x=7968, y=6160, zoom=14, extent=layer.extent)) for p in part]
        for part in feature.parts
    ]
    building = scene3d.Building(feature.id, 5.0, 0.0, rings)
    lat, lon = 40.7056, -4.9013  # next to the third shed
    s = scene3d.summarize_buildings([building], lat, lon)
    assert s.total == 1
    assert s.tallest[0].distance_m < 30


# --- A recorded flight's square (#303) -------------------------------------------


def test_the_flight_extent_skips_the_samples_before_the_gps_locked() -> None:
    home = (43.128, -3.160)
    # 0.001° of latitude is ~111 m north; the (0, 0) and the None are not positions.
    lats = [0.0, None, home[0], home[0] + 0.001, home[0] + 0.0005]
    lons = [0.0, -3.0, home[1], home[1], home[1]]
    assert scene3d.track_extent_m(*home, lats, lons) == pytest.approx(111.2, abs=0.5)


def test_the_flight_extent_of_a_hover_is_zero() -> None:
    home = (40.0, -4.0)
    assert scene3d.track_extent_m(*home, [home[0]] * 5, [home[1]] * 5) == 0.0


def test_the_flight_square_has_a_floor_a_margin_and_a_ceiling() -> None:
    # A hover still gets the floor.
    assert scene3d.flight_half_side_m(0.0) == (scene3d.FLIGHT_SCENE_MIN_HALF_SIDE_M, False)
    # A 900 m track gets itself plus the margin.
    half, capped = scene3d.flight_half_side_m(900.0)
    assert half == 900.0 + scene3d.FLIGHT_SCENE_MARGIN_M and not capped
    # Beyond the ceiling: capped, and said.
    half, capped = scene3d.flight_half_side_m(9_000.0)
    assert half == scene3d.FLIGHT_SCENE_MAX_HALF_SIDE_M and capped
    # Exactly at the ceiling is not capped.
    edge = scene3d.FLIGHT_SCENE_MAX_HALF_SIDE_M - scene3d.FLIGHT_SCENE_MARGIN_M
    assert scene3d.flight_half_side_m(float(edge)) == (
        float(scene3d.FLIGHT_SCENE_MAX_HALF_SIDE_M),
        False,
    )


def test_the_zero_point_is_not_located_but_a_real_one_is() -> None:
    assert not scene3d.located(0.0, 0.0)
    assert not scene3d.located(None, -3.0)
    assert scene3d.located(43.1, -3.1)
    # The equator and the prime meridian are real places on their own.
    assert scene3d.located(0.0, -3.1)
