# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the assistant is allowed to know about ONE flight (issue #249, phase 7).

COPIED VERBATIM from `apps/api/src/aerset_api/agent/flight.py` in wave 89: not
one line of its behaviour is rewritten, because every decision below was measured
— the token budget, which events survive the cap, how much of a context section
travels, and the pilot series that is never assembled. Its imports are
`aerset_domain` only, which is why the move costs nothing: no path changed.

Wave 90 retires the copy in `apps/api` when the API stops serving turns; until
then the two are byte-identical and `test_tools_are_the_measured_ones.py` says so.

`context.py` assembles the ground truth about a SHOOT — what the engine decided
about a flight somebody is planning. This is the other half and deliberately a
module of its own: what an aircraft MEASURED about a flight that already
happened, plus what our sources said over that track, composed small enough to
put in front of a model.

## Why it is here and not another tool query inside `tools.py`

Because it is not a query, it is a COMPOSITION of five sources that only agree at
this level — the `flights` row, `flight_events`, the `replay.v1` blob, the
inventory the flight hangs off, and the stored `flight_context.payload` — and
because two of those five need decisions that have nothing to do with SQL: which
events survive a cap, and how much of a context section can travel. Those
decisions live beside each other here rather than inside a tool body.

## THE PILOT'S OWN POSITION NEVER TRAVELS, and that is a property and not a rule

`flight_telemetry.pilot_blob` is not read on this path — the column is not in any
`SELECT` of this module. #243 decided that series is the owner's and the
importer's and nobody else's, and an assistant answer is read by whoever asked;
there is no principal here to check it against, so the series is not fetched at
all. **What is never assembled cannot be published by mistake**, which is the
same shape `parse_dji_log(keep_pilot=False)` already uses one floor down.

## THE VOICE (#223, in the past tense of #244)

Everything this module returns is DESCRIPTION: what the record measured, what our
sources said, and — where a context section came back `available: false` — the
REASON it could not be consulted, repeated verbatim from
`flight_context.payload`. Not one sentence here judges a flight, and the note the
result carries says so out loud to the model, because a tool result is data the
model reads and a rule it only sees in a system prompt is a rule that competes
with the numbers in front of it.

**The reason is repeated and never filled in.** «Could not be consulted» and
«there is nothing there» are two different facts, and the second one is a
completeness claim about a set we do not own. The note
`agent.flight.context_sections` is what says that in the payload itself.

## The token budget, and it is MEASURED and not estimated

Measured on 2026-09-09 against a real record — `DJIFlightRecord_2022-11-01_
[17-35-02].txt`, decrypted against DJI with `dji-log` 0.5.7, imported into the
local database and counted with Gemini's own `count_tokens` for
`gemini-3.5-flash-lite`, over the compact JSON the SDK actually serialises a
function response as:

    header + maxima + battery + notes, no events, no context ....    583 tokens
    + 20 events ..................................................  2.139
    + 47 events ..................................................  4.275
    + 70 events (the flight the brief asked to fit) ...............  6.114
    + 80 events (`MAX_EVENTS`) ...................................  6.941
    + the stored context of that same flight, 9 sections .......... +1.273
    ------------------------------------------------------------------------
    the whole summary of a 121-event flight WITH its context ......  8.200

So an event costs about **79 tokens** and the context block about **1.273** — nine
sections, seven `available` and two not, with their reasons. The turn that answered
«¿por qué saltó el RTH?» over that payload billed 12.755 input tokens in total.

