# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/public/regulation/requirements?height_m=…`: the zones are judged at the flight.

2026-09-18, the owner watching the Mogro conversation: «sigue sin preguntar la
altura del vuelo y es algo importante porque si es menos de 60 m en algunas
condiciones no se pide coordinación». Until today this route judged every zone at
the open-category ceiling and handed ALL overlapping zones to `derive_conditions`,
so a CTR whose floor is 60 m AGL demanded coordination for a flight at 30 m. With
`height_m` each zone is judged again and only the ones not ruled out reach the
engine's boxes. Without it nothing moves: the restrictive default stays.
"""

from __future__ import annotations

from aerset_api.routes.public_regulation import (
    MAX_JUDGED_HEIGHT_M,
    _judged_at,
    _zone_overlaps,
    _zones_that_apply,
    flight_requirements,
)
from aerset_domain.location_areas import derive_conditions

CTR_60 = {
    "name": "CTR SANTANDER",
    "identifier": "LEXJ_CT",
    "kind": "REQ_AUTHORIZATION",
    "reasons": "AIR_TRAFFIC",
    "message": "CTR",
    "lower": 60.0,
    "lower_reference": "AGL",
    "upper": 305.0,
    "upper_reference": "AGL",
    "applies_at_height": True,
}
AERODROME_0 = {**CTR_60, "name": "ZGUAS LEXJ", "identifier": "LEXJ0", "lower": 0.0, "upper": 900.0}
AMSL_60 = {**CTR_60, "identifier": "LEXJ AT", "lower": 60.0, "lower_reference": "AMSL"}


def test_without_a_height_nothing_is_re_judged() -> None:
    zones = [CTR_60, AERODROME_0]
    assert _judged_at(zones, None) is zones
    assert _judged_at(None, 30) is None


def test_below_the_floor_the_ctr_is_ruled_out_and_no_longer_ticks_in_ctr() -> None:
    judged = _judged_at([CTR_60], 30)
    assert judged[0]["applies_at_height"] is False
    assert _zones_that_apply(judged) == []
    assert derive_conditions(_zone_overlaps(_zones_that_apply(judged)), []).in_ctr is False


def test_above_the_floor_it_still_ticks_and_AT_it_it_does_not() -> None:
    """Was `test_at_or_above_the_floor…` with 60 in the list (`>=`). RD 517/2024 art.
    42.2.a exempts a VLOS operation «a una altura máxima de 60 metros», so a CTR
    published from 60 m AGL does not reach a shoot planned AT 60 (2026-10-19)."""
    for height in (61, 80, 120):
        judged = _judged_at([CTR_60], height)
        assert judged[0]["applies_at_height"] is True, height
        assert derive_conditions(_zone_overlaps(_zones_that_apply(judged)), []).in_ctr is True
    at_the_floor = _judged_at([CTR_60], 60)
    assert at_the_floor is not None
    assert at_the_floor[0]["applies_at_height"] is False
    assert derive_conditions(_zone_overlaps(_zones_that_apply(at_the_floor)), []).in_ctr is False


def test_a_zone_from_the_ground_ticks_at_any_height() -> None:
    judged = _judged_at([AERODROME_0], 5)
    assert judged[0]["applies_at_height"] is True


def test_an_amsl_floor_with_no_terrain_stays_undecidable_and_counts() -> None:
    """The restrictive side: this route consults no terrain, so «60 m AMSL» is
    not a height anybody can be below or above of. `None` applies."""
    judged = _judged_at([AMSL_60], 30)
    assert judged[0]["applies_at_height"] is None
    assert _zones_that_apply(judged) == judged


def test_the_route_publishes_the_parameter_and_its_bound() -> None:
    import inspect

    parameter = inspect.signature(flight_requirements).parameters["height_m"]
    assert parameter.default.default is None
    assert MAX_JUDGED_HEIGHT_M == 500
