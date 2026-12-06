# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arithmetic of a zone of operation, with no database and no network (#260).

`apps/api/tests/test_location_areas.py` proves the routes, PostGIS and the
frontier. This file proves the half that has to be right before any of that is
worth running, and the four things it pins are the four that fail SILENTLY:

**1. A circle walked on the flat is an ELLIPSE.** Dividing metres by 111.320
gives an east-west radius off by `1/cos(lat)` — 38 % at 43,5° N — and nothing
about the result looks wrong on a map. The assertion is on the measured
distance from the centre to every vertex, in both axes.

**2. A bow tie is not refused by PostGIS.** It is stored, and then `ST_Area`
answers the difference of its two lobes. No exception anywhere; the area of
operation simply stops being the shape on the screen.

**3. The vocabulary is enumerable and its words exist.** Every `AreaReason` is
crossed against the interface's catalogue in BOTH directions, so a key with no
sentence behind it — which renders as nothing — cannot ship.

**4. The transcriptions agree.** Migration 0115 writes the two vocabularies by
hand on purpose (a migration does not import from the domain, because the domain
moves and the migration has to keep applying the same way to a database that
already ran it). This is what keeps the two copies honest, the discipline of
0093 with the nineteen regions and of 0107 with the payload contract.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
from math import asin, cos, radians, sin, sqrt

import pytest

from aerset_domain.flight_context import LimitBasis
from aerset_domain.location_areas import (
    AERODROME_MARKERS,
    ASSESSMENT_CONTRACT,
    CAVEATS,
    CIRCLE_SEGMENTS,
    CTR_MARKERS,
    EDGE_COVERAGE,
    MAX_RADIUS_M,
    MIN_RADIUS_M,
    AreaKind,
    AreaReason,
    ConditionsSource,
    ProtectedOverlap,
    ZoneOverlap,
    circle_ring,
    close_ring,
    coverage_band,
    derive_conditions,
    self_intersects,
    validate_radius,
    validate_ring,
    worst_case,
)

ROOT = pathlib.Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0115_a_location_is_an_area_of_operation.py"
#: The interface's own catalogue, both languages. The words live there and never
#: in the domain: what travels is the key (#226).
CATALOGUES = (
    ROOT / "apps/web/src/lib/i18n/es.ts",
    ROOT / "apps/web/src/lib/i18n/en.ts",
)


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000.0 * asin(sqrt(a))


# ---------------------------------------------------------------------------
# 1 · The circle
# ---------------------------------------------------------------------------


def test_a_circle_is_a_circle_in_BOTH_axes():
    """The flat approximation is 38 % too wide at this latitude, and looks fine.

    Measured over the whole ring rather than at four points: an ellipse whose
    axes were checked would still be an ellipse in between.
    """
    lat, lon, radius = 43.4623, -3.8099, 300.0
    ring = circle_ring(lat, lon, radius)
    distances = [_metres(lat, lon, v[1], v[0]) for v in ring]
    assert min(distances) == pytest.approx(radius, rel=0.001)
    assert max(distances) == pytest.approx(radius, rel=0.001)


def test_the_ring_is_LON_first_and_CLOSED():
    """The swap that once returned zero rows from MITECO with no error at all."""
    ring = circle_ring(43.4623, -3.8099, 300)
    assert len(ring) == CIRCLE_SEGMENTS + 1
    assert ring[0] == ring[-1]
    # Longitude first: the negative one is the longitude here, not the latitude.
    assert all(v[0] < 0 < v[1] for v in ring)


def test_the_circle_holds_at_the_equator_and_far_north():
    """`1/cos(lat)` is 1 at the equator, so a flat walk passes there and only there."""
    for lat in (0.0, 43.5, 65.0):
        ring = circle_ring(lat, 12.0, 1_000.0)
        far = max(_metres(lat, 12.0, v[1], v[0]) for v in ring)
        assert far == pytest.approx(1_000.0, rel=0.002), lat


def test_the_polygon_of_a_circle_loses_a_MEASURED_fraction_of_it():
    """`(n/2)·sin(2π/n)/π` — 0,16 % at 64 sides, which is why 64 and not 32.

    Pinned so that changing `CIRCLE_SEGMENTS` has to come with its own
    measurement instead of quietly moving every coverage fraction in the product.
    """
    from math import pi

    kept = (CIRCLE_SEGMENTS / 2) * sin(2 * pi / CIRCLE_SEGMENTS) / pi
    assert 1 - kept == pytest.approx(0.0016, abs=0.0002)


