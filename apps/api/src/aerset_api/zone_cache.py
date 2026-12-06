# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cache in front of servAIS for the PUBLIC zone map (carril D1, #261).

`GET /v1/geo/public/zones` was **one request to `enaire.es` per call, with no
cache and no bucket**, which is what ADR-055 («El ritmo», point 1) names as the
first thing to close before `api.lowlevel.now` exists outside the VPN: on a
published hostname that route is a free proxy against a third party this product
depends on for a verdict, and one we hold **no reuse authorisation from** (README
ADR-012).

## Why the key is a SNAPPED box and not the box that was asked for

An exact-bbox key would be a cache that never hits, and that is measured by
reading the two callers rather than guessed:

- **The web** (`apps/web/src/components/spots/VolarMap.tsx`) builds the query out
  of MapLibre's `getBounds()`, four full-precision doubles. Its own in-browser
  cache rounds them to two decimals — which is the admission that the raw numbers
  never repeat — but the URL it sends carries the unrounded ones, so two people
  looking at the same piece of map send two different keys.
- **The phone** (`apps/mobile/src/fly/point.ts`) asks for a 0,05° box centred on a
  GPS fix. A fix is unique by construction.

So the box is snapped OUTWARD to a grid before it is used as a key and before it
is sent upstream. Outward and never inward: a shrunk box would drop a polygon
that touches the corner of somebody's viewport, and a zone that is not painted is
the one lie this screen must never tell.

**`GRID_DEGREES` is 0,05**, which is the phone's own box size (~5,5 km tall at
43°N) and about a town. What it costs, measured on 2026-09-11 against servAIS:

| box | zones | upstream bytes |
|---|---|---|
| Santander, phone box 0,05° raw | 5 | 28.819 |
| Santander, snapped to the grid | 5 | 28.819 |
| Madrid, phone box 0,05° raw | 13 | 73.251 |
| Madrid, snapped to the grid | 20 | 129.133 |
| widest viewport allowed (1,5°x1,5°, Madrid) | 161 | 935.213 |

Snapping therefore costs up to ~76% more upstream bytes on a dense area and buys
a key that repeats. The extra polygons do NOT reach the caller: the route filters
what it serves back to the box that was asked for, so the answer is the same
answer, and the superset is what sits in memory.

## Why not one upstream call per TILE

Tiling — split the box into cells, fetch and cache each cell, union them — is the
shape that hits most often, and it was rejected on the measurement: the widest
viewport this route allows (1,5°) is 30x30 cells of this grid, so a cold cache
would turn ONE call to servAIS into **nine hundred**. This cache exists to take
load off that service; a design whose worst case multiplies it by three orders of
magnitude fails at the only job it has. Snapping keeps the worst case at exactly
one upstream call per request, which is what the route already costs today.

## The TTL comes from ENAIRE's own publication date

The route already serves that date: `updateDateTime`, which it returns as
`updated_at`. Measured on 2026-09-11, the five zones over Santander all carry
`2026-06-08T10:30:47` — **ninety-five days old** — and the dataset
(`SRV_UAS_ZG_data_V2`) is versioned on the 28-day AIRAC cycle. Ten minutes is
therefore between three and four orders of magnitude inside the cadence of the
data itself, and it is not a new number: `apps/web/src/pages/api/zonas.ts` has
been sending `Cache-Control: public, max-age=600` since 2026-08-05 with exactly
this argument («las zonas cambian de mes a mes, no de minuto a minuto»). Taking
the same figure makes the two layers agree instead of inventing a third.

**`STALE_SECONDS` is the OTHER half and it is not a TTL.** An entry past its TTL
is never served as if it were fresh; it is kept for an hour so that there is a
last-known answer to fall back on when the upstream is unreachable or the rate
limit has degraded the route — a real ENAIRE answer with ENAIRE's own date on it,
which beats `available: false` in both cases. Past an hour it is forgotten, so a
cache nobody evicts cannot outlive an AIRAC roll-over.

## The bound is VERTICES, not entries, because entries differ by 160x

