# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alerts of «Rodando», decided DETERMINISTICALLY (issue #341, phase 2).

PURE, like the permit engine, `flight_conditions` and `viability`: no I/O and no
clock — `now` is an INPUT. It takes what the live view already knows (the traffic
around the point, the forecast for this hour and the next against the aircraft's
limit, the NOTAM active now and the next one to activate, the light, NOAA's Kp and
the health of each source) and answers with a list of ALERTS: a stable key, a
priority, a severity, the facts a sentence needs and the source that said it.

It answers with KEYS and FACTS and never with words. The sentences are composed at
the edge by `live_alert_notes.py` from the `LiveAlertMessages` catalogue (es/en),
and this module is listed in `test_i18n_frontier.py::NORMATIVE_SURFACES` so it
cannot import a catalogue: an alert that changed with the reader's language would
be an alert about a sky nobody chose.

## It ADVISES and never grants (#223), and it is NOT collision avoidance

Every alert is «our sources say X, now». None says a flight may continue, none says
the sky is clear, and the absence of an alert is not a statement about anything:
the traffic layer only sees what broadcasts its position (adsb.lol + the Open
Glider Network, #296/#304), the wind is a FORECAST, and the NOTAM list is what
ENAIRE publishes for the point. The traffic sentence always carries its other half
(«No todo el tráfico emite su posición»).

## The six types, in the owner's order (that order IS the priority)

1. **traffic** — an aircraft within `TRAFFIC_RADIUS_KM` (5 km) and `TRAFFIC_BAND_FT`
   (3.000 ft) of the point, CLOSING on it: the angle between its track and the
   bearing from it to the point is under `CLOSING_ANGLE_DEG`, i.e. the range is
   decreasing. **An unknown track or an unknown altitude does not rule it out** —
   an aircraft that cannot be excluded is announced, saying what is unknown. The
   band is measured from the GROUND at the point (`ground_ft`, the forecast's own
   elevation): pressure altitude over sea level would hide every aircraft over a
   shoot at 1.500 m. With the ground unknown, no altitude is ruled out (the layer's
   own FL100 ceiling still applies upstream).
2. **wind** — this hour's or the next hour's forecast with a factor over the
   aircraft's limit: exactly the STOP factors `flight_conditions.assess` already
   put on that hour (`ForecastHour.stop_factors`). Nothing is judged twice.
3. **notam** — a NOTAM active NOW at the point and height, and one that activates
   within `NOTAM_LEAD_MIN` (30 min). Both through `notam.assess_notam`; a schedule
   it cannot read keeps the NOTAM active (fail closed), and says so.
4. **light** — 30 and 10 minutes before sunset and before the end of civil twilight
   (`LIGHT_THRESHOLDS_MIN`). It informs: whether the flight is a night operation is
   the shoot's `is_night`, set by a person (#279).
5. **kp** — NOAA's G-scale says «storm» (G1 or above). Our threshold is NOAA's own,
   because we have measured none (`geomagnetic.py`).
6. **data** — a source this answer could not read or that is older than its
   `STALE_AFTER_S`. The SERVER emits these for its sources; losing the connection to
   the server is decided by the CLIENT, with the key `CONNECTION_LOST_KEY` and the
   sentence the server serves in advance (`client_alerts`).

## The stable key, and what the CLIENT does with it (the policy lives here, served)

The key names the CONDITION, not the moment: `traffic.approaching`, `wind.now`,
`wind.next_hour`, `notam.active:<id>`, `notam.soon:<id>`, `light.sunset.30`,
`light.civil_dusk.10`, `kp.storm:G2`, `data.stale:weather`, `data.unavailable:notam`,
`data.connection_lost`. The client announces a key the first time it appears, and
then again only (a) after `REPEAT_AFTER_S[type]` has passed while it is still
present, or (b) when its severity RISES. A key that disappears and comes back after
the cooldown is new. `None` in `REPEAT_AFTER_S` means «once per session»: a NOTAM
that stays active, or a light threshold, is said once.

The traffic key cannot name an aircraft, and that is on purpose: the layer carries
no identifier (#296: no registration, no callsign, no ICAO address), so there is no
honest way to tell «the same aircraft» from «another one». One key for «traffic
approaching», with the nearest one's facts and how many there are; the cooldown is
short (60 s) and a rise in severity (`TRAFFIC_WARNING_KM`) is announced at once.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

# --- thresholds: the owner's initial numbers (#341), NOT measured --------------

#: Traffic within this distance of the point is announced (if closing).
TRAFFIC_RADIUS_KM = 5.0
#: …and within this many feet above the ground at the point.
TRAFFIC_BAND_FT = 3000
#: Closer than this, the same alert is a WARNING and not a CAUTION.
TRAFFIC_WARNING_KM = 2.0
#: The range is decreasing when the track points within 90° of the point.
CLOSING_ANGLE_DEG = 90.0
#: A NOTAM that activates within this many minutes is announced.
NOTAM_LEAD_MIN = 30
#: How far ahead the «next NOTAM to activate» is looked for.
NOTAM_LOOKAHEAD_H = 12
#: Minutes before sunset and before the end of civil twilight.
LIGHT_THRESHOLDS_MIN = (30, 10)

#: How old each source may get before the screen is told it is not current. The
#: traffic is seconds deep (a position two minutes old is ~6 km away at 100 kt, the
#: #296 argument); the forecast is hourly; the NOTAM list and the Kp move slowly.
STALE_AFTER_S: dict[str, int] = {
    "traffic": 60,
    "weather": 2 * 3600,
    "notam": 30 * 60,
    "kp": 6 * 3600,
}

#: The key the CLIENT uses when it cannot reach us. Defined here so the contract has
#: one spelling; the server serves its sentence ahead of time.
CONNECTION_LOST_KEY = "data.connection_lost"


class AlertType(StrEnum):
    TRAFFIC = "traffic"
    WIND = "wind"
    NOTAM = "notam"
    LIGHT = "light"
    KP = "kp"
    DATA = "data"


#: The owner's order, which IS the priority (1 = first).
PRIORITY: dict[AlertType, int] = {
    AlertType.TRAFFIC: 1,
    AlertType.WIND: 2,
    AlertType.NOTAM: 3,
    AlertType.LIGHT: 4,
    AlertType.KP: 5,
    AlertType.DATA: 6,
}

#: Seconds before the client may announce a still-present key again; `None` = once
#: per session. See the header for the whole policy.
REPEAT_AFTER_S: dict[AlertType, int | None] = {
    AlertType.TRAFFIC: 60,
    AlertType.WIND: 15 * 60,
    AlertType.NOTAM: None,
    AlertType.LIGHT: None,
    AlertType.KP: 3 * 3600,
    AlertType.DATA: 5 * 60,
}


class Severity(StrEnum):
    """Three rungs, and none of them is «all clear» — there is no such alert."""

    ADVISORY = "advisory"
    CAUTION = "caution"
    WARNING = "warning"


SEVERITY_RANK = {Severity.ADVISORY: 1, Severity.CAUTION: 2, Severity.WARNING: 3}


class AlertReason(StrEnum):
    """WHICH sentence an alert takes. One catalogue field per value (`field_of`)."""

    TRAFFIC_APPROACHING = "live.traffic.approaching"
    TRAFFIC_TRACK_UNKNOWN = "live.traffic.track_unknown"
    WIND_NOW = "live.wind.now"
    WIND_NEXT_HOUR = "live.wind.next_hour"
    NOTAM_ACTIVE = "live.notam.active"
    NOTAM_SOON = "live.notam.soon"
    LIGHT_SUNSET = "live.light.sunset"
    LIGHT_CIVIL_DUSK = "live.light.civil_dusk"
    KP_STORM = "live.kp.storm"
    DATA_STALE = "live.data.stale"
    DATA_UNAVAILABLE = "live.data.unavailable"
    DATA_CONNECTION_LOST = "live.data.connection_lost"


class Source(StrEnum):
    """Whose word an alert is. The interface prints the NAME."""

    TRAFFIC = "adsblol_ogn"
    OPEN_METEO = "open_meteo"
    ENAIRE = "enaire"
    SOLAR = "noaa_solar_calculator"
    NOAA_SWPC = "noaa_swpc"
    AERSET = "aerset"


@dataclass(frozen=True)
class Alert:
    key: str
    type: AlertType
    reason: AlertReason
    severity: Severity
    source: Source
    facts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def priority(self) -> int:
        return PRIORITY[self.type]


# --- inputs ------------------------------------------------------------------


@dataclass(frozen=True)
class TrafficContact:
    """One aircraft as the traffic layer drew it — no identity, by construction."""

    distance_km: float
    #: FROM the point to the aircraft, true north.
    bearing_deg: float
    altitude_ft: int | None
    #: `pressure` | `geometric` | None (see `routes/traffic.py`).
    altitude_kind: str | None
    track_deg: float | None
    ground_speed_kt: float | None = None
    category: str | None = None
    #: Seconds since the position was received.
    age_s: int | None = None


@dataclass(frozen=True)
class TrafficFacts:
    #: At least one network answered (fresh or stale).
    available: bool
    contacts: tuple[TrafficContact, ...] = ()
    #: The ground at the point, feet over sea level; `None` = unknown (no band).
    ground_ft: float | None = None


@dataclass(frozen=True)
class WindReading:
    """One forecast hour, already judged by `flight_conditions.assess`."""

    #: `now` | `next_hour`.
    when: str
    #: Local clock of the hour (`10:00`).
    hour: str
    wind_ms: float | None
    gusts_ms: float | None
    wind_aloft_ms: float | None
    aloft_height_m: int | None
    #: The factors of `flight_conditions.Factor` that reached STOP this hour.
    stop_factors: tuple[str, ...]
    #: The limits those STOPs were judged against (m/s).
    wind_limit_ms: float
    gust_limit_ms: float
    #: Whether the limit is the aircraft's own figure, and its name when ONE flies.
    own_limit: bool = False
    aircraft: str | None = None


@dataclass(frozen=True)
class WindFacts:
    available: bool
    readings: tuple[WindReading, ...] = ()


@dataclass(frozen=True)
class NotamLive:
    """One NOTAM as the live view reads it NOW."""

    notam_id: str | None
    #: A stable identifier for the key: the NOTAM id, or a digest of its fields.
    key_id: str
    active_now: bool
    #: When it next activates, if it is not active now and does within the lookahead.
    activates_at: datetime | None
    floor_text: str | None
    #: `False` when item D could not be read, so «active» is the fail-closed reading.
    schedule_known: bool = True
    #: The local clock of `activates_at` (`17:30`), for the sentence.
    activates_clock: str | None = None


@dataclass(frozen=True)
class NotamFacts:
    available: bool
    notams: tuple[NotamLive, ...] = ()


@dataclass(frozen=True)
class LightFacts:
    available: bool
    sunset: datetime | None = None
    civil_dusk: datetime | None = None
    #: The local clock of each, for the sentence (`19:52`).
    sunset_clock: str | None = None
    civil_dusk_clock: str | None = None


@dataclass(frozen=True)
class KpFacts:
    available: bool
    kp: float | None = None
    scale: str | None = None


@dataclass(frozen=True)
class SourceHealth:
    #: One of `STALE_AFTER_S`'s keys.
    source: str
    available: bool
    age_s: int | None = None


@dataclass(frozen=True)
class LiveInputs:
    now: datetime
    wind: WindFacts = WindFacts(available=False)
    notam: NotamFacts = NotamFacts(available=False)
    light: LightFacts = LightFacts(available=False)
    kp: KpFacts = KpFacts(available=False)
    sources: tuple[SourceHealth, ...] = ()

    def __post_init__(self) -> None:
        if self.now.tzinfo is None:
            raise ValueError("LiveInputs needs a timezone-aware `now`")


# --- the arithmetic ------------------------------------------------------------


def closing(contact: TrafficContact) -> bool | None:
    """Is the range decreasing? `None` when the track is unknown (never «no»)."""
    if contact.track_deg is None:
        return None
    towards_point = (contact.bearing_deg + 180.0) % 360.0
    diff = abs((contact.track_deg - towards_point + 180.0) % 360.0 - 180.0)
    return diff < CLOSING_ANGLE_DEG


def _in_band(contact: TrafficContact, ground_ft: float | None) -> bool:
    """Within `TRAFFIC_BAND_FT` of the ground at the point. Unknown never excludes."""
    if contact.altitude_ft is None or ground_ft is None:
        return True
    return contact.altitude_ft - ground_ft <= TRAFFIC_BAND_FT


def traffic_alerts(traffic: TrafficFacts) -> tuple[Alert, ...]:
    """The traffic alert (one key) and, when no network answered, the data alert."""
    if not traffic.available:
        return (
            Alert(
                key="data.unavailable:traffic",
                type=AlertType.DATA,
                reason=AlertReason.DATA_UNAVAILABLE,
                severity=Severity.CAUTION,
                source=Source.AERSET,
                facts={"source": "traffic"},
            ),
        )
    near = [
        (contact, closing(contact))
        for contact in traffic.contacts
        if contact.distance_km <= TRAFFIC_RADIUS_KM and _in_band(contact, traffic.ground_ft)
    ]
    # «Closing» or «cannot tell»; a contact known to be opening is not announced.
    relevant = sorted(
        ((c, is_closing) for c, is_closing in near if is_closing is not False),
        key=lambda pair: pair[0].distance_km,
    )
    if not relevant:
        return ()
    nearest, is_closing = relevant[0]
    severity = Severity.WARNING if nearest.distance_km <= TRAFFIC_WARNING_KM else Severity.CAUTION
    return (
        Alert(
            key="traffic.approaching",
            type=AlertType.TRAFFIC,
            reason=(
                AlertReason.TRAFFIC_APPROACHING if is_closing else AlertReason.TRAFFIC_TRACK_UNKNOWN
            ),
            severity=severity,
            source=Source.TRAFFIC,
            facts={
                "distance_km": round(nearest.distance_km, 1),
                "bearing_deg": round(nearest.bearing_deg),
                # The eight-wind sector the sentence names, so a voice that composes
                # its own phrase (natural or ICAO phraseology) says the same side.
                "sector": cardinal(nearest.bearing_deg),
                # `True` = closing; `None` = cannot tell (no track). Never `False`:
                # a contact known to be opening is not announced at all.
                "closing": True if is_closing else None,
                "track_deg": None if nearest.track_deg is None else round(nearest.track_deg),
                "ground_speed_kt": (
                    None if nearest.ground_speed_kt is None else round(nearest.ground_speed_kt)
                ),
                "altitude_ft": nearest.altitude_ft,
                "altitude_kind": nearest.altitude_kind,
                "category": nearest.category,
                "age_s": nearest.age_s,
                "count": len(relevant),
                "band_from_ground": traffic.ground_ft is not None,
            },
        ),
    )


#: The wind factors of `flight_conditions.Factor`, worst first for the sentence.
WIND_FACTORS = ("GUSTS", "WIND", "WIND_ALOFT")


def _wind_alert(reading: WindReading) -> Alert | None:
    over = [factor for factor in WIND_FACTORS if factor in reading.stop_factors]
    if not over:
        return None
    factor = over[0]
    measured = {
        "GUSTS": reading.gusts_ms,
        "WIND": reading.wind_ms,
        "WIND_ALOFT": reading.wind_aloft_ms,
    }[factor]
    limit = reading.gust_limit_ms if factor == "GUSTS" else reading.wind_limit_ms
    now = reading.when == "now"
    return Alert(
        key="wind.now" if now else "wind.next_hour",
        type=AlertType.WIND,
        reason=AlertReason.WIND_NOW if now else AlertReason.WIND_NEXT_HOUR,
        severity=Severity.WARNING if now else Severity.CAUTION,
        source=Source.OPEN_METEO,
        facts={
            "factor": factor,
            "measured_ms": measured,
            "limit_ms": limit,
            "hour": reading.hour,
            "own_limit": reading.own_limit,
            "aircraft": reading.aircraft,
            "height_m": reading.aloft_height_m if factor == "WIND_ALOFT" else None,
            "factors": over,
        },
    )


def _minutes_until(then: datetime, now: datetime) -> float:
    return (then - now).total_seconds() / 60.0


def notam_alerts(notam: NotamFacts, now: datetime) -> tuple[Alert, ...]:
    out: list[Alert] = []
    for item in notam.notams:
        facts = {
            "notam_id": item.notam_id,
            "floor_text": item.floor_text,
            "schedule_known": item.schedule_known,
        }
        if item.active_now:
            out.append(
                Alert(
                    key=f"notam.active:{item.key_id}",
                    type=AlertType.NOTAM,
                    reason=AlertReason.NOTAM_ACTIVE,
                    severity=Severity.CAUTION,
                    source=Source.ENAIRE,
                    facts=facts,
                )
            )
        elif item.activates_at is not None:
            minutes = _minutes_until(item.activates_at, now)
            if 0 < minutes <= NOTAM_LEAD_MIN:
                out.append(
                    Alert(
                        key=f"notam.soon:{item.key_id}",
                        type=AlertType.NOTAM,
                        reason=AlertReason.NOTAM_SOON,
                        severity=Severity.CAUTION,
                        source=Source.ENAIRE,
                        facts=facts
                        | {
                            "minutes": math.ceil(minutes),
                            "activates_at": item.activates_at.isoformat(),
                            "clock": item.activates_clock,
                        },
                    )
                )
    return tuple(out)


def light_alerts(light: LightFacts, now: datetime) -> tuple[Alert, ...]:
    """The tightest threshold reached for each event, one key per (event, threshold)."""
    if not light.available:
        return ()
    out: list[Alert] = []
    for event, at, clock, reason in (
        ("sunset", light.sunset, light.sunset_clock, AlertReason.LIGHT_SUNSET),
        ("civil_dusk", light.civil_dusk, light.civil_dusk_clock, AlertReason.LIGHT_CIVIL_DUSK),
    ):
        if at is None:
            continue
        minutes = _minutes_until(at, now)
        if minutes <= 0:
            continue
        reached = [t for t in sorted(LIGHT_THRESHOLDS_MIN) if minutes <= t]
        if not reached:
            continue
        threshold = reached[0]
        out.append(
            Alert(
                key=f"light.{event}.{threshold}",
                type=AlertType.LIGHT,
                reason=reason,
                severity=(
                    Severity.CAUTION
                    if threshold == min(LIGHT_THRESHOLDS_MIN)
                    else Severity.ADVISORY
                ),
                source=Source.SOLAR,
                facts={
                    "event": event,
                    "threshold_min": threshold,
                    "minutes": math.ceil(minutes),
                    "clock": clock,
                },
            )
        )
    return tuple(out)


def kp_alerts(kp: KpFacts) -> tuple[Alert, ...]:
    if not kp.available or kp.scale is None:
        return ()
    return (
        Alert(
            key=f"kp.storm:{kp.scale}",
            type=AlertType.KP,
            reason=AlertReason.KP_STORM,
            severity=Severity.CAUTION,
            source=Source.NOAA_SWPC,
            facts={"kp": kp.kp, "scale": kp.scale},
        ),
    )


def data_alerts(sources: tuple[SourceHealth, ...]) -> tuple[Alert, ...]:
    out: list[Alert] = []
    for health in sources:
        if not health.available:
            out.append(
                Alert(
                    key=f"data.unavailable:{health.source}",
                    type=AlertType.DATA,
                    reason=AlertReason.DATA_UNAVAILABLE,
                    severity=Severity.CAUTION,
                    source=Source.AERSET,
                    facts={"source": health.source},
                )
            )
            continue
        limit = STALE_AFTER_S.get(health.source)
        if limit is not None and health.age_s is not None and health.age_s > limit:
            out.append(
                Alert(
                    key=f"data.stale:{health.source}",
                    type=AlertType.DATA,
                    reason=AlertReason.DATA_STALE,
                    severity=Severity.ADVISORY,
                    source=Source.AERSET,
                    facts={"source": health.source, "age_s": health.age_s},
                )
            )
    return tuple(out)


def order(alerts: tuple[Alert, ...] | list[Alert]) -> tuple[Alert, ...]:
    """Priority first, then the worse severity, then the key — a total order."""
    return tuple(sorted(alerts, key=lambda a: (a.priority, -SEVERITY_RANK[a.severity], a.key)))


def evaluate(inputs: LiveInputs) -> tuple[Alert, ...]:
    """Every alert types 2-6 raise NOW, in priority order. Traffic is `traffic_alerts`.

    Traffic is evaluated where the traffic is read (`GET /v1/shoots/{id}/traffic`,
    every ten seconds) and not here: see `routes/live.py` for why the two answers
    each carry their own alerts and the client merges them by key.
    """
    out: list[Alert] = []
    if inputs.wind.available:
        for reading in inputs.wind.readings:
            alert = _wind_alert(reading)
            if alert is not None:
                out.append(alert)
    if inputs.notam.available:
        out.extend(notam_alerts(inputs.notam, inputs.now))
    out.extend(light_alerts(inputs.light, inputs.now))
    out.extend(kp_alerts(inputs.kp))
    out.extend(data_alerts(inputs.sources))
    return order(out)


def notam_key_id(
    notam_id: str | None, valid_from: str | None, lower: str | None, text: str | None
) -> str:
    """A key that names this NOTAM across polls: its id, or a digest of its fields.

    ENAIRE publishes an id on every NOTAM measured; the digest is the belt for one
    that arrives without, so its key does not change between two polls.
    """
    if notam_id and notam_id.strip():
        return notam_id.strip()
    raw = "|".join(part or "" for part in (valid_from, lower, text))
    return "h" + hashlib.sha256(raw.encode()).hexdigest()[:12]


def cardinal(bearing_deg: float) -> str:
    """The eight-wind name of a bearing: `n`, `ne`, `e`, `se`, `s`, `sw`, `w`, `nw`."""
    names = ("n", "ne", "e", "se", "s", "sw", "w", "nw")
    return names[round((bearing_deg % 360.0) / 45.0) % 8]
