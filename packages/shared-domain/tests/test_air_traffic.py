# SPDX-License-Identifier: AGPL-3.0-or-later
"""The visible-traffic layer's pure half (#296), against a RECORDED adsb.lol answer.

`apps/api/tests/fixtures/adsblol/madrid_cell.json` is the body adsb.lol served on
2026-09-23 for the cell that holds Cuatro Vientos, asked exactly as the product
asks (`scripts/record_adsblol_fixture.py`), with the registrations, callsigns,
ICAO addresses and squawks REPLACED by synthetic values of the same shape. What
it holds, and why each one matters here:

- two helicopters (A7) and a PA-28 (A1) low down near Cuatro Vientos — the
  traffic the layer exists for;
- an A319 at 19.550 ft and an A339 at 39.000 ft — above the ceiling;
- six aircraft reported ON THE GROUND at Barajas, one of them with a GNSS
  altitude and 73 kt (a take-off roll) — the ground flag wins.

What is asserted is what the screen can and cannot receive.
"""

from __future__ import annotations

import json
import math
from dataclasses import fields
from pathlib import Path

import pytest

from aerset_domain import air_traffic
from aerset_domain.air_traffic import (
    CEILING_FT,
    RADIUS_KM,
    UPSTREAM_RADIUS_NM,
    Sighting,
    UnreadableTraffic,
    bearing_deg,
    cell_centre,
    cell_of,
    distance_km,
    nearby,
    point_url,
    sighting_from,
    sightings_from,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "apps" / "api" / "tests" / "fixtures" / "adsblol" / "madrid_cell.json"
CUATRO_VIENTOS = (40.3708, -3.7851)

#: Every name an identifier of an aircraft could travel under. None of them may be
#: a field of what reaches a screen.
IDENTIFIERS = {
    "r",
    "registration",
    "flight",
    "callsign",
    "hex",
    "icao",
    "icao24",
    "squawk",
    "emergency",
}


def _payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class TestTheIdentifiersAreGONE:
    def test_the_fixture_still_carries_them_so_this_test_strips_something(self) -> None:
        """A probe: stripping from a payload that never had them proves nothing."""
        items = _payload()["ac"]
        assert any(item.get("r") for item in items)
        assert all(item.get("hex") for item in items)
        assert any(item.get("flight") for item in items)

    def test_the_fixture_carries_no_REAL_identifier(self) -> None:
        """The recorder replaces them; a re-record that forgot to must fail here."""
        for item in _payload()["ac"]:
            assert item["hex"].startswith("0ff"), item["hex"]
            if item.get("r"):
                assert item["r"].startswith("EC-Z"), item["r"]
            if item.get("flight"):
                assert item["flight"].startswith("TEST"), item["flight"]

    def test_a_sighting_has_no_field_that_could_hold_one(self) -> None:
        names = {f.name for f in fields(Sighting)}
        assert not (names & IDENTIFIERS), names & IDENTIFIERS
        assert not any("reg" in n or "call" in n or "hex" in n for n in names)

    def test_no_identifier_VALUE_survives_the_parse(self) -> None:
        values = set()
        for item in _payload()["ac"]:
            values |= {str(item[k]).strip() for k in ("r", "flight", "hex") if item.get(k)}
        dumped = repr(sightings_from(_payload()))
        for value in values:
            assert value not in dumped, value


class TestTheRecordedCell:
    def test_every_aircraft_with_a_position_is_read(self) -> None:
        assert len(sightings_from(_payload())) == len(_payload()["ac"]) == 11

    def test_the_ground_flag_wins_over_a_gnss_altitude(self) -> None:
        rolling = [
            s for s in sightings_from(_payload()) if s.on_ground and s.ground_speed_kt == 73.0
        ]
        assert len(rolling) == 1
        assert rolling[0].altitude_ft is None

    def test_from_cuatro_vientos_three_aircraft_remain_nearest_first(self) -> None:
        near = nearby(sightings_from(_payload()), *CUATRO_VIENTOS)
        assert [(a.sighting.category, a.sighting.type_code) for a in near] == [
            ("A1", "P28A"),
            ("A7", None),
            ("A7", None),
        ]
        distances = [a.distance_km for a in near]
        assert distances == sorted(distances)
        assert all(d <= RADIUS_KM for d in distances)
        assert all(a.sighting.altitude_ft <= CEILING_FT for a in near)
        assert all(a.sighting.altitude_kind == "pressure" for a in near)

    def test_the_airliners_above_the_ceiling_are_not_drawn(self) -> None:
        near = nearby(sightings_from(_payload()), *CUATRO_VIENTOS)
        assert not any(a.sighting.type_code in {"A319", "A339"} for a in near)


class TestTheFilter:
    def _one(self, **over) -> Sighting:
        item = {"lat": 40.371, "lon": -3.785, "alt_baro": 2000, "track": 90, "gs": 90}
        item.update(over)
        sighting = sighting_from(item)
        assert sighting is not None
        return sighting

    def test_the_ceiling_is_inclusive_and_one_foot_over_is_out(self) -> None:
        at = self._one(alt_baro=CEILING_FT)
        over = self._one(alt_baro=CEILING_FT + 1)
        assert len(nearby((at, over), *CUATRO_VIENTOS)) == 1

    def test_an_aircraft_with_no_altitude_is_KEPT_and_says_so(self) -> None:
        unknown = self._one(alt_baro=None)
        near = nearby((unknown,), *CUATRO_VIENTOS)
        assert len(near) == 1
        assert near[0].sighting.altitude_ft is None
        assert near[0].sighting.altitude_kind is None

    def test_a_gnss_altitude_is_used_only_when_there_is_no_pressure_one_and_is_labelled(
        self,
    ) -> None:
        s = self._one(alt_baro=None, alt_geom=3100)
        assert (s.altitude_ft, s.altitude_kind) == (3100, "geometric")
        s = self._one(alt_baro=2900, alt_geom=3100)
        assert (s.altitude_ft, s.altitude_kind) == (2900, "pressure")

    def test_beyond_the_radius_is_out(self) -> None:
        far = self._one(lat=CUATRO_VIENTOS[0] + 0.2)  # ~22 km north
        assert nearby((far,), *CUATRO_VIENTOS) == []

    def test_no_position_is_not_a_sighting(self) -> None:
        assert sighting_from({"alt_baro": 1000}) is None
        assert sighting_from({"lat": None, "lon": -3.7}) is None
        assert sighting_from({"lat": 91, "lon": -3.7}) is None
        assert sighting_from("not an aircraft") is None

    def test_a_boolean_is_not_a_number(self) -> None:
        assert self._one(gs=True).ground_speed_kt is None


class TestAnUnreadableTrafficIsNeverAnEmptySky:
    @pytest.mark.parametrize("payload", [{}, {"ac": None}, [], "ok", {"msg": "No error"}])
    def test_a_changed_shape_raises(self, payload) -> None:
        with pytest.raises(UnreadableTraffic):
            sightings_from(payload)

    def test_an_empty_list_is_a_real_answer(self) -> None:
        assert sightings_from({"ac": [], "msg": "No error"}) == ()


class TestTheCellAndTheUpstreamRadius:
    def test_the_url_is_the_cell_centre_and_the_radius_in_whole_nm(self) -> None:
        key = cell_of(*CUATRO_VIENTOS)
        assert key == (403, -38)
        assert cell_centre(key) == (40.35, -3.75)
        assert point_url(key) == "https://api.adsb.lol/v2/point/40.35/-3.75/13"

    @pytest.mark.parametrize("lat", [0.0, 27.6, 36.0, 40.4, 43.8, 60.0])
    def test_the_upstream_circle_covers_the_served_radius_from_ANY_point_of_the_cell(
        self, lat: float
    ) -> None:
        """A superset, never a shrunk circle: an aircraft at the edge of somebody's
        15 km must be inside what was asked for, wherever in the cell they are."""
        key = cell_of(lat + 0.03, -3.71)
        c_lat, c_lon = cell_centre(key)
        i, j = key
        g = air_traffic.GRID_DEGREES
        corners = [
            (i * g, j * g),
            ((i + 1) * g, j * g),
            (i * g, (j + 1) * g),
            ((i + 1) * g, (j + 1) * g),
        ]
        worst = max(distance_km(c_lat, c_lon, a, b) for a, b in corners)
        assert worst + RADIUS_KM <= UPSTREAM_RADIUS_NM * air_traffic.KM_PER_NM
        assert UPSTREAM_RADIUS_NM <= 250

    def test_two_shoots_in_one_cell_share_a_key(self) -> None:
        assert cell_of(40.3708, -3.7851) == cell_of(40.3201, -3.7002)


class TestTheGeometry:
    def test_a_degree_of_latitude_is_about_111_km(self) -> None:
        assert math.isclose(distance_km(40.0, -3.7, 41.0, -3.7), 111.2, abs_tol=0.3)

    @pytest.mark.parametrize(
        ("to", "expected"), [((41.0, -3.7), 0.0), ((40.0, -2.7), 90.0), ((39.0, -3.7), 180.0)]
    )
    def test_the_bearing_is_from_true_north(self, to, expected) -> None:
        assert math.isclose(bearing_deg(40.0, -3.7, *to), expected, abs_tol=0.5)


class TestTheLicenceTravels:
    def test_the_attribution_is_odbl_and_names_the_project(self) -> None:
        assert "adsb.lol" in air_traffic.ATTRIBUTION
        assert "ODbL" in air_traffic.ATTRIBUTION
        assert air_traffic.LICENCE_URL == "https://opendatacommons.org/licenses/odbl/1-0/"
