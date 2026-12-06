# SPDX-License-Identifier: AGPL-3.0-or-later
"""The door to ENAIRE's infrastructure zones, and the cache in front of it (#286).

`aerset_domain.infrastructure` reads the answers; this module ASKS and
remembers. It asks ENAIRE's servAIS layer `ZGUAS_Infraestructuras` (layer 0 of
the same `SRV_UAS_ZG_data_V2` service whose layer 2 `routes/geo.py` already
reads) which zones lie within 160 m of a point.

## Measured on 2026-09-23, and why it may be asked from the viability panel

A point query with `distance=150` answered in **0,13-0,19 s** over Puerta del
Sol, Atocha, Santander, the Sardinero and a field in Ávila — the order of the
zone lookup `routes/geo.py::airspace` already makes on every shoot page. So,
unlike the Catastro, this one IS asked by the viability route (#278's «not one
new third-party call» has this one exception, written there too).

## No brake of its own, and that follows a precedent rather than skipping one

`routes/geo.py::airspace` asks servAIS for the studio without a bucket: the
studio is behind a session and `API_PER_USER` already bounds a loop. This does
the same, with an in-process cache (`LookupCache`, 10 minutes — the TTL of
`zone_cache.py` for the same provider) in front, so a panel and a page that ask
for the same point in the same minute cost one call.

## It fails CLOSED

A missing ArcGIS service answers HTTP 200 with a JSON error body; `arcgis_query`
turns that into `None` and `infrastructure.parse_zones` refuses anything without
a feature list. Both are `Unavailable`, never an empty list, and a failure is
never cached.

## The licence, unchanged

ENAIRE's legal notice asks for written authorisation to reuse its data and it
has NOT been obtained (README ADR-012) — the same standing as every other ENAIRE
datum in the product. The screen attributes it, prints ENAIRE's own edit date
and links to ENAIRE's viewer, where the last word is.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx2
import structlog

from aerset_api.cadastre import LookupCache
from aerset_api.routes.flight_context import arcgis_query
from aerset_domain import buildings, infrastructure

log = structlog.get_logger()

#: Measured 0,13-0,19 s. Ten seconds is fifty times that and still short enough
#: that a dark ENAIRE does not hold the viability panel for long.
TIMEOUT_SECONDS = 10

#: The TTL `zone_cache.py` gives ENAIRE's zones, for the same provider and the
#: same kind of datum (a published zone that changes on ENAIRE's schedule).
TTL_SECONDS = 600


class Unavailable(Exception):
    """ENAIRE could not be asked or its answer could not be read."""


@dataclass(frozen=True)
class InfrastructureLookup:
    zones: tuple[infrastructure.InfrastructureZone, ...]
    consulted_at: datetime

    @property
    def vertices(self) -> int:
        return sum(zone.vertices for zone in self.zones)


#: The process's cache, keyed like the Catastro's (four decimals, ~11 m).
CACHE: LookupCache[InfrastructureLookup] = LookupCache(ttl_seconds=TTL_SECONDS)


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here (`cadastre._client`'s reason)."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


async def lookup(lat: float, lon: float) -> InfrastructureLookup:
    """The infrastructure zones ENAIRE publishes within the radius of a point.

    Asked around the ROUNDED point with the radius widened by the rounding margin
    (`infrastructure.query_params`), so the cached answer holds every zone within
    `infrastructure.SEARCH_RADIUS_M` of the real one; the caller measures from the
    real point.
    """
    key = buildings.cache_key(lat, lon)
    held = CACHE.get(key)
    if held is not None:
        log.debug("enaire_infrastructure_cache_hit", zones=len(held.zones))
        return held
    started = time.monotonic()
    async with _client() as client:
        payload = await arcgis_query(
            client, infrastructure.ZONES_URL, infrastructure.query_params(*key)
        )
    if payload is None:
        raise Unavailable("no usable answer")
    try:
        zones = infrastructure.parse_zones(payload)
    except infrastructure.InfrastructureError as exc:
        log.warning("enaire_infrastructure_unreadable", error=str(exc))
        raise Unavailable(str(exc)) from None
    log.info(
        "enaire_infrastructure_upstream",
        zones=len(zones),
        ms=round((time.monotonic() - started) * 1000),
    )
    found = InfrastructureLookup(tuple(zones), datetime.now(UTC))
    CACHE.put(key, found)
    return found
