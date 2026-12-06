# SPDX-License-Identifier: AGPL-3.0-or-later
"""A NOTAM read at an INSTANT (#341): active now, and when it next activates.

`live_state` judges through `notam.assess_notam` and `parse_daily_windows`; these
pin the instants — item D is UTC, windows that cross midnight, a period that has
not started, a floor above the ceiling, and a schedule we cannot read (active, and
no invented activation time).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from aerset_domain.live_state import active_now, next_activation
from aerset_domain.notam import NotamRecord

NOW = datetime(2026, 10, 1, 7, 30, tzinfo=UTC)
UNTIL = NOW + timedelta(hours=12)


def _record(**overrides) -> NotamRecord:
    base = {
        "notam_id": "E1/26",
        "valid_from": datetime(2026, 9, 1, 0, 0, tzinfo=UTC),
        "valid_to": datetime(2026, 12, 31, 23, 59, tzinfo=UTC),
        "schedule": "0800-2100",
        "lower_text": "GND",
        "upper_text": "120M AGL",
    }
    return NotamRecord(**(base | overrides))


def test_outside_its_daily_window_it_is_not_active_and_activates_at_the_window() -> None:
    record = _record()
    assert active_now(record, NOW, 60) == (False, True)
    assert next_activation(record, NOW, UNTIL, 60) == datetime(2026, 10, 1, 8, 0, tzinfo=UTC)


def test_inside_its_window_it_is_active() -> None:
    assert active_now(_record(), NOW + timedelta(hours=1), 60) == (True, True)


def test_a_window_crossing_midnight_activates_at_its_evening_start() -> None:
    record = _record(schedule="2200-0600")
    at = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    assert active_now(record, at, 60)[0] is False
    assert next_activation(record, at, at + timedelta(hours=12), 60) == datetime(
        2026, 10, 1, 22, 0, tzinfo=UTC
    )


def test_a_period_that_has_not_started_activates_when_it_starts() -> None:
    starts = NOW + timedelta(minutes=20)
    record = _record(valid_from=starts, schedule=None)
    assert active_now(record, NOW, 60)[0] is False
    assert next_activation(record, NOW, UNTIL, 60) == starts


def test_a_period_starting_inside_an_open_window_activates_at_the_period() -> None:
    starts = datetime(2026, 10, 1, 9, 15, tzinfo=UTC)
    record = _record(valid_from=starts)
    assert next_activation(record, NOW, UNTIL, 60) == starts


def test_a_floor_above_the_ceiling_never_activates_for_this_flight() -> None:
    record = _record(lower_text="150M AGL")
    assert active_now(record, NOW + timedelta(hours=1), 60)[0] is False
    assert next_activation(record, NOW, UNTIL, 60) is None


def test_an_unreadable_schedule_is_ACTIVE_and_its_activation_is_not_invented() -> None:
    record = _record(schedule="SR-SS")
    assert active_now(record, NOW, 60) == (True, False)
    assert next_activation(record, NOW, UNTIL, 60) is None


def test_beyond_the_lookahead_is_none_and_expired_is_none() -> None:
    record = _record(schedule="2300-2330")
    assert next_activation(record, NOW, NOW + timedelta(hours=2), 60) is None
    old = _record(valid_to=NOW - timedelta(minutes=1))
    assert next_activation(old, NOW, UNTIL, 60) is None


def test_naive_instants_are_refused() -> None:
    with pytest.raises(ValueError):
        next_activation(_record(), datetime(2026, 10, 1, 7, 30), UNTIL, 60)
