# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alerts of «Rodando», said in the reader's language (issue #341).

This is the EDGE of `aerset_domain.live_alerts`, the way `viability_notes.py` is
the edge of `viability.py`: that module decides the alerts and answers with keys
and facts, and it is listed in `test_i18n_frontier.py::NORMATIVE_SURFACES`, so it
cannot import a catalogue. This one can, and its whole job is to.

**What is interpolated is data**: numbers are formatted here with the reader's
marks (`2,5 km`, `1.500 pies`; `2.5 km`, `1,500 ft`), a NOTAM's identifier and its
item F go verbatim, and NOAA's G rung is NOAA's. A reason with no field in the
catalogue is printed as its own key rather than raising — a live view failing to
answer over one word is the worse failure — and `test_live_alerts.py` crosses both
vocabularies so that fallback is never reached.
"""

from __future__ import annotations

from aerset_domain.language import Locale
from aerset_domain.live_alerts import Alert, AlertReason, cardinal
from aerset_domain.messages import live_messages
from aerset_domain.messages.shapes import LiveAlertMessages

_FACTORS = {"WIND": "factor_wind", "GUSTS": "factor_gusts", "WIND_ALOFT": "factor_wind_aloft"}
_SOURCES = {
    "traffic": "source_traffic",
    "weather": "source_weather",
    "notam": "source_notam",
    "kp": "source_kp",
}


def field_of(reason: AlertReason) -> str:
    """The catalogue field that holds a reason's sentence: the key without its prefix."""
    return reason.value.removeprefix("live.").replace(".", "_")


def number(value: float | None, t: LiveAlertMessages, *, decimals: int = 1) -> str:
    """A figure with the reader's marks, trailing zero dropped (`3`, `2,5`, `10,7`)."""
    if value is None:
        return "—"
    text = f"{value:,.{decimals}f}"
    if decimals and "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", "\x00").replace(".", t.decimal_mark).replace("\x00", t.thousands_mark)


def _feet(value: int, t: LiveAlertMessages) -> str:
    """Feet to the nearest hundred: a transponder's figure is not better than that."""
    return number(round(value / 100) * 100, t, decimals=0)


def _altitude(facts, t: LiveAlertMessages) -> str:
    feet = facts.get("altitude_ft")
    if feet is None:
        return t.altitude_unknown
    template = (
        t.altitude_geometric if facts.get("altitude_kind") == "geometric" else t.altitude_pressure
    )
    return template.format(feet=_feet(int(feet), t))


def _age(seconds: int | None, t: LiveAlertMessages) -> str:
    if seconds is None:
        return "—"
    if seconds < 120:
        return t.age_seconds.format(n=seconds)
    if seconds < 2 * 3600:
        return t.age_minutes.format(n=round(seconds / 60))
    return t.age_hours.format(n=round(seconds / 3600))


def _limit(facts, t: LiveAlertMessages) -> str:
    limit = number(facts.get("limit_ms"), t)
    aircraft = facts.get("aircraft")
    if facts.get("own_limit") and aircraft:
        return t.limit_named.format(aircraft=aircraft, limit=limit)
    if facts.get("own_limit"):
        return t.limit_own.format(limit=limit)
    return t.limit_generic.format(limit=limit)


def _notam(facts, t: LiveAlertMessages) -> tuple[str, str]:
    name = facts.get("notam_id") or t.notam_unnamed
    floor = facts.get("floor_text")
    return str(name), (t.notam_floor.format(floor=floor) if floor else "")


def sentence(alert: Alert, locale: Locale) -> str:
    """The sentence for one alert, in this language."""
    t = live_messages(locale)
    facts = alert.facts
    reason = alert.reason
    template = getattr(t, field_of(reason), None)
    if template is None:  # pragma: no cover - crossed by test_live_alerts.py
        return reason.value
    if reason in (AlertReason.TRAFFIC_APPROACHING, AlertReason.TRAFFIC_TRACK_UNKNOWN):
        direction = getattr(t, f"direction_{cardinal(float(facts.get('bearing_deg') or 0))}")
        return template.format(
            distance=number(facts.get("distance_km"), t),
            direction=direction,
            altitude=_altitude(facts, t),
        )
    if reason in (AlertReason.WIND_NOW, AlertReason.WIND_NEXT_HOUR):
        factor_field = _FACTORS.get(str(facts.get("factor")), "factor_wind")
        factor = getattr(t, factor_field).format(height=facts.get("height_m") or "—")
        return template.format(
            factor=factor,
            measured=number(facts.get("measured_ms"), t),
            limit=_limit(facts, t),
            hour=facts.get("hour") or "—",
        )
    if reason == AlertReason.NOTAM_ACTIVE:
        name, floor = _notam(facts, t)
        text = template.format(notam=name, floor=floor)
        if not facts.get("schedule_known", True):
            text += t.notam_schedule_unknown
        return text
    if reason == AlertReason.NOTAM_SOON:
        name, floor = _notam(facts, t)
        return template.format(
            notam=name,
            floor=floor,
            minutes=facts.get("minutes"),
            clock=facts.get("clock") or "—",
        )
    if reason in (AlertReason.LIGHT_SUNSET, AlertReason.LIGHT_CIVIL_DUSK):
        return template.format(minutes=facts.get("minutes"), clock=facts.get("clock") or "—")
    if reason == AlertReason.KP_STORM:
        kp = facts.get("kp")
        # NOAA's own digits, with the reader's mark (the `viability_notes._kp` rule).
        kp_text = "—" if kp is None else f"{kp:g}".replace(".", t.decimal_mark)
        return template.format(scale=facts.get("scale"), kp=kp_text)
    if reason in (AlertReason.DATA_STALE, AlertReason.DATA_UNAVAILABLE):
        source = getattr(t, _SOURCES.get(str(facts.get("source")), "source_weather"))
        return template.format(source=source, age=_age(facts.get("age_s"), t))
    return template
