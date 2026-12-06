# SPDX-License-Identifier: AGPL-3.0-or-later
"""The door to the Open Glider Network, and the cache in front of it (#304).

`aerset_domain.glider_traffic` reads the answers and decides what of them may
reach a screen; this module ASKS, remembers and says what went wrong. It is the
only place in the product that talks to `live.glidernet.org` and
`ddb.glidernet.org`, for the reason `air_traffic.py` gives for adsb.lol: a new
call site has to come through here, where the brakes and the counters are not
optional.

## The same shape as adsb.lol's door, one step longer

1. **The cache**, keyed by the same snapped cell (`air_traffic.cell_of`), fresh for
   `air_traffic.TTL_SECONDS` — its OWN `TrafficCache`, so the two networks never
   share an entry, a cooldown or an eviction. What it holds is what may already be
   DRAWN: the privacy check runs before anything is stored.
2. **The upstream's own «stop»**: after a 429 this process does not ask the
   gateway for `COOLDOWN_AFTER_429_S`. Nobody has seen the gateway answer 429;
   the brake is here because the day it does, retrying at once would be the
   worst answer to a volunteer service.
3. **The studio's bucket** (`OGN_TRAFFIC_PER_TENANT`), then **the platform's**
   (`OGN_PER_MINUTE`, `OGN_PER_HOUR`).
4. **The call**, counted in a `finally` as one `ogn_lookup` row.
5. **The privacy check** (the step adsb.lol does not need): the device ids the
   answer names, minus those checked in the last `PRIVACY_TTL_S`, go to the DDB in
   batches of `glider_traffic.DDB_BATCH`, each batch one `ogn_devices_lookup` row.
   It has no bucket of its own and does not need one: it only runs after a call
   that LEFT for the gateway, so the gateway's buckets bound it (at most one batch
   per sixty new devices). After a DDB failure it is not asked again for
   `DDB_COOLDOWN_S`, and meanwhile what could not be checked is NOT drawn — the
   answer says `privacy_unverified` and the screen says some OGN aircraft may be
   missing.

## `PRIVACY_TTL_S` is fifteen minutes, and the number is OGN's

The opt-in/opt-out page says a change in the DDB «normally takes up to 15 min for
the data to become visible in OGN». Remembering a device's choice for longer than
OGN itself takes to apply it would be the one place where this layer is slower
than the network to honour a «do not track me». What is remembered is the choice
(two booleans) keyed by the id, in memory, and nothing else of the DDB's row.

## Past any brake it DEGRADES, per source

The route asks both networks and each one fails on its own: OGN down leaves the
adsb.lol aircraft drawn, and the notice names the missing source. Never an empty
sky, never a 429 to the browser.

## Nothing is stored, and nothing identifying is logged

No log line carries a position, a device id, a registration or a receiver: they
carry the cell, counts, bytes and milliseconds. The cache holds identifier-free
`Sighting`s; the privacy memory holds ids and their two flags, which are the DDB's
own public answer and are forgotten after fifteen minutes.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.air_traffic import (
    TTL_SECONDS,
    Reading,
    TrafficCache,
    _degrade,
    _from,
)
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.tenancy import OGN_DEVICES_LOOKUP, OGN_LOOKUP, record_usage
from aerset_domain import air_traffic, glider_traffic
from aerset_domain.rate_limits import OGN_PER_HOUR, OGN_PER_MINUTE, OGN_TRAFFIC_PER_TENANT

log = structlog.get_logger()

COOLDOWN_AFTER_429_S = 60
TIMEOUT_SECONDS = 8
#: The study's Spain-wide box (650 km around Madrid) was 28 KB for 306 aircraft; a
#: cell's box holds a handful. A body past this is not an answer to what we asked.
MAX_BYTES = 2 * 1024 * 1024
#: The DDB answers a few hundred bytes for a batch of ids; the whole database, if
#: the filter were ever ignored, is ~5 MB. Past this it is not our answer.
MAX_DDB_BYTES = 512 * 1024
#: How long a device's privacy choice is remembered: OGN's own propagation time.
PRIVACY_TTL_S = 15 * 60
#: After the DDB fails, how long it is not asked again.
DDB_COOLDOWN_S = 60
#: Bound on the remembered choices: a busy summer weekend over Spain names a few
#: hundred devices; this is room for many times that.
MAX_PRIVACY_ENTRIES = 5000

#: Why a fresh answer may still be missing aircraft (`Reading.incomplete`).
PRIVACY_UNVERIFIED = "privacy_unverified"

USER_AGENT = "Aerset traffic layer (+https://aerset.com; info@aerset.com)"


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here. A test substitutes this name."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})


class PrivacyMemory:
    """Device id → (choice, stored_at), bounded, plus the DDB's cooldown."""

    def __init__(self) -> None:
        self._choices: dict[str, tuple[glider_traffic.DevicePrivacy | None, float]] = {}
        self.cooldown_until = 0.0

    def known(self, now: float) -> dict[str, glider_traffic.DevicePrivacy | None]:
        """The choices still inside `PRIVACY_TTL_S`; the expired ones are forgotten."""
        fresh = {k: v for k, v in self._choices.items() if now - v[1] < PRIVACY_TTL_S}
        if len(fresh) != len(self._choices):
            self._choices = fresh
        return {k: v[0] for k, v in fresh.items()}

    def remember(self, choices: dict[str, glider_traffic.DevicePrivacy | None], now: float) -> None:
        for device, choice in choices.items():
            self._choices[device] = (choice, now)
        if len(self._choices) > MAX_PRIVACY_ENTRIES:
            oldest = sorted(self._choices.items(), key=lambda kv: kv[1][1])
            for device, _ in oldest[: len(self._choices) - MAX_PRIVACY_ENTRIES]:
                del self._choices[device]

    def clear(self) -> None:
        self._choices.clear()
        self.cooldown_until = 0.0

    def __len__(self) -> int:
        return len(self._choices)


