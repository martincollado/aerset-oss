# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alert engine of «Rodando» (#341): pure, deterministic, and it never grants.

Every threshold of `aerset_domain.live_alerts` is pinned from BOTH sides — the
case that must raise and the case that must not — so loosening or dropping a
condition turns something red (the probes are named `test_probe_*`). The words are
crossed against the catalogue in both directions and every composed sentence goes
through the #223 constructions of both languages.
"""

from __future__ import annotations

import ast
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aerset_domain import live_alerts as la
from aerset_domain.language import LOCALES
from aerset_domain.live_alert_notes import field_of, number, sentence
from aerset_domain.messages import LIVE, live_messages
from aerset_domain.no_promises import FORBIDDEN_BY_LOCALE
from aerset_domain.user_features import FEATURES

NOW = datetime(2026, 10, 1, 16, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[3]


def _contact(**overrides) -> la.TrafficContact:
    base = {
        "distance_km": 3.0,
        # The aircraft is to the NORTH of the point…
        "bearing_deg": 0.0,
        "altitude_ft": 1500,
        "altitude_kind": "pressure",
        # …flying SOUTH, towards it.
        "track_deg": 180.0,
        "ground_speed_kt": 90.0,
    }
    return la.TrafficContact(**(base | overrides))


def _traffic(*contacts, ground_ft: float | None = 0.0, available: bool = True):
    return la.traffic_alerts(
        la.TrafficFacts(available=available, contacts=tuple(contacts), ground_ft=ground_ft)
    )


# --- traffic ------------------------------------------------------------------------


def test_an_aircraft_closing_inside_the_box_is_announced() -> None:
    (alert,) = _traffic(_contact())
    assert alert.key == "traffic.approaching"
    assert alert.type is la.AlertType.TRAFFIC and alert.priority == 1
    assert alert.reason is la.AlertReason.TRAFFIC_APPROACHING
    assert alert.severity is la.Severity.CAUTION
    assert alert.facts["distance_km"] == 3.0 and alert.facts["altitude_ft"] == 1500


def test_the_owners_example_sentence_is_the_one_composed() -> None:
    (alert,) = _traffic(_contact())
    assert sentence(alert, "es") == (
        "Tráfico visible a 3 km al norte, 1.500 pies, acercándose. "
        "No todo el tráfico emite su posición."
    )
    assert sentence(alert, "en") == (
        "Visible traffic 3 km to the north, 1,500 ft, approaching. "
        "Not all traffic broadcasts its position."
    )


def test_probe_an_aircraft_flying_AWAY_is_not_announced() -> None:
    """Red if the closing condition is dropped: north of the point, flying north."""
    assert _traffic(_contact(track_deg=0.0)) == ()


def test_probe_beyond_five_km_is_not_announced() -> None:
    assert _traffic(_contact(distance_km=5.01)) == ()
    assert _traffic(_contact(distance_km=5.0)) != ()


def test_probe_above_the_band_over_KNOWN_ground_is_not_announced() -> None:
    assert _traffic(_contact(altitude_ft=3001), ground_ft=0.0) == ()
    assert _traffic(_contact(altitude_ft=3000), ground_ft=0.0) != ()


def test_the_band_is_measured_from_the_ground_at_the_point() -> None:
    """A shoot at 1.500 m (4.921 ft): an aircraft at 6.000 ft is 1.079 ft above it."""
    assert _traffic(_contact(altitude_ft=6000), ground_ft=4921.0) != ()
    assert _traffic(_contact(altitude_ft=8000), ground_ft=4921.0) == ()


def test_unknown_ground_or_unknown_altitude_never_rules_an_aircraft_out() -> None:
    assert _traffic(_contact(altitude_ft=9000), ground_ft=None) != ()
    (alert,) = _traffic(_contact(altitude_ft=None))
    assert "altitud desconocida" in sentence(alert, "es")


def test_an_unknown_track_is_announced_saying_so() -> None:
    (alert,) = _traffic(_contact(track_deg=None))
    assert alert.reason is la.AlertReason.TRAFFIC_TRACK_UNKNOWN
    assert alert.key == "traffic.approaching"
    assert "rumbo desconocido" in sentence(alert, "es")


def test_closer_than_two_km_is_a_warning_and_the_nearest_speaks() -> None:
    (alert,) = _traffic(
        _contact(distance_km=4.0), _contact(distance_km=1.5, bearing_deg=90.0, track_deg=270.0)
    )
    assert alert.severity is la.Severity.WARNING
    assert alert.facts["distance_km"] == 1.5 and alert.facts["count"] == 2
    assert "al este" in sentence(alert, "es")


@pytest.mark.parametrize(
    ("bearing", "track", "expected"),
    [
        (350.0, 175.0, True),  # across north: towards the point
        (10.0, 185.0, True),
        (90.0, 269.0, True),
        (90.0, 0.0, False),  # perpendicular: not closing
        (90.0, 90.0, False),  # straight away
    ],
)
def test_closing_arithmetic_across_north(bearing, track, expected) -> None:
    contact = _contact(bearing_deg=bearing, track_deg=track)
    assert la.closing(contact) is expected


def test_no_network_answering_is_a_data_alert_never_an_empty_sky() -> None:
    (alert,) = _traffic(available=False)
    assert alert.key == "data.unavailable:traffic" and alert.type is la.AlertType.DATA
    assert "no ha podido consultarse" in sentence(alert, "es")


# --- wind ---------------------------------------------------------------------------


def _reading(when: str = "now", stop=("GUSTS",), **overrides) -> la.WindReading:
    base = {
        "when": when,
        "hour": "16:00",
        "wind_ms": 8.0,
        "gusts_ms": 13.4,
        "wind_aloft_ms": 9.0,
        "aloft_height_m": 120,
        "stop_factors": tuple(stop),
        "wind_limit_ms": 10.7,
        "gust_limit_ms": 10.7,
        "own_limit": True,
        "aircraft": "DJI Mini 4 Pro",
    }
    return la.WindReading(**(base | overrides))


def _wind(*readings) -> tuple[la.Alert, ...]:
    return la.evaluate(la.LiveInputs(now=NOW, wind=la.WindFacts(True, tuple(readings))))


def test_gusts_over_the_aircrafts_limit_now_are_a_warning() -> None:
    (alert,) = _wind(_reading())
    assert alert.key == "wind.now" and alert.severity is la.Severity.WARNING
    assert alert.facts["factor"] == "GUSTS" and alert.facts["measured_ms"] == 13.4
    assert sentence(alert, "es") == (
        "Previsión de Open-Meteo para esta hora: rachas de 13,4 m/s, por encima del "
        "límite de DJI Mini 4 Pro (10,7 m/s)."
    )


def test_the_next_hour_is_a_caution_with_its_clock() -> None:
    (alert,) = _wind(_reading(when="next_hour", stop=("WIND_ALOFT",), hour="17:00"))
    assert alert.key == "wind.next_hour" and alert.severity is la.Severity.CAUTION
    text = sentence(alert, "en")
    assert "(17:00)" in text and "wind aloft (120 m) of 9 m/s" in text


def test_probe_a_hour_with_no_STOP_raises_nothing() -> None:
    """The engine reads `assess`'s STOP factors; a CAUTION or a rain STOP is not wind."""
    assert _wind(_reading(stop=())) == ()
    assert _wind(_reading(stop=("RAIN",))) == ()


