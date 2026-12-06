# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pure half of the buildings of RD 517/2024 art. 40 (#280).

Four things, each pinned against something that is not this module:

1. **The quotes are literal**, compared against the consolidated article read
   from boe.es (`boe/rd517_articulo_40.txt`), never against themselves.
2. **The axis order** of the Catastro's answers, against RECORDED answers
   (`apps/api/tests/fixtures/catastro/`): Madrid has to land in Madrid.
3. **«No records» is the only empty answer**; every other exception is a failure.
4. **An unconfirmed marking is not C1 or C2** (#232).

And since #286, A3's 150 m: the number against `regime.OPEN_040_2`, the use codes
against the recorded answers, whether A3 reaches an aircraft against the permit
engine's subcategories, and when the evidence is SETTLED — the property that stops
«nothing within 100 m» from being read as «nothing within 150 m».
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from aerset_domain import buildings
from aerset_domain.buildings import (
    A3Rule,
    AreaUse,
    DistanceRule,
    MeasuredBuilding,
    Scope,
    a3_evidence,
    a3_reach,
    area_use,
    read_a3,
)
from aerset_domain.regime import OPEN_040_2

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "apps" / "api" / "tests" / "fixtures" / "catastro"
ARTICLE = Path(__file__).parent / "boe" / "rd517_articulo_40.txt"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# 1 · The norm, word for word
# ---------------------------------------------------------------------------


class TestTheQuotesAreTheBOE:
    ARTICLE_TEXT = _flat(
        "\n".join(
            line for line in ARTICLE.read_text("utf-8").splitlines() if not line.startswith("#")
        )
    )

    @pytest.mark.parametrize("quote", buildings.QUOTES, ids=lambda q: q.reference)
    def test_each_quote_is_a_literal_fragment_of_the_consolidated_article(self, quote) -> None:
        assert _flat(quote.text) in self.ARTICLE_TEXT, quote.reference

    def test_the_probe_a_paraphrase_is_not_found(self) -> None:
        """A comma of ours would make the quote stop being a quote; this proves the check sees it."""
        altered = buildings.ART_40_3_B_1.text.replace("al menos 5 metros", "5 metros")
        assert _flat(altered) not in self.ARTICLE_TEXT

    def test_the_numbers_in_the_code_are_the_numbers_in_the_quotes(self) -> None:
        assert f"al menos {buildings.C1_DISTANCE_M} metros" in buildings.ART_40_3_B_1.text
        assert "igual o superior a 250 gramos" in buildings.ART_40_3_B_1.text
        assert buildings.C1_MIN_MTOM_G == 250
        assert f"al menos {buildings.C2_DISTANCE_M} metros" in buildings.ART_40_3_B_2.text
        assert (
            f"mínimo de {buildings.C2_LOW_SPEED_DISTANCE_M} metros" in buildings.ART_40_3_B_2.text
        )
        assert "inferior a 4 kilogramos" in buildings.ART_40_3_B_2.text
        assert buildings.C2_MAX_MTOM_G == 4000

    def test_every_quote_carries_its_source_and_the_day_it_was_read(self) -> None:
        for quote in buildings.QUOTES:
            assert quote.source_url == "https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377"
            assert "11/07/2025" in quote.vintage
            assert quote.reviewed_at.isoformat() == "2026-09-23"

    def test_the_article_number_is_40(self) -> None:
        assert self.ARTICLE_TEXT.startswith("Artículo 40.")
        for quote in buildings.QUOTES:
            assert quote.reference.startswith("RD 517/2024 · artículo 40")


# ---------------------------------------------------------------------------
# 2 · The Catastro's answers, as recorded
# ---------------------------------------------------------------------------


def _inside(footprints, *, lat: tuple[float, float], lon: tuple[float, float]) -> bool:
    return all(
        lon[0] < x < lon[1] and lat[0] < y < lat[1]
        for f in footprints
        for polygon in f.polygons
        for ring in polygon
        for x, y in ring
    )


class TestTheRecordedAnswers:
    def test_madrid_lands_in_madrid(self) -> None:
        found = buildings.parse_buildings(_fixture("madrid_buildings.xml"))
        assert len(found) == 68
        # `(lon, lat)`: a swapped read would put longitude at 40.
        assert _inside(found, lat=(40.41, 40.42), lon=(-3.71, -3.70))

    def test_santander_lands_in_santander(self) -> None:
        found = buildings.parse_buildings(_fixture("santander_buildings.xml"))
        assert len(found) == 82
        assert _inside(found, lat=(43.45, 43.47), lon=(-3.82, -3.80))

    def test_a_footprint_carries_its_reference_its_use_and_closed_rings(self) -> None:
        found = buildings.parse_buildings(_fixture("madrid_buildings.xml"))
        first = found[0]
        assert re.fullmatch(r"[0-9A-Z]{14}", first.reference)
        assert first.current_use and first.current_use[0].isdigit()
        for footprint in found:
            for polygon in footprint.polygons:
                for ring in polygon:
                    assert ring[0] == ring[-1] and len(ring) >= 4

    @pytest.mark.parametrize("place", ["pamplona", "bilbao"])
    def test_the_foral_communities_answer_no_records_to_both_services(self, place: str) -> None:
        assert buildings.parse_buildings(_fixture(f"{place}_buildings.xml")) == []
        assert buildings.has_parcels(_fixture(f"{place}_parcels.xml")) is False

    def test_a_field_has_no_building_but_has_parcels(self) -> None:
        """The case where «no consta ningún edificio» is honest: the cadastre covers it."""
        assert buildings.parse_buildings(_fixture("rural_buildings.xml")) == []
        assert buildings.has_parcels(_fixture("rural_parcels.xml")) is True


class TestOnlyNoRecordsIsEmpty:
    EXCEPTION = (
        b'<?xml version="1.0" encoding="ISO-8859-1"?>'
        b'<ExceptionReport xmlns="http://www.opengis.net/ows/1.1" version="2.0.0">'
        b'<Exception exceptionCode="OperationProcessingFailed"><ExceptionText>'
        b"<![CDATA[%s]]></ExceptionText></Exception></ExceptionReport>"
    )

    def test_no_records_is_an_empty_list(self) -> None:
        body = self.EXCEPTION % b"No records founded for BBOX and SRS provided"
        assert buildings.parse_buildings(body) == []

    def test_any_other_exception_is_a_failure_and_never_empty(self) -> None:
        body = self.EXCEPTION % b"Service temporarily overloaded"
        with pytest.raises(buildings.CadastreError):
            buildings.parse_buildings(body)
        with pytest.raises(buildings.CadastreError):
            buildings.has_parcels(body)

    def test_html_or_garbage_is_a_failure(self) -> None:
        with pytest.raises(buildings.CadastreError):
            buildings.parse_buildings(b"<html><body>Mantenimiento</body></html>")
        with pytest.raises(buildings.CadastreError):
            buildings.parse_buildings(b"not xml at all")

    def test_a_dtd_is_refused_before_any_entity_is_built(self) -> None:
        bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
        with pytest.raises(buildings.CadastreError):
            buildings.parse_buildings(bomb)


class TestTheBoxThatIsAskedFor:
    def test_the_bbox_is_written_latitude_first(self) -> None:
        """The trap of `SRS_URN`: lon-first returns «No records» over Madrid."""
        box = buildings.box_for(buildings.cache_key(40.4169, -3.7035))
        first, second, third, fourth = (float(n) for n in buildings.bbox_param(box).split(","))
        assert 40 < first < 41 and -4 < second < -3
        assert 40 < third < 41 and -4 < fourth < -3
        assert first < third and second < fourth

    @pytest.mark.parametrize(
        "lat,lon", [(40.41694, -3.70354), (43.46234, -3.80995), (28.12354, -15.43634)]
    )
    def test_the_box_of_the_rounded_point_contains_the_whole_radius_of_the_real_one(
        self, lat: float, lon: float
    ) -> None:
        south, west, north, east = buildings.box_for(buildings.cache_key(lat, lon))
        m_lat = 111_320.0
        m_lon = m_lat * math.cos(math.radians(lat))
        assert (north - lat) * m_lat >= buildings.SEARCH_RADIUS_M
        assert (lat - south) * m_lat >= buildings.SEARCH_RADIUS_M
        assert (east - lon) * m_lon >= buildings.SEARCH_RADIUS_M
        assert (lon - west) * m_lon >= buildings.SEARCH_RADIUS_M

    def test_the_box_stays_far_below_the_documented_4_km2(self) -> None:
        south, west, north, east = buildings.box_for(buildings.cache_key(40.4169, -3.7035))
        area_km2 = ((north - south) * 111.32) * (
            (east - west) * 111.32 * math.cos(math.radians(40.4))
        )
        assert area_km2 < 0.1

    def test_the_geojson_is_lon_lat(self) -> None:
        found = buildings.parse_buildings(_fixture("madrid_buildings.xml"))
        geometry = buildings.to_geojson(found[0])
        assert geometry["type"] == "Polygon"
        lon, lat = geometry["coordinates"][0][0]
        assert -4 < lon < -3 and 40 < lat < 41


# ---------------------------------------------------------------------------
# 3 · What apartado 3.b sets for an aircraft
# ---------------------------------------------------------------------------


class TestTheDistanceOfEachAircraft:
    def test_a_confirmed_c1_of_250_g_or_more_keeps_5_m(self) -> None:
        reading = buildings.read_aircraft(249 + 1, "C1", marking_confirmed=True)
        assert reading.rule is DistanceRule.C1_FIVE_METRES
        assert reading.distance_m == 5 and reading.reducible_to_m is None

    def test_a_confirmed_c1_below_250_g_gets_no_number(self) -> None:
        reading = buildings.read_aircraft(249, "C1", marking_confirmed=True)
        assert reading.rule is DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT
        assert reading.distance_m is None

    def test_a_confirmed_c2_under_4_kg_keeps_30_m_or_5_with_low_speed(self) -> None:
        reading = buildings.read_aircraft(3999, "C2", marking_confirmed=True)
        assert reading.rule is DistanceRule.C2_THIRTY_METRES
        assert (reading.distance_m, reading.reducible_to_m) == (30, 5)

    def test_a_c2_of_4_kg_is_outside_the_letter_of_2(self) -> None:
        reading = buildings.read_aircraft(4000, "C2", marking_confirmed=True)
        assert reading.rule is DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT

    @pytest.mark.parametrize("marking", ["C1", "C2"])
    def test_an_unconfirmed_c1_or_c2_is_NOT_c1_or_c2(self, marking: str) -> None:
        """#232: the class may be the catalogue's, not this unit's."""
        reading = buildings.read_aircraft(900, marking, marking_confirmed=False)
        assert reading.rule is DistanceRule.MARKING_NOT_CONFIRMED
        assert reading.distance_m is None
        assert reading.if_confirmed_m == (5 if marking == "C1" else 30)

    @pytest.mark.parametrize("marking", [None, "", "LEGACY", "C0", "C3", "C4"])
    def test_other_markings_get_no_number_confirmed_or_not(self, marking) -> None:
        for confirmed in (True, False):
            reading = buildings.read_aircraft(900, marking, marking_confirmed=confirmed)
            assert reading.rule is DistanceRule.NO_DISTANCE_FOR_THIS_AIRCRAFT
            assert reading.distance_m is None and reading.if_confirmed_m is None

    def test_a_confirmed_c1_with_no_weight_cannot_be_placed(self) -> None:
        reading = buildings.read_aircraft(None, "C1", marking_confirmed=True)
        assert reading.rule is DistanceRule.NO_WEIGHT

    def test_25_kg_is_outside_the_open_category(self) -> None:
        reading = buildings.read_aircraft(25_000, "C2", marking_confirmed=True)
        assert reading.rule is DistanceRule.OUTSIDE_OPEN_CATEGORY


class TestTheScope:
    def test_only_an_urban_location_is_in_scope(self) -> None:
        assert buildings.scope_for("URBAN") is Scope.URBAN
        for environment in ("RURAL", "COASTAL", "INDUSTRIAL", "PROTECTED_NATURAL", None, ""):
            assert buildings.scope_for(environment) is Scope.NOT_URBAN


class TestTheAttribution:
    def test_the_source_and_the_licence_are_the_ones_the_metadata_declares(self) -> None:
        assert buildings.ATTRIBUTION == "Fuente: Dirección General del Catastro"
        assert buildings.LICENCE == "CC BY 4.0"
        assert buildings.LICENCE_URL == "https://creativecommons.org/licenses/by/4.0/"


# ---------------------------------------------------------------------------
# 5 · A3's 150 m (#286)
# ---------------------------------------------------------------------------


class TestTheA3Norm:
    def test_the_distance_in_the_code_is_the_one_in_the_quote(self) -> None:
        assert buildings.A3_DISTANCE_M == 150
        assert f"de un mínimo de {buildings.A3_DISTANCE_M} m" in OPEN_040_2.text
        assert "residenciales, comerciales, industriales o recreativas" in OPEN_040_2.text

    def test_the_quotes_are_regimes_one_transcription_not_a_second_copy(self) -> None:
        """The flight manual and this page print the SAME constant (#235's discipline)."""
        assert OPEN_040_2 in buildings.A3_QUOTES
        for quote in buildings.A3_QUOTES:
            assert quote.reference.startswith("Reg. (UE) 2019/947 · UAS.OPEN.040")
            assert quote.source_url.startswith("https://eur-lex.europa.eu/")


class TestTheUseCodes:
    @pytest.mark.parametrize(
        ("code", "use"),
        [
            ("1_residential", AreaUse.RESIDENTIAL),
            ("1_2_twoResidences", AreaUse.RESIDENTIAL),
            ("2_agriculture", AreaUse.AGRICULTURE),
            ("3_industrial", AreaUse.INDUSTRIAL),
            ("4_1_office", AreaUse.COMMERCIAL),
            ("4_2_retail", AreaUse.COMMERCIAL),
            ("4_3_publicServices", AreaUse.PUBLIC_SERVICES),
            (None, AreaUse.UNPUBLISHED),
            ("", AreaUse.UNPUBLISHED),
            ("9_something_new", AreaUse.UNPUBLISHED),
        ],
    )
    def test_each_code_is_one_of_the_norms_words_or_unpublished(self, code, use) -> None:
        assert area_use(code) is use

    def test_every_code_the_recorded_answers_carry_is_known(self) -> None:
        """Measured: six codes and a missing one. A seventh would land as UNPUBLISHED
        and say so; this makes it a red test instead of a quiet new label."""
        seen: set[str | None] = set()
        for name in (
            "madrid_buildings.xml",
            "santander_buildings.xml",
            "village_edge_buildings_wide.xml",
            "madrid_buildings_wide.xml",
        ):
            seen |= {f.current_use for f in buildings.parse_buildings(_fixture(name))}
        known = {
            "1_residential",
            "2_agriculture",
            "3_industrial",
            "4_1_office",
            "4_2_retail",
            "4_3_publicServices",
            None,
        }
        assert seen <= known, seen - known
        assert {area_use(code) for code in seen - {None}} <= set(AreaUse) - {AreaUse.UNPUBLISHED}

    def test_agriculture_is_not_counted_and_public_services_is(self) -> None:
        assert AreaUse.AGRICULTURE not in buildings.A3_COUNTED
        assert AreaUse.UNPUBLISHED not in buildings.A3_COUNTED
        assert AreaUse.PUBLIC_SERVICES in buildings.A3_COUNTED


class TestWhetherA3ReachesAnAircraft:
    def test_an_unconfirmed_c1_of_900_g_reads_as_unmarked_and_carries_150_m(self) -> None:
        """#232 fails closed: without the label, the regime is article 20's A3."""
        reading = read_a3(900, "C1", marking_confirmed=False, environment="RURAL")
        assert (reading.rule, reading.subcategories) == (A3Rule.A3_ONLY, ("A3",))
        assert reading.reaches

    def test_a_confirmed_c1_is_a1_and_the_150_m_is_not_its_regime(self) -> None:
        reading = read_a3(900, "C1", marking_confirmed=True, environment="RURAL")
        assert (reading.rule, reading.subcategories) == (A3Rule.NOT_A3, ("A1",))
        assert not reading.reaches

    def test_a_confirmed_c2_in_the_countryside_may_fly_a3(self) -> None:
        reading = read_a3(1800, "C2", marking_confirmed=True, environment="RURAL")
        assert (reading.rule, reading.subcategories) == (A3Rule.A3_OR_A2, ("A2", "A3"))

    def test_a_confirmed_c2_in_town_can_only_be_a2(self) -> None:
        reading = read_a3(1800, "C2", marking_confirmed=True, environment="URBAN")
        assert (reading.rule, reading.subcategories) == (A3Rule.NOT_A3, ("A2",))

    def test_an_a3_only_aircraft_in_town_is_outside_the_open_category(self) -> None:
        reading = read_a3(1800, None, marking_confirmed=False, environment="URBAN")
        assert reading.rule is A3Rule.OUTSIDE_OPEN_CATEGORY

    def test_25_kg_is_outside_and_no_weight_is_unknown(self) -> None:
        assert read_a3(25_000, "C3", marking_confirmed=True, environment="RURAL").rule is (
            A3Rule.OUTSIDE_OPEN_CATEGORY
        )
        assert read_a3(None, "C2", marking_confirmed=True, environment="RURAL").rule is (
            A3Rule.NO_WEIGHT
        )

    def test_under_250_g_is_a1(self) -> None:
        assert read_a3(249, None, marking_confirmed=False, environment="RURAL").rule is (
            A3Rule.NOT_A3
        )

    def test_the_shoot_reaches_a3_if_any_aircraft_does_and_is_unknown_without_one(self) -> None:
        a1 = read_a3(249, None, marking_confirmed=False, environment="RURAL")
        a3 = read_a3(900, None, marking_confirmed=False, environment="RURAL")
        unknown = read_a3(None, None, marking_confirmed=False, environment="RURAL")
        assert a3_reach([]) is None
        assert a3_reach([a1]) is False
        assert a3_reach([a1, a3]) is True
        assert a3_reach([a1, unknown]) is None
        assert a3_reach([a3, unknown]) is True


class TestTheA3Evidence:
    def test_a_counted_building_within_100_m_settles_it_without_the_wider_box(self) -> None:
        evidence = a3_evidence(
            [MeasuredBuilding("2_agriculture", 12.0), MeasuredBuilding("1_residential", 61.3)],
            searched_m=100,
            complete=True,
        )
        assert evidence.settled
        assert (evidence.nearest_m, evidence.nearest_use) == (61.3, AreaUse.RESIDENTIAL)
        assert evidence.counted_uses == (AreaUse.RESIDENTIAL,)

    def test_nothing_counted_within_100_m_leaves_it_open(self) -> None:
        """100 m of nothing is not 150 m of nothing."""
        evidence = a3_evidence(
            [MeasuredBuilding("2_agriculture", 30.0)], searched_m=100, complete=True
        )
        assert not evidence.settled
        assert evidence.nearest_m is None

    def test_a_building_past_the_searched_radius_is_not_read(self) -> None:
        """The 100 m box is complete to 100 m: a footprint at 108 m is the wider box's."""
        evidence = a3_evidence(
            [MeasuredBuilding("1_residential", 108.0)], searched_m=100, complete=True
        )
        assert not evidence.settled and evidence.uses == ()

    def test_the_full_150_m_uncapped_settles_it_either_way(self) -> None:
        empty = a3_evidence([], searched_m=150, complete=True)
        found = a3_evidence(
            [MeasuredBuilding("3_industrial", 144.2)], searched_m=150, complete=True
        )
        beyond = a3_evidence(
            [MeasuredBuilding("3_industrial", 151.0)], searched_m=150, complete=True
        )
        assert empty.settled and empty.nearest_m is None
        assert found.settled and found.nearest_m == 144.2
        assert beyond.settled and beyond.nearest_m is None and beyond.uses == ()

    def test_a_capped_answer_settles_only_if_it_found_one(self) -> None:
        capped_none = a3_evidence(
            [MeasuredBuilding("2_agriculture", 90)], searched_m=150, complete=False
        )
        capped_one = a3_evidence(
            [MeasuredBuilding("4_2_retail", 120)], searched_m=150, complete=False
        )
        assert not capped_none.settled
        assert capped_one.settled and capped_one.nearest_use is AreaUse.COMMERCIAL

    def test_unpublished_uses_are_counted_apart_and_never_as_counted(self) -> None:
        evidence = a3_evidence(
            [MeasuredBuilding(None, 40), MeasuredBuilding(None, 70)], searched_m=150, complete=True
        )
        assert evidence.unpublished == 2 and evidence.counted_uses == ()


class TestTheWiderBox:
    def test_it_contains_the_whole_150_m_of_the_real_point(self) -> None:
        lat, lon = 40.41694, -3.70354
        south, west, north, east = buildings.wide_box_for(buildings.cache_key(lat, lon))
        dlat = buildings.A3_DISTANCE_M / 111_320
        dlon = buildings.A3_DISTANCE_M / (111_320 * math.cos(math.radians(lat)))
        assert south <= lat - dlat and north >= lat + dlat
        assert west <= lon - dlon and east >= lon + dlon

    def test_the_recorded_dense_answer_comes_back_at_the_cap(self) -> None:
        """Measured: the service returns `count + 1`, so the cap is read with `>=`."""
        madrid = buildings.parse_buildings(_fixture("madrid_buildings_wide.xml"))
        assert len(madrid) >= buildings.A3_WIDE_COUNT
        assert len(buildings.parse_buildings(_fixture("village_edge_buildings_wide.xml"))) < (
            buildings.A3_WIDE_COUNT
        )

    def test_the_village_edge_has_nothing_in_the_100_m_box_and_something_in_the_wider(self) -> None:
        assert buildings.parse_buildings(_fixture("village_edge_buildings.xml")) == []
        assert buildings.has_parcels(_fixture("village_edge_parcels.xml"))
        assert buildings.parse_buildings(_fixture("village_edge_buildings_wide.xml"))
        assert buildings.parse_buildings(_fixture("rural_buildings_wide.xml")) == []


# --- The heights of the 3D views: building parts and their floors (#303) ---------


def test_the_building_answer_carries_no_floors_which_is_why_parts_are_asked() -> None:
    """The measurement that sent the 3D views to `BU.BUILDINGPART`: in every
    recorded `BU.BUILDING` answer the floor count is nil, `other:unpopulated`."""
    import re

    for name in ("madrid_buildings.xml", "santander_buildings.xml", "madrid_buildings_wide.xml"):
        body = _fixture(name).decode("latin-1")
        floors = re.findall(r"<bu-ext2d:numberOfFloorsAboveGround([^>]*)>", body)
        assert floors, name
        assert all("unpopulated" in attrs for attrs in floors), name


def test_the_parts_carry_their_floors_and_land_where_they_are() -> None:
    parts = buildings.parse_building_parts(_fixture("santillana_parts.xml"))
    assert len(parts) == 120
    floors = [p.floors for p in parts]
    assert floors.count(1) == 46 and floors.count(2) == 42 and floors.count(3) == 27
    assert floors.count(0) == 4 and floors.count(4) == 1
    # (lon, lat) order: Santillana del Mar, not a point off Somalia.
    lon, lat = parts[0].polygons[0][0][0]
    assert -4.12 < lon < -4.09 and 43.38 < lat < 43.40
    assert all(p.reference.endswith(tuple(f"_part{i}" for i in range(1, 30))) for p in parts)


def test_a_part_is_floors_times_the_documented_constant_and_zero_is_nothing() -> None:
    assert buildings.METRES_PER_FLOOR == 3.66
    assert buildings.part_height_m(3) == pytest.approx(10.98)
    assert buildings.part_height_m(0) is None
    assert buildings.part_height_m(None) is None


def test_the_foral_answer_is_empty_and_not_an_error() -> None:
    assert buildings.parse_building_parts(_fixture("pamplona_parts.xml")) == []


def test_a_parts_answer_that_is_not_a_collection_fails_closed() -> None:
    with pytest.raises(buildings.CadastreError):
        buildings.parse_building_parts(b"<html>busy</html>")
