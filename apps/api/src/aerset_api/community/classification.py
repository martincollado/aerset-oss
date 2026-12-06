# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turn a coordinate into a stored verdict about how hard it is to fly there.

## Why this is not `GET /geo/airspace`

That endpoint answers "what is over this point RIGHT NOW, for THIS flight" — it
fetches zones, NOTAMs, obstacles, terrain and frequencies, five services, and it
reasons about a specific height and time window. It is the right answer for an
operator planning tomorrow's shoot, and the wrong one here twice over:

  - a spot has no flight. There is no height, no date, no window — a NOTAM that
    expires on Tuesday says nothing about whether a place is worth driving to.
  - the map draws hundreds of pins. Classifying on read would be hundreds of
    calls to somebody else's ArcGIS every time somebody pans.

So this fetches only what decides the verdict — published zones, protected
areas, distance to the nearest aerodrome — runs `aerset_domain.spots.classify`
and hands back something to store.

## It is computed ONCE, and there is no refresh at all. Issue #195

This paragraph used to say «once per spot, refreshed on a schedule» and
**no existe ningún trabajo en el worker que lo haga** —that sentence stays in
Spanish word for word on purpose: `test_spots_without_refresh.py` reads this
header looking for it, on one line—: a spot's verdict is the one of the day it
was created, for ever, and the only thing that recalculates it is moving the pin
(`routes/spots.py::update_spot`, and only if the coordinate really changes).

The promise is WITHDRAWN rather than left «on the way», which is `CLAUDE.md`'s
rule: **a note asserting a mechanism that does not exist is worse than having no
note**, because it invites people to lean on it — and what would be leaned on
here is an airspace decision. What IS true and was already said on the three
screens: every verdict travels with its date, «Comprobado el …», and with no date
it comes out as «Sin comprobar».

**And building it is NOT scheduling a `CronTrigger`**, which is the part one has
to know before trying. There is an accounting decision in front of it, discovered
in #191: this function calls Open-Meteo (the terrain elevation), those calls have
been counted in `usage_events` ever since, and that table has `tenant_id`
**NOT NULL** (written on one line: a guard reads this header for it). That is why
`classify_point` demands `tenant_id` with no default: today its three callers sit
behind `CurrentPrincipal`, so there is always somebody to charge the call to.