The result is capped in three places and each cap says how much it dropped:
`MAX_EVENTS` on the timeline, `MAX_CONTEXT_ITEMS` on any list inside a context
section, and `MAX_TEXT` on any single string. See the constants for the numbers
and for what was measured against them.
"""

from __future__ import annotations

import json
import uuid
from bisect import bisect_right
from datetime import datetime, time, timedelta
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.djilog import decode_replay
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import agent_flight_note, context_reason

log = structlog.get_logger(__name__)

#: How many flights a lookup may offer when the description matches more than
#: one. Twelve and not `tools.MAX_ROWS`: this list exists to be read back to a
#: person as «which of these did you mean», and a question with twenty options is
#: a question nobody answers.
MAX_CANDIDATES = 12

#: Events carried in one summary. **Eighty, and the number comes off the
#: thirty-five real records rather than off a round figure.**
#:
#: All thirty-five of the owner's records were decrypted against DJI on 2026-09-09
#: (`dji-log` 0.5.7) and parsed with `djilog.parse_dji_log`. Events per flight:
#:
#:     min 7 · p50 36 · max 121, and 32 of the 35 are at or under 80
#:
#: So a seventy-event flight fits WHOLE — which is what the brief asked for — and
#: so does the ninety-first percentile of everything this fleet has produced. The
#: three that do not (81, 105 and 121) are the ones the cap exists for, and what it
#: costs them is measured beside it: about 79 tokens an event, so the cap is the
#: difference between 6.941 and roughly 10.200 tokens on the busiest record.
#:
#: **Above the cap the trimming is by SEVERITY and never by time** — see
#: `_trim_events` for why the first eighty by `t_ms` would hide the landing, which
#: is where a `SmartPowerGoHome` ends.
MAX_EVENTS = 80

#: Items kept from any list inside a context section (zones, NOTAM, protected
#: areas, obstacles). Six, because that is what a person can be told in one
#: sentence, and because the sections that carry lists are the ones whose
#: individual entries are long: one ENAIRE zone is a name, a ceiling, a reference
#: and a stretch of the flight.
MAX_CONTEXT_ITEMS = 6

#: Any single string in the payload, in characters. `flight_events.message` is
#: `text` and a DJI warning is a sentence; a NOTAM body is several. The cut is
#: marked with `…` so the model can see it was cut rather than reading a truncated
#: sentence as the whole of it.
MAX_TEXT = 240

#: How deep the context compactor walks a section before it stops. Three is what
#: the stored payload actually needs (section → list → item); anything deeper in
#: there is geometry, which is dropped by name below anyway.
MAX_DEPTH = 3

#: Keys dropped from a context section whatever they hold. They are the polygon
#: itself: thousands of coordinates that say nothing to a reader and cost more
#: tokens than the whole rest of the summary.
_GEOMETRY_KEYS = frozenset({"geometry", "rings", "polygon", "coordinates", "segments"})


# ---------------------------------------------------------------------------
# 1 · Finding the flight somebody is talking about
# ---------------------------------------------------------------------------

#: Candidates for «the flight of the beach», «yesterday's flight», «OPS-015».
#:
#: **`days_ago` is computed in SQL and travels with every candidate**, and that is
#: what makes «el vuelo de ayer» answerable without the model knowing today's
#: date. The alternative — putting the current date in the prompt — is a fact the
#: model then has to do arithmetic on, and a model that miscounts a day answers
#: about the wrong flight with complete confidence.
#:
#: The `ILIKE` runs over the four things a person actually calls a flight by: the
#: name somebody gave it, the place written on it, the location it hangs off and
#: the aircraft's own name from the record. **`notes` is deliberately NOT in
#: there**: it is free text where a pilot writes anything, so it matches
#: everything and turns «the beach one» into six candidates.
_CANDIDATES = """
    SELECT f.id, f.flown_on, f.display_name, f.place, f.duration_min,
           f.pilot_name, f.log_source, f.aircraft_name,
           l.name AS location,
           e.brand AS aircraft_brand, e.model AS aircraft_model,
           (current_date - f.flown_on) AS days_ago
      FROM flights f
      LEFT JOIN locations l ON l.id = f.location_id AND l.tenant_id = f.tenant_id
      LEFT JOIN equipment e ON e.id = f.equipment_id AND e.tenant_id = f.tenant_id
     WHERE f.tenant_id = :tenant
       AND (CAST(:on AS date) IS NULL OR f.flown_on = CAST(:on AS date))
       AND (
             CAST(:q AS text) IS NULL
          OR f.display_name ILIKE :like
          OR f.place ILIKE :like
          OR l.name ILIKE :like
          OR f.aircraft_name ILIKE :like
       )
     ORDER BY f.flown_on DESC, f.created_at DESC
     LIMIT :limit