A cached entry is one polygon over Barcelona (10.464 bytes) or the 161 of the
widest viewport allowed over Madrid, and that one measures 11.731 vertices / ~1,7
MB of Python floats for its first 120 alone (measured the same day, deep
`sys.getsizeof` over the parsed rings: ~143 bytes per vertex). Counting entries
would let 256 of those become hundreds of megabytes inside a pod whose limit is
640Mi (`infra/kustomize/base/api/deployment.yaml`), which is a cache that can be
used to kill the replica — the opposite of protecting anything. So the budget is
in vertices, `MAX_ENTRIES` is a second ceiling for the case the budget cannot see
(thousands of tiny boxes), and both evict least-recently-used.

**The entry holds the WHOLE answer, uncapped, and the route caps what it serves.**
That is not an oversight of the bound: capping on the way in, over a box bigger
than the caller's, would keep 120 polygons that may not be over their viewport at
all and drop the one they are standing in.

## It is per PROCESS, and that is said rather than discovered

Like `geomagnetic.py`'s, and with the same consequence: with N replicas the
ceiling is N calls per TTL per box, and a deploy empties it. What a shared cache
would buy is not worth a Redis in the path of a public map, and the rate limit —
which is counted in PostgreSQL and therefore IS shared — is what bounds the total
regardless of how many replicas miss at once. **A cache that survives a restart is
a decision and a migration; this is neither.**
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from math import ceil, floor
from typing import Any

#: The cell of the key grid, in degrees. See the header for what it was measured
#: against and why it is the phone's own box size.
GRID_DEGREES = 0.05

#: How long an entry is served as fresh. ENAIRE's own cadence is the 28-day AIRAC
#: cycle and the data measured was 95 days old; this is the web layer's existing
#: `max-age=600`, taken rather than reinvented.
TTL_SECONDS = 600

#: How long an expired entry is KEPT, to have a last-known answer when the
#: upstream fails or the rate limit degrades the route. Never served as fresh.
STALE_SECONDS = 3600

#: Ceiling on cached vertices. 200.000 is ~28 MiB at the measured ~143 bytes per
#: vertex, i.e. under 5% of the pod's 640Mi limit, and seventeen of the widest
#: viewport this route will answer at all.
VERTEX_BUDGET = 200_000

#: Second ceiling, for the case the budget above cannot see: thousands of tiny
#: boxes, each a handful of vertices, is a dictionary that grows without ever
#: spending the vertex budget.
MAX_ENTRIES = 256

#: Measured on 2026-09-11 over the widest viewport's parsed rings (11.731 vertices,
#: 1.720.272 bytes by deep `sys.getsizeof`). It is documentation for the budget
#: above, not something this module computes with.
BYTES_PER_VERTEX = 143

#: A snapped box, as integer grid indices: `(south, north, west, east)`. Integers
#: and not floats on purpose — `-77 * 0.05` is `-3.8500000000000005`, and a key
#: that depends on the last bit of a float is a key that sometimes misses itself.
BoxKey = tuple[int, int, int, int]


@dataclass(frozen=True)
class Entry:
    """One cached answer: what was parsed, when, and how much of the budget it holds.

    `zones` is deliberately `list[Any]`: this module never looks inside it. The
    shape belongs to `routes/geo.py` (it is what that route turns into
    `ZonePolygon`), and importing it here would be a cycle for no gain — what a
    cache has to know about its payload is its size and its age.
    """

    zones: list[Any]
    vertices: int
    stored_at: float

    def age_s(self, now: float) -> float:
        return now - self.stored_at

    def is_fresh(self, now: float) -> bool:
        return self.age_s(now) < TTL_SECONDS


def snap(*, north: float, south: float, east: float, west: float) -> BoxKey:
    """The grid cell indices that CONTAIN this box.

    Outward on all four sides, so the snapped box is always a superset of the one
    asked for: `floor` on the low edges and `ceil` on the high ones. A box that
    already sits on the grid snaps to itself.

    Nothing is clamped here. The indices are turned back into degrees by
    `degrees()`, which is where the poles and the antimeridian are dealt with,
    because the KEY has to stay a pure function of the four numbers — clamping
    inside would make two different boxes near the pole share a key and then
    disagree about what that key means.
    """
    return (
        floor(south / GRID_DEGREES),
        ceil(north / GRID_DEGREES),
        floor(west / GRID_DEGREES),
        ceil(east / GRID_DEGREES),
    )


