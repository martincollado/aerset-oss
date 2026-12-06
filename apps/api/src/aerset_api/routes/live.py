# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando»: the live view of the day of a shoot, and its session (issue #341, wave B).

Three things live here, all behind ONE switch per ACCOUNT (`user_features`,
migration 0149, turned on from the panel):

- `GET /v1/shoots/{id}/live` — a compact answer to poll every 30-60 s
  (`refresh_s`): the wind now and next hour against the aircraft's limit, the light
  with its countdowns, the NOTAM active now at the point and height and the next one
  to activate, NOAA's Kp now, the frequencies near the point, the health of each
  source with its age, and the ALERTS of types 2-6 (`aerset_domain.live_alerts`).
- `GET /v1/shoots/{id}/live/checklist` — the shoot's operational checklist grouped
  by the phases of the day (`shoot_sessions.phase_of`).
- The SESSION of the day: start, record an event (an alert raised, a checklist
  mark), end, read — and, once ended, the logbook PROPOSAL (nothing is written to
  the logbook).

## Who can (issue #186 audit)

**Any member of the studio whose ACCOUNT has «Rodando» switched on**, on every plan:
the switch is an experiment the owner opens one person at a time, and it is not a
capability anybody buys (403 `live.not_enabled` otherwise — a switch, so the
sentence sends to Support and never to `/precios`). Past the switch, the rule is the
shoot's own: any member reads the live view and runs a session, like the traffic
and the viability of the same shoot. No money, no identity, no credential.

## Every input comes through its EXISTING door — and none of them per poll

The forecast is `geo.weather` (so `_open_meteo` counts and brakes it) with the
shoot's id and ceiling (so the aircraft's limit and the wind aloft are judged the
way the weather page judges them); the zones and NOTAM are `geo.airspace`; the
light is `solar`; the Kp is NOAA's process-wide cache; the frequencies are
`geo.nearby_frequencies` over our own tables; each NOTAM's «active now» and «next
activation» are `notam.assess_notam` (`live_state`). Nothing is copied.