"""


def _candidate(row: Any) -> dict:
    """One row of the picker, with the two names a person would use."""
    aircraft = " ".join(
        p for p in (row["aircraft_brand"], row["aircraft_model"]) if p and str(p).strip()
    )
    return {
        "flight_id": str(row["id"]),
        "flown_on": row["flown_on"].isoformat(),
        "days_ago": int(row["days_ago"]) if row["days_ago"] is not None else None,
        "name": row["display_name"] or None,
        "place": row["place"] or row["location"] or None,
        "duration_min": row["duration_min"],
        "pilot": row["pilot_name"] or None,
        "aircraft": aircraft or row["aircraft_name"] or None,
        "imported": bool(row["log_source"]),
    }


async def find_flights(
    session: AsyncSession,
    tenant_id: str,
    *,
    query: str | None = None,
    flown_on: str | None = None,
    limit: int = MAX_CANDIDATES,
) -> list[dict]:
    """Flights of THIS studio matching a description, most recent first.

    `tenant_id` is filtered explicitly beside the RLS policy, and here that is not
    house habit: this statement walks three tables hanging off each other, which is
    the shape `routes/replay.py` writes down as the one where the frontier goes
    down **without raising anything**.
    """
    rows = (
        (
            await session.execute(
                text(_CANDIDATES),
                {
                    "tenant": tenant_id,
                    "q": query or None,
                    "like": f"%{query}%" if query else "%",
                    "on": flown_on or None,
                    "limit": max(1, min(limit, MAX_CANDIDATES)),
                },
            )
        )
        .mappings()
        .all()
    )
    return [_candidate(r) for r in rows]


# ---------------------------------------------------------------------------
# 2 · The events, and the clock they hang off
# ---------------------------------------------------------------------------


def _offset(t_ms: int) -> str:
    """`mm:ss` from take-off. Always present, whatever the flight's clock says."""
    seconds = max(0, t_ms) // 1000
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _clock(start: time | None, t_ms: int) -> str | None:
    """Wall-clock time of an event, or `None` when the flight has no start time.

    **It is the annotated LOCAL time plus the offset, and nothing else.** The
    record's own clock is UTC (`DjiFlightSummary.times_are_utc`) and the row's
    `start_time` is what the importer left after a person checked it, so the sum is
    the only figure that means the same thing as the hour a pilot remembers. The
    note `agent.flight.times_are_as_annotated` says exactly that in the payload.
    """
    if start is None:
        return None
    base = datetime.combine(datetime.min.date(), start) + timedelta(milliseconds=max(0, t_ms))
    return base.time().strftime("%H:%M:%S")


#: Event kinds that survive the cap whatever their severity. A mode change and a
#: flight action are the skeleton of the timeline — trimming them turns a flight
#: into a list of warnings with no shape — and `rth`, `link_loss` and
#: `link_restored` are the three the black box exists to show.
_ALWAYS_KEPT = frozenset(
    {"flight_mode", "flight_action", "rth", "link_loss", "link_restored", "limit_reached"}
)


def _trim_events(events: list[dict]) -> tuple[list[dict], int]:
    """At most `MAX_EVENTS`, keeping what an answer is made of.

    Returns `(kept, dropped)`. **The trim is by IMPORTANCE and the result is
    re-sorted by time**, because the alternative — the first eighty by `t_ms` —
    would cut the flight in half and hide the landing, which is where a
    `SmartPowerGoHome` ends. What gets dropped first is `info`-severity photo,
    video and tip events, which are the numerous ones.
    """
    if len(events) <= MAX_EVENTS:
        return events, 0
    ranked = sorted(
        events,
        key=lambda e: (
            0 if e["severity"] == "serious" else 1 if e["severity"] == "warning" else 2,
            0 if e["kind"] in _ALWAYS_KEPT else 1,
            e["t_ms"],
        ),
    )
    kept = sorted(ranked[:MAX_EVENTS], key=lambda e: (e["t_ms"], e["kind"]))
    return kept, len(events) - MAX_EVENTS


# ---------------------------------------------------------------------------
# 3 · The telemetry, read for the three figures an answer needs
# ---------------------------------------------------------------------------


def _series_of(blob: bytes) -> dict:
    """`t_ms` plus the three columns this summary quotes, or an empty reading.

    **The whole blob is decoded and three columns are kept.** `decode_replay` has
    no partial mode, and writing one would be a second reader of a format this
    repository already keeps in one place — the argument the encoder and the
    decoder living side by side is made of. What is NOT kept is everything else:
    thirty series of four thousand samples never reach the payload.

    It cannot raise: a blob this decoder does not understand costs the battery
    figures, never the whole answer.
    """
    try:
        payload = decode_replay(blob)
    except Exception as exc:  # pragma: no cover - a corrupt blob is not this path's job
        log.warning("agent_flight_blob_unreadable", error=str(exc)[:200])
        return {}
    # `decode_replay` is typed `dict[str, object]` — the blob's header NAMES its
    # columns, so the decoder cannot promise which ones are there — and that is why
    # each read is narrowed here instead of chained: `payload["series"]["battery"]`
    # is three attribute accesses pyright cannot justify, which is the shape
    # `test_attribute_access.py` exists to catch.
    series = payload.get("series")
    columns: dict[str, list] = series if isinstance(series, dict) else {}
    stamps = payload.get("t_ms")
    return {
        "t_ms": stamps if isinstance(stamps, list) else [],
        "battery": columns.get("battery") or [],
        "height": columns.get("height") or [],
        "speed": columns.get("speed") or [],
    }


