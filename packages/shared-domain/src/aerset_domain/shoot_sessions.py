# SPDX-License-Identifier: AGPL-3.0-or-later
"""The session of a shoot's day, its events, its checklist phases (issue #341, 0150).

PURE: vocabularies, the phase of an operational checklist line, and the logbook
PROPOSAL a finished session leaves. The rows live in `shoot_sessions` and
`shoot_session_events` (migration 0150); the routes in `routes/live.py`.

## The phases of «Rodando», and how the three house moments map onto them

Migration 0094 gave the operational layer THREE moments, as templates with keys
namespaced by moment (`checklists.PREFIX_BY_MOMENT`): `PRESHOOT` («El día antes»),
`PREFLIGHT` («Antes de despegar») and `POSTFLIGHT` («Después de volar»). The live
view speaks of three PHASES of the day itself — before take-off, in flight, after
landing — and the mapping is by the line's KEY, so nothing existing moves:

| house moment | key prefix    | live phase        |
|---|---|---|
| PREFLIGHT    | `preflight.`  | `before_takeoff`  |
| POSTFLIGHT   | `postflight.` | `after_landing`   |
| PRESHOOT     | `preshoot.`   | `other` — the day BEFORE is not a phase of the day |
| (none)       | —             | `in_flight` — **no house list exists for it yet** |
| a tenant's own line (`own.*`) or one typed by hand | — | `other` |
| a KIT line, one per assigned piece (`equipment.<uuid>`, #371) | — | `before_takeoff` |

`in_flight` is in the vocabulary and in the `CHECK` so the day a house «En vuelo»
template exists (keys `inflight.`), its lines land there with no migration; until
then it is always empty, and that is said on screen rather than hidden. A tenant's
own template carries its moment on the TEMPLATE, never on the copied line
(`own.` keys have no moment), so its lines are `other` — the owner's decision on
whether to key them by moment is written in the #341 report.

## What a finished session proposes, and why it writes nothing

`logbook_proposal` turns a session into the fields of the logbook form (the names
of `routes/logbook.py::FlightIn`): the day, the shoot, the location, the local
start and end, the aircraft that flew the shoot. **It never writes a flight**: the
logbook is written by a person (`checklists.SUGGESTS_THE_LOGBOOK`), and a session is
not a flight — it is the time the crew was on site, not the time an aircraft was
airborne, so `duration_min` is left empty for the form to derive or the pilot to
type from the battery.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from aerset_domain.checklists import moment_of
from aerset_domain.kit_checklist import KEY_PREFIX as KIT_KEY_PREFIX

#: The two kinds of event a session records (the `CHECK` of 0150).
EVENT_KINDS: tuple[str, ...] = ("alert", "checklist")
ALERT = "alert"
CHECKLIST = "checklist"

#: The severities an alert event may carry (= `live_alerts.Severity`).
SEVERITIES: tuple[str, ...] = ("advisory", "caution", "warning")

#: The phases of the day, in the order the screen shows them (the `CHECK` of 0150).
PHASES: tuple[str, ...] = ("before_takeoff", "in_flight", "after_landing", "other")

#: House moment → live phase. `PRESHOOT` is deliberately absent: see the header.
PHASE_OF_MOMENT: dict[str, str] = {
    "PREFLIGHT": "before_takeoff",
    "INFLIGHT": "in_flight",
    "POSTFLIGHT": "after_landing",
}

#: A session records at most this many events. An alert is announced once per key
#: and cooldown, and a checklist has tens of lines, so a real day is dozens; the cap
#: is what stops a looping client from filling a table nobody reads.
MAX_EVENTS_PER_SESSION = 2000


def phase_of(item_key: str | None) -> str:
    """The live phase of an operational checklist line, by its key.

    A kit line (`equipment.<uuid>`, #371) is «antes de despegar»: the crew counts the
    kit before the first take-off. It has no house moment (`moment_of` is `None`).
    """
    if item_key and item_key.startswith(KIT_KEY_PREFIX):
        return "before_takeoff"
    moment = moment_of(item_key)
    if moment is None and item_key and item_key.startswith("inflight."):
        moment = "INFLIGHT"
    return PHASE_OF_MOMENT.get(moment or "", "other")


@dataclass(frozen=True)
class LogbookProposal:
    """What the logbook form could be filled with. Names follow `FlightIn`."""

    flown_on: date
    shoot_id: str
    location_id: str | None
    place: str | None
    #: Local clock times of the SESSION (not of a flight): `HH:MM`.
    start_time: str
    end_time: str | None
    #: The aircraft of the shoot; the pilot picks the one that flew (a flight row
    #: names ONE aircraft, and guessing it would decide the maintenance counter).
    aircraft_ids: tuple[str, ...]
    alerts: int
    checklist_marks: int


def logbook_proposal(
    *,
    shoot_id: str,
    location_id: str | None,
    place: str | None,
    started_at_local: datetime,
    ended_at_local: datetime | None,
    aircraft_ids: tuple[str, ...],
    alerts: int,
    checklist_marks: int,
) -> LogbookProposal:
    """The proposal for a session, from its LOCAL start and end (the caller converts)."""
    return LogbookProposal(
        flown_on=started_at_local.date(),
        shoot_id=shoot_id,
        location_id=location_id,
        place=place,
        start_time=started_at_local.strftime("%H:%M"),
        end_time=ended_at_local.strftime("%H:%M") if ended_at_local else None,
        aircraft_ids=aircraft_ids,
        alerts=alerts,
        checklist_marks=checklist_marks,
    )
