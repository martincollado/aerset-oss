# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the live view reads off a NOTAM at THIS instant (issue #341).

PURE, and deliberately thin: whether a NOTAM reaches a flight is `notam.assess_notam`
and nothing here judges that again. What this module adds is the one question the
planning screens never asked — «is it active NOW, and if not, WHEN does it next
activate?» — answered with the same two readings `notam.py` already trusts: the
validity period (items B and C, UTC) and the daily schedule (item D, only the
shapes `parse_daily_windows` understands).

- **Active now** is `assess_notam` over a zero-length window at `now`, at the
  shoot's ceiling. A schedule it cannot read keeps the NOTAM active (its `UNKNOWN`
  never removes anything) and `schedule_known` says so — the fail-closed reading.
- **Next activation** is the earliest instant in `(now, until]` where the period and
  a daily window both hold. With no item D it is the start of the period. With an
  item D we cannot read it is `None` — we do not know when, and the NOTAM is already
  reported active by the rule above, so nothing is lost by not guessing.
- A NOTAM whose floor is above the shoot's ceiling never activates for this flight.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from aerset_domain.notam import (
    FlightWindow,
    NotamRecord,
    Verdict,
    assess_notam,
    parse_daily_windows,
    parse_level_m_agl,
)


def active_now(record: NotamRecord, now: datetime, height_m: float | None) -> tuple[bool, bool]:
    """`(active, schedule_known)` at `now` for a flight up to `height_m` AGL."""
    verdict = assess_notam(record, FlightWindow(start=now, end=now, max_height_m_agl=height_m))
    return verdict.applies, verdict.schedule != Verdict.UNKNOWN


def next_activation(
    record: NotamRecord, now: datetime, until: datetime, height_m: float | None
) -> datetime | None:
    """The earliest instant in `(now, until]` at which this NOTAM is in force, or `None`."""
    if now.tzinfo is None or until.tzinfo is None:
        raise ValueError("next_activation needs timezone-aware instants")
    floor = parse_level_m_agl(record.lower_text)
    if height_m is not None and floor is not None and height_m < floor:
        return None
    if record.valid_to is not None and record.valid_to <= now:
        return None
    start = max(now, record.valid_from) if record.valid_from is not None else now
    end = min(until, record.valid_to) if record.valid_to is not None else until
    if start > end:
        return None
    if record.schedule is None:
        # In force for its whole period: it activates when the period starts.
        if record.valid_from is not None and now < record.valid_from <= until:
            return record.valid_from
        return None
    windows = parse_daily_windows(record.schedule)
    if windows is None:
        return None
    candidates: list[datetime] = []
    day = start.astimezone(UTC).date()
    last_day = end.astimezone(UTC).date()
    while day <= last_day:
        midnight = datetime.combine(day, time(0, 0), tzinfo=UTC)
        for lo, hi in windows:
            opens = midnight + timedelta(minutes=lo)
            closes = midnight + timedelta(minutes=hi)
            if closes <= start or opens > end:
                continue
            # A window already open when the period starts activates AT the start.
            at = max(opens, start)
            if at > now:
                candidates.append(at)
        day += timedelta(days=1)
    return min(candidates) if candidates else None