def _at(reading: dict, column: str, t_ms: int) -> float | None:
    """The value of `column` at the sample that was live at `t_ms`.

    `bisect_right` over `t_ms`, i.e. the last sample AT OR BEFORE the event and
    never the nearest one. That asymmetry is the point: an event and the sample
    that follows it are separated by whatever the event caused, so «the battery
    when the RTH fired» has to be the reading the aircraft had when it decided.
    """
    stamps = reading.get("t_ms") or []
    values = reading.get(column) or []
    if not stamps or not values:
        return None
    index = bisect_right(stamps, t_ms) - 1
    if index < 0 or index >= len(values):
        return None
    value = values[index]
    return None if value is None else float(value)


def _battery_span(reading: dict) -> dict:
    """Start → end of the battery percentage, plus the lowest it reached.

    Zeros are skipped at both ends: the pack reports zero before it has spoken and
    after it stops, which `djilog` already measured, and a flight that «started at
    0 %» is the reading of a sensor and not of a battery.
    """
    values = [v for v in (reading.get("battery") or []) if v]
    if not values:
        return {}
    return {
        "start_pct": round(values[0]),
        "end_pct": round(values[-1]),
        "lowest_pct": round(min(values)),
    }


# ---------------------------------------------------------------------------
# 4 · The stored context, compacted without inventing anything
# ---------------------------------------------------------------------------


def _short(value: str) -> str:
    return value if len(value) <= MAX_TEXT else value[: MAX_TEXT - 1] + "…"


def _compact(value: Any, depth: int = 0) -> Any:
    """One value of a context section, small enough to travel.

    Three rules and each one closes a way this payload gets big: geometry is
    dropped BY NAME (a polygon is thousands of numbers nobody reads), a list keeps
    `MAX_CONTEXT_ITEMS` and says how many it dropped, and a string is cut at
    `MAX_TEXT` with a visible ellipsis.

    **Nothing is renamed and no value is rewritten.** What comes out is a subset of
    what the row holds, so a figure the assistant quotes is the figure
    `/v1/flights/{id}/context` would serve — two shapes of one stored document
    would be two answers to «what did our sources say over this track».
    """
    if depth >= MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, inner in value.items():
            if key in _GEOMETRY_KEYS:
                continue
            out[key] = _compact(inner, depth + 1)
        return out
    if isinstance(value, list):
        kept = [_compact(item, depth + 1) for item in value[:MAX_CONTEXT_ITEMS]]
        if len(value) > MAX_CONTEXT_ITEMS:
            kept.append(f"… y {len(value) - MAX_CONTEXT_ITEMS} más")
        return kept
    if isinstance(value, str):
        return _short(value)
    return value


def _sections(payload: dict, locale: Locale) -> dict[str, dict]:
    """The stored sections, worded and compacted.

    **`reason_key` is turned into a SENTENCE here with the same function the route
    uses** (`messages.context_reason`), and the key travels beside it: the key is
    what a log line and a test can be written against, and the sentence is what the
    assistant is expected to repeat. That is `flight_context._worded`'s own split,
    applied at the one other place that reads this column.
    """
    out: dict[str, dict] = {}
    for name, section in (payload.get("sections") or {}).items():
        if not isinstance(section, dict):
            continue
        key = section.get("reason_key")
        compacted = {k: v for k, v in _compact(section).items() if k != "reason_key"}
        compacted["reason_key"] = key
        compacted["reason"] = context_reason(key, locale) if key else None
        out[name] = compacted
    return out


# ---------------------------------------------------------------------------
# 5 · The summary
# ---------------------------------------------------------------------------

