# SPDX-License-Identifier: AGPL-3.0-or-later
"""The traffic cache on its own (#296): TTL, stale window and the bound. No database.

The route's test (`test_air_traffic_route.py`) proves the ORDER of cache, brakes
and call against PostgreSQL; this one pins the three numbers the cache is built
on, with a clock passed in rather than waited for.
"""

from __future__ import annotations

from datetime import UTC, datetime

from aerset_api import air_traffic as door
from aerset_domain import air_traffic

KEY = air_traffic.cell_of(40.3708, -3.7851)
NOW = datetime(2026, 9, 23, 10, 0, tzinfo=UTC)


def test_the_ttl_is_the_cadence_the_browser_asks_at() -> None:
    """One watched cell costs at most six calls a minute however many people watch it."""
    assert door.TTL_SECONDS == air_traffic.REFRESH_SECONDS == 10
    assert 60 / door.TTL_SECONDS <= 6


def test_an_expired_entry_is_kept_for_the_stale_window_and_then_forgotten() -> None:
    cache = door.TrafficCache()
    cache.store(KEY, (), NOW, now=1000.0)
    fresh = cache.look_up(KEY, 1000.0 + door.TTL_SECONDS - 0.1)
    assert fresh is not None and fresh.age_s(1000.0 + door.TTL_SECONDS - 0.1) < door.TTL_SECONDS
    stale = cache.look_up(KEY, 1000.0 + door.TTL_SECONDS + 60)
    assert stale is not None, "an expired entry is what a brake degrades to"
    assert cache.look_up(KEY, 1000.0 + door.TTL_SECONDS + door.STALE_SECONDS) is None
    assert len(cache) == 0


def test_the_stale_window_is_minutes_and_not_the_zone_caches_hour() -> None:
    """An aircraft two minutes old is ~6 km away at 100 kt: past that it is a lie."""
    assert door.STALE_SECONDS <= 120


def test_the_bound_evicts_the_least_recently_used_cell() -> None:
    cache = door.TrafficCache()
    for i in range(door.MAX_ENTRIES + 5):
        cache.store((i, 0), (), NOW, now=float(i))
    assert len(cache) == door.MAX_ENTRIES
    assert cache.look_up((0, 0), float(door.MAX_ENTRIES)) is None
    assert cache.look_up((door.MAX_ENTRIES + 4, 0), float(door.MAX_ENTRIES + 4)) is not None


def test_clear_also_lifts_the_cooldown() -> None:
    cache = door.TrafficCache()
    cache.cooldown_until = 10**9
    cache.clear()
    assert cache.cooldown_until == 0.0


def test_the_cooldown_after_a_429_is_longer_than_the_block_the_study_saw_lift() -> None:
    """The study: the 429 «se levantó solo en menos de un minuto», and a retry eight
    seconds in was refused again. A minute of silence is the least that respects both."""
    assert door.COOLDOWN_AFTER_429_S >= 60
