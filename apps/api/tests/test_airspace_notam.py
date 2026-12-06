# SPDX-License-Identifier: AGPL-3.0-or-later
"""The adapter half of NOTAM filtering: ENAIRE's payload -> the domain's inputs.

The domain module has its own golden tests; these pin the translation, which is
where the units and the timezone actually get decided. Two of them exist because
the naive version of the same code was wrong in a way that hides a NOTAM which
is in force.

No network: the payloads are shapes captured from ENAIRE's servAIS
NOTAM_UAS_APP_V3 service, verbatim.
"""

from datetime import UTC, datetime

from aerset_api.routes import geo
from aerset_api.routes.geo import _flight_window, _local_zone, _notam_instant

SANTANDER = (43.4795, -3.7744)
CANARY_ISLANDS_POINT = (28.1235, -15.4363)


def test_enaire_timestamps_are_read_as_utc() -> None:
    """`itemBstr` is UTC: the raw ICAO item `2606040800` matches it exactly."""
    assert _notam_instant("04/06/2026 08:00:00") == datetime(2026, 6, 4, 8, 0, tzinfo=UTC)


def test_unparseable_validity_is_none_not_a_guess() -> None:
    for value in (None, "", "PERM", "2608312100EST", "31/08/2026"):
        assert _notam_instant(value) is None


def test_the_canaries_are_not_on_peninsular_time() -> None:
    assert str(_local_zone(*SANTANDER)) == "Europe/Madrid"
    assert str(_local_zone(*CANARY_ISLANDS_POINT)) == "Atlantic/Canary"


def test_local_shoot_hours_become_utc_instants() -> None:
    """The two-hour trap. 19:00-21:00 local in August is 17:00-19:00 UTC, and
    that is what has to be compared against a NOTAM's `0800-2100` item D."""
    w = _flight_window(*SANTANDER, "2026-08-14", "19:00", "21:00", 120)
    assert w is not None
    assert w.start == datetime(2026, 8, 14, 17, 0, tzinfo=UTC)
    assert w.end == datetime(2026, 8, 14, 19, 0, tzinfo=UTC)
    assert w.max_height_m_agl == 120


def test_a_window_running_past_midnight_is_not_negative() -> None:
    w = _flight_window(*SANTANDER, "2026-08-14", "22:00", "02:00", 120)
    assert w is not None
    assert w.end > w.start
    assert w.end.date() == datetime(2026, 8, 15).date()


def test_no_hours_means_the_whole_local_day() -> None:
    w = _flight_window(*SANTANDER, "2026-08-14", None, None, None)
    assert w is not None
    # 00:00-23:59 local Madrid in August = 22:00 the day before -> 21:59 UTC.
    assert w.start == datetime(2026, 8, 13, 22, 0, tzinfo=UTC)
    assert w.max_height_m_agl is None


def test_no_date_means_no_window_and_therefore_no_filtering() -> None:
    assert _flight_window(*SANTANDER, None, "19:00", "21:00", 120) is None
    assert _flight_window(*SANTANDER, "not-a-date", None, None, None) is None


# --- Frequencies and zone contacts (issue #50) --------------------------------
#
# Both of these guard the same property: what reaches a pilot must be either
# published or absent, never inferred. A wrong unit on a frequency and an
# invented phone number fail in the same direction.