_FLIGHT = """
    SELECT f.id, f.flown_on, f.start_time, f.end_time, f.duration_min,
           f.place, f.display_name, f.pilot_name, f.activity,
           f.log_source, f.max_altitude_m, f.max_distance_m,
           f.aircraft_name, f.aircraft_sn, f.firmware,
           f.photo_count, f.video_seconds,
           f.battery_cycles, f.battery_full_capacity_mah,
           f.battery_designed_capacity_mah, f.battery_max_cell_deviation_v,
           f.battery_max_temperature_c,
           l.name AS location, l.lat, l.lon,
           e.brand AS aircraft_brand, e.model AS aircraft_model,
           e.serial AS aircraft_serial, e.eas_class,
           b.brand AS battery_brand, b.model AS battery_model, b.serial AS battery_serial
      FROM flights f
      LEFT JOIN locations l ON l.id = f.location_id AND l.tenant_id = f.tenant_id
      LEFT JOIN equipment e ON e.id = f.equipment_id AND e.tenant_id = f.tenant_id
      LEFT JOIN equipment b ON b.id = f.battery_id AND b.tenant_id = f.tenant_id
     WHERE f.id = :flight AND f.tenant_id = :tenant
"""

_EVENTS = """
    SELECT t_ms, kind, severity, code, message
      FROM flight_events
     WHERE flight_id = :flight AND tenant_id = :tenant
     ORDER BY t_ms, kind
"""

_PHOTOS = """
    SELECT t_ms, lat, lon
      FROM flight_photos
     WHERE flight_id = :flight AND tenant_id = :tenant
     ORDER BY t_ms NULLS LAST
"""

#: `pilot_blob` is NOT in this statement, and its absence is the enforcement of
#: the rule in this module's header — see there for why it is not fetched at all
#: rather than fetched and dropped.
_TELEMETRY = """
    SELECT sample_hz, point_count, blob
      FROM flight_telemetry
     WHERE flight_id = :flight AND tenant_id = :tenant
"""

_CONTEXT = """
    SELECT computed_at, version, payload
      FROM flight_context
     WHERE flight_id = :flight AND tenant_id = :tenant
"""


def _named(brand: Any, model: Any, fallback: Any) -> str | None:
    parts = [p for p in (brand, model) if p and str(p).strip()]
    if parts:
        return " ".join(str(p).strip() for p in parts)
    return str(fallback) if fallback else None


