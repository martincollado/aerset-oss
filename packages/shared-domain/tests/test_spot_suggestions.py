# SPDX-License-Identifier: AGPL-3.0-or-later
"""Grouping take-off points into «places you already fly from». Issue **#249**.

The arithmetic of `aerset_domain.spot_suggestions`, and the two crosses that
keep its numbers from becoming a fourth answer to a question the product already
answers: the window is `flight_stats.DEFAULT_RANGE_DAYS` and the Location radius
is `logbook.PLACE_RADIUS_M`, both read as TEXT out of `apps/api` because
`packages/shared-domain` may not import it.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from aerset_domain.geotrack import haversine_m
from aerset_domain.spot_suggestions import (
    CLUSTER_RADIUS_M,
    KNOWN_LOCATION_RADIUS_M,
    KNOWN_SPOT_RADIUS_M,
    MIN_DAYS,
    MIN_FLIGHTS,
    WINDOW_DAYS,
    KnownPlace,
    TakeoffPoint,
    is_site_key,
    key_point,
    repeated_sites,
    site_key,
    snap_to_grid,
)

ROOT = Path(__file__).resolve().parents[3]

#: A real field, so the distances below are the distances of a real latitude.
#: La Magdalena, Santander — the point the development database already carries as
#: a saved Location.
BASE_LAT, BASE_LON = 43.469629, -3.765731


def _north(metres: float) -> float:
    """A latitude `metres` north of `BASE_LAT`. Only used to place the fixtures."""
    return BASE_LAT + metres / 111_194.9


def _point(
    *,
    day: int,
    metres_north: float = 0.0,
    height: int | None = None,
    pilot: str | None = None,
) -> TakeoffPoint:
    return TakeoffPoint(
        lat=_north(metres_north),
        lon=BASE_LON,
        flown_on=date(2026, 6, day),
        max_altitude_m=height,
        pilot_name=pilot,
    )


# ---------------------------------------------------------------------------
# 1 · The thresholds
# ---------------------------------------------------------------------------


def test_three_flights_on_two_days_is_a_place() -> None:
    sites = repeated_sites(
        [_point(day=1), _point(day=1, metres_north=20), _point(day=8, metres_north=-15)]
    )
    assert len(sites) == 1
    site = sites[0]
    assert site.flights == 3
    assert site.days == 2
    assert site.first_flown_on == date(2026, 6, 1)
    assert site.last_flown_on == date(2026, 6, 8)


def test_three_flights_on_one_afternoon_is_a_shoot_and_not_a_habit() -> None:
    """`MIN_DAYS` is the whole difference, and it is the point of the feature."""
    sites = repeated_sites(
        [_point(day=1), _point(day=1, metres_north=20), _point(day=1, metres_north=-15)]
    )
    assert sites == []


def test_two_flights_are_not_enough_however_far_apart_the_days() -> None:
    sites = repeated_sites([_point(day=1), _point(day=200 % 28 + 1, metres_north=10)])
    assert sites == []


def test_the_thresholds_are_the_ones_the_module_publishes() -> None:
    """A probe that would pass with any numbers is a probe of nothing (#196)."""
    assert (MIN_FLIGHTS, MIN_DAYS) == (3, 2)
    assert CLUSTER_RADIUS_M == 150.0
    assert KNOWN_SPOT_RADIUS_M == 2 * CLUSTER_RADIUS_M


# ---------------------------------------------------------------------------
# 2 · What «the same field» means
# ---------------------------------------------------------------------------


def test_a_field_that_spreads_two_hundred_metres_is_still_one_field() -> None:
    """The spread `logbook.PLACE_RADIUS_M` measured, held by one group.

    The radius is measured from the CENTROID, so a group is 300 m across: the
    «couple of hundred metres» a pilot's parking produces fits inside it.
    """
    sites = repeated_sites(
        [
            _point(day=1, metres_north=-100),
            _point(day=8, metres_north=0),
            _point(day=15, metres_north=100),
        ]
    )
    assert len(sites) == 1
    assert sites[0].flights == 3


def test_a_field_is_held_whichever_end_the_first_flight_was_at() -> None:
    """The regression `_Group.would_still_fit` exists for.

    Testing the distance to the centroid AS IT STANDS makes the answer depend on
    where the earliest flight happened: with the first take-off at the southern
    edge the centroid is still 50 m south when the third arrives, and the field
    splits into two under-threshold halves — i.e. into no suggestion at all, with
    nothing to say why.
    """
    for earliest in (-100.0, 0.0, 100.0):
        others = [metres for metres in (-100.0, 0.0, 100.0) if metres != earliest]
        points = [_point(day=1, metres_north=earliest)] + [
            _point(day=day, metres_north=metres)
            for day, metres in zip((8, 15), others, strict=True)
        ]
        sites = repeated_sites(points)
        assert len(sites) == 1, f"the field split when the first flight was at {earliest:.0f} m"
        assert sites[0].flights == 3


def test_a_line_of_take_offs_does_not_chain_along_a_beach() -> None:
    """Single linkage would swallow a kilometre of coast into one point in the sea."""
    points = [_point(day=index + 1, metres_north=index * 140.0) for index in range(10)]
    sites = repeated_sites(points)
    assert len(sites) >= 3
    for site in sites:
        assert haversine_m(BASE_LAT, BASE_LON, site.lat, site.lon) <= 10 * 140.0


def test_two_fields_four_hundred_metres_apart_stay_two() -> None:
    """The awkward case: near enough to be tempting, far enough to be another place."""
    near = [_point(day=d, metres_north=0) for d in (1, 8, 15)]
    far = [_point(day=d, metres_north=400) for d in (2, 9, 16)]
    sites = repeated_sites(near + far)
    assert len(sites) == 2
    assert haversine_m(sites[0].lat, sites[0].lon, sites[1].lat, sites[1].lon) > 300


def test_the_grouping_does_not_depend_on_the_order_the_rows_arrived_in() -> None:
    """Leader clustering is order-sensitive, so the module sorts before it runs."""
    points = [_point(day=d, metres_north=m) for d, m in ((1, 0), (8, 120), (15, 240), (2, 60))]
    forwards = repeated_sites(points)
    backwards = repeated_sites(list(reversed(points)))
    assert [(s.lat, s.lon, s.flights) for s in forwards] == [
        (s.lat, s.lon, s.flights) for s in backwards
    ]


def test_a_flight_with_no_fix_is_not_a_position() -> None:
    """(0, 0) is the samples before the GPS locked, not the Gulf of Guinea."""
    ghost = TakeoffPoint(lat=0.0, lon=0.0, flown_on=date(2026, 6, 3))
    sites = repeated_sites([_point(day=1), _point(day=8, metres_north=20), ghost])
    assert sites == []


def test_three_flights_with_no_fix_are_not_a_place_in_the_atlantic() -> None:
    ghosts = [TakeoffPoint(lat=0.0, lon=0.0, flown_on=date(2026, 6, d)) for d in (1, 8, 15)]
    assert repeated_sites(ghosts) == []


# ---------------------------------------------------------------------------
# 3 · What is already on a map is not a suggestion
# ---------------------------------------------------------------------------


def test_a_spot_that_already_exists_removes_the_suggestion() -> None:
    points = [_point(day=d) for d in (1, 8, 15)]
    assert len(repeated_sites(points)) == 1
    covered = KnownPlace(lat=_north(200), lon=BASE_LON, radius_m=KNOWN_SPOT_RADIUS_M)
    assert repeated_sites(points, known=[covered]) == []


def test_a_spot_far_enough_away_leaves_the_suggestion_standing() -> None:
    points = [_point(day=d) for d in (1, 8, 15)]
    far = KnownPlace(lat=_north(700), lon=BASE_LON, radius_m=KNOWN_SPOT_RADIUS_M)
    assert len(repeated_sites(points, known=[far])) == 1


def test_a_saved_location_is_compared_at_its_own_radius() -> None:
    """400 m: inside a Location's 500 and outside a spot's 300, so the kind decides."""
    points = [_point(day=d) for d in (1, 8, 15)]
    at_400 = _north(400)
    as_spot = KnownPlace(lat=at_400, lon=BASE_LON, radius_m=KNOWN_SPOT_RADIUS_M)
    as_location = KnownPlace(lat=at_400, lon=BASE_LON, radius_m=KNOWN_LOCATION_RADIUS_M)
    assert len(repeated_sites(points, known=[as_spot])) == 1
    assert repeated_sites(points, known=[as_location]) == []


def test_the_known_filter_runs_after_the_thresholds() -> None:
    """Otherwise the leftovers of a covered field form a second, smaller group.

    Six take-offs of one field, a spot in the middle of it: the answer is nothing.
    If the points near the spot were dropped FIRST, the three furthest ones would
    cluster on their own and be offered as a new place a couple of hundred metres
    from a spot that already exists.
    """
    points = [
        _point(day=d, metres_north=m)
        for d, m in ((1, -120), (8, -100), (15, -80), (2, 80), (9, 100), (16, 120))
    ]
    covered = KnownPlace(lat=BASE_LAT, lon=BASE_LON, radius_m=KNOWN_SPOT_RADIUS_M)
    assert repeated_sites(points, known=[covered]) == []


# ---------------------------------------------------------------------------
# 4 · What the group carries
# ---------------------------------------------------------------------------


def test_the_group_carries_the_highest_flown_there_and_never_invents_one() -> None:
    with_heights = repeated_sites(
        [
            _point(day=1, height=40),
            _point(day=8, height=118),
            _point(day=15, height=None),
        ]
    )
    assert with_heights[0].max_altitude_m == 118
    without = repeated_sites([_point(day=d) for d in (1, 8, 15)])
    assert without[0].max_altitude_m is None


def test_the_top_pilot_is_whoever_signed_most_of_them() -> None:
    sites = repeated_sites(
        [
            _point(day=1, pilot="Ana Pérez"),
            _point(day=8, pilot="Ana Pérez"),
            _point(day=15, pilot="Luis Ruiz"),
        ]
    )
    assert sites[0].top_pilot_name == "Ana Pérez"


def test_an_unsigned_group_names_nobody() -> None:
    sites = repeated_sites([_point(day=d) for d in (1, 8, 15)])
    assert sites[0].top_pilot_name is None


def test_a_tie_is_broken_by_the_name_and_not_by_the_row_order() -> None:
    rows = [
        _point(day=1, pilot="Luis Ruiz"),
        _point(day=8, pilot="Ana Pérez"),
        _point(day=15, pilot="Luis Ruiz"),
        _point(day=22, pilot="Ana Pérez"),
    ]
    assert repeated_sites(rows)[0].top_pilot_name == "Ana Pérez"
    assert repeated_sites(list(reversed(rows)))[0].top_pilot_name == "Ana Pérez"


def test_the_most_flown_place_comes_first() -> None:
    quiet = [_point(day=d, metres_north=0) for d in (1, 8, 15)]
    busy = [_point(day=d, metres_north=800) for d in (1, 2, 8, 9, 15)]
    sites = repeated_sites(quiet + busy)
    assert [s.flights for s in sites] == [5, 3]


# ---------------------------------------------------------------------------
# 5 · The key, which is what makes the weekly notice idempotent
# ---------------------------------------------------------------------------


def test_the_key_reads_back_as_the_point_it_names() -> None:
    key = site_key(BASE_LAT, BASE_LON)
    read = key_point(key)
    assert read is not None
    assert haversine_m(BASE_LAT, BASE_LON, read[0], read[1]) < 50


def test_a_centroid_that_drifts_a_few_metres_keeps_its_key() -> None:
    """The property the weekly sweep depends on: one more flight is not a new field."""
    assert site_key(BASE_LAT, BASE_LON) == site_key(_north(5), BASE_LON)


def test_two_fields_three_hundred_metres_apart_get_different_keys() -> None:
    assert site_key(BASE_LAT, BASE_LON) != site_key(_north(300), BASE_LON)


def test_the_grid_cell_is_roughly_square_on_the_ground() -> None:
    """Without dividing the longitude step by the cosine it is 37 m wide at 43°."""
    lat, lon = snap_to_grid(BASE_LAT, BASE_LON)
    next_lat, _ = snap_to_grid(lat + 60 / 111_194.9, lon)
    _, next_lon = snap_to_grid(lat, lon + 60 / 111_194.9)
    tall = haversine_m(lat, lon, next_lat, lon)
    wide = haversine_m(lat, lon, lat, next_lon)
    assert abs(tall - wide) < 10, f"cell is {tall:.0f} m tall and {wide:.0f} m wide"


@pytest.mark.parametrize(
    "text",
    ["", "currency:abc:2026-06", "spot_suggestion:no:no", "spot_suggestion:43.4", "43.4:-3.7"],
)
def test_a_key_that_is_not_ours_answers_none_and_never_raises(text: str) -> None:
    assert key_point(text) is None
    assert not is_site_key(text)


def test_a_key_out_of_the_world_is_not_a_key() -> None:
    assert key_point("spot_suggestion:943.00000:-3.70000") is None


# ---------------------------------------------------------------------------
# 6 · The two numbers that are NOT ours, crossed with where they come from
# ---------------------------------------------------------------------------


def _constant(relative: str, name: str) -> int:
    source = (ROOT / relative).read_text(encoding="utf-8")
    found = re.search(rf"^{name}\s*=\s*(\d+)", source, re.M)
    assert found, f"{name} is not a module constant of {relative} any more"
    return int(found.group(1))


def test_the_window_is_the_panels_own_default_range() -> None:
    """Two windows for «how much have I flown lately» is two panels (#249)."""
    assert (
        _constant("apps/api/src/aerset_api/routes/flight_stats.py", "DEFAULT_RANGE_DAYS")
        == WINDOW_DAYS
    )


def test_the_location_radius_is_the_one_the_logbook_already_uses() -> None:
    """`nearest_location` already answers «is this the same place as that Location»."""
    assert (
        _constant("apps/api/src/aerset_api/routes/logbook.py", "PLACE_RADIUS_M")
        == KNOWN_LOCATION_RADIUS_M
    )
