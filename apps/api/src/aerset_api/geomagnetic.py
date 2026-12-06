# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading the planetary Kp from NOAA SWPC, ONCE for the whole process.

The index itself, the licence that lets us serve it and the rule that we publish
no verdict over it are in `aerset_domain.geomagnetic`. What is here is the two
things that cannot live in a pure package: the call, and the cache in front of
it.

## The cache is GLOBAL, and that is the decision this module exists for

**One entry, no key, no tenant.** Issue #240 trap 2, and it is deliberately the
OPPOSITE of what the code next door does:

- `_por_plan` in `routes/geo.py` tiers the forecast per plan, because the
  forecast is per coordinate and depth is what the ladder sells.
- `_open_meteo` in the same file counts and brakes PER TENANT, because
  Open-Meteo bills per call and a tenant's traffic is that tenant's cost.

Neither reason survives contact with Kp. **It is a single planetary number that
changes every three hours**: two tenants asking within the same interval are
asking for a byte-identical answer, so a per-tenant cache would multiply one free
datum by the number of organisations and turn it into a hammering of a public
service that asks us for nothing. Copying the shape of the code beside this one
is the specific mistake the issue was written to prevent, so the shape is
different on purpose and the reason is written here rather than in a commit
message.

Two consequences worth stating, because they look like bugs and are not:

- **A rate-limited or unauthorised caller costs NOAA nothing**, since the value
  they would be served is already in memory. That is why the lookup can sit
  before the per-tenant brake in `geo.py` without opening a hole.
- **The cache is per PROCESS, not per cluster.** With N replicas the ceiling is
  N calls per TTL, which at our size is single digits per hour against an
  endpoint whose own `cache-control` is 60 s. A shared cache would buy nothing
  and would put a Redis dependency in the path of a datum whose absence is
  already handled.

## Failure is a state, never a number

An outage returns `available=False`, and the response says so: `geo.py` already
does exactly this for the protected-area lookup, and for the same reason —
reporting «Kp 0» because a query broke would publish the quietest reading the
scale has on the strength of a failure. A failed attempt is cached BRIEFLY
(`_FAILURE_TTL`) so that a NOAA outage does not turn every one of our requests
into a fresh ten-second timeout, which would take our own latency down with
theirs.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx2
from pydantic import BaseModel

from aerset_domain.geomagnetic import ATTRIBUTION, SOURCE_URL, latest_kp, storm_scale

logger = logging.getLogger(__name__)

#: Kp is published on three-hour intervals, so anything under three hours is
#: fresh enough by construction. Fifteen minutes is the compromise: it bounds
#: how stale a reading can look on screen right after an interval rolls over,
#: while keeping the whole process to four calls an hour.
_TTL = timedelta(minutes=15)

#: A failure is remembered for much less than a success. Long enough that a NOAA
#: outage cannot make every request of ours pay a network timeout, short enough
#: that the value comes back on its own within a minute of NOAA returning.
_FAILURE_TTL = timedelta(minutes=1)

#: Short on purpose. This call is never the reason our own response is late: if
#: NOAA is slow the forecast still goes out, with the Kp marked unavailable.
_TIMEOUT_SECONDS = 5.0


class PlanetaryKp(BaseModel):
    """Geomagnetic activity, for the PLANET, inside a response about a point.

    **`scope` is a constant and it travels anyway** (issue #240 trap 1). The
    envelope this rides in — `WeatherForecast` — carries `lat` and `lon`, so
    every other figure in it is about one coordinate and a reader has no reason
    to suspect this one is not. The field name says «planetary» and this field
    says it again in the payload, so a client that renders the response
    generically cannot paint it as another layer of the map.

    There is deliberately no severity, no colour and no verdict here: see the
    header of `aerset_domain.geomagnetic` for why, and `flight_conditions.py`
    for where the verdicts that DO exist are computed. This value is not one of
    their inputs.

    `available=False` means the reading could not be obtained. It is not a quiet
    magnetic field and it must never be rendered as one.
    """

    available: bool
    scope: Literal["planetary"] = "planetary"
    #: The published index, 0-9. `None` whenever `available` is False.
    kp: float | None = None
    #: NOAA's own G rung (`"G1"`…`"G5"`), or `None` when the reading is below
    #: where that scale begins. `None` is a fact about the scale, not a verdict.
    scale: str | None = None
    #: Start of the three-hour interval NOAA stamped on the reading, ISO with
    #: its timezone. The date of the datum, like every other provenance here.
    observed_at: str | None = None
    attribution: str = ATTRIBUTION
    source_url: str = SOURCE_URL


#: The whole cache: the moment it expires and what it holds. A single module
#: global and not a dict, because there is nothing to key it by — see the header.
_cached: tuple[datetime, PlanetaryKp] | None = None

#: So that N concurrent cold requests make ONE call and not N. Without it the
#: first burst after a deploy is exactly the hammering the cache exists to stop.
_lock = asyncio.Lock()

_UNAVAILABLE = PlanetaryKp(available=False)


def reset_cache() -> None:
    """Forget the cached reading.

    For tests, and named for what it does rather than hidden behind an
    underscore: a module global that survives between tests is a shared fixture
    whether or not it is admitted to be one.
    """
    global _cached
    _cached = None


async def planetary_kp() -> PlanetaryKp:
    """The current planetary Kp, from cache when it is fresh.

    Never raises. Every failure — network, HTTP status, a payload that does not
    parse — comes back as `available=False`, because the caller is a weather
    route and a space-weather outage is not a reason to fail a wind forecast.
    """
    global _cached
    now = datetime.now(UTC)
    if _cached is not None and now < _cached[0]:
        return _cached[1]

    async with _lock:
        # Checked again inside the lock: everyone who queued behind the caller
        # that actually made the call is served by it instead of repeating it.
        if _cached is not None and datetime.now(UTC) < _cached[0]:
            return _cached[1]
        reading = await _fetch()
        ttl = _TTL if reading.available else _FAILURE_TTL
        _cached = (datetime.now(UTC) + ttl, reading)
        return reading


async def _fetch() -> PlanetaryKp:
    try:
        async with httpx2.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            response = await client.get(SOURCE_URL)
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("NOAA answered something that is not a series")
        newest = latest_kp(payload)
        if newest is None:
            raise ValueError("no usable record in the NOAA series")
    except Exception:
        # WARNING and not ERROR: nothing of ours is broken and nothing degrades
        # except one optional figure. It is logged at all so that a NOAA outage
        # is visible as itself instead of as a field that quietly stopped
        # appearing on a screen.
        logger.warning("planetary Kp unavailable", exc_info=True)
        return _UNAVAILABLE

    kp, observed = newest
    return PlanetaryKp(
        available=True,
        kp=kp,
        scale=storm_scale(kp),
        observed_at=observed.isoformat(),
    )
