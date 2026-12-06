# SPDX-License-Identifier: AGPL-3.0-or-later
"""The brief «Pensar ideas en Lightwake» hands to Lightwake (issue #615, F5a / D10).

From a shoot or a project the studio opens a NEW project in Lightwake with the
place, the date, the drone and the briefing's restrictions already filled in. This
module is the whole contract of what travels, and it is an ALLOW-LIST: a field is
here because somebody decided it may leave, and nothing is copied by name from the
shoot. The client, the crew, the operator, the registration numbers and the free
notes are not in it, and `test_lightwake_handoff.py` writes them into the shoot
first and asserts they are absent from the serialised brief.

## How it travels

Not in the address. The button POSTs, the API stores this brief frozen under a code
of 256 bits (only its SHA-256 is kept, migration 0168) and the browser is sent to
Lightwake with the code alone. Lightwake's SERVER redeems the code over HTTPS from
the address in ITS configuration, never one that came in the link. The code is
readable again until it expires — the confirmation screen reloads — and it dies at
`HANDOFF_TTL`.

## What it says, and what it does not

The restrictions are the requirements Aerset's permit engine computed for that
shoot, with their authority and status: advice with its source, never a permit.
Lightwake writes them as «según Aerset, fecha» and leaves the place in «por
comprobar» (its CLAUDE.md, «Realidad»).
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

#: Bumped when a key changes meaning or leaves; a key added keeps it.
BRIEF_SCHEMA_VERSION = "2026-12-04"

#: How long the code redeems. Thirty minutes: the click, the sign-in or the sign-up
#: (a magic link included) and a read of the confirmation screen. Anything longer
#: is a link left in a history that still opens a stranger's place and date.
HANDOFF_TTL = timedelta(minutes=30)

#: The code's length is the argument: 256 bits make an attempt cap unnecessary
#: (`flight_share.new_share_token`, same shape and no prefix on purpose: a prefix is
#: a string a crawler can grep for).
CODE_BYTES = 32

#: Coordinates leave rounded to four decimals (~11 m): a place to plan around, not
#: the point a person stood on.
COORD_DECIMALS = 4

#: A free text that leaves is cut here, so a long sentence typed into a title cannot
#: carry a paragraph across.
MAX_TEXT = 200
MAX_RESTRICTIONS = 12

#: Statuses of a requirement that mean «nothing is asked of you here».
_NOT_ASKED = frozenset({"NOT_REQUIRED"})


def new_code() -> str:
    return secrets.token_urlsafe(CODE_BYTES)


def _text(value: object) -> str | None:
    if value is None:
        return None
    out = " ".join(str(value).split())[:MAX_TEXT]
    return out or None


def _coord(value: float | None) -> float | None:
    return None if value is None else round(float(value), COORD_DECIMALS)


def restriction(title: object, authority: object, status: object, deadline: date | None) -> dict:
    return {
        "title": _text(title) or "",
        "authority": _text(authority),
        "status": str(status) if status is not None else None,
        "deadline": deadline.isoformat() if deadline else None,
    }


def build_brief(
    *,
    title: str,
    place_name: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    scheduled_date: date | None = None,
    is_night: bool = False,
    start_time: str | None = None,
    end_time: str | None = None,
    max_height_m: int | None = None,
    drones: Iterable[tuple[str | None, str]] = (),
    requirements: Iterable[Mapping[str, Any]] = (),
    equipment_warnings: Iterable[str] = (),
    checked_at: datetime,
    disclaimer: str,
) -> dict[str, Any]:
    """The brief, from plain values. Every key is spelled out here."""
    asked = [r for r in requirements if r.get("status") not in _NOT_ASKED][:MAX_RESTRICTIONS]
    place: dict[str, Any] | None = None
    if place_name or (lat is not None and lon is not None):
        place = {"name": _text(place_name), "lat": _coord(lat), "lon": _coord(lon)}
    return {
        "schema_version": BRIEF_SCHEMA_VERSION,
        "source": "aerset",
        "title": _text(title) or "",
        "place": place,
        "date": scheduled_date.isoformat() if scheduled_date else None,
        "is_night": bool(is_night),
        "window": {"start": start_time, "end": end_time} if start_time and end_time else None,
        "max_height_m": max_height_m,
        "drones": [{"brand": _text(brand), "model": _text(model) or ""} for brand, model in drones],
        "restrictions": asked,
        "equipment_warnings": [t for t in (_text(w) for w in equipment_warnings) if t],
        "checked_at": checked_at.isoformat(),
        "disclaimer": disclaimer,
    }
