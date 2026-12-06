# SPDX-License-Identifier: AGPL-3.0-or-later
"""The visible air traffic around a shoot — EXPERIMENTAL (#296, #304).

`GET /v1/shoots/{shoot_id}/traffic`. The shoot brings the point (its location);
TWO doors bring the sightings of the cell that contains it —
`aerset_api.air_traffic` (adsb.lol: ADS-B) and `aerset_api.glider_traffic`
(the Open Glider Network: FLARM, FANET, OGN trackers, since #304)—;
`aerset_domain.air_traffic` keeps what is within `RADIUS_KM` and under
`CEILING_FT` and merges the two lists (`air_traffic.merge`: an aircraft both
networks hear is drawn once, and a doubt is drawn twice). **Situational awareness, never separation**: nothing here says a
flight may be made, and an empty list is never «no hay tráfico» — it is «no nos
llega ninguna aeronave que emita ADS-B en este radio», which the screen says with
its other half («eso no quiere decir que no haya ninguna»).

## Who can (issue #186 audit)

**Any member, on every plan.** The owner's decision on #296: the layer is free and
labelled experimental. It is a safety reading like `geo/airspace` and
`shoots/{id}/buildings`, it writes no row a person can see, touches no money and
no identity, so it is not rationed by role or by plan. What rations it is the
rate — per studio and per platform, three buckets per network
(`rate_limits.TRAFFIC_PER_TENANT`, `ADSB_LOL_PER_MINUTE`, `ADSB_LOL_PER_HOUR`;
`OGN_TRAFFIC_PER_TENANT`, `OGN_PER_MINUTE`, `OGN_PER_HOUR`) — because on the other
side are two volunteer services with limits nobody published.

## Why the SHOOT and not a free `lat`/`lon`

The study proposed `GET /v1/traffic/near?lat&lon`. Hanging it off a shoot instead
closes two doors at once: the point comes from a row the studio owns (RLS and the
`tenant_id` filter both), so this route cannot be turned into a free proxy that
sweeps Spain one coordinate at a time; and the layer lives where the owner asked
for it, on the shoot's map. A second surface (the phone's «volar» screen) would
get its own route over the same door, not a widening of this one.

## A GET that reaches a third party, and why that is allowed here

`routes/flight_context.py` writes that «a GET in this product does not spend
somebody else's quota». Nothing renders this: the shoot pages never call it on
the server, so hovering a link (Astro's prefetch renders whole pages) cannot reach
adsb.lol. Only the map's toggle does, from the browser, every ten seconds while it
is on and the tab is visible. A repeated cell is answered from memory, and every
call that leaves is braked and counted (`air_traffic_lookup`).

## How it fails, and it never fails into an empty sky — PER SOURCE

Each network is asked on its own and fails on its own; `sources` carries one
status per network, always both and always in the order `adsb`, `ogn`:

| what happened to ONE source | its `available` | its `reason` | its `stale` |
|---|---|---|---|
| a brake is on and nothing recent is held | `false` | `rate_limited` / `upstream_busy` | `false` |
| a brake is on and the last answer is < 2 min old | `true` | `rate_limited` / `upstream_busy` | `true` |
| it failed or answered something unreadable | as above | `upstream_unavailable` | as above |
| (OGN) the DDB could not be read, so unchecked devices were left out | `true` | `privacy_unverified` | `false` |

## And since #341 it carries the TRAFFIC alert of «Rodando»

For an account with «Rodando» switched on (`user_features`, 0149) the answer adds
`alerts`: the traffic alert of `aerset_domain.live_alerts` computed from the
aircraft THIS answer returns (an aircraft within 5 km and 3.000 ft of the ground at
the point, closing), plus a data alert when no network answered. It costs no call:
it reads what was just drawn. It rides HERE and not on `/live` because the traffic
cache is per process — see `routes/live.py`. For every other account `alerts` is
empty and nothing else about this answer moves; the field is additive.

The answer as a whole is `available` when at least one source is, and its
`reason` is `no_coordinates` (nobody was asked) or `all_sources_unavailable`; a
source that is missing while the other one draws is said by the screen with the
NAME of the missing one. `age_s` travels on every source that answered, and each
aircraft carries its own (its position's age at the time of the answer plus the
answer's age), so the screen can fade what is old without guessing.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api import air_traffic as door
from aerset_api import glider_traffic as glider_door
from aerset_api import live_cache
from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.live_mode import has_live_mode
from aerset_api.routes.live import LiveAlertOut, alert_out
from aerset_domain import air_traffic, glider_traffic
from aerset_domain import live_alerts as la
from aerset_domain.errors import NotFoundError

router = APIRouter(prefix="/shoots", tags=["traffic"])


class AircraftOut(BaseModel):
    """One aircraft near the shoot. **No registration, no callsign, no ICAO address,
    no FLARM id and no competition number**: `aerset_domain.air_traffic.Sighting`
    cannot hold them, and this model is built from that and nothing else."""

    #: The network that reported it: `adsb` (adsb.lol) or `ogn` (Open Glider Network).
    #: An aircraft both heard is drawn once, as `adsb`.
    source: Literal["adsb", "ogn"]
    lat: float
    lon: float
    #: Kilometres from the shoot's point, and the bearing FROM the point, true north.
    distance_km: float
    bearing_deg: float
    #: Feet. `altitude_kind` says which altitude it is: `pressure` (over 1013,25 hPa,
    #: what ADS-B reports first), `geometric` (GNSS, only when no pressure altitude
    #: arrived) or `None` when neither did. Never a height above the ground.
    altitude_ft: int | None
    altitude_kind: str | None
    #: Track over the ground, degrees from true north. What the icon is rotated by.
    track_deg: float | None
    ground_speed_kt: float | None
    vertical_rate_fpm: int | None
    #: ICAO type designator (`PA28`, `EC35`): a model, not an identity.
    type_code: str | None
    #: ADS-B emitter category (`A1` light, `A7` rotorcraft, `B1` glider, `B4` hang
    #: glider / paraglider…). For OGN, the category of the type its device announces
    #: (`glider_traffic.CATEGORY_OF_TYPE`), `None` for powered traffic of unknown size.
    category: str | None
    #: Seconds since this position was received, as of NOW (not as of the answer).
    age_s: int | None


class TrafficSourceOut(BaseModel):
    """How ONE network answered. Always both, in the order `adsb`, `ogn`."""

    source: Literal["adsb", "ogn"]
    available: bool
    #: Why this source is missing, not fresh or incomplete; see the module table.
    reason: str | None
    #: `True` when this is the last known answer served because a brake is on or the
    #: source failed. The screen says so beside the age.
    stale: bool
    #: When the source answered, and how old that is now.
    fetched_at: datetime | None
    age_s: int | None
    #: `Retry-After` in the body too, for a screen that cannot read headers.
    retry_after_s: int | None
    #: ODbL §4.3, per source: both licences travel whatever each one answered.
    attribution: str
    licence: str
    licence_url: str
    source_url: str


class ShootTrafficOut(BaseModel):
    #: `True` when at least one source answered (fresh or stale).
    available: bool
    #: `no_coordinates`, `all_sources_unavailable`, or `None`.
    reason: str | None
    #: `True` when any source's answer is a stale one.
    stale: bool
    #: Always `True`: the owner's label for this layer (#296).
    experimental: bool
    lat: float | None
    lon: float | None
    radius_km: int
    ceiling_ft: int
    #: How often the screen should ask, so the browser carries no copy of it.
    refresh_s: int
    #: Both networks merged, nearest first.
    aircraft: list[AircraftOut]
    sources: list[TrafficSourceOut]
    #: «Rodando» (#341): the traffic alert and the traffic data alert, for an account
    #: with the live view switched on; empty for every other account.
    alerts: list[LiveAlertOut] = []


async def _point(session, tenant_id: str, shoot_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT l.lat, l.lon
                    FROM shoots s JOIN locations l ON l.id = s.location_id
                    WHERE s.id = :s AND s.tenant_id = :t AND l.tenant_id = :t
                    """
                ),
                {"s": str(shoot_id), "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Shoot", shoot_id)
    return row


