# SPDX-License-Identifier: AGPL-3.0-or-later
"""The door to adsb.lol, and the cache in front of it (#296).

`aerset_domain.air_traffic` reads the answers and decides what of them may
reach a screen; this module ASKS, remembers and says what went wrong. It is the
only place in the product that talks to `api.adsb.lol`, for the reason
`cadastre.py` gives: a new call site has to come through here, and here the three
brakes and the counter are not optional.

## The browser never talks to adsb.lol, and that is three rules at once

The web's CSP is `connect-src 'self'`, so the map cannot fetch a third party; the
licence asks for attribution and for a rate nobody published; and one viewer per
call would multiply adsb.lol's load by our number of users. Everything therefore
goes browser → web route → this API → here → adsb.lol, and here is where the call
count is decided.

## The order of the steps is the design (`zone_cache.py`'s, one brake longer)

1. **The cache.** Keyed by the snapped CELL (`air_traffic.cell_of`), fresh for
   `TTL_SECONDS`. A fresh entry never reaches adsb.lol and never touches a bucket:
   an answer that does not leave this process costs nobody anything, and charging
   it would refuse people for work that was not done.
2. **The upstream's own «stop»**, in process. adsb.lol answered 429 to the study
   at the seventh quick call, with no `Retry-After`, and **retrying early extended
   the block** (the retry eight seconds later was refused again). So after a 429
   this process does not ask again for `COOLDOWN_AFTER_429_S`, whatever the
   buckets say: it is the one brake that reacts to THEIR answer instead of
   counting ours.
3. **The studio's bucket** (`TRAFFIC_PER_TENANT`), then **the platform's**
   (`ADSB_LOL_PER_MINUTE`, `ADSB_LOL_PER_HOUR`). Tenant first so a studio past
   its share does not also spend the platform's.
4. **The call**, counted in a `finally` as one `air_traffic_lookup` row, like
   `_open_meteo` and `cadastre._ask`: a call that failed was still a call.

## Past any brake it DEGRADES, and says how old the answer is

Never a 429 to the browser: the layer is situational awareness on a map that is
also the airspace map, and refusing it would be the kind of failure that looks
like the map broke. The answer is the **last known one for that cell**, kept for
`STALE_SECONDS` past its TTL and served with its age and `stale: true`, or —when
there is none— `Unavailable`, which the screen says as «no hemos podido consultar
el tráfico», never as an empty sky.

**`STALE_SECONDS` is two minutes and not the zone cache's hour**: a zone published
by ENAIRE is valid for weeks; an aircraft position two minutes old is ~6 km away
at 100 kt, and past that a dot on the map is a lie about where somebody is.

## It is per PROCESS, and nothing is stored

With N replicas the ceiling is N calls per TTL per cell, and a deploy empties it;
the buckets, counted in PostgreSQL, are what bound the total regardless. The
cache holds the IDENTIFIER-FREE sightings the domain module built (no `r`, no
`flight`, no `hex` ever enters this memory) and forgets them after two minutes and
ten seconds. **No log line carries a position**: they carry the cell, counts,
bytes and milliseconds.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.tenancy import AIR_TRAFFIC_LOOKUP, record_usage
from aerset_domain import air_traffic
from aerset_domain.rate_limits import (
    ADSB_LOL_PER_HOUR,
    ADSB_LOL_PER_MINUTE,
    TRAFFIC_PER_TENANT,
)

log = structlog.get_logger()

#: Fresh for as long as the browser waits between two looks: one watched cell then
#: costs at most six calls a minute, however many people watch it.
TTL_SECONDS = air_traffic.REFRESH_SECONDS

#: How long an expired entry is kept to be served, SAYING its age, when a brake is
#: on or adsb.lol fails. Two minutes: see the header.
STALE_SECONDS = 120

#: After a 429 from adsb.lol, how long this process does not ask again. The study
#: saw the block lift «en menos de un minuto» and saw an early retry refused.
COOLDOWN_AFTER_429_S = 60

#: The study measured 16,3 KB for 29 aircraft in 25 nm over Madrid; a 13 nm cell
#: holds fewer. A body past this is not an answer to what we asked.
MAX_BYTES = 2 * 1024 * 1024

TIMEOUT_SECONDS = 8

#: Cells, not points: a handful are watched at once. The second ceiling is for the
#: case nobody expects — a sweep of distinct shoots — and keeps the dictionary small.
MAX_ENTRIES = 128

#: The `User-Agent` names us and where to complain, as the catalog's image fetcher
#: does: a volunteer project that sees an unknown client cannot write to it.
USER_AGENT = "Aerset traffic layer (+https://aerset.com; info@aerset.com)"


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here. A test substitutes this name."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})


class Unavailable(Exception):
    """No answer at all for this cell: nothing fresh and nothing recent enough.

    `reason` is the wire code the screen turns into a sentence.
    """

    def __init__(self, reason: str, retry_after: int | None = None) -> None:
        self.reason = reason
        self.retry_after = retry_after
        super().__init__(reason)


@dataclass(frozen=True)
class Reading:
    """What this module hands the route for one cell."""

    sightings: tuple[air_traffic.Sighting, ...]
    #: When adsb.lol answered.
    fetched_at: datetime
    #: `False` when a brake or a failure made us serve the last known answer.
    fresh: bool
    #: Why it is not fresh (`rate_limited`, `upstream_busy`, `upstream_unavailable`).
    degraded_reason: str | None = None
    retry_after: int | None = None
    #: Why a FRESH answer may still be missing aircraft — the OGN door's
    #: `privacy_unverified` (#304). adsb.lol's answers never carry one.
    incomplete: str | None = None


@dataclass(frozen=True)
class _Entry:
    sightings: tuple[air_traffic.Sighting, ...]
    fetched_at: datetime
    stored_at: float
    #: `Reading.incomplete` of the answer this entry holds, so a cache hit says it too.
    note: str | None = None

    def age_s(self, now: float) -> float:
        return now - self.stored_at


class TrafficCache:
    """Bounded LRU with a TTL and a stale window. One event loop, no `await` inside.

    Keyed by cell and blind to the source: the OGN door (#304) keeps an instance of
    its own, so the two networks never share an entry, a cooldown or an eviction.
    """

    def __init__(self) -> None:
        self._entries: OrderedDict[air_traffic.CellKey, _Entry] = OrderedDict()
        #: Monotonic instant before which adsb.lol is not asked (after a 429).
        self.cooldown_until = 0.0

    def look_up(self, key: air_traffic.CellKey, now: float) -> _Entry | None:
        """The entry for this cell, fresh or stale, or `None`. Freshness is the caller's."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.age_s(now) >= TTL_SECONDS + STALE_SECONDS:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return entry

    def store(
        self,
        key: air_traffic.CellKey,
        sightings: tuple[air_traffic.Sighting, ...],
        fetched_at: datetime,
        now: float,
        note: str | None = None,
    ) -> None:
        self._entries.pop(key, None)
        self._entries[key] = _Entry(sightings, fetched_at, now, note)
        while len(self._entries) > MAX_ENTRIES:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        """For tests: a module global that survives between tests is a shared fixture."""
        self._entries.clear()
        self.cooldown_until = 0.0

    def __len__(self) -> int:
        return len(self._entries)


#: The process's one cache.
CACHE = TrafficCache()


def _from(entry: _Entry, *, fresh: bool, reason: str | None = None, retry_after=None) -> Reading:
    return Reading(
        sightings=entry.sightings,
        fetched_at=entry.fetched_at,
        fresh=fresh,
        degraded_reason=reason,
        retry_after=retry_after,
        incomplete=entry.note,
    )


def _degrade(
    key: air_traffic.CellKey,
    held: _Entry | None,
    reason: str,
    retry_after: int | None,
    now: float,
    event_prefix: str = "air_traffic",
) -> Reading:
    """The last known answer with its age, or `Unavailable`. Never an empty sky."""
    if held is not None:
        log.warning(
            f"{event_prefix}_served_stale",
            cell=list(key),
            reason=reason,
            age_s=round(held.age_s(now)),
        )
        return _from(held, fresh=False, reason=reason, retry_after=retry_after)
    raise Unavailable(reason, retry_after)


async def _brake(session: AsyncSession, tenant_id: str) -> int | None:
    """The studio's bucket, then the platform's two. Returns the seconds to wait, or `None`."""
    for limit, suffix in (
        (TRAFFIC_PER_TENANT, tenant_id),
        (ADSB_LOL_PER_MINUTE, ""),
        (ADSB_LOL_PER_HOUR, ""),
    ):
        mark = await hit_limit(session, limit, suffix)
        if mark.exceeded:
            note_excess(mark)
            return mark.reset_seconds
    return None


async def lookup(lat: float, lon: float, *, session: AsyncSession, tenant_id: str) -> Reading:
    """The sightings of the cell that contains this point, from the cache or from adsb.lol.

    Raises `Unavailable` only when there is nothing to serve at all; every brake
    and every failure first tries the last known answer (see the header).
    """
    key = air_traffic.cell_of(lat, lon)
    now = time.monotonic()
    held = CACHE.look_up(key, now)
    if held is not None and held.age_s(now) < TTL_SECONDS:
        log.debug("air_traffic_cache_hit", cell=list(key), aircraft=len(held.sightings))
        return _from(held, fresh=True)

    if now < CACHE.cooldown_until:
        wait = max(1, round(CACHE.cooldown_until - now))
        return _degrade(key, held, "upstream_busy", wait, now)

    wait = await _brake(session, tenant_id)
    if wait is not None:
        return _degrade(key, held, "rate_limited", wait, now)

    url = air_traffic.point_url(key)
    started = time.monotonic()
    status: int | None = None
    try:
        async with _client() as client:
            response = await client.get(url)
        status = response.status_code
        if status == 429:
            CACHE.cooldown_until = time.monotonic() + COOLDOWN_AFTER_429_S
            log.warning("air_traffic_upstream_refused", cell=list(key), status=429)
            return _degrade(key, held, "upstream_busy", COOLDOWN_AFTER_429_S, now)
        response.raise_for_status()
        body = response.content
        if len(body) > MAX_BYTES:
            raise air_traffic.UnreadableTraffic(f"{len(body)} bytes")
        sightings = air_traffic.sightings_from(response.json())
    except (httpx2.HTTPError, ValueError) as exc:
        # `ValueError` covers a body that is not JSON and `UnreadableTraffic`, which
        # is one: a changed shape is «no pudimos leerlo», never «no hay nada».
        log.warning(
            "air_traffic_upstream_failed",
            cell=list(key),
            status=status,
            error=type(exc).__name__,
            ms=round((time.monotonic() - started) * 1000),
        )
        return _degrade(key, held, "upstream_unavailable", None, now)
    finally:
        await record_usage(session, tenant_id, AIR_TRAFFIC_LOOKUP)

    fetched_at = datetime.now(UTC)
    log.info(
        "air_traffic_upstream",
        cell=list(key),
        aircraft=len(sightings),
        bytes=len(body),
        ms=round((time.monotonic() - started) * 1000),
    )
    CACHE.store(key, sightings, fetched_at, time.monotonic())
    return Reading(sightings=sightings, fetched_at=fetched_at, fresh=True)