def test_a_radius_is_checked_at_BOTH_ends():
    assert validate_radius(300) is None
    assert validate_radius(MIN_RADIUS_M) is None
    assert validate_radius(MAX_RADIUS_M) is None
    assert validate_radius(MIN_RADIUS_M - 1) is AreaReason.RADIUS_OUT_OF_RANGE
    assert validate_radius(MAX_RADIUS_M + 1) is AreaReason.RADIUS_OUT_OF_RANGE
    assert validate_radius(None) is AreaReason.RADIUS_OUT_OF_RANGE
    assert validate_radius(0) is AreaReason.RADIUS_OUT_OF_RANGE


# ---------------------------------------------------------------------------
# 2 · The outline
# ---------------------------------------------------------------------------


def test_closing_a_ring_is_a_fact_about_the_FORMAT():
    """An editor hands over what somebody clicked, which is an open path."""
    open_path = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
    closed = close_ring(open_path)
    assert closed[-1] == closed[0]
    assert len(closed) == 4
    # Idempotent: closing a closed ring adds nothing.
    assert close_ring(closed) == closed
    # And it does not mutate what it was given.
    assert len(open_path) == 3


def test_a_bow_tie_is_caught_and_a_square_is_not():
    assert self_intersects([[0, 0], [1, 1], [1, 0], [0, 1]]) is True
    assert self_intersects([[0, 0], [1, 0], [1, 1], [0, 1]]) is False
    # Clockwise is the same square and is not an intersection either.
    assert self_intersects([[0, 0], [0, 1], [1, 1], [1, 0]]) is False


def test_a_concave_outline_is_LEGITIMATE():
    """An L-shaped field is an ordinary zone of operation, not a mistake."""
    ell = [[0, 0], [2, 0], [2, 1], [1, 1], [1, 2], [0, 2]]
    assert self_intersects(ell) is False
    assert validate_ring(ell) is None


def test_a_ring_with_fewer_than_three_DISTINCT_vertices_is_not_a_surface():
    assert validate_ring([[0, 0], [1, 1]]) is AreaReason.RING_TOO_SHORT
    # Three vertices, two of them the same point: a line with a repeat.
    assert validate_ring([[0, 0], [1, 1], [1, 1]]) is AreaReason.RING_TOO_SHORT
    # And a closed triangle IS one, even though it carries four vertices.
    assert validate_ring([[0, 0], [1, 0], [0, 1], [0, 0]]) is None


# ---------------------------------------------------------------------------
# 3 · The worst case, and the three boxes
# ---------------------------------------------------------------------------


def _zone(name: str, upper: float | None = None, reference: str | None = "AGL", **kwargs):
    return ZoneOverlap(
        name=name,
        identifier=kwargs.get("identifier"),
        kind=kwargs.get("kind"),
        reasons=kwargs.get("reasons"),
        message=None,
        authority=None,
        lower_limit=None,
        upper_limit=None,
        upper_m=upper,
        upper_reference=reference,
        updated_at=kwargs.get("updated_at"),
        coverage=kwargs.get("coverage", 0.5),
        lower_m=kwargs.get("lower_m"),
        lower_reference=kwargs.get("lower_reference"),
    )


def test_the_worst_case_is_flight_contexts_arithmetic_and_not_a_second_one():
    """Only an AGL ceiling is comparable, and one ABOVE the general limit is not
    a permission. Two pickers would be two places able to disagree."""
    verdict = worst_case(
        [
            _zone("TMA SANTANDER", 4420.0, "AMSL"),
            _zone("SANTANDER/Seve Ballesteros", 900.0, "AGL"),
            _zone("CTR SANTANDER", 60.0, "AGL"),
        ]
    )
    assert verdict.limit.metres == 60.0
    assert verdict.limit.basis is LimitBasis.ZONE
    assert verdict.limit.zone == "CTR SANTANDER"
    assert verdict.zones == 3


def test_with_no_zone_the_limit_is_the_CATALOGUE_and_says_so():
    verdict = worst_case([])
    assert verdict.limit.basis is LimitBasis.CATALOGUE
    assert verdict.limit.metres == 120.0
    assert verdict.zones == 0
    assert verdict.most_covering is None


def test_the_most_covering_zone_is_the_WORST_and_not_the_last():
    verdict = worst_case([_zone("Un borde", coverage=0.01), _zone("Casi entera", coverage=0.9)])
    assert verdict.most_covering == "Casi entera"
    assert verdict.worst_coverage == 0.9


def test_ANY_area_ticks_the_box_for_the_whole_location():
    """An operation one third of which sits inside a CTR is inside a CTR.

    Averaging the coverage or demanding a majority would be inventing a threshold
    nobody published.
    """
    derived = derive_conditions([_zone("CTR SANTANDER", coverage=0.3)], [])
    assert derived.in_ctr is True
    assert derived.near_aerodrome is False
    assert derived.in_protected_area is False