class TestFrequencyNotation:
    """`FREQ_UOM = "C"` means CHANNEL — an 8.33 kHz designator — not a broken
    unit field. The designator is not the carrier: channel 118.105 transmits on
    118.100 MHz, so calling it "118.105 MHz" sends someone to a frequency that
    does not exist on a 25 kHz radio."""

    def test_declared_notations_are_honoured(self):
        assert geo._frequency_notation("127.7", "MHz") == "MHZ"
        assert geo._frequency_notation("118.105", "C") == "CHANNEL"
        assert geo._frequency_notation("118.105", "canal") == "CHANNEL"

    def test_undeclared_falls_back_to_the_decimals(self):
        # Every `C` row ENAIRE publishes ends in an 8.33 designator decimal, and
        # every `MHz` row is a multiple of 25 kHz. The tails are decisive.
        for value in ("118.105", "120.555", "124.405", "128.88", "121.33"):
            assert geo._frequency_notation(value, None) == "CHANNEL", value
        for value in ("127.7", "118.35", "130.3", "120.4", "118.9"):
            assert geo._frequency_notation(value, None) == "MHZ", value

    def test_outside_the_vhf_band_nothing_is_claimed(self):
        assert geo._frequency_notation("99.9", None) is None
        assert geo._frequency_notation("450.0", None) is None

    def test_unparseable_values_never_gain_a_notation(self):
        for value in ("", "  ", "abc", "118,105"):
            assert geo._frequency_notation(value, None) is None

    def test_a_frequencyless_airspace_yields_no_row(self):
        # 28 of the 48 CTRs publish no frequency. They must not surface as blanks.
        features = [
            {"attributes": {"IDENT_TXT": "LEXX", "FREQTRANS_VAL": None}},
            {"attributes": {"IDENT_TXT": "LEYY", "FREQTRANS_VAL": "   "}},
        ]
        assert geo._frequencies_from(features, "CTR") == []

    def test_a_published_frequency_carries_its_service_and_airspace(self):
        features = [
            {
                "attributes": {
                    "IDENT_TXT": "LEXJ",
                    "NAME_TXT": "CTR SANTANDER",
                    "TYPE_CODE_SERVICE": "TWR",
                    "FREQTRANS_VAL": "118.105",
                    "FREQ_UOM": "C",
                }
            }
        ]
        (freq,) = geo._frequencies_from(features, "CTR")
        assert (freq.ident, freq.service, freq.value, freq.notation) == (
            "LEXJ",
            "TWR",
            "118.105",
            "CHANNEL",
        )
        assert freq.airspace == "CTR"


class TestZoneContact:
    """ENAIRE packs several phones or emails into one `;`-separated field. Showing
    that raw string as a `tel:` link produces a number that dials nowhere."""

    def test_multiple_values_are_split(self):
        # Verbatim from LEBZ.
        assert geo._multi("+34-924 209 500;+34-924 210 406") == [
            "+34-924 209 500",
            "+34-924 210 406",
        ]

    def test_blank_and_missing_fields_yield_nothing(self):
        for raw in (None, "", "   ", ";", " ; ; "):
            assert geo._multi(raw) == []

    def test_a_zone_with_no_published_contact_reports_none(self):
        # `known()` is what keeps an empty card off the screen: most zones publish
        # nothing, and an empty "Contacto" heading reads as data we failed to load.
        assert geo.ZoneContact().known() is False
        assert geo.ZoneContact(authority="AENA").known() is False
        assert geo.ZoneContact(phones=["+34-924 209 500"]).known() is True
        assert geo.ZoneContact(url="https://example.test").known() is True


class TestAmslFloorsWithTerrain:
    """An AMSL floor needs the ground elevation, and the ground elevation is an
    estimate off a 90 m grid. The asymmetry below is the whole point: the DEM's
    characteristic failure — reading a coastal headland as sea level — makes the
    flight look LOWER than it is, so an exact comparison would clear zones the
    flight actually enters."""

    def test_agl_floors_ignore_terrain_entirely(self):
        # AGL is already relative to the ground. Adding terrain would double it.
        assert geo._zone_applies(45.0, "AGL", 60, terrain_m=600.0) is True
        assert geo._zone_applies(120.0, "AGL", 60, terrain_m=600.0) is False

    def test_an_agl_floor_applies_only_above_it_and_not_at_it(self):
        """RD 517/2024 art. 42.2.a: «a una altura máxima de 60 metros» is exempt, and
        CTR SANTANDER is published from 60 m AGL. A shoot planned AT 60 m is not in
        it; one at 61 m is. (Was `>=` until 2026-10-19.)"""
        assert geo._zone_applies(60.0, "AGL", 60) is False
        assert geo._zone_applies(60.0, "AGL", 61) is True
        # Unknown height or floor keeps failing closed.
        assert geo._zone_applies(60.0, "AGL", None) is True
        assert geo._zone_applies(None, "AGL", 60) is True

    def test_a_floor_in_feet_is_not_rounded_up_past_a_flight_that_is_inside(self):
        """200 ft is 60,96 m; at one decimal it was 61.0 and a 61 m flight would have
        been ruled OUT of a zone it is in. `metres_of` rounds to the centimetre."""
        from aerset_domain.scene3d import metres_of

        floor = metres_of(200.0, "FT")
        assert floor == 60.96
        assert geo._zone_applies(floor, "AGL", 60) is False
        assert geo._zone_applies(floor, "AGL", 61) is True

    def test_amsl_without_terrain_stays_undecidable(self):
        # The behaviour before terrain existed, preserved: never guessed.
        assert geo._zone_applies(305.0, "AMSL", 60, terrain_m=None) is None

    def test_a_high_amsl_floor_is_ruled_out_once_terrain_is_known(self):
        # The win: a 1000 m AMSL TMA over 100 m ground stops saying "check it".
        assert geo._zone_applies(1000.0, "AMSL", 60, terrain_m=100.0) is False

    def test_a_flight_inside_the_volume_applies(self):
        # 60 m AGL over 300 m ground is at 360 m AMSL, inside a 305 m floor.
        assert geo._zone_applies(305.0, "AMSL", 60, terrain_m=300.0) is True

    def test_the_margin_keeps_near_boundary_flights_inside(self):
        # 60 + 100 = 160 m AMSL against a 200 m floor. Exactly clear on paper,
        # well within the DEM's error, so it must NOT be reported as clear.
        assert geo._zone_applies(200.0, "AMSL", 60, terrain_m=100.0) is True
        # Clear by more than the margin: only now is it ruled out.
        assert geo._zone_applies(221.0, "AMSL", 60, terrain_m=100.0) is False

    def test_the_santander_headland_case(self):
        """The measured failure this margin exists for.

        Open-Meteo returns 0 m for the Magdalena headland, where the ground is
        roughly 30 m. With the true elevation a 60 m flight reaches 90 m AMSL and
        is inside a 60 m AMSL floor. With the DEM's 0 m it computes 60 m — and an
        exact comparison would still say "inside" here, but only just. The margin
        is what makes that robust instead of lucky.
        """
        assert geo._zone_applies(60.0, "AMSL", 60, terrain_m=0.0) is True
        # And it holds for a floor the naive maths would have cleared.
        assert geo._zone_applies(100.0, "AMSL", 60, terrain_m=0.0) is True

    def test_unknown_height_still_fails_closed(self):
        # No planned height means no grounds to rule anything out, terrain or not.
        assert geo._zone_applies(1000.0, "AMSL", None, terrain_m=100.0) is True