A scheduled job reclassifying spots **has nobody to charge it to**: a spot is
community data, with no `tenant_id`, and nobody has asked for anything. The
possible exits, none of them free and none of them chosen yet:

  - **Charging it to the spot's author.** That is inventing a request: that
    person would be charged in their quota for a call they did not make, months
    later, and they may not even be a customer any more.
  - **Leaving it out of `usage_events`**, like the corpus embedding, which is out
    on purpose for exactly this reason. Then Open-Meteo's volume stops being
    complete precisely where it grows most — and that volume is the only thing
    measured of the provider today (#191), with the non-commercial licence still
    unresolved (#182).
  - **Giving `usage_events` an owner that is not a tenant**, which is a migration
    and a decision about what that table means.

Choosing that is issue #195; **until it is chosen, the refresh is not built
half-way**, because half-way means a job spending calls to a provider with a
non-commercial licence with nothing counting them.

`packages/shared-domain/tests/test_spots_without_refresh.py` pins the absence: the
prose cannot promise it again and the worker cannot ship the job without somebody
deleting that test by hand, which is the conversation.

## What it reuses, and why that matters

`_point_query` and `ENAIRE_ZONES_URL` are imported from `routes.geo` rather than
copied. The query carries a trap that cost a debugging session already (the
ArcGIS `outSR`, and lon-before-lat), and a second copy of it is a second place
to get it wrong. The parsing here is deliberately shallower than geo's: it only
keeps the fields the verdict rests on.

## Failure is a verdict, not an exception

Every failure path returns `desconocido` with `complete=False` — never a raised
error, never `libre`. A spot mislabelled `libre` is a person flying into a CTR;
`desconocido` only costs the map a pin nobody can act on.

`complete=False` is today a LABEL and not a work queue: it is stored, it is shown
(«no pudimos comprobarlo») and **nobody retries it**, for what the previous
section says. The only way of trying again is for a person to move the pin. That
is written here on purpose: the sentence that occupied this place said the worker
would retry, and whoever read it would take at face value a wait that never ends.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.config import get_settings
from aerset_api.routes.geo import (
    ENAIRE_ATTRIBUTION,
    ENAIRE_ZONES_URL,
    _point_query,
    _terrain_elevation,
    _zone_applies,
)
from aerset_domain.scene3d import metres_of, zone_name
from aerset_domain.spots import (
    COVERED_COUNTRY,
    Difficulty,
    Verdict,
    classify,
    maybe_in_coverage,
)

log = structlog.get_logger()

#: The height a spot is judged against: 120 m AGL, the open-category ceiling of
#: Regulation (EU) 2019/947. A spot has no planned flight, so SOMETHING has to
#: stand in — and the alternative, counting every zone whatever its floor, was
#: measured and rejected: over Liencres it reported "TMA SANTANDER" as a reason
#: to call the place restricted, when that TMA's floor is 305 m AGL and a legal
#: open-category flight cannot reach it. Applied to the whole country that turns
#: the map into a wall of red pins, which tells nobody anything.
#:
#: The CTR in the same query has a 60 m floor and DOES apply, so the verdict
#: there stays `restringido` — on the zone that actually reaches the drone.
OPEN_CATEGORY_CEILING_M = 120

#: How far out to look for an aerodrome. Wider than the 8 km that makes a spot
#: `restringido` so the stored detail can also say "the nearest one is 24 km
#: away", which is information even when it changes nothing.
AERODROME_SEARCH_KM = 40.0

#: ENAIRE is a third party and this runs while somebody waits on a form. Ten
#: seconds is long enough for a slow day and short enough that the alta does not
#: feel broken; past that the spot is stored `desconocido` **and there it stays**
#: (issue #195: there is no refresh, and saying «re-checked later» was promising
#: one).
TIMEOUT_S = 10.0

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"


async def _country(client: httpx2.AsyncClient, lat: float, lon: float) -> str | None:
    """ISO country code for a point, or None when it could not be resolved.

    `result_type=country` asks Google for the administrative answer directly
    instead of making us dig through a full address.

    None is deliberately NOT optimistic. An unresolved country means we cannot
    know whether ENAIRE speaks for this point, and the caller turns that into
    `sin_cobertura` — never into a classification built on sources that might
    describe a different country entirely.
    """
    settings = get_settings()
    if not settings.google_geocoding_api_key:
        return None
    try:
        response = await client.get(
            GEOCODE_URL,
            params={
                "latlng": f"{lat},{lon}",
                "result_type": "country",
                "key": settings.google_geocoding_api_key,
            },
        )
        payload = response.json() or {}
        if payload.get("status") != "OK":
            return None
        for component in (payload.get("results") or [{}])[0].get("address_components", []):
            if "country" in component.get("types", []):
                return component.get("short_name")
    except Exception as exc:
        log.warning("spot_country_unavailable", lat=lat, lon=lon, error=str(exc))
    return None


@dataclass(frozen=True)
class Classification:
    """The verdict plus everything needed to SHOW it. `detail` goes to the
    `spots.classification` JSONB column verbatim."""

    verdict: Verdict
    detail: dict[str, Any]
    classified_at: datetime

    @property
    def difficulty(self) -> str:
        return self.verdict.difficulty.value


async def _zones(
    client: httpx2.AsyncClient, lat: float, lon: float, terrain_m: float | None
) -> list[dict] | None:
    """Published UAS zones containing the point, or None if ENAIRE did not answer.

    None and `[]` are different answers and the caller must not conflate them:
    an empty list means "asked, nothing there"; None means "could not ask".

    Each zone is judged against `OPEN_CATEGORY_CEILING_M` with the same
    `_zone_applies` the shoot planner uses — including its asymmetric terrain
    margin, so a zone is only ever ruled out when the flight clears its floor
    with room to spare. Undecidable stays undecidable and therefore counts.
    """
    try:
        response = await client.get(ENAIRE_ZONES_URL, params=_point_query(lon, lat))
        body = response.json() or {}
        # A missing ArcGIS layer answers HTTP 200 with an error body, so the
        # status code alone would read an outage as an empty sky.
        if "error" in body:
            raise ValueError("ArcGIS error body")
    except Exception as exc:
        log.warning("spot_zones_unavailable", lat=lat, lon=lon, error=str(exc))
        return None

    zones: list[dict] = []
    for feature in body.get("features", []):
        attrs = feature.get("attributes", {})
        zones.append(
            {
                "name": zone_name(attrs.get("name")),
                "identifier": attrs.get("Identifier") or attrs.get("identifier"),
                "kind": attrs.get("extendedProperties"),
                "reasons": attrs.get("reasons"),
                "message": attrs.get("message"),
                # Metres, converted from feet when ENAIRE published feet (#292).
                "lower": metres_of(attrs.get("lower"), attrs.get("uom")),
                "lower_reference": attrs.get("lowerReference"),
                "upper": metres_of(attrs.get("upper"), attrs.get("uom")),
                "upper_reference": attrs.get("upperReference"),
                "applies_at_height": _zone_applies(
                    metres_of(attrs.get("lower"), attrs.get("uom")),
                    attrs.get("lowerReference"),
                    OPEN_CATEGORY_CEILING_M,
                    terrain_m,
                ),
            }
        )
    return zones


async def _protected(session: AsyncSession, lat: float, lon: float) -> list[dict] | None:
    """MITECO areas containing the point, or None if the query broke."""
    try:
        rows = (
            (
                await session.execute(
                    text(
                        """
                    SELECT name, designation, authority, dataset_vintage
                    FROM protected_areas
                    WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                    LIMIT 20
                    """
                    ),
                    {"lat": lat, "lon": lon},
                )
            )
            .mappings()
            .all()
        )
    except Exception as exc:
        log.warning("spot_protected_unavailable", lat=lat, lon=lon, error=str(exc))
        return None
    return [dict(row) for row in rows]


async def _nearest_aerodrome(
    session: AsyncSession, lat: float, lon: float
) -> tuple[dict | None, bool]:
    """(nearest aerodrome or None, query_ok).

    Great-circle over the stored lat/lon, same as `GET /geo/aerodromes`: these
    are points, not polygons, and PostGIS would buy nothing here.
    """
    deg_lat = AERODROME_SEARCH_KM / 111.0
    deg_lon = AERODROME_SEARCH_KM / 70.0  # generous at Iberian latitudes
    try:
        row = (
            (
                await session.execute(
                    text(
                        """
                    SELECT icao, name, kind,
                           (6371 * acos(LEAST(1, GREATEST(-1,
                               cos(radians(:lat)) * cos(radians(lat))
                               * cos(radians(lon) - radians(:lon))
                               + sin(radians(:lat)) * sin(radians(lat))
                           )))) AS distance_km
                    FROM aerodromes
                    WHERE kind <> 'ABANDONED'
                      AND lat BETWEEN :lat_min AND :lat_max
                      AND lon BETWEEN :lon_min AND :lon_max
                    ORDER BY distance_km
                    LIMIT 1
                    """
                    ),
                    {
                        "lat": lat,
                        "lon": lon,
                        "lat_min": lat - deg_lat,
                        "lat_max": lat + deg_lat,
                        "lon_min": lon - deg_lon,
                        "lon_max": lon + deg_lon,
                    },
                )
            )
            .mappings()
            .first()
        )
    except Exception as exc:
        log.warning("spot_aerodromes_unavailable", lat=lat, lon=lon, error=str(exc))
        return None, False
    return (dict(row) if row else None), True


async def classify_point(
    session: AsyncSession,
    lat: float,
    lon: float,
    *,
    tenant_id: str,
    environment: list[str] | None = None,
) -> Classification:
    """The whole verdict for one coordinate. Never raises.

    `tenant_id` does not describe the spot —a spot is community data and has no
    tenancy owner, that is its third class of data— but **who caused the call to
    Open-Meteo** inside it (the terrain elevation). It is a call to the same
    provider and under the same licence as the forecast, so it is counted the same
    way (issue #191), and it is charged to whoever asked for it: that is the
    criterion of `costs.ALLOCATION_CRITERIA["ia"]`, direct attribution and not
    apportionment. Mandatory and with no default so that a new route classifying a
    point cannot leave the call uncounted. The three places that call here sit
    behind `CurrentPrincipal`, so there is always a tenant.
    """
    # Which country this is decides whether our sources can speak for it. The
    # box is only a cheap reject so a spot in Chile costs no geocoding call;
    # anything plausibly Iberian gets the real answer, because the box itself
    # cannot tell Spain from Portugal.
    country: str | None = None
    if maybe_in_coverage(lat, lon):
        async with httpx2.AsyncClient(timeout=TIMEOUT_S) as client:
            country = await _country(client, lat, lon)

    covered = country == COVERED_COUNTRY
    if not covered:
        verdict = classify(
            airspace_available=True,
            zones=[],
            protected_available=True,
            protected_areas=[],
            nearest_aerodrome_km=None,
            # Nothing was asked and nothing needed to be: out of coverage the
            # verdict is `sin_cobertura` whatever the three flags say. They are
            # passed as "available" so that this call cannot be read as a lookup
            # that failed — see the first check of `classify`.
            aerodromes_available=True,
            environment=environment,
            covered=False,
        )
        classified = Classification(
            verdict=verdict,
            detail={
                "covered": False,
                "country": country,
                "reasons": verdict.reasons,
                "complete": True,
                "sources": [],
                # Said in the data, not only in the copy, so anything that reads
                # a spot row later cannot mistake this for a checked verdict.
                "coverage_note": (
                    "Aerset comprueba el espacio aéreo en España. Este punto queda fuera."
                ),
            },
            classified_at=datetime.now(UTC),
        )
        log.info("spot_classified_out_of_coverage", lat=lat, lon=lon)
        return classified

    async def _from_our_database() -> tuple[list[dict] | None, tuple[dict | None, bool]]:
        """The two database lookups, ONE AFTER THE OTHER, and that is the point.

        **An `AsyncSession` cannot serve two queries at once**, and putting
        `_protected` and `_nearest_aerodrome` side by side in the `gather` below
        was the shape this function shipped with until wave 84. What it cost is
        worth writing down, because the symptom was silence in both directions:

        - On a session that already holds a connection the `gather` **does not
          fail and does not parallelise anything**. SQLAlchemy's asyncpg adapter
          serialises statements behind an `_execute_mutex`, so the second query
          simply queues. Measured on 2026-09-14: a gathered `pg_sleep(0.5)` plus a
          trivial `SELECT` finished in 0,514 s wall, and the trivial one reported
          0,514 s of its own — it waited for the whole sleep. So the concurrency
          was never real; the `gather` only ever bought the risk.
        - On a session that does NOT yet hold one, the second query raises
          `InvalidRequestError: This session is provisioning a new connection;
          concurrent operations are not permitted` — and **both helpers catch
          their own exceptions**, so nothing reaches a 500. Measured the same day
          against the local stack with a cold session: `_protected` won the race
          and answered `[]`, `_nearest_aerodrome` lost it and returned
          `(None, False)`, and a point **3,1 km from LEXJ** came out `libre` with
          `complete=True`. That row satisfies migration 0086's three proof marks
          —they describe the OTHER two lookups— so it is stored, served verbatim
          as a green pin, and never re-checked (#195).

        **And the cold session is reachable, it is not a laboratory condition.**
        This function's only guarantee of a warm one is `_terrain_elevation`
        above, which writes a `usage_events` row through the same session — except
        when Open-Meteo's cap is exceeded, where issue #88 decided the terrain
        figure DEGRADES: `_frenar_al_proveedor` raises before `record_usage` is
        reached, `_terrain_elevation` answers `None`, and on `GET /spots/classify`
        nothing else has touched the session yet. So the one path that was built
        to degrade gently is the path that turned the aerodrome rule off.

        Same fix and same reasoning as `routes/public_regulation.py` (wave 83,
        lane c), which found this on the requirements route by reading a field
        that should have had a number in it. The ENAIRE fetch is httpx2 and touches
        no session, so it stays concurrent with this; the two queries inside are
        sequential. Two round trips to our own Postgres cost a millisecond each.
        """
        return (await _protected(session, lat, lon)), (await _nearest_aerodrome(session, lat, lon))

    async with httpx2.AsyncClient(timeout=TIMEOUT_S) as client:
        # Terrain first and on its own: an AMSL zone floor cannot be resolved
        # without it, and fetching it in parallel with the zones would mean
        # judging them with a figure that had not arrived yet. It is one small
        # request, and when it fails those floors simply stay undecidable.
        terrain_m = await _terrain_elevation(client, lat, lon, session=session, tenant_id=tenant_id)
        zones, (protected, aerodrome_result) = await asyncio.gather(
            _zones(client, lat, lon, terrain_m),
            _from_our_database(),
        )
    aerodrome, aerodrome_ok = aerodrome_result

    verdict = classify(
        airspace_available=zones is not None,
        zones=zones or [],
        protected_available=protected is not None,
        protected_areas=protected or [],
        # An unreachable aerodromes table must not read as "no aerodrome
        # nearby", and until wave 84 `None` alone said both things at once — so
        # it said neither, and the 8 km rule was simply skipped. The distance and
        # the availability now travel as two arguments, which is what lets
        # `classify` fail closed on this lookup as it already did on the others.
        nearest_aerodrome_km=(aerodrome or {}).get("distance_km") if aerodrome_ok else None,
        aerodromes_available=aerodrome_ok,
        environment=environment,
        covered=True,
    )

    detail: dict[str, Any] = {
        "covered": True,
        "country": country,
        "zones": zones or [],
        "zones_available": zones is not None,
        "protected_areas": protected or [],
        "protected_available": protected is not None,
        "nearest_aerodrome": aerodrome,
        "aerodromes_available": aerodrome_ok,
        # Both shown in the sheet: the verdict rests on them, so hiding them
        # would make it unauditable by the person standing at the spot.
        "judged_at_height_m": OPEN_CATEGORY_CEILING_M,
        "terrain_elevation_m": terrain_m,
        "reasons": verdict.reasons,
        "complete": verdict.complete,
        # Shown next to the verdict. A classification without its source and
        # date would be this product asserting a legal fact, which it does not do.
        "attribution": ENAIRE_ATTRIBUTION,
        "sources": ["ENAIRE servAIS (ED-318)", "MITECO/IEPNB", "Aerset aerodromes"],
    }

    classified = Classification(verdict=verdict, detail=detail, classified_at=datetime.now(UTC))
    log.info(
        "spot_classified",
        lat=lat,
        lon=lon,
        difficulty=classified.difficulty,
        complete=verdict.complete,
        zones=len(zones or []),
    )
    return classified


#: `stale_before(days=30)` used to live here and went with issue #195. It was the
#: cut-off for a reclassification that **never existed**: zero callers in the whole
#: tree, and yet the thing that most looked like a half-built mechanism. It is
#: worse than the prose beside it — a sentence can be read sceptically, a function
#: with a default of 30 days reads as a policy in force. The day it is decided
#: where the provider's calls are accounted for (see the header), the cut-off is
#: written again next to the job that uses it, not before.

#: Re-exported so callers can compare without importing the domain module too.
UNKNOWN = Difficulty.DESCONOCIDO
