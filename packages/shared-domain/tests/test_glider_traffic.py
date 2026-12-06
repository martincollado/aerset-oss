# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Open Glider Network's pure half (#304), against RECORDED gateway and DDB answers.

`apps/api/tests/fixtures/ogn/` holds what `live.glidernet.org` and
`ddb.glidernet.org` served on 2026-09-23 around 14:08 UTC, asked exactly as the
product asks (`scripts/record_ogn_fixture.py`), with every identifier REPLACED by a
synthetic value of the same shape:

- `fuentemilanos.xml` — two gliders (type 1) thermalling under the Guadarrama, both
  with a registered FLARM;
- `algodonales.xml` — twenty-two markers over the Sierra de Líjar: paragliders
  (type 7), anonymous and registered, some older than five minutes, and one
  «static object» (type 15);
- `castejon.xml` — one hang glider relayed from SafeSky (receiver `SafeSky`);
- `ddb.json` — the DDB's answer about the six device ids those files name.

What is asserted is what may reach a screen and what may not: no identifier, no
SafeSky relay, no device whose owner said «do not track me», nothing unchecked when
the check fails, and the merge rule with adsb.lol.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from aerset_domain import air_traffic, glider_traffic
from aerset_domain.air_traffic import (
    ADSB,
    OGN,
    NearbyAircraft,
    Sighting,
    UnreadableTraffic,
    cell_centre,
    cell_of,
    distance_km,
    merge,
    nearby,
    sightings_from,
)
from aerset_domain.glider_traffic import (
    DevicePrivacy,
    bbox_of,
    ddb_url,
    ids_to_check,
    live_url,
    positions_from,
    privacy_from,
    visible,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "apps" / "api" / "tests" / "fixtures" / "ogn"
ADSB_FIXTURE = ROOT / "apps" / "api" / "tests" / "fixtures" / "adsblol" / "madrid_cell.json"

FUENTEMILANOS = (40.8886, -4.2375)
ALGODONALES = (36.8967, -5.4051)
CASTEJON = (42.5125, 0.4920)


def _xml(name: str) -> str:
    return (FIXTURES / f"{name}.xml").read_text(encoding="utf-8")


def _markers(name: str) -> list[list[str]]:
    return [m.split(",") for m in re.findall(r'<m a="([^"]*)"', _xml(name))]


def _ddb() -> dict:
    return json.loads((FIXTURES / "ddb.json").read_text(encoding="utf-8"))


def _privacy() -> dict[str, DevicePrivacy | None]:
    ddb = _ddb()
    return privacy_from(ddb, ddb["asked"])


class TestTheFixturesCarryNoRealIdentifier:
    def test_every_identifier_field_is_synthetic(self) -> None:
        """The recorder replaces them; a re-record that forgot to must fail here."""
        for name in ("fuentemilanos", "algodonales", "castejon"):
            for f in _markers(name):
                assert re.fullmatch(r"(T\d+|_[0-9a-f]{2})", f[2]), f[2]
                assert re.fullmatch(r"(EC-Z\d{2}|[0-9a-f]{8})", f[3]), f[3]
                assert f[11] == "SafeSky" or re.fullmatch(r"RX\d{2}", f[11]), f[11]
                assert f[12] == "0" or f[12].startswith("0FF"), f[12]
                assert f[13].startswith("f0000"), f[13]
        for row in _ddb()["devices"]:
            assert row["device_id"].startswith("0FF")
            assert row["registration"] == row["cn"] == row["aircraft_model"] == ""

    def test_the_fixtures_still_carry_them_so_this_test_strips_something(self) -> None:
        """A probe: stripping from a payload that never had them proves nothing."""
        algodonales = _markers("algodonales")
        assert any(f[12] != "0" for f in algodonales)
        assert any(f[3].startswith("EC-Z") for f in algodonales)

    def test_a_sighting_holds_no_ogn_identifier_by_value(self) -> None:
        for name in ("fuentemilanos", "algodonales"):
            dumped = repr(visible(positions_from(_xml(name)), _privacy()).sightings)
            for f in _markers(name):
                for value in (f[2], f[3], f[11], f[13]) + ((f[12],) if f[12] != "0" else ()):
                    assert value not in dumped, value


class TestTheRecordedCells:
    def test_the_two_gliders_of_fuentemilanos(self) -> None:
        drawn = visible(positions_from(_xml("fuentemilanos")), _privacy())
        assert drawn.unverified == 0
        assert [s.category for s in drawn.sightings] == ["B1", "B1"]
        # The box is a superset: the second glider is ~20 km away, inside the cell's
        # box and outside the field's 15 km, and the shoot's own filter drops it.
        near = nearby(drawn.sightings, *FUENTEMILANOS)
        assert [(a.sighting.category, round(a.distance_km)) for a in near] == [("B1", 13)]
        first = next(s for s in drawn.sightings if math.isclose(s.lat, 40.79583))
        # 2007 m, 106 km/h, -0,8 m/s, as served; turned into the units the screen reads.
        assert (first.altitude_ft, first.altitude_kind) == (6585, "geometric")
        assert first.geometric_ft == first.altitude_ft
        assert first.ground_speed_kt == 57.2
        assert first.vertical_rate_fpm == -157
        assert (first.source, first.type_code, first.on_ground) == (OGN, None, False)
        assert first.seen_pos_s == 53

    def test_algodonales_drops_the_static_object_and_what_is_older_than_five_minutes(
        self,
    ) -> None:
        markers = _markers("algodonales")
        assert len(markers) == 22
        static = [f for f in markers if f[10] == "15"]
        old = [f for f in markers if float(f[6]) > glider_traffic.MAX_POSITION_AGE_S]
        assert len(static) == 1 and len(old) == 4
        positions = positions_from(_xml("algodonales"))
        assert len(positions) == 22 - 1 - 4
        assert {p.sighting.category for p in positions} == {"B4"}

    def test_every_position_is_far_inside_ogns_24_hour_rule(self) -> None:
        for name in ("fuentemilanos", "algodonales", "castejon"):
            for p in positions_from(_xml(name)):
                assert p.sighting.seen_pos_s <= glider_traffic.MAX_POSITION_AGE_S < 24 * 3600

    def test_an_anonymous_device_carries_no_id_to_look_up(self) -> None:
        positions = positions_from(_xml("algodonales"))
        assert any(p.device_id is None for p in positions)
        assert all(p.device_id is None or p.device_id.startswith("0FF") for p in positions)


class TestSafeSkyRelaysAreNeverShown:
    def test_the_recorded_relay_is_recognised_by_its_label(self, monkeypatch) -> None:
        """Recorded 651 s old, so it is dropped by age first; with the age limit
        lifted, what is left to drop it is the SafeSky label — pinned here against
        the gateway's real answer, so a renamed label turns this red."""
        monkeypatch.setattr(glider_traffic, "MAX_POSITION_AGE_S", 3600)
        positions = positions_from(_xml("castejon"))
        assert [p.relayed_from_safesky for p in positions] == [True]
        assert visible(positions, {}).sightings == ()
        assert ids_to_check(positions) == []

    def test_a_fresh_relay_is_dropped_and_not_counted(self) -> None:
        body = (
            "<markers>"
            '<m a="42.70,0.47,_1,00000001,1200,14:00:00,5,90,40,0.0,6,SafeSky,0,f0000001"/>'
            '<m a="42.71,0.48,_2,00000002,1200,14:00:00,5,90,40,0.0,6,RX01,0,f0000002"/>'
            "</markers>"
        )
        drawn = visible(positions_from(body), {})
        assert len(drawn.sightings) == 1 and drawn.unverified == 0


class TestThePrivacyChoicesAreHonoured:
    def test_every_registered_device_of_the_fixture_is_tracked(self) -> None:
        privacy = _privacy()
        assert set(privacy) == set(_ddb()["asked"])
        assert all(p is not None and p.tracked for p in privacy.values())

    def test_a_device_whose_owner_said_do_not_track_me_is_not_drawn(self) -> None:
        positions = positions_from(_xml("fuentemilanos"))
        privacy = _privacy()
        everyone = visible(positions, privacy)
        hidden = positions[0].device_id
        privacy[hidden] = DevicePrivacy(tracked=False, identified=True)
        honoured = visible(positions, privacy)
        assert len(honoured.sightings) == len(everyone.sightings) - 1
        assert positions[0].sighting not in honoured.sightings
        # Not a «could not check»: the choice WAS read, and it is simply followed.
        assert honoured.unverified == 0

    def test_the_flag_is_read_from_the_ddbs_own_answer(self) -> None:
        ddb = _ddb()
        ddb["devices"][0]["tracked"] = "N"
        privacy = privacy_from(ddb, ddb["asked"])
        assert privacy[ddb["devices"][0]["device_id"]] == DevicePrivacy(
            tracked=False, identified=True
        )

    def test_a_device_the_ddb_does_not_know_is_unregistered_and_kept(self) -> None:
        privacy = privacy_from({"devices": []}, ["0FF001"])
        assert privacy == {"0FF001": None}
        positions = positions_from(_xml("fuentemilanos"))
        assert len(visible(positions, dict.fromkeys(ids_to_check(positions))).sightings) == 2

    def test_when_the_ddb_could_not_be_read_what_carries_an_id_is_NOT_drawn(self) -> None:
        """Fail closed: an unchecked device might be one that asked not to be shown."""
        positions = positions_from(_xml("algodonales"))
        with_id = sum(1 for p in positions if p.device_id is not None)
        anonymous = len(positions) - with_id
        drawn = visible(positions, {})
        assert with_id > 0 and anonymous > 0
        assert drawn.unverified == with_id
        assert len(drawn.sightings) == anonymous

    @pytest.mark.parametrize("payload", [{}, {"devices": None}, [], "Y"])
    def test_a_changed_ddb_shape_raises_and_is_never_nobody_opted_out(self, payload) -> None:
        with pytest.raises(UnreadableTraffic):
            privacy_from(payload, ["0FF001"])

    def test_the_ids_asked_are_distinct_sorted_and_only_six_hex_digits(self) -> None:
        body = (
            "<markers>"
            '<m a="40.1,-3.1,T1,EC-Z01,1000,14:00:00,5,0,0,0,1,RX01,dd1234,f1"/>'
            '<m a="40.1,-3.1,T2,EC-Z02,1000,14:00:00,5,0,0,0,1,RX01,DD1234,f2"/>'
            '<m a="40.1,-3.1,T3,EC-Z03,1000,14:00:00,5,0,0,0,1,RX01,ABC,f3"/>'
            '<m a="40.1,-3.1,T4,EC-Z04,1000,14:00:00,5,0,0,0,1,RX01,0,f4"/>'
            "</markers>"
        )
        positions = positions_from(body)
        assert ids_to_check(positions) == ["DD1234"]
        # The malformed id cannot be asked about, so it cannot be vouched for.
        drawn = visible(positions, {"DD1234": None})
        assert (len(drawn.sightings), drawn.unverified) == (3, 1)


class TestAnUnreadableAnswerIsNeverAnEmptySky:
    @pytest.mark.parametrize("body", ["", "<html>maintenance</html>", "{}", "<markers>"])
    def test_a_changed_shape_raises(self, body: str) -> None:
        with pytest.raises(UnreadableTraffic):
            positions_from(body)

    @pytest.mark.parametrize("body", ['<?xml version="1.0"?>\n<markers>\n</markers>', "<markers/>"])
    def test_an_empty_document_is_a_real_answer(self, body: str) -> None:
        assert positions_from(body) == ()

    def test_a_marker_with_too_few_fields_or_no_position_is_skipped(self) -> None:
        body = (
            "<markers>"
            '<m a="40.1,-3.1,T1"/>'
            '<m a="x,-3.1,T1,EC-Z01,1000,14:00:00,5,0,0,0,1,RX01,0,f1"/>'
            '<m a="95,-3.1,T1,EC-Z01,1000,14:00:00,5,0,0,0,1,RX01,0,f1"/>'
            "</markers>"
        )
        assert positions_from(body) == ()


class TestTheBox:
    def test_the_url_is_the_cells_box_and_nothing_else(self) -> None:
        key = cell_of(*FUENTEMILANOS)
        assert live_url(key) == (
            "https://live.glidernet.org/lxml.php?a=0&b=41.0349&c=40.6651&d=-4.0215&e=-4.4785"
        )
        assert ddb_url(["0FF001", "0FF002"]) == (
            "https://ddb.glidernet.org/download/?j=1&device_id=0FF001,0FF002"
        )

    @pytest.mark.parametrize("lat", [0.0, 27.6, 36.0, 40.4, 43.8, 60.0])
    def test_the_box_holds_the_served_radius_from_ANY_point_of_the_cell(self, lat: float) -> None:
        """A superset, as the adsb.lol circle is: a glider at the edge of somebody's
        15 km must be inside the box, wherever in the cell that somebody is."""
        key = cell_of(lat + 0.03, -3.71)
        north, south, east, west = bbox_of(key)
        i, j = key
        g = air_traffic.GRID_DEGREES
        for plat, plon in [(i * g, j * g), ((i + 1) * g, (j + 1) * g), cell_centre(key)]:
            # The four points at RADIUS_KM due north, south, east and west.
            km_per_deg = math.pi / 180 * air_traffic.EARTH_RADIUS_KM
            dlat = air_traffic.RADIUS_KM / km_per_deg
            dlon = air_traffic.RADIUS_KM / (km_per_deg * math.cos(math.radians(plat)))
            assert south <= plat - dlat and plat + dlat <= north
            assert west <= plon - dlon and plon + dlon <= east

    def test_the_attribution_names_ogn_and_the_licence(self) -> None:
        assert "Open Glider Network" in glider_traffic.ATTRIBUTION
        assert "ODbL" in glider_traffic.ATTRIBUTION
        assert glider_traffic.LICENCE_URL == air_traffic.LICENCE_URL


# ---------------------------------------------------------------------------
# The merge rule
# ---------------------------------------------------------------------------


def _s(**over) -> Sighting:
    base = {
        "lat": 40.36,
        "lon": -3.78,
        "altitude_ft": 3000,
        "altitude_kind": "pressure",
        "track_deg": 90.0,
        "ground_speed_kt": 90.0,
        "vertical_rate_fpm": 0,
        "type_code": None,
        "category": "A1",
        "seen_pos_s": 1.0,
        "on_ground": False,
        "source": ADSB,
        "geometric_ft": 3450,
    }
    base.update(over)
    return Sighting(**base)


def _ogn(**over) -> Sighting:
    base = {
        "altitude_kind": "geometric",
        "category": None,
        "source": OGN,
        "altitude_ft": 3450,
        "geometric_ft": 3450,
    }
    base.update(over)
    return _s(**base)


def _near(*sightings: Sighting) -> list[NearbyAircraft]:
    return nearby(tuple(sightings), 40.37, -3.785)


class TestTheMerge:
    def test_the_real_pressure_to_gnss_gap_is_why_gnss_is_compared_to_gnss(self) -> None:
        """Measured on the recorded adsb.lol cell: 425-525 ft between the two
        altitudes of the SAME aircraft down low. A pressure-to-GNSS comparison
        with the rule's tolerance would have missed every one of them."""
        payload = json.loads(ADSB_FIXTURE.read_text(encoding="utf-8"))
        low = [
            s
            for s in sightings_from(payload)
            if s.altitude_ft is not None and s.geometric_ft is not None and s.altitude_ft < 10_000
        ]
        gaps = sorted(s.geometric_ft - s.altitude_ft for s in low)
        assert len(gaps) == 3 and gaps[0] >= 400
        assert all(g > air_traffic.SAME_AIRCRAFT_FT for g in gaps)

    def test_an_ogn_relay_of_a_recorded_adsb_aircraft_is_drawn_once(self) -> None:
        """The P28A of the recorded adsb.lol cell, as OGN would relay it: its GNSS
        altitude, a few metres off, a second older."""
        payload = json.loads(ADSB_FIXTURE.read_text(encoding="utf-8"))
        adsb = nearby(sightings_from(payload), 40.3708, -3.7851)
        piper = next(a.sighting for a in adsb if a.sighting.type_code == "P28A")
        relay = _ogn(
            lat=piper.lat + 0.0005,
            lon=piper.lon,
            altitude_ft=piper.geometric_ft + 60,
            geometric_ft=piper.geometric_ft + 60,
            ground_speed_kt=piper.ground_speed_kt,
            seen_pos_s=(piper.seen_pos_s or 0) + 1,
        )
        merged = merge(adsb, nearby((relay,), 40.3708, -3.7851))
        assert len(merged) == len(adsb)
        assert [a.sighting.source for a in merged] == [ADSB] * len(adsb)

    def test_a_powered_duplicate_is_merged_and_the_adsb_copy_kept(self) -> None:
        merged = merge(_near(_s()), _near(_ogn(lat=40.3605)))
        assert [a.sighting.source for a in merged] == [ADSB]

    def test_a_glider_on_tow_next_to_its_tug_is_NEVER_merged(self) -> None:
        tug = _s(category="A1")
        glider = _ogn(lat=40.3601, category="B1")
        merged = merge(_near(tug), _near(glider))
        assert sorted(a.sighting.source for a in merged) == [ADSB, OGN]

    @pytest.mark.parametrize("category", sorted(air_traffic.NON_POWERED))
    def test_non_powered_traffic_is_never_merged_even_with_its_own_kind(self, category) -> None:
        """A gaggle in a thermal: two gliders, one heard by each network."""
        merged = merge(_near(_s(category=category)), _near(_ogn(lat=40.3601, category=category)))
        assert len(merged) == 2

    def test_a_gnss_gap_over_the_tolerance_is_two_aircraft(self) -> None:
        over = _ogn(geometric_ft=3450 + air_traffic.SAME_AIRCRAFT_FT + 1)
        assert len(merge(_near(_s()), _near(over))) == 2
        at = _ogn(geometric_ft=3450 + air_traffic.SAME_AIRCRAFT_FT)
        assert len(merge(_near(_s()), _near(at))) == 1

    def test_without_a_gnss_altitude_on_either_side_nothing_is_merged(self) -> None:
        assert len(merge(_near(_s(geometric_ft=None)), _near(_ogn()))) == 2
        assert len(merge(_near(_s()), _near(_ogn(geometric_ft=None)))) == 2

    def test_the_distance_allowance_grows_with_speed_times_the_age_gap(self) -> None:
        # ~1,1 km apart: too far for two positions of the same instant...
        far = _ogn(lat=40.36 + 0.01, seen_pos_s=1.0)
        assert len(merge(_near(_s()), _near(far))) == 2
        # ...but 90 kt for 8 s is 0,37 km, and 120 kt for 9 s is 0,56 km.
        late = _ogn(lat=40.36 + 0.007, seen_pos_s=10.0, ground_speed_kt=120.0)
        assert len(merge(_near(_s()), _near(late))) == 1

    def test_an_age_gap_over_ten_seconds_is_two_instants_not_two_copies(self) -> None:
        late = _ogn(seen_pos_s=1.0 + air_traffic.MAX_AGE_GAP_S + 0.5)
        assert len(merge(_near(_s()), _near(late))) == 2

    def test_the_answers_own_age_counts_in_the_gap(self) -> None:
        copy = _ogn()
        assert len(merge(_near(_s()), _near(copy), ogn_age_s=11)) == 2
        assert len(merge(_near(_s()), _near(copy), ogn_age_s=9)) == 1

    def test_each_sighting_is_in_at_most_one_pair_and_the_nearest_wins(self) -> None:
        one = _s(lat=40.3600)
        two = _s(lat=40.3620)
        relay = _ogn(lat=40.3601)
        merged = merge(_near(one, two), _near(relay))
        assert len(merged) == 2 and {a.sighting.source for a in merged} == {ADSB}

    def test_the_merged_list_is_nearest_first_across_sources(self) -> None:
        near_glider = _ogn(lat=40.369, category="B1")
        far_plane = _s(lat=40.30)
        merged = merge(_near(far_plane), _near(near_glider))
        assert [a.sighting.source for a in merged] == [OGN, ADSB]
        assert [a.distance_km for a in merged] == sorted(a.distance_km for a in merged)

    def test_no_source_is_ever_emptied_by_the_other(self) -> None:
        assert merge([], _near(_ogn())) == _near(_ogn())
        assert merge(_near(_s()), []) == _near(_s())

    def test_the_merge_rule_numbers(self) -> None:
        assert air_traffic.SAME_AIRCRAFT_KM == 0.3
        assert air_traffic.SAME_AIRCRAFT_FT == 300
        assert air_traffic.MAX_AGE_GAP_S == 10
        assert distance_km(40.36, -3.78, 40.3626, -3.78) <= air_traffic.SAME_AIRCRAFT_KM