#: The process's one cache of drawable OGN answers, and its privacy memory.
CACHE = TrafficCache()
PRIVACY = PrivacyMemory()


async def _brake(session: AsyncSession, tenant_id: str) -> int | None:
    """The studio's bucket, then the platform's two. Returns the seconds to wait, or `None`."""
    for limit, suffix in (
        (OGN_TRAFFIC_PER_TENANT, tenant_id),
        (OGN_PER_MINUTE, ""),
        (OGN_PER_HOUR, ""),
    ):
        mark = await hit_limit(session, limit, suffix)
        if mark.exceeded:
            note_excess(mark)
            return mark.reset_seconds
    return None


async def _check_privacy(
    positions: tuple[glider_traffic.Position, ...],
    *,
    session: AsyncSession,
    tenant_id: str,
    key: air_traffic.CellKey,
) -> dict[str, glider_traffic.DevicePrivacy | None]:
    """The privacy choice of every device id the answer names that can be vouched for.

    Ids already remembered are not asked again. An id missing from the returned
    map could NOT be checked, and `glider_traffic.visible` drops it.
    """
    now = time.monotonic()
    known = PRIVACY.known(now)
    wanted = [d for d in glider_traffic.ids_to_check(positions) if d not in known]
    if not wanted or now < PRIVACY.cooldown_until:
        return known
    for start in range(0, len(wanted), glider_traffic.DDB_BATCH):
        batch = wanted[start : start + glider_traffic.DDB_BATCH]
        started = time.monotonic()
        try:
            async with _client() as client:
                response = await client.get(glider_traffic.ddb_url(batch))
            response.raise_for_status()
            if len(response.content) > MAX_DDB_BYTES:
                raise air_traffic.UnreadableTraffic(f"{len(response.content)} bytes")
            choices = glider_traffic.privacy_from(response.json(), batch)
        except (httpx2.HTTPError, ValueError) as exc:
            PRIVACY.cooldown_until = time.monotonic() + DDB_COOLDOWN_S
            log.warning(
                "ogn_privacy_check_failed",
                cell=list(key),
                devices=len(batch),
                error=type(exc).__name__,
                ms=round((time.monotonic() - started) * 1000),
            )
            break
        finally:
            await record_usage(session, tenant_id, OGN_DEVICES_LOOKUP)
        PRIVACY.remember(choices, time.monotonic())
        known.update(choices)
    return known


async def lookup(lat: float, lon: float, *, session: AsyncSession, tenant_id: str) -> Reading:
    """The drawable OGN sightings of the cell that contains this point.

    Raises `Unavailable` only when there is nothing to serve at all; every brake
    and every failure first tries the last known answer — `air_traffic.lookup`'s
    contract, which the route relies on for both sources alike.
    """
    key = air_traffic.cell_of(lat, lon)
    now = time.monotonic()
    held = CACHE.look_up(key, now)
    if held is not None and held.age_s(now) < TTL_SECONDS:
        log.debug("ogn_traffic_cache_hit", cell=list(key), aircraft=len(held.sightings))
        return _from(held, fresh=True)

    if now < CACHE.cooldown_until:
        wait = max(1, round(CACHE.cooldown_until - now))
        return _degrade(key, held, "upstream_busy", wait, now, "ogn_traffic")

    wait = await _brake(session, tenant_id)
    if wait is not None:
        return _degrade(key, held, "rate_limited", wait, now, "ogn_traffic")

    url = glider_traffic.live_url(key)
    started = time.monotonic()
    status: int | None = None
    try:
        async with _client() as client:
            response = await client.get(url)
        status = response.status_code
        if status == 429:
            CACHE.cooldown_until = time.monotonic() + COOLDOWN_AFTER_429_S
            log.warning("ogn_traffic_upstream_refused", cell=list(key), status=429)
            return _degrade(key, held, "upstream_busy", COOLDOWN_AFTER_429_S, now, "ogn_traffic")
        response.raise_for_status()
        body = response.content
        if len(body) > MAX_BYTES:
            raise air_traffic.UnreadableTraffic(f"{len(body)} bytes")
        positions = glider_traffic.positions_from(body.decode("utf-8", errors="replace"))
    except (httpx2.HTTPError, ValueError) as exc:
        log.warning(
            "ogn_traffic_upstream_failed",
            cell=list(key),
            status=status,
            error=type(exc).__name__,
            ms=round((time.monotonic() - started) * 1000),
        )
        return _degrade(key, held, "upstream_unavailable", None, now, "ogn_traffic")
    finally:
        await record_usage(session, tenant_id, OGN_LOOKUP)

    fetched_at = datetime.now(UTC)
    ms = round((time.monotonic() - started) * 1000)
    privacy = await _check_privacy(positions, session=session, tenant_id=tenant_id, key=key)
    drawable = glider_traffic.visible(positions, privacy)
    note = PRIVACY_UNVERIFIED if drawable.unverified else None
    log.info(
        "ogn_traffic_upstream",
        cell=list(key),
        received=len(positions),
        aircraft=len(drawable.sightings),
        unverified=drawable.unverified,
        bytes=len(body),
        ms=ms,
    )
    CACHE.store(key, drawable.sightings, fetched_at, time.monotonic(), note)
    return Reading(sightings=drawable.sightings, fetched_at=fetched_at, fresh=True, incomplete=note)