def test_the_generic_limit_is_named_as_generic() -> None:
    (alert,) = _wind(_reading(own_limit=False, aircraft=None, gust_limit_ms=12.0))
    assert "límite genérico (12 m/s)" in sentence(alert, "es")


# --- NOTAM --------------------------------------------------------------------------


def _notam(**overrides) -> la.NotamLive:
    base = {
        "notam_id": "E1234/26",
        "key_id": "E1234/26",
        "active_now": False,
        "activates_at": None,
        "floor_text": "GND",
        "activates_clock": "18:20",
    }
    return la.NotamLive(**(base | overrides))


def _notams(*items) -> tuple[la.Alert, ...]:
    return la.evaluate(la.LiveInputs(now=NOW, notam=la.NotamFacts(True, tuple(items))))


def test_an_active_notam_is_announced_by_its_own_key() -> None:
    (alert,) = _notams(_notam(active_now=True))
    assert alert.key == "notam.active:E1234/26"
    assert sentence(alert, "es") == (
        "NOTAM E1234/26 activo ahora en este punto desde GND. Consulta su texto."
    )


def test_an_unreadable_schedule_is_said() -> None:
    (alert,) = _notams(_notam(active_now=True, schedule_known=False))
    assert "lo tratamos como activo" in sentence(alert, "es")


def test_probe_a_notam_activating_in_thirty_minutes_yes_thirty_one_no() -> None:
    (alert,) = _notams(_notam(activates_at=NOW + timedelta(minutes=30)))
    assert alert.key == "notam.soon:E1234/26" and alert.facts["minutes"] == 30
    assert "se activa en 30 min (18:20)" in sentence(alert, "es")
    assert _notams(_notam(activates_at=NOW + timedelta(minutes=31))) == ()