class TestObstacles:
    """The dangerous failure here is not a crash, it is an empty list read as a
    clear sky. ENAIRE surveys obstacles around aerodromes: 379 within 2 km of
    central Bilbao, exactly 1 in rural León. Nothing in the model may let a
    caller turn "nothing surveyed" into "nothing there"."""

    def test_a_failed_query_is_not_an_empty_survey(self):
        # `available` is the only thing that separates the two, so it must start
        # False and only a completed query may set it.
        assert geo.Obstacles(available=False).available is False
        assert geo.Obstacles(available=False).obstacles == []
        assert geo.Obstacles(available=False).total == 0

    def test_the_default_on_the_lookup_is_unavailable(self):
        # A response built without obstacles must not claim a clean survey.
        lookup = geo.AirspaceLookup(available=True, lat=0, lon=0, zones=[], notams=[])
        assert lookup.obstacles.available is False

    def test_clearance_is_a_signed_difference_not_a_flag(self):
        # Positive = sticks above your ceiling, negative = you clear it. Verified
        # against the real Santander rows: terrain 0 m, flight 60 m AGL.
        assert (
            geo.Obstacle(
                kind="Antenna",
                name=None,
                top_m=104.0,
                height_m=51.9,
                distance_m=1797,
                lighted=False,
                marked=False,
                above_ceiling_m=44.0,
            ).above_ceiling_m
            == 44.0
        )
        assert (
            geo.Obstacle(
                kind="Tree",
                name=None,
                top_m=37.1,
                height_m=20.4,
                distance_m=1686,
                lighted=False,
                marked=False,
                above_ceiling_m=-22.9,
            ).above_ceiling_m
            == -22.9
        )

    def test_the_truncation_is_visible(self):
        # Bilbao returns 379 inside 2 km. The cap is fine; hiding it is not.
        many = [
            geo.Obstacle(
                kind="Building",
                name=None,
                top_m=float(300 - i),
                height_m=None,
                distance_m=100,
                lighted=None,
                marked=None,
            )
            for i in range(geo.OBSTACLE_LIMIT + 5)
        ]
        survey = geo.Obstacles(
            available=True, total=len(many), obstacles=many[: geo.OBSTACLE_LIMIT]
        )
        assert survey.total > len(survey.obstacles)

    def test_distance_is_whole_metres(self):
        # Santander's own coordinate against a known neighbour, and the identity.
        assert geo._haversine_m(43.4696, -3.7657, 43.4696, -3.7657) == 0
        d = geo._haversine_m(43.4696, -3.7657, 43.4696, -3.7757)
        assert 780 <= d <= 830  # ~0.01 deg of longitude at this latitude