def _aircraft(near: list[air_traffic.NearbyAircraft], ages: dict[str, float]) -> list[AircraftOut]:
    out = []
    for a in near:
        s = a.sighting
        answer_age = ages.get(s.source, 0.0)
        out.append(
            AircraftOut(
                source=s.source,
                lat=round(s.lat, 5),
                lon=round(s.lon, 5),
                distance_km=a.distance_km,
                bearing_deg=a.bearing_deg,
                altitude_ft=s.altitude_ft,
                altitude_kind=s.altitude_kind,
                track_deg=None if s.track_deg is None else round(s.track_deg, 1),
                ground_speed_kt=None if s.ground_speed_kt is None else round(s.ground_speed_kt),
                vertical_rate_fpm=s.vertical_rate_fpm,
                type_code=s.type_code,
                category=s.category,
                age_s=None if s.seen_pos_s is None else round(s.seen_pos_s + answer_age),
            )
        )
    return out


#: Each network's door and its licence, in the order the answer lists them.
_SOURCES = (
    (
        air_traffic.ADSB,
        door,
        air_traffic.ATTRIBUTION,
        air_traffic.LICENCE,
        air_traffic.LICENCE_URL,
        air_traffic.SOURCE_URL,
    ),
    (
        air_traffic.OGN,
        glider_door,
        glider_traffic.ATTRIBUTION,
        glider_traffic.LICENCE,
        glider_traffic.LICENCE_URL,
        glider_traffic.SOURCE_URL,
    ),
)