def test_the_box_carries_the_floor_of_the_zone_that_ticked_it():
    """Ucieda, 2026-09-28: only TMA SANTANDER (from 305 m AGL) is over the point.
    The box ticked with NO floor, the engine failed closed, and a 60 m flight was
    told to coordinate with the CTR. With the floor stored, it is not."""
    from aerset_domain.permits.engine import zone_applies_at_height

    derived = derive_conditions([_zone("TMA SANTANDER", lower_m=305.0, lower_reference="AGL")], [])
    assert derived.in_ctr is True
    assert derived.ctr_floor_m == 305
    assert zone_applies_at_height(derived.in_ctr, derived.ctr_floor_m, 60) is False
    # AT the floor is not above it (`>`, 2026-10-19), and one metre over is.
    assert zone_applies_at_height(derived.in_ctr, derived.ctr_floor_m, 305) is False
    assert zone_applies_at_height(derived.in_ctr, derived.ctr_floor_m, 306) is True


def test_a_floor_published_in_feet_is_stored_rounded_down_and_decides_like_the_original():
    """200 ft AGL = 60,96 m. Stored as 60, a flight at 60 is not above it and a
    flight at 61 is — which is what the published floor says."""
    from aerset_domain.permits.engine import zone_applies_at_height
    from aerset_domain.scene3d import metres_of

    derived = derive_conditions(
        [_zone("CTR X", lower_m=metres_of(200.0, "FT"), lower_reference="AGL")], []
    )
    assert derived.ctr_floor_m == 60
    assert zone_applies_at_height(derived.in_ctr, derived.ctr_floor_m, 60) is False
    assert zone_applies_at_height(derived.in_ctr, derived.ctr_floor_m, 61) is True


def test_the_LOWEST_floor_wins_and_it_is_rounded_down():
    derived = derive_conditions(
        [
            _zone("TMA SANTANDER", lower_m=305.0, lower_reference="AGL"),
            _zone("CTR SANTANDER", lower_m=60.9, lower_reference="AGL"),
        ],
        [],
    )
    assert derived.ctr_floor_m == 60


def test_a_floor_it_cannot_affirm_over_the_ground_is_None_so_the_engine_fails_closed():
    """AMSL needs the terrain, a flight level is pressure altitude, and a zone
    with no published floor says nothing: any of them among the ticking zones
    leaves the floor unknown, and unknown keeps the requirement."""
    for zone in (
        _zone("CTR X", lower_m=500.0, lower_reference="AMSL"),
        _zone("CTR X", lower_m=None, lower_reference="AGL"),
        _zone("CTR X", lower_m=45.0, lower_reference="STD"),
    ):
        derived = derive_conditions(
            [zone, _zone("TMA Y", lower_m=305.0, lower_reference="AGL")], []
        )
        assert derived.in_ctr is True
        assert derived.ctr_floor_m is None
    assert derive_conditions([], []).ctr_floor_m is None


def test_the_aerodrome_box_carries_its_own_floor():
    derived = derive_conditions(
        [_zone("ATZ SEVE BALLESTEROS", lower_m=45.0, lower_reference="AGL")], []
    )
    assert derived.near_aerodrome is True
    assert derived.aerodrome_floor_m == 45
    assert derived.ctr_floor_m is None


def test_the_floors_do_not_travel_in_the_wire_dict_compared_against_the_boxes():
    derived = derive_conditions([_zone("TMA S", lower_m=305.0, lower_reference="AGL")], [])
    assert set(derived.as_wire()) == {"in_ctr", "near_aerodrome", "in_protected_area"}


def test_a_zone_with_ZERO_coverage_still_ticks():
    """The service said the polygons meet, so the zone's EDGE runs through it."""
    assert derive_conditions([_zone("CTR SANTANDER", coverage=0.0)], []).in_ctr is True


def test_an_unrecognised_zone_ticks_NOTHING_and_hides_nothing():
    """Narrow on purpose: what the box decides is which paperwork the engine asks
    for, and every crossed zone is listed beside it with its own words."""
    derived = derive_conditions([_zone("ZONA GEOGRÁFICA DE INTERÉS")], [])
    assert derived.as_wire() == {
        "in_ctr": False,
        "near_aerodrome": False,
        "in_protected_area": False,
    }


def test_an_aerodrome_is_not_a_CTR_and_the_two_lists_do_not_overlap():
    aerodrome = derive_conditions([_zone("ATZ SANTANDER")], [])
    assert aerodrome.near_aerodrome is True
    assert aerodrome.in_ctr is False
    assert not set(CTR_MARKERS) & set(AERODROME_MARKERS)


def test_the_markers_match_the_zones_own_WORDS_wherever_they_are():
    """Name, kind and reasons, case-insensitively — the precedent of `spots`."""
    assert derive_conditions([_zone("SIN NOMBRE", kind="ctr")], []).in_ctr is True
    assert (
        derive_conditions([_zone("SIN NOMBRE", reasons="Aeródromo militar")], []).near_aerodrome
        is True
    )


