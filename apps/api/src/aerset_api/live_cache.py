# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the live view remembers between two polls, so polling costs nobody a call (#341).

`GET /v1/shoots/{id}/live` is asked every 30-60 s for as long as a crew is on site.
Two of its inputs come from third parties through doors that DO NOT cache on their
own, by design, because the planning screens want an answer about a date and a
window: the forecast (`geo.weather` → `_open_meteo`, counted and braked per tenant)
and the zones/NOTAM (`geo.airspace` → ENAIRE, plus one counted Open-Meteo elevation
call). Called on every poll they would cost one to three third-party calls per
minute per crew. So the live view calls them through THIS memo, and the doors
themselves are untouched: what leaves still leaves through them, counted and
braked exactly as for the screens.

## The order is the design (`zone_cache.py`'s)

1. **A fresh entry answers** — no call, no bucket, no usage row: a call that did not
   leave this process cost nobody anything.
2. **A failure is remembered for `FAILURE_TTL_S`**, so a provider outage does not
   turn every poll into a fresh timeout (the Kp module's rule).
3. **Otherwise the door is called**, and what it answers is stored when it is an
   answer (`available`); a failed call serves the LAST GOOD entry while it is
   younger than `stale_for`, with its age, and never an empty sky.

## How long, and why each number

- **Forecast: 15 min fresh, served stale up to 2 h.** Open-Meteo's hourly series
  moves once an hour; «now and the next hour» cannot change faster than that.
- **Zones and NOTAM: 10 min fresh, served stale up to 30 min.** A NOTAM that becomes
  active is computed from the stored validity and schedule at EVERY poll
  (`live_state`), so the activation instant is exact; what the TTL delays is only
  learning of a NOTAM PUBLISHED in the last ten minutes, and the screen shows the
  list's age.

## It is per PROCESS, and nothing is stored

With N replicas the ceiling is N calls per TTL per shoot; a deploy empties it.
Keyed by tenant, shoot, locale and the inputs that change the answer (point,
ceiling, day, the aircraft's limits), so an edit of the shoot is a new key. The
forecast's ground elevation is also kept per shoot, for the traffic alert's
3.000 ft band (`routes/traffic.py`): in a process that has not served `/live` for
that shoot it is `None`, and the band then rules nothing out — the side that fails
closed.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeVar

T = TypeVar("T")

WEATHER_TTL_S = 15 * 60
WEATHER_STALE_S = 2 * 3600
AIRSPACE_TTL_S = 10 * 60
AIRSPACE_STALE_S = 30 * 60
FAILURE_TTL_S = 60
MAX_ENTRIES = 256
#: The ground elevation of a shoot's point, kept as long as a forecast entry.
GROUND_TTL_S = WEATHER_STALE_S


@dataclass(frozen=True)
class Held[V]:
    """What the memo hands back: the value, when it was fetched, and whether fresh."""

    value: V
    fetched_at: datetime
    fresh: bool
    #: Why it is not fresh: `rate_limited` | `upstream_unavailable`.
    reason: str | None = None

    @property
    def age_s(self) -> int:
        return max(0, round((datetime.now(UTC) - self.fetched_at).total_seconds()))


@dataclass
class _Entry:
    value: object | None
    fetched_at: datetime | None
    stored_at: float
    failed_until: float = 0.0
    failure_reason: str | None = None


class LiveMemo:
    """Bounded LRU. One event loop, no `await` between a read and its write."""

    def __init__(self) -> None:
        self._entries: OrderedDict[Hashable, _Entry] = OrderedDict()

    def clear(self) -> None:
        """For tests: a module global that survives between tests is a shared fixture."""
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    def failure_of(self, key: Hashable) -> str | None:
        """Why the last attempt for `key` failed (`rate_limited`…), or `None`."""
        entry = self._entries.get(key)
        return entry.failure_reason if entry is not None else None

    def _put(self, key: Hashable, entry: _Entry) -> None:
        self._entries.pop(key, None)
        self._entries[key] = entry
        while len(self._entries) > MAX_ENTRIES:
            self._entries.popitem(last=False)

    async def remembered(
        self,
        key: Hashable,
        fetch: Callable[[], Awaitable[T]],
        *,
        ttl_s: int,
        stale_for_s: int,
        is_answer: Callable[[T], bool],
        rate_limited_on: tuple[type[BaseException], ...] = (),
        now: float | None = None,
    ) -> Held[T] | None:
        """The value for `key`: fresh from memory, fetched, or the last good one.

        `None` only when nothing was ever fetched and this attempt failed: the caller
        says «no pudimos consultarlo», never an empty answer. An exception in
        `rate_limited_on` is a failure with reason `rate_limited` (our own brake in
        front of the provider, #88); any other one is `upstream_unavailable`.
        """
        clock = time.monotonic() if now is None else now
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
            if entry.value is not None and clock - entry.stored_at < ttl_s:
                return Held(entry.value, entry.fetched_at, fresh=True)  # pyright: ignore[reportArgumentType, reportReturnType]  # ty: ignore[invalid-argument-type, invalid-return-type]
            if clock < entry.failed_until:
                return self._stale(entry, clock, stale_for_s, entry.failure_reason)

        try:
            value = await fetch()
        except rate_limited_on:
            return self._failed(key, entry, clock, stale_for_s, "rate_limited")
        except Exception:
            return self._failed(key, entry, clock, stale_for_s, "upstream_unavailable")
        if not is_answer(value):
            return self._failed(key, entry, clock, stale_for_s, "upstream_unavailable")
        fetched_at = datetime.now(UTC)
        self._put(key, _Entry(value=value, fetched_at=fetched_at, stored_at=clock))
        return Held(value, fetched_at, fresh=True)

    def _failed(
        self, key: Hashable, entry: _Entry | None, clock: float, stale_for_s: int, reason: str
    ) -> Held | None:
        kept = entry or _Entry(value=None, fetched_at=None, stored_at=clock)
        kept.failed_until = clock + FAILURE_TTL_S
        kept.failure_reason = reason
        self._put(key, kept)
        return self._stale(kept, clock, stale_for_s, reason)

    @staticmethod
    def _stale(entry: _Entry, clock: float, stale_for_s: int, reason: str | None) -> Held | None:
        if entry.value is None or entry.fetched_at is None:
            return None
        if clock - entry.stored_at >= stale_for_s:
            return None
        return Held(entry.value, entry.fetched_at, fresh=False, reason=reason)


#: The two memos of the process: the forecast and the zones/NOTAM.
WEATHER = LiveMemo()
AIRSPACE = LiveMemo()

#: shoot id → (ground elevation in metres, monotonic instant stored).
_GROUND: OrderedDict[str, tuple[float, float]] = OrderedDict()


def remember_ground(shoot_id: str, elevation_m: float | None) -> None:
    if elevation_m is None:
        return
    _GROUND.pop(shoot_id, None)
    _GROUND[shoot_id] = (float(elevation_m), time.monotonic())
    while len(_GROUND) > MAX_ENTRIES:
        _GROUND.popitem(last=False)


def ground_of(shoot_id: str) -> float | None:
    """The ground elevation at a shoot's point, metres, if this process knows it."""
    held = _GROUND.get(shoot_id)
    if held is None:
        return None
    elevation, stored = held
    if time.monotonic() - stored >= GROUND_TTL_S:
        _GROUND.pop(shoot_id, None)
        return None
    return elevation


def clear() -> None:
    """For tests."""
    WEATHER.clear()
    AIRSPACE.clear()
    _GROUND.clear()
