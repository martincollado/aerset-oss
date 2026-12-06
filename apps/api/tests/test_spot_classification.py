# SPDX-License-Identifier: AGPL-3.0-or-later
"""The height a spot is judged at, pinned.

The first version of the classifier passed `applies_at_height=None` for every
zone, reasoning that a spot has no planned flight. Measured against real ENAIRE
data over Puerto de Liencres, that reported:

    TMA SANTANDER   floor 305 m AGL   → counted
    CTR SANTANDER   floor  60 m AGL   → counted

The CTR is right; the TMA is not. A legal open-category flight tops out at 120 m
AGL and cannot enter a volume whose floor is 305 m. TMAs cover most of populated
Spain, so counting them turned every pin red — a map where everything is
restricted tells nobody anything, and it would have shipped looking deliberate.

These tests pin the two halves of the fix: high floors are ruled out, low ones
are not, and an unresolvable floor still counts.
"""

import pytest

from aerset_api.community.classification import OPEN_CATEGORY_CEILING_M
from aerset_api.routes.geo import _zone_applies
from aerset_domain.spots import Difficulty, classify


def test_open_category_ceiling_is_the_legal_one():
    """120 m AGL, Regulation (EU) 2019/947. If this ever changes it is a
    regulatory change, not a tuning knob."""
    assert OPEN_CATEGORY_CEILING_M == 120


def test_tma_floor_is_out_of_reach():
    """TMA SANTANDER, the zone that caused the whole map to go red."""
    assert _zone_applies(305.0, "AGL", OPEN_CATEGORY_CEILING_M, 30.0) is False


def test_ctr_floor_is_in_reach():
    """CTR SANTANDER over the same point: 60 m AGL, and a drone at 120 m is in it."""
    assert _zone_applies(60.0, "AGL", OPEN_CATEGORY_CEILING_M, 30.0) is not False


def test_ground_floor_always_applies():
    assert _zone_applies(0.0, "AGL", OPEN_CATEGORY_CEILING_M, 30.0) is not False


def test_amsl_floor_without_terrain_stays_undecidable():
    """No terrain figure means the comparison cannot be made. Undecidable must
    not resolve to "clear" — `classify` counts None, and that is the point."""
    assert _zone_applies(600.0, "AMSL", OPEN_CATEGORY_CEILING_M, None) is None


@pytest.mark.parametrize(
    "applies,expected",
    [
        (False, Difficulty.LIBRE),  # ruled out on height: nothing left to report
        (None, Difficulty.RESTRINGIDO),  # undecidable counts
        (True, Difficulty.RESTRINGIDO),
    ],
)
def test_verdict_follows_the_height_judgement(applies, expected):
    verdict = classify(
        airspace_available=True,
        zones=[{"name": "TMA SANTANDER", "kind": "TMA", "applies_at_height": applies}],
        protected_available=True,
        protected_areas=[],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
    )
    assert verdict.difficulty is expected