def test_a_notam_without_id_keeps_a_stable_key() -> None:
    one = la.notam_key_id(None, "01/10/2026 08:00:00", "GND", "texto")
    two = la.notam_key_id(None, "01/10/2026 08:00:00", "GND", "texto")
    assert one == two and one.startswith("h")
    assert la.notam_key_id(" E1/26 ", None, None, None) == "E1/26"


# --- light --------------------------------------------------------------------------


def _light(minutes_to_sunset: float, minutes_to_dusk: float) -> tuple[la.Alert, ...]:
    return la.evaluate(
        la.LiveInputs(
            now=NOW,
            light=la.LightFacts(
                available=True,
                sunset=NOW + timedelta(minutes=minutes_to_sunset),
                civil_dusk=NOW + timedelta(minutes=minutes_to_dusk),
                sunset_clock="16:30",
                civil_dusk_clock="17:00",
            ),
        )
    )


def test_probe_thirty_and_ten_minutes_each_have_their_key() -> None:
    assert _light(31, 61) == ()
    (thirty,) = _light(30, 60)
    assert thirty.key == "light.sunset.30" and thirty.severity is la.Severity.ADVISORY
    assert sentence(thirty, "es") == "Faltan 30 min para la puesta de sol (16:30)."
    ten, dusk = _light(9.5, 28)
    assert ten.key == "light.sunset.10" and ten.severity is la.Severity.CAUTION
    assert dusk.key == "light.civil_dusk.30"
    assert sentence(dusk, "en") == "28 min to the end of civil twilight (17:00)."


def test_a_passed_sunset_raises_nothing() -> None:
    assert _light(-1, -1) == ()


# --- Kp and data --------------------------------------------------------------------


def test_probe_kp_only_on_noaas_storm_scale() -> None:
    quiet = la.LiveInputs(now=NOW, kp=la.KpFacts(available=True, kp=4.67, scale=None))
    assert la.evaluate(quiet) == ()
    (alert,) = la.evaluate(
        la.LiveInputs(now=NOW, kp=la.KpFacts(available=True, kp=6.33, scale="G2"))
    )
    assert alert.key == "kp.storm:G2"
    assert "tormenta G2 (Kp 6,33)" in sentence(alert, "es")


def test_probe_a_source_past_its_age_is_stale_and_one_below_is_not() -> None:
    limit = la.STALE_AFTER_S["weather"]
    ok = la.LiveInputs(now=NOW, sources=(la.SourceHealth("weather", True, limit),))
    assert la.evaluate(ok) == ()
    (alert,) = la.evaluate(
        la.LiveInputs(now=NOW, sources=(la.SourceHealth("weather", True, limit + 1),))
    )
    assert alert.key == "data.stale:weather"
    assert sentence(alert, "es") == "La previsión lleva 2 h sin actualizarse: puede no ser actual."


def test_the_client_decides_the_connection_loss_and_the_key_is_one() -> None:
    assert la.CONNECTION_LOST_KEY == "data.connection_lost"
    alert = la.Alert(
        key=la.CONNECTION_LOST_KEY,
        type=la.AlertType.DATA,
        reason=la.AlertReason.DATA_CONNECTION_LOST,
        severity=la.Severity.CAUTION,
        source=la.Source.AERSET,
    )
    assert "Sin conexión con Aerset" in sentence(alert, "es")


# --- order and policy -------------------------------------------------------------------


def test_the_list_is_in_the_owners_order_then_severity() -> None:
    alerts = la.evaluate(
        la.LiveInputs(
            now=NOW,
            wind=la.WindFacts(True, (_reading(when="next_hour"), _reading())),
            notam=la.NotamFacts(True, (_notam(active_now=True),)),
            light=la.LightFacts(True, sunset=NOW + timedelta(minutes=5), sunset_clock="16:05"),
            kp=la.KpFacts(True, 5.0, "G1"),
            sources=(la.SourceHealth("notam", False),),
        )
    )
    assert [a.type.value for a in alerts] == ["wind", "wind", "notam", "light", "kp", "data"]
    assert [a.key for a in alerts[:2]] == ["wind.now", "wind.next_hour"]


def test_the_policy_covers_every_type_and_the_order_is_the_owners() -> None:
    assert set(la.PRIORITY) == set(la.AlertType) == set(la.REPEAT_AFTER_S)
    assert sorted(la.AlertType, key=la.PRIORITY.get) == [
        la.AlertType.TRAFFIC,
        la.AlertType.WIND,
        la.AlertType.NOTAM,
        la.AlertType.LIGHT,
        la.AlertType.KP,
        la.AlertType.DATA,
    ]