def test_a_protected_space_ticks_its_box_and_only_its_box():
    space = ProtectedOverlap(
        source="MITECO",
        name="Marismas de Santoña",
        designation="ZEPA",
        designation_code="ZEPA",
        authority="Gobierno de Cantabria",
        region="Cantabria",
        coverage=0.2,
    )
    derived = derive_conditions([], [space])
    assert derived.in_protected_area is True
    assert derived.in_ctr is False


def test_the_measurement_can_be_compared_with_what_is_STORED():
    derived = derive_conditions([_zone("CTR SANTANDER")], [])
    assert derived.differs_from(in_ctr=False, near_aerodrome=False, protected=False) is True
    assert derived.differs_from(in_ctr=True, near_aerodrome=False, protected=False) is False


# ---------------------------------------------------------------------------
# 4 · How a coverage is SAID
# ---------------------------------------------------------------------------


def test_a_zone_that_DOES_cross_is_never_printed_as_a_zero():
    """Rounding 0,2 % to «0 %» prints the one number this must never print."""
    assert coverage_band(0.0) == "edge"
    assert coverage_band(EDGE_COVERAGE / 2) == "edge"
    assert coverage_band(EDGE_COVERAGE) == "partial"
    assert coverage_band(0.5) == "partial"
    assert coverage_band(1.0) == "whole"


# ---------------------------------------------------------------------------
# 5 · The vocabulary, crossed in BOTH directions
# ---------------------------------------------------------------------------


def test_every_reason_is_a_KEY_and_never_a_sentence():
    for reason in AreaReason:
        assert reason.value.startswith("location_areas."), reason
        assert " " not in reason.value, reason


def test_a_caveat_annotates_a_section_that_IS_available():
    """The day a caveat is used to mark a section unavailable, or the other way
    round, the two lists disagree and this goes red."""
    assert set(AreaReason) >= CAVEATS
    assert AreaReason.ZONES_UNREACHABLE not in CAVEATS
    assert AreaReason.PROTECTED_AREAS_UNREACHABLE not in CAVEATS


def test_every_reason_has_WORDS_in_every_language():
    """A key with no sentence behind it renders as nothing, which is the failure
    this crossing exists to make impossible."""
    for catalogue in CATALOGUES:
        text = catalogue.read_text(encoding="utf-8")
        missing = [r.value for r in AreaReason if f"'{r.value}'" not in text]
        assert not missing, f"{catalogue.name} has no sentence for {missing}"


def test_no_catalogue_carries_a_reason_that_does_not_exist():
    """The reverse ratchet: a sentence for a key nobody raises is a sentence
    nobody will ever see, and it hides the one that is missing."""
    known = {r.value for r in AreaReason}
    for catalogue in CATALOGUES:
        text = catalogue.read_text(encoding="utf-8")
        found = set(re.findall(r"'(location_areas\.[a-z_.]+)'", text))
        assert found <= known, f"{catalogue.name} names {found - known}"


# ---------------------------------------------------------------------------
# 6 · What migration 0115 transcribed by hand
# ---------------------------------------------------------------------------


def _literal(name: str):
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
            return ast.literal_eval(node.value)
    raise AssertionError(f"migration 0115 no longer declares {name}")


def test_the_migration_and_the_domain_agree_on_what_a_SHAPE_is():
    assert set(_literal("_KINDS")) == {k.value for k in AreaKind}


def test_the_migration_and_the_domain_agree_on_where_a_BOX_comes_from():
    assert set(_literal("_SOURCES")) == {s.value for s in ConditionsSource}


def test_the_contract_is_a_version_and_the_reader_can_check_it():
    assert ASSESSMENT_CONTRACT == "location_assessment.v1"


def test_the_editors_geometry_says_the_SAME_as_this_one():
    """`apps/web/src/lib/areas.ts` is the browser's copy of the circle, and it is
    a PREVIEW: the stored polygon is always built by the server. The two agree on
    the number of sides, which is what makes the preview honest — a 32-sided
    sketch of a 64-sided record would be a different shape at the edges.
    """
    source = (ROOT / "apps/web/src/lib/areas.ts").read_text(encoding="utf-8")
    assert f"CIRCLE_SEGMENTS = {CIRCLE_SEGMENTS}" in source
    assert f"MIN_RADIUS_M = {int(MIN_RADIUS_M)}" in source
    assert f"MAX_RADIUS_M = {int(MAX_RADIUS_M)}" in source


def test_the_wire_of_the_assessment_is_JSON():
    """`as_wire()` is what the route hands to Pydantic, so it has to serialise."""
    derived = derive_conditions([_zone("CTR SANTANDER")], [])
    assert json.loads(json.dumps(derived.as_wire()))["in_ctr"] is True