def degrees(key: BoxKey) -> tuple[float, float, float, float]:
    """`(north, south, east, west)` in degrees for a snapped key, clamped to the globe.

    Rounded to six decimals — about ten centimetres — because the multiplication
    leaves the float noise the key exists to avoid, and a query string reading
    `-3.8500000000000005` is noise travelling to somebody else's server.
    """
    south, north, west, east = key
    return (
        min(90.0, round(north * GRID_DEGREES, 6)),
        max(-90.0, round(south * GRID_DEGREES, 6)),
        min(180.0, round(east * GRID_DEGREES, 6)),
        max(-180.0, round(west * GRID_DEGREES, 6)),
    )


class ZoneCache:
    """Bounded LRU with a TTL and a stale window. Not thread-safe, and not asked to be.

    Every request runs on one event loop and nothing here awaits, so a lookup and
    a store cannot interleave with each other. What CAN happen is two requests
    missing the same box at once and both going upstream: that costs one extra
    call to servAIS and is bounded by the rate limit, whereas a lock would make
    every reader of a hot box wait on one slow fetch. `geomagnetic.py` takes the
    lock because it has ONE entry and a cold burst is N callers on that entry;
    here the entries are per-viewport and the burst is spread across them.
    """

    def __init__(self) -> None:
        self._entries: OrderedDict[BoxKey, Entry] = OrderedDict()
        self._vertices = 0
        #: Counters for the log line, not for `/analitica`: `rate_limit` is the
        #: only counter with a row in the database and it counts the MISSES, which
        #: is what actually reaches ENAIRE.
        self.hits = 0
        self.misses = 0

    def look_up(self, key: BoxKey, *, now: float | None = None) -> Entry | None:
        """The entry for this box, fresh or stale, or `None` if there is none.

        **Freshness is the CALLER's question**, asked through `Entry.is_fresh`.
        Returning only fresh entries would throw away the stale one at exactly the
        moment it is worth most — the upstream is down, or the bucket is spent —
        and that fallback is half of what this cache is for.

        Counting happens here and counts a stale entry as a MISS, because a stale
        entry is one that is about to cost a call to servAIS.
        """
        moment = time.monotonic() if now is None else now
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return None
        if entry.age_s(moment) >= STALE_SECONDS:
            self._forget(key)
            self.misses += 1
            return None
        self._entries.move_to_end(key)
        if entry.is_fresh(moment):
            self.hits += 1
        else:
            self.misses += 1
        return entry

    def store(
        self,
        key: BoxKey,
        zones: list[Any],
        *,
        vertices: int,
        now: float | None = None,
    ) -> None:
        """Keep this answer, evicting the oldest until both ceilings hold.

        An entry bigger than the whole budget would evict everything and then sit
        there alone, so it is simply not cached: measured, the biggest answer this
        route can produce is 11.731 vertices against a budget of 200.000, so this
        branch is unreachable today and exists so that raising the cap on polygons
        cannot quietly turn the cache into one entry.
        """
        if vertices > VERTEX_BUDGET:
            return
        moment = time.monotonic() if now is None else now
        self._forget(key)
        self._entries[key] = Entry(zones=zones, vertices=vertices, stored_at=moment)
        self._vertices += vertices
        while self._entries and (
            self._vertices > VERTEX_BUDGET or len(self._entries) > MAX_ENTRIES
        ):
            oldest, _ = next(iter(self._entries.items()))
            if oldest == key:
                # The newcomer is the least-recently-used only when it is the one
                # thing in here, and then there is nothing to evict but itself.
                break
            self._forget(oldest)

    def clear(self) -> None:
        """Forget everything. For tests, and named for what it does — a module
        global that survives between tests is a shared fixture whether or not
        anybody admits it is one (`geomagnetic.reset_cache`'s reason)."""
        self._entries.clear()
        self._vertices = 0
        self.hits = 0
        self.misses = 0

    @property
    def vertices(self) -> int:
        return self._vertices

    def __len__(self) -> int:
        return len(self._entries)

    def _forget(self, key: BoxKey) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._vertices -= entry.vertices


#: The process's cache. One instance, imported by the route; `clear()` is what a
#: test calls between cases.
ZONES = ZoneCache()