#: Metres to feet, for the ground elevation the traffic band is measured from.
_FEET_PER_METRE = 1 / 0.3048


@router.get("/{shoot_id}/traffic", response_model=ShootTrafficOut)
async def shoot_traffic(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ShootTrafficOut:
    """The aircraft within 15 km of the shoot's point and under FL100, from both networks."""
    answer = await _shoot_traffic(shoot_id, response, session, principal)
    if answer.reason == "no_coordinates" or not await has_live_mode(session, principal.user_id):
        return answer
    ground_m = live_cache.ground_of(str(shoot_id))
    alerts = la.traffic_alerts(
        la.TrafficFacts(
            available=answer.available,
            contacts=tuple(
                la.TrafficContact(
                    distance_km=a.distance_km,
                    bearing_deg=a.bearing_deg,
                    altitude_ft=a.altitude_ft,
                    altitude_kind=a.altitude_kind,
                    track_deg=a.track_deg,
                    ground_speed_kt=a.ground_speed_kt,
                    category=a.category,
                    age_s=a.age_s,
                )
                for a in answer.aircraft
            ),
            ground_ft=None if ground_m is None else ground_m * _FEET_PER_METRE,
        )
    )
    return answer.model_copy(
        update={"alerts": [alert_out(alert, principal.locale) for alert in la.order(alerts)]}
    )


async def _shoot_traffic(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal
) -> ShootTrafficOut:
    place = await _point(session, principal.tenant_id, shoot_id)
    lat, lon = place["lat"], place["lon"]
    # Never cached by anything between us and the browser: the answer is ten
    # seconds deep, and a proxy holding it longer would be drawing old positions.
    response.headers["Cache-Control"] = "no-store"

    def status(source, attribution, licence, licence_url, source_url, **kwargs):
        base = {
            "source": source,
            "available": False,
            "reason": None,
            "stale": False,
            "fetched_at": None,
            "age_s": None,
            "retry_after_s": None,
            "attribution": attribution,
            "licence": licence,
            "licence_url": licence_url,
            "source_url": source_url,
        }
        return TrafficSourceOut(**(base | kwargs))

    def answer(sources: list[TrafficSourceOut], **kwargs) -> ShootTrafficOut:
        base = {
            "available": False,
            "reason": None,
            "stale": False,
            "experimental": True,
            "lat": lat,
            "lon": lon,
            "radius_km": air_traffic.RADIUS_KM,
            "ceiling_ft": air_traffic.CEILING_FT,
            "refresh_s": air_traffic.REFRESH_SECONDS,
            "aircraft": [],
            "sources": sources,
        }
        return ShootTrafficOut(**(base | kwargs))

    if lat is None or lon is None:
        return answer([status(*spec[:1], *spec[2:]) for spec in _SOURCES], reason="no_coordinates")

    # One after the other and not together: both doors write to the request's
    # session (buckets, usage rows), and an `AsyncSession` runs one statement at a
    # time. Each door answers from memory for ten seconds, so the second wait is
    # rare.
    statuses: list[TrafficSourceOut] = []
    nearby: dict[str, list[air_traffic.NearbyAircraft]] = {}
    ages: dict[str, float] = {}
    retry_after: list[int] = []
    for source, source_door, *licence in _SOURCES:
        try:
            reading = await source_door.lookup(
                lat, lon, session=session, tenant_id=principal.tenant_id
            )
        except door.Unavailable as missing:
            if missing.retry_after:
                retry_after.append(missing.retry_after)
            statuses.append(
                status(source, *licence, reason=missing.reason, retry_after_s=missing.retry_after)
            )
            continue
        if reading.retry_after:
            retry_after.append(reading.retry_after)
        age = max(0.0, (datetime.now(UTC) - reading.fetched_at).total_seconds())
        ages[source] = age
        nearby[source] = air_traffic.nearby(reading.sightings, lat, lon)
        statuses.append(
            status(
                source,
                *licence,
                available=True,
                reason=reading.degraded_reason or reading.incomplete,
                stale=not reading.fresh,
                fetched_at=reading.fetched_at,
                age_s=round(age),
                retry_after_s=reading.retry_after,
            )
        )

    if retry_after:
        response.headers["Retry-After"] = str(min(retry_after))
    if not nearby:
        return answer(statuses, reason="all_sources_unavailable")
    merged = air_traffic.merge(
        nearby.get(air_traffic.ADSB, []),
        nearby.get(air_traffic.OGN, []),
        adsb_age_s=ages.get(air_traffic.ADSB, 0.0),
        ogn_age_s=ages.get(air_traffic.OGN, 0.0),
    )
    return answer(
        statuses,
        available=True,
        stale=any(st.stale for st in statuses),
        aircraft=_aircraft(merged, ages),
    )