async def flight_summary(
    session: AsyncSession,
    tenant_id: str,
    flight_id: uuid.UUID,
    *,
    locale: Locale = DEFAULT_LOCALE,
) -> dict | None:
    """Everything the assistant may know about one flight, or `None`.

    `None` means «no flight of this studio has that id», which the caller turns
    into a note the model reads. It is deliberately not an exception: a model
    invents an id from time to time, and a 500 inside a tool loop costs the whole
    answer where a sentence costs a round.
    """
    row = (
        (await session.execute(text(_FLIGHT), {"flight": flight_id, "tenant": tenant_id}))
        .mappings()
        .first()
    )
    if row is None:
        return None

    notes: list[str] = [agent_flight_note("agent.flight.voice", locale)]

    header = {
        "flight_id": str(row["id"]),
        "name": row["display_name"] or None,
        "flown_on": row["flown_on"].isoformat(),
        "start_time": row["start_time"].strftime("%H:%M") if row["start_time"] else None,
        "end_time": row["end_time"].strftime("%H:%M") if row["end_time"] else None,
        "duration_min": row["duration_min"],
        "place": row["place"] or row["location"] or None,
        "coords": (
            f"{float(row['lat']):.5f},{float(row['lon']):.5f}"
            if row["lat"] is not None and row["lon"] is not None
            else None
        ),
        "pilot": row["pilot_name"] or None,
        "activity": row["activity"] or None,
        "aircraft": _named(row["aircraft_brand"], row["aircraft_model"], row["aircraft_name"]),
        "aircraft_serial": row["aircraft_serial"] or None,
        # The serial the RECORD read, which is not the one somebody typed into the
        # inventory. Both travel because crossing them is a feature and never a
        # default — `models.Flight` writes that rule down for the column.
        "aircraft_serial_recorded": row["aircraft_sn"] or None,
        "eas_class": row["eas_class"] or None,
        "firmware": row["firmware"] or None,
        "source": row["log_source"] or "typed",
    }

    maxima = {
        # Above the TAKE-OFF point and never above sea level (ADR-026). The name
        # says so because a figure that reads as aeronautical without being one is
        # worse than not having it, and here the reader is a model.
        "max_height_over_takeoff_m": row["max_altitude_m"],
        "max_distance_from_home_m": row["max_distance_m"],
        "photos": row["photo_count"],
        "video_seconds": row["video_seconds"],
    }

    battery = {
        "pack": _named(row["battery_brand"], row["battery_model"], row["battery_serial"]),
        "cycles": row["battery_cycles"],
        "full_capacity_mah": row["battery_full_capacity_mah"],
        "designed_capacity_mah": row["battery_designed_capacity_mah"],
        "max_cell_deviation_v": (
            float(row["battery_max_cell_deviation_v"])
            if row["battery_max_cell_deviation_v"] is not None
            else None
        ),
        "max_temperature_c": (
            float(row["battery_max_temperature_c"])
            if row["battery_max_temperature_c"] is not None
            else None
        ),
    }

    if not row["log_source"]:
        notes.append(agent_flight_note("agent.flight.typed_flight", locale))

    raw_events = (
        (await session.execute(text(_EVENTS), {"flight": flight_id, "tenant": tenant_id}))
        .mappings()
        .all()
    )

    telemetry = (
        (await session.execute(text(_TELEMETRY), {"flight": flight_id, "tenant": tenant_id}))
        .mappings()
        .first()
    )
    reading = _series_of(bytes(telemetry["blob"])) if telemetry is not None else {}
    if raw_events and not reading:
        notes.append(agent_flight_note("agent.flight.no_telemetry", locale))

    start = row["start_time"]
    if raw_events and start is None:
        notes.append(agent_flight_note("agent.flight.no_start_time", locale))
    elif raw_events:
        notes.append(agent_flight_note("agent.flight.times_are_as_annotated", locale))

    events: list[dict] = []
    for event in raw_events:
        t_ms = int(event["t_ms"])
        entry = {
            "t_ms": t_ms,
            "at": _offset(t_ms),
            "clock": _clock(start, t_ms),
            "kind": event["kind"],
            "severity": event["severity"],
            "code": event["code"],
            "message": _short(event["message"]) if event["message"] else None,
        }
        # The three figures that make an event answerable. `battery_pct` is the one
        # the RTH question is made of: «why did it go home» is answered by the code
        # plus the charge the aircraft had when it decided.
        battery_pct = _at(reading, "battery", t_ms)
        if battery_pct is not None:
            entry["battery_pct"] = round(battery_pct)
        height = _at(reading, "height", t_ms)
        if height is not None:
            entry["height_m"] = round(height, 1)
        speed = _at(reading, "speed", t_ms)
        if speed is not None:
            entry["speed_kmh"] = round(speed * 3.6, 1)
        events.append(entry)

    events, dropped = _trim_events(events)
    if dropped:
        notes.append(
            agent_flight_note(
                "agent.flight.events_truncated",
                locale,
                total=len(raw_events),
                shown=len(events),
            )
        )

    photos = (
        (await session.execute(text(_PHOTOS), {"flight": flight_id, "tenant": tenant_id}))
        .mappings()
        .all()
    )

    span = _battery_span(reading)
    if span:
        battery.update(span)

    context_row = (
        (await session.execute(text(_CONTEXT), {"flight": flight_id, "tenant": tenant_id}))
        .mappings()
        .first()
    )
    if context_row is None:
        context: dict[str, Any] = {"computed": False}
        notes.append(agent_flight_note("agent.flight.context_not_computed", locale))
    else:
        payload = context_row["payload"] or {}
        if isinstance(payload, str):  # pragma: no cover - jsonb comes back decoded
            payload = json.loads(payload)
        context = {
            "computed": True,
            "computed_at": context_row["computed_at"].isoformat(),
            "calculation": context_row["version"],
            "sections": _sections(payload, locale),
        }
        notes.append(agent_flight_note("agent.flight.context_sections", locale))

    return {
        "flight": header,
        "maxima": maxima,
        "battery": battery,
        "telemetry": (
            {
                "point_count": telemetry["point_count"],
                "sample_hz": (
                    float(telemetry["sample_hz"]) if telemetry["sample_hz"] is not None else None
                ),
            }
            if telemetry is not None
            else None
        ),
        "events": events,
        "event_count": len(raw_events),
        "photos": [
            {
                "at": _offset(int(p["t_ms"])) if p["t_ms"] is not None else None,
                "clock": _clock(start, int(p["t_ms"])) if p["t_ms"] is not None else None,
                "coords": (
                    f"{float(p['lat']):.5f},{float(p['lon']):.5f}"
                    if p["lat"] is not None and p["lon"] is not None
                    else None
                ),
            }
            for p in photos[:MAX_CONTEXT_ITEMS]
        ],
        "photo_count": len(photos),
        "context": context,
        "notes": notes,
    }