def test_now_must_carry_its_zone() -> None:
    with pytest.raises(ValueError):
        la.LiveInputs(now=datetime(2026, 10, 1, 16, 0))


# --- the catalogue, both directions, and #223 -------------------------------------------


_HELPERS = {
    "decimal_mark",
    "thousands_mark",
    "altitude_pressure",
    "altitude_geometric",
    "altitude_unknown",
    "factor_wind",
    "factor_gusts",
    "factor_wind_aloft",
    "limit_named",
    "limit_own",
    "limit_generic",
    "notam_unnamed",
    "notam_floor",
    "notam_schedule_unknown",
    "source_traffic",
    "source_weather",
    "source_notam",
    "source_kp",
    "age_seconds",
    "age_minutes",
    "age_hours",
    "disclaimer",
    "frequencies_verify",
    "logbook_notes",
    "logbook_proposal",
}


def test_every_reason_has_its_sentence_and_every_sentence_its_reason() -> None:
    fields = set(LIVE["es"].__dataclass_fields__)
    reasons = {field_of(r) for r in la.AlertReason}
    directions = {f for f in fields if f.startswith("direction_")}
    assert reasons <= fields
    assert fields - reasons - directions == _HELPERS
    assert {d.removeprefix("direction_") for d in directions} == {
        "n",
        "ne",
        "e",
        "se",
        "s",
        "sw",
        "w",
        "nw",
    }


def _every_alert() -> list[la.Alert]:
    out = [
        *_traffic(_contact()),
        *_traffic(_contact(track_deg=None, altitude_ft=None)),
        *_traffic(_contact(altitude_kind="geometric")),
        *_traffic(available=False),
        *_wind(_reading(), _reading(when="next_hour", stop=("WIND",), own_limit=False)),
        *_notams(_notam(active_now=True, schedule_known=False, notam_id=None, floor_text=None)),
        *_notams(_notam(activates_at=NOW + timedelta(minutes=5))),
        *_light(8, 25),
        *la.kp_alerts(la.KpFacts(True, 7.0, "G3")),
        *la.data_alerts((la.SourceHealth("kp", False), la.SourceHealth("notam", True, 99999))),
        la.Alert(
            key=la.CONNECTION_LOST_KEY,
            type=la.AlertType.DATA,
            reason=la.AlertReason.DATA_CONNECTION_LOST,
            severity=la.Severity.CAUTION,
            source=la.Source.AERSET,
        ),
    ]
    assert {a.reason for a in out} == set(la.AlertReason), "the sweep covers every reason"
    return out


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_no_composed_sentence_grants_a_permission_or_closes_a_set(locale: str) -> None:
    forbidden = FORBIDDEN_BY_LOCALE[locale]
    t = live_messages(locale)
    texts = [sentence(a, locale) for a in _every_alert()]
    texts += [t.disclaimer, t.frequencies_verify, t.logbook_proposal]
    texts.append(t.logbook_notes.format(start="10:00", end="12:00", alerts=3, marks=12))
    for text in texts:
        assert "{" not in text and "}" not in text, text
        for name, (pattern, _destination) in forbidden.items():
            assert not re.search(pattern, text, re.IGNORECASE), f"{name}: {text}"


def test_the_traffic_sentence_always_says_what_the_layer_cannot_see() -> None:
    for alert in _every_alert():
        if alert.type is la.AlertType.TRAFFIC:
            assert "No todo el tráfico emite su posición" in sentence(alert, "es")
            assert "Not all traffic broadcasts its position" in sentence(alert, "en")


def test_numbers_carry_the_readers_marks() -> None:
    assert number(2.5, LIVE["es"]) == "2,5" and number(2.5, LIVE["en"]) == "2.5"
    assert number(3.0, LIVE["es"]) == "3"
    assert number(1500, LIVE["es"], decimals=0) == "1.500"
    assert number(1500, LIVE["en"], decimals=0) == "1,500"


def test_the_feature_vocabulary_is_the_migrations() -> None:
    """`user_features.FEATURES` against the literal the `CHECK` of 0149 is built from."""
    migration = ROOT / "apps/api/alembic/versions/0149_live_mode_is_switched_on_per_account.py"
    tree = ast.parse(migration.read_text())
    literal = next(
        ast.literal_eval(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_VOCABULARY" for t in node.targets)
    )
    assert tuple(literal) == FEATURES
