# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every alert reaches the wire with its REASON and its facts TYPED (#341).

The live view's voice has two registers —natural language and ICAO phraseology—
and it composes its phrase from `reason` + `facts`, not from `message`. So the
contract is: every `AlertReason` the engine can produce goes through `alert_out`
in both languages, and every fact it carries is a declared field of
`LiveAlertFactsOut` (`extra="forbid"`: a new fact without a field is red here, not
silently dropped on the wire). Pure: no database, no provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from aerset_api.routes.live import LiveAlertFactsOut, alert_out, client_alerts
from aerset_domain import live_alerts as la
from aerset_domain.language import LOCALES, Locale

NOW = datetime(2026, 10, 1, 18, 0, tzinfo=UTC)


def _every_alert() -> list[la.Alert]:
    closing = la.TrafficContact(
        distance_km=1.4,
        bearing_deg=2.0,
        altitude_ft=1500,
        altitude_kind="pressure",
        track_deg=182.0,
        ground_speed_kt=95.4,
        category="A1",
        age_s=3,
    )
    no_track = la.TrafficContact(
        distance_km=3.0, bearing_deg=90.0, altitude_ft=None, altitude_kind=None, track_deg=None
    )
    wind = la.WindReading(
        when="now",
        hour="18:00",
        wind_ms=12.0,
        gusts_ms=15.0,
        wind_aloft_ms=16.0,
        aloft_height_m=120,
        stop_factors=("GUSTS", "WIND"),
        wind_limit_ms=10.7,
        gust_limit_ms=12.0,
        own_limit=True,
        aircraft="Mavic 3 Pro",
    )
    alerts: list[la.Alert] = [
        *la.traffic_alerts(la.TrafficFacts(available=True, contacts=(closing,), ground_ft=0)),
        *la.traffic_alerts(la.TrafficFacts(available=True, contacts=(no_track,), ground_ft=0)),
        *la.traffic_alerts(la.TrafficFacts(available=False)),
        *(a for a in (la._wind_alert(wind),) if a is not None),
        *(
            a
            for a in (la._wind_alert(la.WindReading(**{**wind.__dict__, "when": "next_hour"})),)
            if a is not None
        ),
        *la.notam_alerts(
            la.NotamFacts(
                available=True,
                notams=(
                    la.NotamLive(
                        notam_id="E1234/26",
                        key_id="E1234/26",
                        active_now=True,
                        activates_at=None,
                        floor_text="SFC",
                        schedule_known=False,
                    ),
                    la.NotamLive(
                        notam_id="E5678/26",
                        key_id="E5678/26",
                        active_now=False,
                        activates_at=NOW + timedelta(minutes=12),
                        floor_text=None,
                        activates_clock="20:12",
                    ),
                ),
            ),
            NOW,
        ),
        *la.light_alerts(
            la.LightFacts(
                available=True,
                sunset=NOW + timedelta(minutes=8),
                civil_dusk=NOW + timedelta(minutes=25),
                sunset_clock="20:08",
                civil_dusk_clock="20:25",
            ),
            NOW,
        ),
        *la.kp_alerts(la.KpFacts(available=True, kp=6.33, scale="G2")),
        *la.data_alerts(
            (
                la.SourceHealth(source="weather", available=True, age_s=99_999),
                la.SourceHealth(source="notam", available=False),
            )
        ),
    ]
    return alerts


@pytest.mark.parametrize("locale", LOCALES)
def test_every_reason_reaches_the_wire_with_typed_facts(locale: Locale) -> None:
    alerts = _every_alert()
    served = [alert_out(alert, locale) for alert in alerts] + client_alerts(locale)
    reasons = {out.reason for out in served}
    assert reasons == {reason.value for reason in la.AlertReason}, (
        "a reason the engine can produce is not exercised here; add it so its facts "
        "are proven to fit LiveAlertFactsOut"
    )
    for out in served:
        assert out.message and not out.message.startswith("live.")
        assert isinstance(out.facts, LiveAlertFactsOut)


def test_the_traffic_facts_carry_what_a_phraseology_needs() -> None:
    approaching, unknown = _every_alert()[:2]
    first = alert_out(approaching, "es")
    assert first.reason == "live.traffic.approaching"
    assert first.facts.sector == "n"
    assert first.facts.closing is True
    assert first.facts.distance_km == 1.4
    assert first.facts.altitude_ft == 1500
    assert first.facts.altitude_kind == "pressure"
    assert first.facts.track_deg == 182
    assert first.facts.ground_speed_kt == 95
    second = alert_out(unknown, "es")
    assert second.reason == "live.traffic.track_unknown"
    assert second.facts.closing is None
    assert second.facts.sector == "e"
    assert second.facts.altitude_ft is None


def test_the_facts_cannot_carry_an_identity() -> None:
    """#296: the traffic layer holds no registration, callsign, ICAO address or squawk."""
    forbidden = {"registration", "callsign", "flight", "hex", "icao", "squawk", "r", "emergency"}
    assert not forbidden & set(LiveAlertFactsOut.model_fields)


def test_a_fact_without_a_field_is_refused_rather_than_dropped() -> None:
    with pytest.raises(ValueError, match="extra"):
        LiveAlertFactsOut(**{"callsign": "IBE1234"})