**Polling must not become a third-party call per minute**, so the two doors that do
not cache on their own are called through `live_cache` (forecast 15 min fresh,
zones/NOTAM 10 min; a failure serves the last good answer with its age). The
worst case per shoot and per API replica is one forecast call every 15 min and one
airspace call (ENAIRE + one counted elevation) every 10 min, whoever and however
often polls. The light is arithmetic, the Kp costs NOAA four calls an hour for the
whole process, and the frequencies are a database read. Each door's own call runs
inside a SAVEPOINT: `_open_meteo` writes the bucket and the usage row through the
request's session, and a database error inside it must not abort the transaction
the rest of this answer still reads with (the #302 lesson).

## Why the TRAFFIC alert is not here, and the traffic route carries it instead

The traffic is read every ten seconds by `GET /v1/shoots/{id}/traffic`, and its
cache is per PROCESS. A separate `/live/alerts` reading «the traffic cache» would,
with two API replicas, find it cold half the time — so it would either stay silent
or call adsb.lol/OGN a second time and spend the studio's `TRAFFIC_PER_TENANT` twice.
So the traffic route computes the traffic alert from the aircraft it has just
returned (`routes/traffic.py`, additive field `alerts`, only for an account with
the switch) and this answer carries types 2-6. The client merges both lists by
KEY; the policy that says when a key is announced again travels in `alert_policy`.

## The session's clock, and what a proposal is

An event carries `occurred_at` (the device's clock, a screen offline in a valley
sends its alerts later) and `recorded_at` (ours). `occurred_at` must fall between
the session's start and now (give or take `CLOCK_SKEW_S` of device clock); outside that it is a 422, never a
silently moved time. Ending a session proposes the logbook fields
(`shoot_sessions.logbook_proposal`) and writes NO flight: the logbook is written by
a person.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal, NoReturn
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from aerset_api import geomagnetic as kp_source
from aerset_api import live_cache
from aerset_api.auth import CurrentPrincipal
from aerset_api.channel_hub import ring_session, ring_shoot
from aerset_api.deps import DbSession
from aerset_api.live_mode import require_live_mode
from aerset_api.ratelimit import RateExceeded
from aerset_api.refusals import InvalidShootSession, ShootSessionConflict
from aerset_api.routes import checklists as checklist_routes
from aerset_api.routes import geo as geo_routes
from aerset_domain import kit_checklist, live_state, shoot_sessions, solar
from aerset_domain import live_alerts as la
from aerset_domain.checklists import moment_of, summarise
from aerset_domain.enums import DRONE_CATEGORIES, ChecklistBacking, ChecklistState
from aerset_domain.errors import NotFoundError
from aerset_domain.flight_conditions import Aircraft, wind_envelope
from aerset_domain.language import Locale
from aerset_domain.live_alert_notes import sentence
from aerset_domain.messages import live_messages, refusal
from aerset_domain.notam import NotamRecord
from aerset_domain.persistence.models import (
    ChecklistItem,
    ChecklistOrigin,
    Equipment,
    Shoot,
)

router = APIRouter(prefix="/shoots", tags=["live"])
log = structlog.get_logger()

#: The contract of `GET /v1/shoots/{id}/live`, versioned apart from the API's, like
#: `viability.VIABILITY_CONTRACT`: the live view is a screen that polls this shape.
LIVE_CONTRACT = "shoot_live.v1"
#: How often the screen should ask, served so the browser carries no copy of it.
REFRESH_S = 45
#: How far an event's device clock may run ahead of ours before it is refused.
CLOCK_SKEW_S = 120


# --- the answer's shape -----------------------------------------------------------


class LiveHourOut(BaseModel):
    """One forecast hour as the weather route judged it (`geo.ForecastHour`)."""

    time: str
    hour: str
    wind_ms: float | None = None
    gusts_ms: float | None = None
    wind_aloft_ms: float | None = None
    #: The worst verdict of the hour (`OK`… never shown as «go»), and which factors
    #: crossed a threshold / reached STOP — `flight_conditions.Factor` keys.
    worst: str | None = None
    factors: list[str] = []
    stop_factors: list[str] = []


class LiveWindOut(BaseModel):
    available: bool
    #: `no_coordinates`, `outside_spain`, `rate_limited`, `upstream_unavailable`,
    #: `no_hour` (the forecast carries no row for this hour), or `None`.
    reason: str | None = None
    #: `True` when this is the last good forecast served because a refresh failed.
    stale: bool = False
    fetched_at: datetime | None = None
    age_s: int | None = None
    #: The aircraft whose limit judges it (named when ONE flies), and the limits.
    aircraft: str | None = None
    own_limit: bool = False
    wind_limit_ms: float | None = None
    gust_limit_ms: float | None = None
    #: The published height that stands for the shoot's ceiling (`aloft.level_for`).
    aloft_height_m: int | None = None
    now: LiveHourOut | None = None
    next_hour: LiveHourOut | None = None
    source: str = la.Source.OPEN_METEO.value
    attribution: str = geo_routes.WEATHER_ATTRIBUTION


class LightMomentOut(BaseModel):
    at: datetime
    #: Local clock (`19:52`).
    clock: str
    #: Seconds from now; negative once it has passed.
    in_s: int


class LiveLightOut(BaseModel):
    """The light of today at the point (`solar`, NOAA's calculator). Informs, never decides."""

    available: bool
    timezone: str | None = None
    sunset: LightMomentOut | None = None
    #: The evening golden hour: sun from +6° down to -4° (photographers' convention).
    golden_hour_start: LightMomentOut | None = None
    golden_hour_end: LightMomentOut | None = None
    civil_dusk: LightMomentOut | None = None
    after_civil_dusk: bool = False
    source: str = la.Source.SOLAR.value
    source_url: str = solar.SOURCE_URL


class LiveNotamOut(BaseModel):
    """One NOTAM as the live view reads it NOW. Reported verbatim, never interpreted."""

    notam_id: str | None
    #: The stable part of this NOTAM's alert keys (`notam.active:<key>`).
    key: str
    aerodrome: str | None
    text: str | None
    lower_text: str | None
    upper_text: str | None
    valid_from: str | None
    valid_to: str | None
    daily_schedule: str | None
    #: `False` when item D could not be read, so «active» is the fail-closed reading.
    schedule_known: bool
    #: For the next to activate: when, and in how many seconds.
    activates_at: datetime | None = None
    in_s: int | None = None


class LiveNotamsOut(BaseModel):
    available: bool
    reason: str | None = None
    stale: bool = False
    fetched_at: datetime | None = None
    age_s: int | None = None
    #: The shoot's ceiling the NOTAMs are judged at (`None` = none planned, so no
    #: NOTAM is set aside on height).
    ceiling_m: int | None = None
    active: list[LiveNotamOut] = []
    next: LiveNotamOut | None = None
    #: How many NOTAMs at the point are neither active now nor activating within the
    #: lookahead: counted, never hidden without saying so.
    set_aside: int = 0
    lookahead_h: int = la.NOTAM_LOOKAHEAD_H
    attribution: str = geo_routes.ENAIRE_ATTRIBUTION
    viewer_url: str = geo_routes.ENAIRE_VIEWER


class LiveSourceOut(BaseModel):
    """How one source of this answer is doing, with its age."""

    source: str
    available: bool
    stale: bool
    fetched_at: datetime | None = None
    age_s: int | None = None
    #: Past this age the screen is told the source may not be current.
    max_age_s: int | None = None


class LiveAlertFactsOut(BaseModel):
    """The facts an alert was decided on, TYPED, so a client can compose its own phrase.

    `message` is the product's sentence; this is what a voice that speaks in another
    register (natural language or ICAO phraseology: «Tráfico, norte, tres
    kilómetros, uno mil quinientos pies, convergente») composes from, together with
    `reason`. Every field is optional because each reason fills its own subset; the
    union is closed (`extra="forbid"`), so a fact the domain starts producing without
    a field here fails the tests instead of vanishing from the wire.

    **No identity, by construction** (#296): there is no registration, callsign, ICAO
    address or squawk here and there cannot be — the traffic layer never holds them.
    """

    model_config = ConfigDict(extra="forbid")

    # --- traffic -------------------------------------------------------------
    distance_km: float | None = None
    #: FROM the shoot's point TO the aircraft, true north, whole degrees.
    bearing_deg: int | None = None
    #: The eight-wind sector of that bearing: `n` `ne` `e` `se` `s` `sw` `w` `nw`.
    sector: str | None = None
    #: `True` = closing; `None` = cannot tell (no track). Never `False`.
    closing: bool | None = None
    track_deg: int | None = None
    ground_speed_kt: int | None = None
    altitude_ft: int | None = None
    #: `pressure` | `geometric` | `None` (unknown altitude).
    altitude_kind: str | None = None
    #: The emitter category as the network broadcast it (`A1`, `A7`, `B1`…), or None.
    category: str | None = None
    #: How many contacts are relevant (the alert names the nearest).
    count: int | None = None
    #: Whether the 3,000 ft band was measured from the ground at the point.
    band_from_ground: bool | None = None
    # --- wind ----------------------------------------------------------------
    #: `WIND` | `GUSTS` | `WIND_ALOFT`: the worst factor over the limit.
    factor: str | None = None
    factors: list[str] | None = None
    measured_ms: float | None = None
    limit_ms: float | None = None
    #: The local hour of the forecast row (`14:00`).
    hour: str | None = None
    #: The limit is the aircraft's own (from the inventory), not the generic one.
    own_limit: bool | None = None
    #: The operator's own aircraft name when `own_limit`.
    aircraft: str | None = None
    height_m: float | None = None
    # --- NOTAM ---------------------------------------------------------------
    notam_id: str | None = None
    floor_text: str | None = None
    schedule_known: bool | None = None
    activates_at: datetime | None = None
    # --- light ---------------------------------------------------------------
    #: `sunset` | `civil_dusk`.
    event: str | None = None
    threshold_min: int | None = None
    # --- shared: NOTAM soon and light ----------------------------------------
    minutes: int | None = None
    #: The local clock time of the event (`20:41`).
    clock: str | None = None
    # --- Kp ------------------------------------------------------------------
    kp: float | None = None
    #: NOAA's G rung (`G1`…`G5`).
    scale: str | None = None
    # --- data ----------------------------------------------------------------
    #: `traffic` | `weather` | `notam` | `kp`.
    source: str | None = None
    age_s: int | None = None


class LiveAlertOut(BaseModel):
    """One alert: a stable key, a priority, a severity, whose word, and its sentence."""

    key: str
    #: `traffic` | `wind` | `notam` | `light` | `kp` | `data`.
    type: str
    #: The `AlertReason` it was decided for (`live.traffic.approaching`,
    #: `live.traffic.track_unknown`, `live.wind.now`…): with `facts`, what a client
    #: composes its own phrase from. The vocabulary is `aerset_domain.live_alerts`.
    reason: str
    #: 1 (traffic) … 6 (data): the owner's order.
    priority: int
    #: `advisory` | `caution` | `warning`. There is no «all clear».
    severity: str
    source: str
    #: The product's sentence, in the account's language.
    message: str
    facts: LiveAlertFactsOut


class AlertPolicyOut(BaseModel):
    """When the client may announce a still-present key again (`None` = once)."""

    type: str
    priority: int
    repeat_after_s: int | None


class ShootLiveOut(BaseModel):
    contract: str = LIVE_CONTRACT
    shoot_id: uuid.UUID
    generated_at: datetime
    refresh_s: int = REFRESH_S
    #: Always `True`: the owner's label for «Rodando» (#341).
    experimental: bool = True
    located: bool
    lat: float | None = None
    lon: float | None = None
    max_height_m: int | None = None
    #: What «Rodando» is and is not, in the reader's language.
    disclaimer: str
    wind: LiveWindOut
    light: LiveLightOut
    notams: LiveNotamsOut
    kp: kp_source.PlanetaryKp
    #: The airfields' frequencies (OurAirports) and the VOLMET; `None` without a point.
    frequencies: geo_routes.FrequenciesOut | None = None
    #: ENAIRE's LIVE contact frequency for the airspaces over the point, from the same
    #: cached airspace read. A third provenance, never merged with the other two.
    enaire_frequencies: list[geo_routes.RadioFrequency] = []
    sources: list[LiveSourceOut] = []
    #: Types 2-6, in priority order. Traffic alerts ride on `/traffic`.
    alerts: list[LiveAlertOut] = []
    alert_policy: list[AlertPolicyOut] = []
    #: Alerts the CLIENT raises (today: `data.connection_lost`), with their sentence
    #: served ahead of time so the screen carries no copy of it.
    client_alerts: list[LiveAlertOut] = []


# --- reading the shoot --------------------------------------------------------------


async def _live_shoot(session, tenant_id: str, shoot_id: uuid.UUID) -> Shoot:
    """The shoot with its location and kit — and nothing else, since this is polled."""
    shoot = (
        await session.execute(
            select(Shoot)
            .options(selectinload(Shoot.location), selectinload(Shoot.equipment))
            .where(Shoot.id == shoot_id, Shoot.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if shoot is None:
        raise NotFoundError("Shoot", shoot_id)
    return shoot


def _aircraft_of(shoot: Shoot) -> Aircraft | None:
    """The limits that judge the wind: the strictest aircraft, as `geo._shoot_aircraft`."""
    drones = [e for e in shoot.equipment if e.category in DRONE_CATEGORIES]
    winds = [float(e.max_wind_ms) for e in drones if e.max_wind_ms is not None]
    if not drones:
        return None
    name = f"{drones[0].brand or ''} {drones[0].model}".strip() if len(drones) == 1 else None
    return Aircraft(name=name, max_wind_ms=min(winds) if winds else None)


def _zone(lat: float | None, lon: float | None) -> ZoneInfo | None:
    if lat is None or lon is None:
        return None
    name = solar.spain_zone_of(lat, lon)
    return ZoneInfo(name) if name else None


def _clock(at: datetime, zone: ZoneInfo) -> str:
    return at.astimezone(zone).strftime("%H:%M")


# --- the three blocks ---------------------------------------------------------------


def _hour_out(hour: geo_routes.ForecastHour) -> LiveHourOut:
    return LiveHourOut(
        time=hour.time,
        hour=hour.hour,
        wind_ms=hour.wind_ms,
        gusts_ms=hour.gusts_ms,
        wind_aloft_ms=hour.wind_aloft_ms,
        worst=hour.worst,
        factors=list(hour.factors),
        stop_factors=list(hour.stop_factors),
    )


def _this_and_next(
    hours: list[geo_routes.ForecastHour], local_now: datetime
) -> tuple[geo_routes.ForecastHour | None, geo_routes.ForecastHour | None]:
    """The forecast row of this local hour and of the next one (by date and HH:00)."""
    by_key = {(h.date, h.hour): h for h in hours}
    this = local_now.replace(minute=0, second=0, microsecond=0)
    following = this + timedelta(hours=1)
    return (
        by_key.get((this.date().isoformat(), this.strftime("%H:%M"))),
        by_key.get((following.date().isoformat(), following.strftime("%H:%M"))),
    )


async def _wind(
    session, principal, shoot: Shoot, zone: ZoneInfo | None, now: datetime
) -> tuple[LiveWindOut, la.WindFacts, la.SourceHealth]:
    location = shoot.location
    aircraft = _aircraft_of(shoot)
    envelope = wind_envelope(aircraft)
    base = {
        "aircraft": envelope.aircraft,
        "own_limit": envelope.own_limit,
        "wind_limit_ms": envelope.wind_limit_ms,
        "gust_limit_ms": envelope.gust_limit_ms,
    }
    if location.lat is None or location.lon is None:
        return (
            LiveWindOut(available=False, reason="no_coordinates", **base),
            la.WindFacts(available=False),
            la.SourceHealth(source="weather", available=False),
        )
    if zone is None:
        return (
            LiveWindOut(available=False, reason="outside_spain", **base),
            la.WindFacts(available=False),
            la.SourceHealth(source="weather", available=False),
        )

    async def fetch() -> geo_routes.WeatherForecast:
        async with session.begin_nested():
            return await geo_routes.weather(
                lat=location.lat,
                lon=location.lon,
                principal=principal,
                session=session,
                # Today and tomorrow: «the next hour» at 23:30 is tomorrow's 00:00.
                days=2,
                date=None,
                start=None,
                end=None,
                shoot_id=shoot.id,
                # The traffic light's model, always (#287): the live view is a
                # verdict, not an exploration.
                model=None,
                height_m=shoot.max_height_m,
            )

    key = (
        principal.tenant_id,
        str(shoot.id),
        principal.locale,
        round(location.lat, 5),
        round(location.lon, 5),
        shoot.max_height_m,
        now.astimezone(zone).date().isoformat(),
        envelope,
    )
    held = await live_cache.WEATHER.remembered(
        key,
        fetch,
        ttl_s=live_cache.WEATHER_TTL_S,
        stale_for_s=live_cache.WEATHER_STALE_S,
        is_answer=lambda forecast: forecast.available,
        rate_limited_on=(RateExceeded,),
    )
    if held is None:
        reason = live_cache.WEATHER.failure_of(key) or "upstream_unavailable"
        return (
            LiveWindOut(available=False, reason=reason, **base),
            la.WindFacts(available=False),
            la.SourceHealth(source="weather", available=False),
        )
    forecast = held.value
    live_cache.remember_ground(str(shoot.id), forecast.elevation_m)
    this, following = _this_and_next(forecast.hours, now.astimezone(zone))
    aloft = forecast.aloft.height_m if forecast.aloft is not None else None
    health = la.SourceHealth(source="weather", available=True, age_s=held.age_s)
    out = LiveWindOut(
        available=this is not None,
        reason=None if this is not None else "no_hour",
        stale=not held.fresh,
        fetched_at=held.fetched_at,
        age_s=held.age_s,
        aloft_height_m=aloft,
        now=_hour_out(this) if this else None,
        next_hour=_hour_out(following) if following else None,
        attribution=forecast.attribution,
        **base,
    )
    readings = tuple(
        la.WindReading(
            when=when,
            hour=hour.hour,
            wind_ms=hour.wind_ms,
            gusts_ms=hour.gusts_ms,
            wind_aloft_ms=hour.wind_aloft_ms,
            aloft_height_m=aloft,
            stop_factors=tuple(hour.stop_factors),
            wind_limit_ms=envelope.wind_limit_ms,
            gust_limit_ms=envelope.gust_limit_ms,
            own_limit=envelope.own_limit,
            aircraft=envelope.aircraft,
        )
        for when, hour in (("now", this), ("next_hour", following))
        if hour is not None
    )
    return out, la.WindFacts(available=this is not None, readings=readings), health


def _light(
    shoot: Shoot, zone: ZoneInfo | None, now: datetime
) -> tuple[LiveLightOut, la.LightFacts]:
    location = shoot.location
    if zone is None or location.lat is None or location.lon is None:
        return LiveLightOut(available=False), la.LightFacts(available=False)
    today = now.astimezone(zone).date()
    day = solar.day_light(today, location.lat, location.lon, zone.key)

    def moment(at: datetime | None) -> LightMomentOut | None:
        if at is None:
            return None
        return LightMomentOut(at=at, clock=_clock(at, zone), in_s=round((at - now).total_seconds()))

    evening = next((i for i in day.golden_hours if i.part == "evening"), None)
    out = LiveLightOut(
        available=True,
        timezone=zone.key,
        sunset=moment(day.sunset),
        golden_hour_start=moment(evening.start if evening else None),
        golden_hour_end=moment(evening.end if evening else None),
        civil_dusk=moment(day.civil_dusk),
        after_civil_dusk=day.civil_dusk is not None and now >= day.civil_dusk,
    )
    facts = la.LightFacts(
        available=True,
        sunset=day.sunset,
        civil_dusk=day.civil_dusk,
        sunset_clock=_clock(day.sunset, zone) if day.sunset else None,
        civil_dusk_clock=_clock(day.civil_dusk, zone) if day.civil_dusk else None,
    )
    return out, facts


def _record(notam: geo_routes.NotamArea) -> NotamRecord:
    """ENAIRE's fields back into the record `notam.py` judges — through the same parser."""
    return NotamRecord(
        notam_id=notam.notam_id,
        valid_from=geo_routes._notam_instant(notam.valid_from),
        valid_to=geo_routes._notam_instant(notam.valid_to),
        schedule=notam.daily_schedule,
        lower_text=notam.lower_text,
        upper_text=notam.upper_text,
    )


async def _notams(
    session, principal, shoot: Shoot, zone: ZoneInfo | None, now: datetime
) -> tuple[LiveNotamsOut, la.NotamFacts, la.SourceHealth, list[geo_routes.RadioFrequency]]:
    location = shoot.location
    ceiling = shoot.max_height_m
    if location.lat is None or location.lon is None:
        return (
            LiveNotamsOut(available=False, reason="no_coordinates", ceiling_m=ceiling),
            la.NotamFacts(available=False),
            la.SourceHealth(source="notam", available=False),
            [],
        )

    async def fetch() -> geo_routes.AirspaceLookup:
        async with session.begin_nested():
            return await geo_routes.airspace(
                lat=location.lat,
                lon=location.lon,
                principal=principal,
                session=session,
                height_m=ceiling,
                # No window: every NOTAM at the point comes back, and «now» is judged
                # below at every poll from the stored period and schedule.
                date=None,
                start=None,
                end=None,
                geometry=False,
            )

    key = (
        principal.tenant_id,
        str(shoot.id),
        principal.locale,
        round(location.lat, 5),
        round(location.lon, 5),
        ceiling,
    )
    held = await live_cache.AIRSPACE.remembered(
        key,
        fetch,
        ttl_s=live_cache.AIRSPACE_TTL_S,
        stale_for_s=live_cache.AIRSPACE_STALE_S,
        is_answer=lambda lookup: lookup.available,
    )
    if held is None:
        return (
            LiveNotamsOut(available=False, reason="upstream_unavailable", ceiling_m=ceiling),
            la.NotamFacts(available=False),
            la.SourceHealth(source="notam", available=False),
            [],
        )
    lookup = held.value
    until = now + timedelta(hours=la.NOTAM_LOOKAHEAD_H)
    active: list[LiveNotamOut] = []
    upcoming: list[tuple[datetime, LiveNotamOut]] = []
    facts: list[la.NotamLive] = []
    set_aside = 0
    for notam in lookup.notams:
        record = _record(notam)
        is_active, schedule_known = live_state.active_now(record, now, ceiling)
        activates = None if is_active else live_state.next_activation(record, now, until, ceiling)
        key_id = la.notam_key_id(notam.notam_id, notam.valid_from, notam.lower_text, notam.text)
        row = LiveNotamOut(
            notam_id=notam.notam_id,
            key=key_id,
            aerodrome=notam.aerodrome,
            text=notam.text,
            lower_text=notam.lower_text,
            upper_text=notam.upper_text,
            valid_from=notam.valid_from,
            valid_to=notam.valid_to,
            daily_schedule=notam.daily_schedule,
            schedule_known=schedule_known,
            activates_at=activates,
            in_s=round((activates - now).total_seconds()) if activates else None,
        )
        if is_active:
            active.append(row)
        elif activates is not None:
            upcoming.append((activates, row))
        else:
            set_aside += 1
        facts.append(
            la.NotamLive(
                notam_id=notam.notam_id,
                key_id=key_id,
                active_now=is_active,
                activates_at=activates,
                floor_text=notam.lower_text,
                schedule_known=schedule_known,
                activates_clock=_clock(activates, zone) if activates and zone else None,
            )
        )
    upcoming.sort(key=lambda pair: pair[0])
    out = LiveNotamsOut(
        available=True,
        stale=not held.fresh,
        fetched_at=held.fetched_at,
        age_s=held.age_s,
        ceiling_m=ceiling,
        active=active,
        next=upcoming[0][1] if upcoming else None,
        set_aside=set_aside + max(0, len(upcoming) - 1),
    )
    health = la.SourceHealth(source="notam", available=True, age_s=held.age_s)
    return out, la.NotamFacts(available=True, notams=tuple(facts)), health, lookup.frequencies


def _kp_age(kp: kp_source.PlanetaryKp, now: datetime) -> int | None:
    if not kp.observed_at:
        return None
    try:
        observed = datetime.fromisoformat(kp.observed_at)
    except ValueError:
        return None
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=UTC)
    return max(0, round((now - observed).total_seconds()))


def alert_out(alert: la.Alert, locale: Locale) -> LiveAlertOut:
    return LiveAlertOut(
        key=alert.key,
        type=alert.type.value,
        priority=alert.priority,
        severity=alert.severity.value,
        reason=alert.reason.value,
        source=alert.source.value,
        message=sentence(alert, locale),
        facts=LiveAlertFactsOut(**alert.facts),
    )


def alert_policy() -> list[AlertPolicyOut]:
    return [
        AlertPolicyOut(
            type=kind.value, priority=la.PRIORITY[kind], repeat_after_s=la.REPEAT_AFTER_S[kind]
        )
        for kind in sorted(la.AlertType, key=lambda k: la.PRIORITY[k])
    ]


def client_alerts(locale: Locale) -> list[LiveAlertOut]:
    return [
        alert_out(
            la.Alert(
                key=la.CONNECTION_LOST_KEY,
                type=la.AlertType.DATA,
                reason=la.AlertReason.DATA_CONNECTION_LOST,
                severity=la.Severity.CAUTION,
                source=la.Source.AERSET,
            ),
            locale,
        )
    ]


@router.get("/{shoot_id}/live", response_model=ShootLiveOut)
async def shoot_live(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ShootLiveOut:
    """The live state of the shoot, for a screen that asks every `refresh_s` seconds."""
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    now = datetime.now(UTC)
    location = shoot.location
    located = location.lat is not None and location.lon is not None
    zone = _zone(location.lat, location.lon)

    # One after the other: every door writes or reads through the request's session.
    wind_out, wind_facts, wind_health = await _wind(session, principal, shoot, zone, now)
    notams_out, notam_facts, notam_health, enaire = await _notams(
        session, principal, shoot, zone, now
    )
    light_out, light_facts = _light(shoot, zone, now)
    kp = await kp_source.planetary_kp()
    frequencies = (
        await geo_routes.nearby_frequencies(
            session, principal, location.lat, location.lon, radius_km=50, limit=5
        )
        if located
        else None
    )

    kp_health = la.SourceHealth(source="kp", available=kp.available, age_s=_kp_age(kp, now))
    healths = (wind_health, notam_health, kp_health) if located else (kp_health,)
    alerts = la.evaluate(
        la.LiveInputs(
            now=now,
            wind=wind_facts,
            notam=notam_facts,
            light=light_facts,
            kp=la.KpFacts(available=kp.available, kp=kp.kp, scale=kp.scale),
            sources=healths,
        )
    )
    held_at = {"weather": wind_out.fetched_at, "notam": notams_out.fetched_at}
    sources = [
        LiveSourceOut(
            source=h.source,
            available=h.available,
            stale=(
                h.age_s is not None
                and la.STALE_AFTER_S.get(h.source) is not None
                and h.age_s > la.STALE_AFTER_S[h.source]
            )
            or (h.source == "weather" and wind_out.stale)
            or (h.source == "notam" and notams_out.stale),
            fetched_at=held_at.get(h.source),
            age_s=h.age_s,
            max_age_s=la.STALE_AFTER_S.get(h.source),
        )
        for h in healths
    ]
    log.info(
        "shoot_live",
        shoot_id=str(shoot_id),
        alerts=[a.key for a in alerts],
        weather_fresh=not wind_out.stale,
        notam_fresh=not notams_out.stale,
    )
    return ShootLiveOut(
        shoot_id=shoot.id,
        generated_at=now,
        located=located,
        lat=location.lat,
        lon=location.lon,
        max_height_m=shoot.max_height_m,
        disclaimer=live_messages(principal.locale).disclaimer,
        wind=wind_out,
        light=light_out,
        notams=notams_out,
        kp=kp,
        frequencies=frequencies,
        enaire_frequencies=enaire,
        sources=sources,
        alerts=[alert_out(a, principal.locale) for a in alerts],
        alert_policy=alert_policy(),
        client_alerts=client_alerts(principal.locale),
    )


# --- the checklist by phase -----------------------------------------------------------


class LiveChecklistItemOut(checklist_routes.OperationalItemOut):
    #: The house moment the line was copied from (`PREFLIGHT`…), or `None`.
    moment: str | None = None
    #: `before_takeoff` | `in_flight` | `after_landing` | `other`.
    phase: str
    #: A KIT line (#371) names a piece: its id, the short code its label's QR
    #: carries and its category, so a scan resolves on the device — offline too,
    #: from the stored package. `None` on every other line, and on a kit line whose
    #: piece was deleted from the inventory since.
    equipment_id: uuid.UUID | None = None
    equipment_code: str | None = None
    equipment_category: str | None = None


class LiveChecklistPhaseOut(BaseModel):
    phase: str
    items: list[LiveChecklistItemOut]
    ticked: int
    total: int


class LiveChecklistOut(BaseModel):
    """The shoot's operational checklist, by the phases of the day (#341).

    `in_flight` is always present and, today, empty: no house list exists for it
    (`shoot_sessions` explains the mapping). `sentence` is the one a checklist is
    allowed to say (`ChecklistSummary.sentence_in`, #223), served.
    """

    phases: list[LiveChecklistPhaseOut]
    sentence: str
    total: int
    ticked: int


async def _kit_of(session, tenant_id: str, rows) -> dict[str, Equipment]:
    """The pieces the kit lines name, in ONE query (and only this studio's)."""
    ids = {kit_checklist.equipment_id_of(row.item_key) for row in rows} - {None}
    if not ids:
        return {}
    pieces = (
        await session.execute(
            select(Equipment).where(
                Equipment.tenant_id == tenant_id,
                Equipment.id.in_([uuid.UUID(i) for i in ids if _is_uuid(i)]),
            )
        )
    ).scalars()
    return {str(p.id): p for p in pieces}


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


async def _checklist_out(session, principal, shoot_id: uuid.UUID) -> LiveChecklistOut:
    rows = await checklist_routes._operational_items(session, principal.tenant_id, shoot_id)
    kit = await _kit_of(session, principal.tenant_id, rows)
    grouped: dict[str, list[LiveChecklistItemOut]] = {p: [] for p in shoot_sessions.PHASES}
    for row in rows:
        base = checklist_routes._item_out(row, principal.locale)
        piece = kit.get(kit_checklist.equipment_id_of(row.item_key) or "")
        grouped[shoot_sessions.phase_of(row.item_key)].append(
            LiveChecklistItemOut(
                **base.model_dump(),
                moment=moment_of(row.item_key),
                phase=shoot_sessions.phase_of(row.item_key),
                equipment_id=piece.id if piece else None,
                equipment_code=piece.code if piece else None,
                equipment_category=str(piece.category) if piece else None,
            )
        )
    summary = summarise(rows)
    return LiveChecklistOut(
        phases=[
            LiveChecklistPhaseOut(
                phase=phase,
                items=items,
                ticked=sum(1 for i in items if i.state == ChecklistState.DONE),
                total=len(items),
            )
            for phase, items in grouped.items()
        ],
        sentence=summary.sentence_in(principal.locale),
        total=summary.total,
        ticked=summary.ticked,
    )


@router.get("/{shoot_id}/live/checklist", response_model=LiveChecklistOut)
async def live_checklist(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> LiveChecklistOut:
    """The operational checklist grouped by phase, for the live view."""
    await require_live_mode(session, principal)
    await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    return await _checklist_out(session, principal, shoot_id)


#: Kit lines sort BEFORE the house lines (1000+) and after the engine's (0+): in
#: «antes de despegar» the crew counts the kit first.
KIT_SORT_BASE = checklist_routes.OPERATIONAL_SORT_BASE - 100


@router.post("/{shoot_id}/live/checklist/kit", response_model=LiveChecklistOut)
async def ensure_kit_lines(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> LiveChecklistOut:
    """One «está aquí» line per piece ASSIGNED to the shoot (#371), and the checklist.

    Idempotent — the screen calls it when it opens, so a scan can tick a line the
    device already knows (offline too). The rule is `kit_checklist.plan`: a piece
    with no line gets one; a line whose piece left the shoot goes ONLY while it is
    still unticked (a ticked one is the record of a day). Nothing here ticks
    anything: a tick is a normal checklist event, by the session's own route.
    """
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    rows = await checklist_routes._operational_items(session, principal.tenant_id, shoot_id)
    lines = [
        kit_checklist.Line(
            item_id=str(row.id),
            equipment_id=kit_checklist.equipment_id_of(row.item_key) or "",
            state=str(row.state),
        )
        for row in rows
        if kit_checklist.is_kit_line(row.item_key)
    ]
    pieces = [
        kit_checklist.Piece(
            id=str(e.id),
            category=str(e.category),
            brand=e.brand,
            model=e.model,
            serial=e.serial,
        )
        for e in shoot.equipment
    ]
    plan = kit_checklist.plan(pieces, lines)
    gone = set(plan.remove)
    for row in rows:
        if str(row.id) in gone:
            await session.delete(row)
    kit_sorts = [r.sort for r in rows if kit_checklist.is_kit_line(r.item_key)]
    sort = max(kit_sorts, default=KIT_SORT_BASE - 1) + 1
    for piece in plan.add:
        session.add(
            ChecklistItem(
                tenant_id=principal.tenant_id,
                shoot_id=shoot_id,
                # The Spanish section is stored, like every copied line; `_item_out`
                # serves it in the reader's language.
                label=kit_checklist.label_of(piece),
                section=kit_checklist.section_in("es"),
                state=ChecklistState.TODO,
                sort=sort,
                origin=ChecklistOrigin.OPERATIONAL,
                backing=ChecklistBacking.OPERATIONAL,
                item_key=kit_checklist.key_for(piece.id),
            )
        )
        sort += 1
    await session.flush()
    if plan.add or plan.remove:
        # Every device watching the shoot gets the new lines (ADR-059).
        await ring_shoot(session, shoot_id, "checklist")
        log.info(
            "kit_lines_ensured",
            shoot_id=str(shoot_id),
            added=len(plan.add),
            removed=len(plan.remove),
        )
    return await _checklist_out(session, principal, shoot_id)


# --- the session ---------------------------------------------------------------------


class SessionEventIn(BaseModel):
    """One thing to record. `kind` decides which of the two field sets is read."""

    kind: Literal["alert", "checklist"]
    #: When it happened ON THE DEVICE; defaults to now. Must fall inside the session.
    occurred_at: datetime | None = None
    alert_key: str | None = Field(default=None, min_length=1, max_length=160)
    severity: Literal["advisory", "caution", "warning"] | None = None
    checklist_item_id: uuid.UUID | None = None
    state: ChecklistState | None = None


class SessionEventOut(BaseModel):
    id: uuid.UUID
    kind: str
    occurred_at: datetime
    recorded_at: datetime
    alert_key: str | None = None
    severity: str | None = None
    checklist_item_id: uuid.UUID | None = None
    phase: str | None = None
    state: str | None = None
    by_me: bool


class ProposedAircraftOut(BaseModel):
    equipment_id: uuid.UUID
    name: str


class LogbookProposalOut(BaseModel):
    """What the logbook form could hold. NOTHING is written (`proposal` says so)."""

    flown_on: date
    shoot_id: uuid.UUID
    location_id: uuid.UUID | None
    place: str | None
    #: Local clock of the SESSION — the crew on site, not an aircraft airborne.
    start_time: str
    end_time: str | None
    #: Left empty on purpose: the form derives it, or the pilot reads it off a battery.
    duration_min: int | None = None
    aircraft: list[ProposedAircraftOut]
    notes: str
    proposal: str
    #: The pre-flight videos of the session (#370), for the flight created from this
    #: proposal to carry (`PUT /v1/flights/{id}/preflight-videos/{video_id}`).
    preflight_video_ids: list[uuid.UUID] = []


class ShootSessionOut(BaseModel):
    id: uuid.UUID
    shoot_id: uuid.UUID
    started_at: datetime
    ended_at: datetime | None
    open: bool
    started_by_me: bool
    alerts: int
    checklist_marks: int
    events: list[SessionEventOut]
    #: Once ended: the logbook proposal. `None` while open.
    logbook_proposal: LogbookProposalOut | None = None


class ActiveSessionOut(BaseModel):
    """The open session of a shoot, or `None` — a 200 either way, for a screen to poll."""

    session: ShootSessionOut | None


async def _session_row(session, tenant_id: str, shoot_id: uuid.UUID, session_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, shoot_id, started_at, started_by, ended_at, ended_by "
                    "FROM shoot_sessions "
                    "WHERE id = :id AND shoot_id = :shoot AND tenant_id = :t"
                ),
                {"id": str(session_id), "shoot": str(shoot_id), "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("ShootSession", session_id)
    return row


async def _session_out(session, principal, shoot: Shoot, row) -> ShootSessionOut:
    events = (
        (
            await session.execute(
                text(
                    "SELECT id, kind, occurred_at, recorded_at, alert_key, severity, "
                    "checklist_item_id, phase, state, created_by "
                    "FROM shoot_session_events "
                    "WHERE session_id = :s AND tenant_id = :t "
                    "ORDER BY occurred_at, id"
                ),
                {"s": str(row["id"]), "t": principal.tenant_id},
            )
        )
        .mappings()
        .all()
    )
    out_events = [
        SessionEventOut(
            id=e["id"],
            kind=e["kind"],
            occurred_at=e["occurred_at"],
            recorded_at=e["recorded_at"],
            alert_key=e["alert_key"],
            severity=e["severity"],
            checklist_item_id=e["checklist_item_id"],
            phase=e["phase"],
            state=e["state"],
            by_me=e["created_by"] == principal.user_id,
        )
        for e in events
    ]
    alerts = sum(1 for e in out_events if e.kind == shoot_sessions.ALERT)
    marks = sum(1 for e in out_events if e.kind == shoot_sessions.CHECKLIST)
    proposal = None
    if row["ended_at"] is not None:
        proposal = _proposal(principal.locale, shoot, row, alerts, marks)
        proposal.preflight_video_ids = list(
            (
                await session.execute(
                    text(
                        "SELECT id FROM preflight_videos WHERE session_id = :s "
                        "AND tenant_id = :t ORDER BY created_at, id"
                    ),
                    {"s": str(row["id"]), "t": principal.tenant_id},
                )
            ).scalars()
        )
    return ShootSessionOut(
        id=row["id"],
        shoot_id=row["shoot_id"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        open=row["ended_at"] is None,
        started_by_me=row["started_by"] == principal.user_id,
        alerts=alerts,
        checklist_marks=marks,
        events=out_events,
        logbook_proposal=proposal,
    )


def _proposal(locale: Locale, shoot: Shoot, row, alerts: int, marks: int) -> LogbookProposalOut:
    location = shoot.location
    zone = _zone(location.lat, location.lon) or ZoneInfo("Europe/Madrid")
    started = row["started_at"].astimezone(zone)
    ended = row["ended_at"].astimezone(zone) if row["ended_at"] else None
    drones = [e for e in shoot.equipment if e.category in DRONE_CATEGORIES]
    proposal = shoot_sessions.logbook_proposal(
        shoot_id=str(shoot.id),
        location_id=str(location.id) if location else None,
        place=location.name if location else None,
        started_at_local=started,
        ended_at_local=ended,
        aircraft_ids=tuple(str(e.id) for e in drones),
        alerts=alerts,
        checklist_marks=marks,
    )
    t = live_messages(locale)
    return LogbookProposalOut(
        flown_on=proposal.flown_on,
        shoot_id=shoot.id,
        location_id=location.id if location else None,
        place=proposal.place,
        start_time=proposal.start_time,
        end_time=proposal.end_time,
        aircraft=[
            ProposedAircraftOut(equipment_id=e.id, name=f"{e.brand or ''} {e.model}".strip())
            for e in drones
        ],
        notes=t.logbook_notes.format(
            start=proposal.start_time,
            end=proposal.end_time or "—",
            alerts=proposal.alerts,
            marks=proposal.checklist_marks,
        ),
        proposal=t.logbook_proposal,
    )


def _already_ended(locale: Locale) -> NoReturn:
    """ONE raise site for «this session is over», wherever a write finds it ended."""
    raise ShootSessionConflict(
        refusal("shoot_session.already_ended", locale), code="shoot_session.already_ended"
    )


@router.post("/{shoot_id}/sessions", response_model=ShootSessionOut, status_code=201)
async def start_session(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ShootSessionOut:
    """Start the day's session. One OPEN session per shoot: a second is a 409."""
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        async with session.begin_nested():
            row = (
                (
                    await session.execute(
                        text(
                            "INSERT INTO shoot_sessions (tenant_id, shoot_id, started_by) "
                            "VALUES (:t, :shoot, :user) "
                            "RETURNING id, shoot_id, started_at, started_by, ended_at, ended_by"
                        ),
                        {
                            "t": principal.tenant_id,
                            "shoot": str(shoot_id),
                            "user": principal.user_id,
                        },
                    )
                )
                .mappings()
                .one()
            )
    except IntegrityError as exc:
        # The partial unique index decides, and only it: a check beforehand is not
        # atomic (two tablets pressing «Empezar» at once both pass it).
        if "uq_shoot_sessions_one_open" not in str(exc.orig):
            raise
        raise ShootSessionConflict(
            refusal("shoot_session.already_open", principal.locale),
            code="shoot_session.already_open",
        ) from None
    # The tablet that was watching the shoot learns NOW that the day has started
    # (ADR-059: the owner had to leave the screen and come back to see it).
    await ring_shoot(session, shoot_id, "session")
    log.info("shoot_session_started", shoot_id=str(shoot_id), session_id=str(row["id"]))
    return await _session_out(session, principal, shoot, row)


@router.get("/{shoot_id}/sessions/active", response_model=ActiveSessionOut)
async def active_session(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ActiveSessionOut:
    """The shoot's open session, or `null`. Declared BEFORE `/{session_id}`."""
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, shoot_id, started_at, started_by, ended_at, ended_by "
                    "FROM shoot_sessions "
                    "WHERE shoot_id = :shoot AND tenant_id = :t AND ended_at IS NULL"
                ),
                {"shoot": str(shoot_id), "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    return ActiveSessionOut(
        session=await _session_out(session, principal, shoot, row) if row else None
    )


@router.get("/{shoot_id}/sessions/{session_id}", response_model=ShootSessionOut)
async def read_session(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootSessionOut:
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    row = await _session_row(session, principal.tenant_id, shoot_id, session_id)
    return await _session_out(session, principal, shoot, row)


@router.post(
    "/{shoot_id}/sessions/{session_id}/events",
    response_model=SessionEventOut,
    status_code=201,
)
async def record_event(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    body: SessionEventIn,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SessionEventOut:
    """Record an alert raised, or a checklist mark — which also sets the line's state.

    A mark WRITES the checklist line's state in the same transaction, through the
    same door as the checklist screen (`checklists._operational_item_or_404`), so the
    state of the line and the log of who ticked it when cannot disagree: the line
    says what is ticked now, the event says when it was ticked during the session.
    """
    await require_live_mode(session, principal)
    await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    row = await _session_row(session, principal.tenant_id, shoot_id, session_id)
    if row["ended_at"] is not None:
        _already_ended(principal.locale)
    now = datetime.now(UTC)
    occurred = body.occurred_at or now
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=UTC)
    skew = timedelta(seconds=CLOCK_SKEW_S)
    if occurred < row["started_at"] - skew or occurred > now + skew:
        raise InvalidShootSession(
            refusal("shoot_session.event_out_of_window", principal.locale),
            code="shoot_session.event_out_of_window",
        )
    count = (
        await session.execute(
            text(
                "SELECT count(*) FROM shoot_session_events WHERE session_id = :s AND tenant_id = :t"
            ),
            {"s": str(session_id), "t": principal.tenant_id},
        )
    ).scalar_one()
    if count >= shoot_sessions.MAX_EVENTS_PER_SESSION:
        raise InvalidShootSession(
            refusal(
                "shoot_session.too_many_events",
                principal.locale,
                limit=shoot_sessions.MAX_EVENTS_PER_SESSION,
            ),
            code="shoot_session.too_many_events",
        )

    values: dict[str, object | None] = {
        "alert_key": None,
        "severity": None,
        "item": None,
        "phase": None,
        "state": None,
    }
    incomplete = (
        body.alert_key is None or body.severity is None
        if body.kind == shoot_sessions.ALERT
        else body.checklist_item_id is None or body.state is None
    )
    if incomplete:
        raise InvalidShootSession(
            refusal("shoot_session.event_incomplete", principal.locale),
            code="shoot_session.event_incomplete",
        )
    if body.kind == shoot_sessions.ALERT:
        values |= {"alert_key": body.alert_key, "severity": body.severity}
    else:
        item = await checklist_routes._operational_item_or_404(
            session, principal.tenant_id, shoot_id, body.checklist_item_id
        )
        item.state = body.state
        values |= {
            "item": str(item.id),
            "phase": shoot_sessions.phase_of(item.item_key),
            "state": body.state.value,
        }
        await session.flush()

    event = (
        (
            await session.execute(
                text(
                    "INSERT INTO shoot_session_events (tenant_id, session_id, kind, occurred_at, "
                    "created_by, alert_key, severity, checklist_item_id, phase, state) "
                    "VALUES (:t, :s, :kind, :at, :user, :alert_key, :severity, "
                    "CAST(:item AS uuid), :phase, :state) "
                    "RETURNING id, kind, occurred_at, recorded_at, alert_key, severity, "
                    "checklist_item_id, phase, state"
                ),
                {
                    "t": principal.tenant_id,
                    "s": str(session_id),
                    "kind": body.kind,
                    "at": occurred,
                    "user": principal.user_id,
                    **values,
                },
            )
        )
        .mappings()
        .one()
    )
    # Every device of the shoot: the session's log (and the line, for a mark).
    await ring_shoot(session, shoot_id, "session")
    if body.kind == shoot_sessions.CHECKLIST:
        await ring_shoot(session, shoot_id, "checklist")
    return SessionEventOut(**event, by_me=True)


@router.post("/{shoot_id}/sessions/{session_id}/end", response_model=ShootSessionOut)
async def end_session(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootSessionOut:
    """End the session and answer its logbook PROPOSAL. No flight is written."""
    await require_live_mode(session, principal)
    shoot = await _live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    await _session_row(session, principal.tenant_id, shoot_id, session_id)
    row = (
        (
            await session.execute(
                text(
                    "UPDATE shoot_sessions SET ended_at = now(), ended_by = :user "
                    "WHERE id = :id AND tenant_id = :t AND ended_at IS NULL "
                    "RETURNING id, shoot_id, started_at, started_by, ended_at, ended_by"
                ),
                {"id": str(session_id), "t": principal.tenant_id, "user": principal.user_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        _already_ended(principal.locale)
    # The tower's streams (#372) close on this bell instead of on their next beat,
    # and every live socket of the shoot learns the day is over (ADR-059).
    await ring_session(session, session_id)
    await ring_shoot(session, shoot_id, "session")
    log.info("shoot_session_ended", shoot_id=str(shoot_id), session_id=str(session_id))
    return await _session_out(session, principal, shoot, row)
