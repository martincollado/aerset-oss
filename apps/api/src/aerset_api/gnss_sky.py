# SPDX-License-Identifier: AGPL-3.0-or-later
"""What `/v1/geo/gnss` holds between requests: the orbits, and the horizons (issue #288).

Two in-process caches, the shape `zone_cache.py` and `cadastre.py` already use —
no Redis, no table of ours for either. With N replicas each pod keeps its own
copy and a deploy empties both, which costs one re-read and one call; that is
the whole price.

## The orbits: re-read only when the worker has written

`gnss_elements` is replaced twice a day by the worker (`jobs/gnss_elements.py`).
Building ~150 SGP4 records per request would be wasted work, so the built set is
kept and a request only asks the database ONE cheap question — the newest
`fetched_at` and the row count — and rebuilds when the answer moved. A stale
answer is impossible by construction: the key IS what the table says now.

## The horizons: one elevation call per ~100 m cell, kept for a month

The terrain does not change. A profile is 97 points — the origin and 24 azimuths
x 4 distances (`gnss.HORIZON_*`) — and Open-Meteo's elevation API takes up to
100 coordinates in ONE request, so a new point costs exactly one metered call
(`routes/geo.py::_horizon`, through `_open_meteo`, `kind = terrain_elevation`).
Measured on 2026-09-23 over six Spanish points: 45-181 ms and 0,5-0,8 KB per
call. The key is the point rounded to 3 decimals (~110 m, a bit more than the
90 m cell of the model) and the profile is COMPUTED FOR THE ROUNDED POINT, so
two requests in the same cell cannot get two different skies.

Only a successful profile is kept. A failure (rate limit, provider down, a hole
in the answer) is never cached: the next request tries again, and until then
the answer says it is open sky.
"""

from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain import gnss

log = structlog.get_logger()

#: How long a horizon is kept. Terrain is not weather; a month bounds the memory
#: of a point nobody asks about any more, not the truth of the profile.
HORIZON_TTL = timedelta(days=30)
#: How many horizons one pod keeps. A profile is 24 floats; 4.096 of them are
#: well under a megabyte.
HORIZON_MAX_ENTRIES = 4096
#: The key's precision, in decimal degrees (see the header).
HORIZON_KEY_DECIMALS = 3


@dataclass(frozen=True)
class Orbits:
    element_sets: tuple[gnss.ElementSet, ...]
    satellites: gnss.Constellations
    #: When the worker downloaded them (the newest row), UTC.
    fetched_at: datetime


_orbits: tuple[tuple[datetime, int], Orbits] | None = None


async def orbits(session: AsyncSession) -> Orbits | None:
    """The stored orbits, built for propagation. `None` when the table is empty."""
    global _orbits
    newest, count = (
        await session.execute(text("SELECT max(fetched_at), count(*) FROM gnss_elements"))
    ).one()
    if newest is None or not count:
        return None
    key = (newest, int(count))
    if _orbits is not None and _orbits[0] == key:
        return _orbits[1]
    rows = (
        await session.execute(
            text("SELECT constellation, norad_id, name, epoch, omm FROM gnss_elements")
        )
    ).all()
    sets: list[gnss.ElementSet] = []
    for constellation, norad_id, name, epoch, omm in rows:
        fields = omm if isinstance(omm, dict) else json.loads(omm)
        sets.append(
            gnss.ElementSet(
                constellation=gnss.Constellation(constellation),
                norad_id=int(norad_id),
                name=name,
                epoch=epoch,
                fields={k: str(v) for k, v in fields.items()},
            )
        )
    built = Orbits(
        element_sets=tuple(sets),
        satellites=gnss.Constellations.of(sets),
        fetched_at=newest,
    )
    _orbits = (key, built)
    log.info("gnss_orbits_loaded", satellites=len(sets), fetched_at=newest.isoformat())
    return built


def horizon_key(lat: float, lon: float) -> tuple[float, float]:
    """The cell a point falls in — also the point the profile is computed FOR."""
    return (round(lat, HORIZON_KEY_DECIMALS), round(lon, HORIZON_KEY_DECIMALS))


_horizons: OrderedDict[tuple[float, float], tuple[float, gnss.HorizonProfile]] = OrderedDict()


def cached_horizon(key: tuple[float, float]) -> gnss.HorizonProfile | None:
    entry = _horizons.get(key)
    if entry is None:
        return None
    stored_at, profile = entry
    if monotonic() - stored_at > HORIZON_TTL.total_seconds():
        _horizons.pop(key, None)
        return None
    _horizons.move_to_end(key)
    return profile


def keep_horizon(key: tuple[float, float], profile: gnss.HorizonProfile) -> None:
    _horizons[key] = (monotonic(), profile)
    _horizons.move_to_end(key)
    while len(_horizons) > HORIZON_MAX_ENTRIES:
        _horizons.popitem(last=False)


def forget_everything() -> None:
    """For tests: both caches back to empty."""
    global _orbits
    _orbits = None
    _horizons.clear()
