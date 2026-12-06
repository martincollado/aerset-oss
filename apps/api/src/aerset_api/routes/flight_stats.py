# SPDX-License-Identifier: AGPL-3.0-or-later
"""The whole logbook added up: the fleet panel of the black box (issue #245, phase 4).

`routes/replay.py` answers ONE flight, `routes/flight_context.py` crosses ONE
flight, `routes/flight_papers.py` judges the papers of ONE flight. This is the
other axis: **the studio's entire book, in one answer** — the annual activity map,
the totals, the aircraft, the batteries, the hours of the day, the take-off cells
and the pilots' recent minutes.

It is the «Overview» open-dronelog has, over OUR data, and it is worth copying for
the reason #245 says out loud: those are good ideas. What is deliberately not
copied is anything that dresses a count up as a verdict.

## It is computed in SQL, and that is not a preference

The obvious shape is `SELECT * FROM flights` and Python doing the arithmetic. It
works at thirty flights and it is a load-bearing mistake at three thousand: every
row crosses the wire, every `NULL` becomes a branch, and the panel gets slower on
exactly the studios that use the product most. So every figure below comes out of
an aggregate — eight statements, each one named, each one grouped by the thing it
reports — and Python only ever touches result sets that are already small (the
groups, the crew, the batteries).

**MEASURED on 2026-09-09 against the local database (PG 18 on port 5433) with
1.000 synthetic flights in one studio** — ten aircraft, twenty battery serials,
five pilot names, two thirds of them imported and a third carrying a
`flight_context` row so the travelled distance and the take-off point have
something to come from. Best of five per statement, no index beyond the two
`flights` already has:

| statement | what it answers | measured |
|---|---|---|
| `_TOTALS` | counts, sums, maxima, averages, coverage | 2,15 ms |
| `_ACTIVITY` | flights per day AND per month, one pass | 0,97 ms |
| `_DISTRIBUTION` | duration bands AND hour of day, one pass | 0,56 ms |
| `_BY_AIRCRAFT` | per equipment row | 2,12 ms |
| `_BY_BATTERY` | per serial the record left | 0,54 ms |
| `_HOME_CELLS` | take-off points on a ~1 km grid | 3,05 ms |
| `_TOP` | three longest and three farthest | 0,70 ms |
| `_BY_PILOT` | minutes over 30 / 90 / 365 days | 0,53 ms |
| `_battery_rows` | the studio's battery inventory (ORM) | 0,86 ms |
| `_crew` | the studio's crew records (ORM) | 0,24 ms |
| **whole route**, end to end through ASGI | | **13,3 ms** |

Thirteen milliseconds is a fifteenth of the 200 ms above which this would have had
to be cached, **so it is NOT cached**, and that is the decision rather than an
omission. `routes/stats.py` caches because it serves the most-crawled URL we have
with figures nobody's own work depends on being current; this serves a signed-in
studio its OWN book, and a flight logged a minute ago not showing up in the panel is
the kind of bug that reads as data loss. A five-minute cache would buy 13 ms and
sell that.

Two honest footnotes on the table, because a measurement without them is a claim:
the two ORM statements cost **4,9 ms and 1,5 ms on the FIRST call of a process**
while SQLAlchemy compiles them, which is why the route's own figure is the warm
one and a cold container's first panel is slower; and the numbers are a measurement
with a date, so a wave that adds a statement here re-measures rather than trusting
this table. `apps/api/tests/test_flight_stats_route.py::test_the_panel_is_one_query_per_thing_it_reports`
is what keeps the count of statements from growing unnoticed.

## THE FIGURES THAT DO NOT EXIST, and why they are holes rather than numbers

Three of the things an overview naturally shows are **not stored by any
migration**, and this module publishes them as `null` with a note instead of
inventing them:

- **Speed.** `djilog` measures it and `flightlog` measures it, but neither
  `flights` nor `flight_context` has a column for it: the only copy is inside
  `flight_telemetry.blob`, which is gzipped `replay.v1` and therefore opaque to
  SQL. Adding it up would mean decompressing every flight in the range in Python,
  which is the exact shape this module's second chapter forbids. So
  `maxima.speed_kmh` and `averages.speed_kmh` are `null`, always, until a column
  exists — `routes/replay.py::_flight_header` already says out loud that it
  recomputes them per flight for the same reason.
- **Distance travelled.** Same absence, with one exit: `flight_context.payload`'s
  `track.length_m` IS that number, stored, and reachable with `#>>`. But that row
  only exists for a flight somebody has crossed (`POST …/context/recompute`), so
  the total is a **partial** one and says so — `coverage.travelled_m` against
  `coverage.of_flights` is the whole sentence.
- **The take-off point.** `flight_telemetry` holds it as the first located sample
  of a gzipped blob, so it is not SQL either. What IS SQL is the first sample of
  `flight_context`'s terrain section — the same point, written down when the
  context was computed — and, failing that, the coordinate of the `locations` row
  the flight points at. Two sources, labelled per cell, and the note says which is
  which.

**What would remove all three is two columns on `flights` and one pair on
`flight_telemetry`**, populated at import; that is written down in the report to
58a rather than done here, because migrations are one agent's file in this wave.

## Height and distance are IMPORTED-ONLY, and that is not a gap in the data

`max_altitude_m` and `max_distance_m` are `NULL` for a hand-typed flight, which is
the normal state of a row somebody filled in on landing — `models.py` says so. The
maxima and the averages therefore describe the imported half of the book, and
`coverage` is what turns that from a lie into a statement: «the highest flight of
the ninety-six we have a record for» is true, «the highest flight you made» is not.

## The grid is a CELL and never the trace

`home_cells` aggregates to roughly one kilometre **in SQL** and returns the
centroid of the points that fell in each cell with a count. The trace never leaves
this route, not even for the studio's own eyes: a heat map does not need it, and a
payload that carried 1.000 polylines because a panel might want to draw them is how
a movement record ends up in a browser cache. `routes/replay.py` is the one address
that serves a track, one flight at a time, with `no-store`.

## Ceilings, all of them explicit

Every list this returns is capped and every cap reports what it left out
(`*_omitted`), because a truncated list that does not say so is a wrong number
rather than a short one. The window itself is capped: a request for a century
comes back as the widest window this panel adds up, with `range.clamped` true and
the note that says so. Nothing here is unbounded — the discipline of
`NO_CEILING_ACCEPTED`, applied to a read.

## Who can (issue #186 audit)

**Any member, and there is NO plan gate**, deliberately and for the reason
`entitlements.py`'s header has carried from the start and `routes/logbook.py`
repeats: the flight log and the maintenance it feeds are not charged for in any
plan, because charging for planning a legal flight pushes people into flying
unplanned. This is the same book read sideways. It reaches no third party, spends
no quota and writes nothing.

**And nothing crosses a studio.** Every statement carries `tenant_id = :tenant`
AND runs under RLS with the context `current_principal` set, which is the belt and
the braces this repository already decided it wants: the `WHERE` is what an
`EXPLAIN` can show and the policy is what holds when somebody forgets the `WHERE`.
The absence of another studio's figures is asserted as an ABSENCE in
`test_flight_stats_route.py`, never as a count — the shape `test_logbook_export.py`
was written for, where the frontier goes down without raising anything.

## The index this rests on

    CREATE INDEX ix_flights_tenant_flown_on ON flights (tenant_id, flown_on);

Requested from 58a (migration 0108) rather than written here. Without it the
existing `ix_flights_equipment (tenant_id, equipment_id, flown_on)` still serves
every statement — `tenant_id` leads it — but the date range degrades into a filter
over the whole studio instead of a range scan. At 1.000 flights that is the 13,3 ms
measured above and the index buys nothing worth naming; it is the shape that stops
mattering only until somebody has ten years of book.

"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession

# The ONE normalizer, imported rather than rewritten. `flight_papers._folded` is
# what decides whose licence gets printed under a flight, and this module answers
# «how many minutes has this person flown» about the same names: two folds would
# be two different people the day one of them learned to ignore a hyphen. It is a
# private name on purpose there — nothing outside should INVENT a fold — and
# importing it is the opposite of inventing one.
from aerset_api.routes.flight_papers import _folded
from aerset_domain.enums import EquipmentCategory
from aerset_domain.messages import flight_stats_note
from aerset_domain.persistence.models import CrewMember, Equipment

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-stats"])

#: `flights.flown_on` is a LOCAL date — whoever landed wrote down the day they
#: landed, in their own day. So «today» has to be the local today: on a UTC
#: container between midnight and 02:00 in summer, `date.today()` is yesterday in
#: Spain, and a panel whose default window silently ends a day early is the
#: quietest wrong number there is. Same reason `routes/logbook.py` and
#: `routes/shoots.py` each carry this line.
MADRID = ZoneInfo("Europe/Madrid")

# ---------------------------------------------------------------------------
# 1 · The ceilings, all of them, in one place
# ---------------------------------------------------------------------------

#: How many days wide the window may be. Ten years: long enough that no real
#: logbook is cut (the product is younger than that) and short enough to bound the
#: work of a request nobody is watching. A wider one comes back CLAMPED and says
#: so — see `_window`.
MAX_RANGE_DAYS = 3653

#: The default window, and the one the heat map is drawn from: 365 days ending
#: today. It is inclusive on both ends, so `days` is 365 and not 366.
DEFAULT_RANGE_DAYS = 365

#: Rows per grouped list. Two hundred aircraft or two hundred battery serials is
#: already a fleet nobody paints in one screen, and whatever is left over is
#: reported as `*_omitted` rather than silently dropped.
MAX_GROUPS = 200

#: Pilot rows, capped HIGHER than the rest and the reason is the fold: the group
#: happens in SQL on the raw `pilot_name` and the folding happens after, so the cap
#: bites on SPELLINGS and not on people. A studio with more than five hundred
#: distinct spellings could see one person's two spellings fall on either side of
#: the cut; that is the price of having exactly one normalizer, and it is cheaper
#: than a second one that lived in SQL.
MAX_PILOTS = 500

#: Cells of the take-off map. Five hundred one-kilometre cells is more than any
#: browser clusters usefully, and they come back busiest first, so what a cap
#: removes is always the tail.
MAX_CELLS = 500

#: How many flights each top list carries. Three, because #245 asks for three.
TOP_N = 3

#: The grid step in degrees of latitude: 1 km ≈ 0,00899°. The longitude step is
#: this divided by the cosine of the cell's own latitude, so a cell is about as
#: wide as it is tall wherever it is — a fixed degree step would make a cell 1 km
#: tall and 700 m wide in Spain and 100 m wide in Svalbard.
CELL_DEGREES = 0.00899

#: The floor of that cosine. Not a rounding guard: at the poles the divisor would
#: go to zero and the whole map would collapse into one column. 0,02 pins the
#: narrowest cell at about 50 km, which is nonsense that is VISIBLE rather than a
#: division by zero inside a panel.
MIN_COSINE = 0.02


# ---------------------------------------------------------------------------
# 2 · The notes, keyed
# ---------------------------------------------------------------------------

#: The keys `messages.flight_stats_note` words. Literal strings and not an enum,
#: for the reason `errors.Coded` writes down about keys assembled at runtime: this
#: is the whole list, it is short, and `test_flight_stats_route.py` crosses it
#: against both languages of the catalogue so a key with no sentence is red in CI
#: rather than a key printed on a screen.
NOTE_TRAVELLED = "flight_stats.travelled.only_where_context_is_computed"
NOTE_SPEED = "flight_stats.speed.not_stored"
NOTE_MAXIMA = "flight_stats.maxima.imported_only"
NOTE_DURATION = "flight_stats.duration.zero_is_not_a_short_flight"
NOTE_HOUR = "flight_stats.hour.only_with_a_start_time"
NOTE_BATTERY = "flight_stats.battery.by_serial"
NOTE_HOME = "flight_stats.home.from_the_track_or_the_place"
NOTE_PILOT = "flight_stats.pilot.by_folded_name"
NOTE_CLAMPED = "flight_stats.range.clamped"
NOTE_EMPTY = "flight_stats.range.empty"

#: The notes every answer carries, in the order a panel reads them. They are
#: UNCONDITIONAL on purpose: «no column stores speed» is true of an empty logbook
#: too, and a caveat that only appears once there is data to caveat is a caveat
#: nobody sees while they are building the screen.
ALWAYS_NOTED = (
    NOTE_MAXIMA,
    NOTE_TRAVELLED,
    NOTE_SPEED,
    NOTE_DURATION,
    NOTE_HOUR,
    NOTE_BATTERY,
    NOTE_HOME,
    NOTE_PILOT,
)


# ---------------------------------------------------------------------------
# 3 · The wire
# ---------------------------------------------------------------------------

#: What the payload calls itself. A client that pins this knows the shape below is
#: the shape it was built against; an additive field does not move it and a
#: removed one cannot happen inside `/v1` (see `contract.py`).
STATS_CONTRACT = "flight_stats.v1"

#: The duration bands, and the boundaries are written here ONCE because the SQL
#: and the screen have to agree about which side 10 minutes falls on. Half-open
#: upwards except the last: `UNDER_5` is 1 to 4, `FROM_5_TO_10` is 5 to 9,
#: `FROM_10_TO_20` is 10 to 20, `OVER_20` is 21 and up. A flight of exactly 20
#: minutes is a ten-to-twenty flight, which is what somebody reading «10-20» expects.
DURATION_BANDS = ("UNDER_5", "FROM_5_TO_10", "FROM_10_TO_20", "OVER_20")


class Note(BaseModel):
    """One caveat: the stable key, and the sentence in the reader's language.

    Both, and not one. The sentence is what a person reads; the KEY is what a
    screen anchors a footnote to, and a screen that switched on a sentence would
    break the day somebody fixed a comma.
    """

    key: str
    note: str


class Window(BaseModel):
    """The window that was actually added up, which is not always the one asked for."""

    #: Inclusive.
    from_: date = Field(serialization_alias="from")
    #: Inclusive.
    to: date
    #: Inclusive on both ends, so a 365-day window says 365.
    days: int
    #: The request was wider than `MAX_RANGE_DAYS` and this is the trimmed window.
    clamped: bool
    #: `from` is after `to`: no day is in the window and every figure is empty.
    empty: bool

    model_config = {"populate_by_name": True}


class Totals(BaseModel):
    """The sums. `travelled_m` is the partial one — see `Coverage`."""

    flights: int
    minutes: int
    photos: int
    video_seconds: int
    #: Rows that came out of a log (`log_source IS NOT NULL`), and rows a person
    #: typed. They add up to `flights` by construction, and they are BOTH published
    #: because that is what makes every figure below readable.
    imported: int
    typed: int
    #: Metres, from `flight_context.track.length_m`. `None` when no flight in the
    #: window has a computed context.
    travelled_m: int | None


class Maxima(BaseModel):
    """The biggest of each. Imported-only except the duration."""

    #: Above the TAKE-OFF point and never above sea level, like the column.
    altitude_m: int | None
    distance_from_home_m: int | None
    #: Always `None`. No migration stores a speed — see the module header.
    speed_kmh: float | None
    duration_min: int | None


class Averages(BaseModel):
    """The means, over the flights that HAVE the figure and never over all of them."""

    distance_from_home_m: float | None
    duration_min: float | None
    #: Always `None`, for the same reason as `Maxima.speed_kmh`.
    speed_kmh: float | None


class Coverage(BaseModel):
    """HOW MANY flights each figure above was computed over.

    This block is the difference between a statistic and a claim. `of_flights` is
    the denominator for every one of them.
    """

    of_flights: int
    altitude_m: int
    distance_from_home_m: int
    travelled_m: int
    #: Always 0. It is published anyway so a screen can treat the hole the same way
    #: it treats a partial figure instead of special-casing one field.
    speed_kmh: int
    duration_min: int
    hour_of_day: int
    home_point: int


class DayCount(BaseModel):
    """One day of the heat map. Only days with at least one flight are listed."""

    date: date
    flights: int
    minutes: int


class MonthCount(BaseModel):
    """One month. `month` is the first day of it, so it sorts and parses as a date."""

    month: date
    flights: int
    minutes: int


class Activity(BaseModel):
    by_day: list[DayCount]
    by_month: list[MonthCount]


class AircraftRow(BaseModel):
    equipment_id: uuid.UUID
    #: Brand and model joined, which is how the inventory screen names a unit.
    name: str
    #: What somebody TYPED into the inventory. It is not `flights.aircraft_sn` —
    #: crossing those two is `routes/flight_papers.py`'s job and a discrepancy
    #: there is a finding, not a formatting problem.
    serial: str | None
    category: str
    flights: int
    minutes: int
    last_flown_on: date


class BatteryRow(BaseModel):
    """One battery serial the flight records left behind.

    Grouped by `flights.battery_sn` because that is what exists: the record writes
    the pack's own number and nothing joins it to a row. `equipment_id` is filled
    in when that number folds equal to the serial of a registered `BATTERY`, and
    stays `None` otherwise — a pack nobody put in the inventory still flew.
    """

    battery_sn: str
    equipment_id: uuid.UUID | None
    name: str | None
    flights: int
    minutes: int
    last_flown_on: date


class BandCount(BaseModel):
    band: str
    flights: int


class HourCount(BaseModel):
    """Local hour of the flight, 0 to 23. All twenty-four are always present."""

    hour: int
    flights: int


class HomeCell(BaseModel):
    """A ~1 km cell with a count. The centroid of the points, never a trace."""

    lat: float
    lon: float
    flights: int
    #: How many of them came from the first point of the track, and how many from
    #: the place written on the flight. Two different qualities of evidence, and a
    #: cell that mixed them without saying so would be one claim about both.
    from_track: int
    from_place: int


class TopFlight(BaseModel):
    id: uuid.UUID
    #: `display_name` when somebody named it, and the ISO date otherwise — the
    #: date is DATA and not copy, so it carries no locale and the browser formats
    #: it like every other figure of this panel (#178).
    name: str
    flown_on: date
    duration_min: int
    distance_from_home_m: int | None
    #: Whether there is a `replay.v1` blob to reproduce (`flight_telemetry`).
    #:
    #: **It travels because the screen has to decide whether to OFFER the replay**,
    #: and a link that lands on «este vuelo no tiene telemetría» is a link that
    #: should not have been offered. It is an `EXISTS` over at most six rows — the
    #: two top threes — and not a figure over the range: asking it of every flight
    #: of the window would be a second question about a set this panel does not
    #: report on.
    #:
    #: Added in wave 77 (`contract.py` 1.9.1). A field may be ADDED inside `/v1`;
    #: the panel read it from the first day and got `false` for every flight,
    #: which is exactly the shape of silence `test_wire_field_names.py` exists for.
    has_telemetry: bool = False


class PilotRow(BaseModel):
    """One pilot's recent minutes, for Formación.

    The three windows are FIXED — 30, 90 and 365 days ending at `range.to` — and
    they are deliberately not the requested window: the question this answers is
    «how much has this person flown lately», and it would stop meaning that if a
    panel asking for one month got «minutes in the last 365 days» computed over
    thirty of them.
    """

    #: One of the spellings found, kept as written: a name is somebody's.
    pilot_name: str
    #: The crew record whose folded name is this one, when exactly one matches.
    #: `None` on no match AND on two — `routes/flight_papers.py`'s rule, and the
    #: same reason: picking one attributes somebody else's hours.
    crew_member_id: uuid.UUID | None
    flights_30: int
    minutes_30: int
    flights_90: int
    minutes_90: int
    flights_365: int
    minutes_365: int


class FlightStats(BaseModel):
    """The fleet panel, in one answer.

    THE SEAM OF THE WIRE. `apps/web` reads these names; a field may be ADDED here
    inside `/v1` and never renamed or removed (`contract.py`). The keys are English
    like the rest of the studio's API — `routes/stats.py`'s Spanish keys are the
    marketing surfaces' exception and are argued for there.
    """

    contract: str = STATS_CONTRACT
    #: When this was computed. The panel is not cached, so it is always now — and
    #: it travels anyway, because a figure on a screen with no timestamp is a
    #: figure somebody will still be looking at in an hour.
    as_of: datetime
    range: Window
    totals: Totals
    maxima: Maxima
    averages: Averages
    coverage: Coverage
    notes: list[Note]
    activity: Activity
    by_aircraft: list[AircraftRow]
    aircraft_omitted: int
    by_battery: list[BatteryRow]
    batteries_omitted: int
    by_duration: list[BandCount]
    by_hour: list[HourCount]
    home_cells: list[HomeCell]
    cells_omitted: int
    top_longest: list[TopFlight]
    top_farthest: list[TopFlight]
    by_pilot: list[PilotRow]
    pilots_omitted: int


# ---------------------------------------------------------------------------
# 4 · The statements. One per thing reported, all of them aggregates.
# ---------------------------------------------------------------------------

#: Every count, sum, maximum, mean and coverage figure, in ONE pass over the range.
#:
#: `FILTER` rather than `CASE WHEN … THEN 1 END` throughout: it says what it means
#: and it is what makes «the average duration of the flights that HAVE a duration»
#: a different expression from «the average of a column with zeros in it», which is
#: the arithmetic mistake this panel would otherwise ship.
#:
#: `count(column)` counts the non-nulls, which is exactly the coverage figure. The
#: two are the same statement on purpose: a coverage computed anywhere else could
#: disagree with the number it is supposed to qualify.
_TOTALS = text("""
    SELECT
      count(*)                                                 AS flights,
      coalesce(sum(f.duration_min), 0)                         AS minutes,
      coalesce(sum(f.photo_count), 0)                          AS photos,
      coalesce(sum(f.video_seconds), 0)                        AS video_seconds,
      count(*) FILTER (WHERE f.log_source IS NOT NULL)         AS imported,
      count(*) FILTER (WHERE f.log_source IS NULL)             AS typed,
      max(f.max_altitude_m)                                    AS max_altitude_m,
      max(f.max_distance_m)                                    AS max_distance_m,
      max(f.duration_min) FILTER (WHERE f.duration_min > 0)    AS max_duration_min,
      avg(f.max_distance_m)                                    AS avg_distance_m,
      avg(f.duration_min) FILTER (WHERE f.duration_min > 0)    AS avg_duration_min,
      count(f.max_altitude_m)                                  AS with_altitude,
      count(f.max_distance_m)                                  AS with_distance,
      count(*) FILTER (WHERE f.duration_min > 0)               AS with_duration,
      count(f.start_time)                                      AS with_start_time,
      -- The travelled distance lives in the stored context and nowhere else; see
      -- the module header. `#>>` reaches it as text and the cast is explicit,
      -- because a numeric cast of a JSON string is the one place a wrong shape
      -- would surface as a 500 instead of as a hole.
      sum((c.payload #>> '{sections,track,length_m}')::numeric)   AS travelled_m,
      count(c.payload #>> '{sections,track,length_m}')            AS with_travelled,
      -- The take-off point's coverage, counted HERE rather than off the grid
      -- below, so a cell cap can never make the coverage figure shrink.
      count(
        coalesce(
          (c.payload #>> '{sections,terrain,samples,0,lat}'),
          l.lat::text
        )
      )                                                        AS with_home
    FROM flights f
    LEFT JOIN flight_context c
           ON c.flight_id = f.id AND c.tenant_id = f.tenant_id
    LEFT JOIN locations l
           ON l.id = f.location_id AND l.tenant_id = f.tenant_id
    WHERE f.tenant_id = :tenant
      AND f.flown_on BETWEEN :from AND :to
""")

#: Flights per DAY and per MONTH in a single pass, with `GROUPING SETS`.
#:
#: Two queries would read more plainly and would walk the range twice for an answer
#: the first walk already had. The month is grouped alongside the day in the first
#: set — a day determines its month, so `(month, day)` is the same grouping as
#: `(day)` — which is what lets both sets select both columns without Postgres
#: refusing the ungrouped one.
#:
#: `grouping(f.flown_on)` is 0 on a day row and 1 on a month row. It is read rather
#: than «day IS NULL», because a `NULL` in a grouping set means «not grouped here»
#: and a `NULL` in the data would be indistinguishable — `flown_on` is `NOT NULL`
#: today, and a test that rested on that would be a test resting on a schema
#: detail from another module.
_ACTIVITY = text("""
    SELECT
      date_trunc('month', f.flown_on)::date  AS month,
      f.flown_on                             AS day,
      grouping(f.flown_on)                   AS is_month,
      count(*)                               AS flights,
      coalesce(sum(f.duration_min), 0)       AS minutes
    FROM flights f
    WHERE f.tenant_id = :tenant
      AND f.flown_on BETWEEN :from AND :to
    GROUP BY GROUPING SETS (
      (date_trunc('month', f.flown_on)::date, f.flown_on),
      (date_trunc('month', f.flown_on)::date)
    )
    ORDER BY month, day NULLS FIRST
""")

#: Duration bands AND hour of the day, one pass, same trick.
#:
#: **A flight of zero minutes lands in NEITHER band**, and that is the decision the
#: note `flight_stats.duration.zero_is_not_a_short_flight` explains: the column's
#: server default is 0, so «nobody wrote a duration» and «a very short flight» are
#: the same value, and filing the first under «under 5 minutes» would invent
#: flights. It comes back as a `NULL` band, is dropped, and is visible as the gap
#: between `coverage.duration_min` and `coverage.of_flights`.
#:
#: The hour is `start_time`'s, which is a `time` with no zone — the LOCAL hour the
#: pilot wrote down. That is the right one and it is right for free: converting it
#: would mean guessing which zone a hand-written landing time was in.
_DISTRIBUTION = text("""
    SELECT
      x.band,
      x.hour,
      grouping(x.band) AS no_band,
      grouping(x.hour) AS no_hour,
      count(*)         AS flights
    FROM (
      SELECT
        CASE
          WHEN f.duration_min <= 0  THEN NULL
          WHEN f.duration_min < 5   THEN 'UNDER_5'
          WHEN f.duration_min < 10  THEN 'FROM_5_TO_10'
          WHEN f.duration_min <= 20 THEN 'FROM_10_TO_20'
          ELSE 'OVER_20'
        END                                      AS band,
        extract(hour FROM f.start_time)::int     AS hour
      FROM flights f
      WHERE f.tenant_id = :tenant
        AND f.flown_on BETWEEN :from AND :to
    ) x
    GROUP BY GROUPING SETS ((x.band), (x.hour))
""")

#: Per aircraft. Joined on `(id, tenant_id)` and not on `id` alone — the composite
#: is what `uq_flights_id_tenant` and its siblings exist for, and a join on the bare
#: primary key is how a row of another studio becomes reachable the day a policy is
#: relaxed.
#:
#: `count(*) OVER ()` runs AFTER the grouping, so it is the number of groups and
#: not the number of flights: that is what makes `aircraft_omitted` honest under a
#: `LIMIT` instead of a guess.
_BY_AIRCRAFT = text("""
    SELECT
      e.id                              AS equipment_id,
      e.brand,
      e.model,
      e.serial,
      e.category,
      count(*)                          AS flights,
      coalesce(sum(f.duration_min), 0)  AS minutes,
      max(f.flown_on)                   AS last_flown_on,
      count(*) OVER ()                  AS groups
    FROM flights f
    JOIN equipment e ON e.id = f.equipment_id AND e.tenant_id = f.tenant_id
    WHERE f.tenant_id = :tenant
      AND f.flown_on BETWEEN :from AND :to
    GROUP BY e.id, e.brand, e.model, e.serial, e.category
    ORDER BY minutes DESC, flights DESC, e.model
    LIMIT :cap
""")

#: Per battery, by the SERIAL the record left. There is no `flights.battery_id` in
#: the schema this was written against (head 0107): when one lands, the `GROUP BY`
#: moves to it and this becomes the fallback for the rows that predate it. Until
#: then the serial is the only thing there is, and grouping by it is a fact about
#: packs rather than an assumption about the inventory.
_BY_BATTERY = text("""
    SELECT
      f.battery_sn,
      count(*)                          AS flights,
      coalesce(sum(f.duration_min), 0)  AS minutes,
      max(f.flown_on)                   AS last_flown_on,
      count(*) OVER ()                  AS groups
    FROM flights f
    WHERE f.tenant_id = :tenant
      AND f.flown_on BETWEEN :from AND :to
      AND f.battery_sn IS NOT NULL
      AND btrim(f.battery_sn) <> ''
    GROUP BY f.battery_sn
    ORDER BY minutes DESC, flights DESC, f.battery_sn
    LIMIT :cap
""")

#: Take-off cells, aggregated to ~1 km IN SQL.
#:
#: The latitude band is decided first (`gy`), and the longitude step is derived from
#: the band's own middle rather than from each point's latitude: that makes the grid
#: a grid — every point of a band divided by the same number — instead of a set of
#: cells whose edges move with their contents.
#:
#: **A fix at exactly (0, 0) is not a position**, it is the samples before the GPS
#: locked, and both parsers already drop them for the track and the distance. Letting
#: one through here would put a cell in the Gulf of Guinea with the count of every
#: flight that had a bad first fix — the Null Island failure `flightlog.py` records,
#: arriving by a different door.
_HOME_CELLS = text("""
    WITH points AS (
      SELECT
        CASE
          WHEN (c.payload #>> '{sections,terrain,samples,0,lat}') IS NOT NULL
            THEN 'TRACK' ELSE 'PLACE'
        END AS source,
        coalesce(
          (c.payload #>> '{sections,terrain,samples,0,lat}')::double precision, l.lat
        ) AS lat,
        coalesce(
          (c.payload #>> '{sections,terrain,samples,0,lon}')::double precision, l.lon
        ) AS lon
      FROM flights f
      LEFT JOIN flight_context c
             ON c.flight_id = f.id AND c.tenant_id = f.tenant_id
      LEFT JOIN locations l
             ON l.id = f.location_id AND l.tenant_id = f.tenant_id
      WHERE f.tenant_id = :tenant
        AND f.flown_on BETWEEN :from AND :to
    ),
    banded AS (
      SELECT source, lat, lon, floor(lat / :cell) AS gy
      FROM points
      WHERE lat IS NOT NULL AND lon IS NOT NULL
        AND (lat <> 0 OR lon <> 0)
        AND lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
    )
    SELECT
      avg(lat)                                    AS lat,
      avg(lon)                                    AS lon,
      count(*)                                    AS flights,
      count(*) FILTER (WHERE source = 'TRACK')    AS from_track,
      count(*) FILTER (WHERE source = 'PLACE')    AS from_place,
      count(*) OVER ()                            AS groups
    FROM banded
    GROUP BY
      gy,
      floor(lon / (:cell / greatest(cos(radians((gy + 0.5) * :cell)), :min_cos)))
    ORDER BY flights DESC, lat, lon
    LIMIT :cap
""")

#: The three longest and the three farthest, in one round trip.
#:
#: A `UNION ALL` of two capped subqueries rather than one `ROW_NUMBER()` window over
#: two orderings: the window version reads cleverer and walks the range once for
#: each ordering anyway, and this one is what an index can serve.
#:
#: The two are ordered by `flown_on DESC` as the tie-break so a studio with ten
#: identical six-minute flights gets the SAME three every time it opens the panel. A
#: list that reshuffles on refresh is read as a bug in the data.
_TOP = text("""
    (
      SELECT 'LONGEST' AS kind, f.id, f.display_name, f.flown_on,
             f.duration_min, f.max_distance_m,
             EXISTS (
               SELECT 1 FROM flight_telemetry t
                WHERE t.flight_id = f.id AND t.tenant_id = f.tenant_id
             ) AS has_telemetry
      FROM flights f
      WHERE f.tenant_id = :tenant
        AND f.flown_on BETWEEN :from AND :to
        AND f.duration_min > 0
      ORDER BY f.duration_min DESC, f.flown_on DESC, f.id
      LIMIT :top
    )
    UNION ALL
    (
      SELECT 'FARTHEST' AS kind, f.id, f.display_name, f.flown_on,
             f.duration_min, f.max_distance_m,
             EXISTS (
               SELECT 1 FROM flight_telemetry t
                WHERE t.flight_id = f.id AND t.tenant_id = f.tenant_id
             ) AS has_telemetry
      FROM flights f
      WHERE f.tenant_id = :tenant
        AND f.flown_on BETWEEN :from AND :to
        AND f.max_distance_m IS NOT NULL
      ORDER BY f.max_distance_m DESC, f.flown_on DESC, f.id
      LIMIT :top
    )
""")

#: Minutes per pilot over three FIXED windows ending at `range.to`.
#:
#: The three are `FILTER`ed out of one pass rather than asked for three times: the
#: 30-day window is inside the 90 which is inside the 365, so a single scan of the
#: widest one answers all three. The widest is 365 days and NOT the requested
#: window — see `PilotRow`.
_BY_PILOT = text("""
    SELECT
      f.pilot_name,
      count(*) FILTER (WHERE f.flown_on >= :d30)                          AS flights_30,
      coalesce(sum(f.duration_min) FILTER (WHERE f.flown_on >= :d30), 0)  AS minutes_30,
      count(*) FILTER (WHERE f.flown_on >= :d90)                          AS flights_90,
      coalesce(sum(f.duration_min) FILTER (WHERE f.flown_on >= :d90), 0)  AS minutes_90,
      count(*)                                                           AS flights_365,
      coalesce(sum(f.duration_min), 0)                                   AS minutes_365,
      count(*) OVER ()                                                   AS groups
    FROM flights f
    WHERE f.tenant_id = :tenant
      AND f.pilot_name IS NOT NULL
      AND btrim(f.pilot_name) <> ''
      AND f.flown_on BETWEEN :d365 AND :to
    GROUP BY f.pilot_name
    ORDER BY minutes_365 DESC, flights_365 DESC, f.pilot_name
    LIMIT :cap
""")


# ---------------------------------------------------------------------------
# 5 · The window
# ---------------------------------------------------------------------------


def _window(asked_from: date | None, asked_to: date | None) -> Window:
    """The window that will be added up, plus what had to be done to the request.

    Three states and each of them is REPORTED rather than corrected in silence:

      - the default, 365 days ending on the LOCAL today (see `MADRID`);
      - **clamped**, when the request is wider than `MAX_RANGE_DAYS`. The `to` end
        is kept and `from` is moved, because «the most recent N days» is what a
        panel is for and dropping the recent half of a long request would be the
        surprising half to drop;
      - **empty**, when `from` is after `to`. Two valid dates in that order are not
        malformed — there is nothing to refuse — they simply enclose no day, and the
        honest answer is every figure at zero with the flag and the note that say
        why. Swapping them would be guessing which of the two the caller meant.
    """
    today = datetime.now(MADRID).date()
    end = asked_to or today
    start = asked_from or (end - timedelta(days=DEFAULT_RANGE_DAYS - 1))

    if start > end:
        return Window(from_=start, to=end, days=0, clamped=False, empty=True)

    clamped = (end - start).days + 1 > MAX_RANGE_DAYS
    if clamped:
        start = end - timedelta(days=MAX_RANGE_DAYS - 1)
    return Window(from_=start, to=end, days=(end - start).days + 1, clamped=clamped, empty=False)


def _notes(window: Window, locale: str) -> list[Note]:
    """The caveats, worded. `ALWAYS_NOTED` plus whatever the window did."""
    keys = list(ALWAYS_NOTED)
    if window.clamped:
        keys.insert(0, NOTE_CLAMPED)
    if window.empty:
        keys.insert(0, NOTE_EMPTY)
    return [Note(key=key, note=flight_stats_note(key, locale)) for key in keys]


def _empty(window: Window, locale: str) -> FlightStats:
    """The answer for a window with no day in it.

    Written out rather than left to fall out of nine queries against an impossible
    range: an inverted window would make every statement return its zero anyway, and
    running them to find that out is nine round trips to learn something arithmetic
    already knew. It carries the SAME shape — every list present and empty, every
    figure present and zero or `None` — because a screen that has to branch on a
    missing key is a screen that will crash on the one it forgot.
    """
    return FlightStats(
        as_of=datetime.now(UTC),
        range=window,
        totals=Totals(
            flights=0, minutes=0, photos=0, video_seconds=0, imported=0, typed=0, travelled_m=None
        ),
        maxima=Maxima(
            altitude_m=None, distance_from_home_m=None, speed_kmh=None, duration_min=None
        ),
        averages=Averages(distance_from_home_m=None, duration_min=None, speed_kmh=None),
        coverage=Coverage(
            of_flights=0,
            altitude_m=0,
            distance_from_home_m=0,
            travelled_m=0,
            speed_kmh=0,
            duration_min=0,
            hour_of_day=0,
            home_point=0,
        ),
        notes=_notes(window, locale),
        activity=Activity(by_day=[], by_month=[]),
        by_aircraft=[],
        aircraft_omitted=0,
        by_battery=[],
        batteries_omitted=0,
        by_duration=[BandCount(band=band, flights=0) for band in DURATION_BANDS],
        by_hour=[HourCount(hour=hour, flights=0) for hour in range(24)],
        home_cells=[],
        cells_omitted=0,
        top_longest=[],
        top_farthest=[],
        by_pilot=[],
        pilots_omitted=0,
    )


# ---------------------------------------------------------------------------
# 6 · The small joins Python does, and why it is Python that does them
# ---------------------------------------------------------------------------


def _equipment_name(brand: str | None, model: str) -> str:
    """«DJI Mini 3 Pro». The model alone when nobody typed a brand."""
    return f"{brand} {model}".strip() if brand else model


async def _battery_rows(session: AsyncSession, tenant_id: str) -> list[Equipment]:
    """The studio's registered batteries that carry a serial.

    A query of its own and a small one — a fleet has tens of packs — because the
    join it feeds cannot be done in SQL without a SECOND normalizer. `_folded` is
    NFKD plus casefold, and `lower(btrim())` is neither; the day one of them learned
    to ignore a dash they would disagree about which pack flew, silently, on the one
    screen that is supposed to say when a pack is worn out.
    """
    return list(
        (
            await session.execute(
                select(Equipment).where(
                    Equipment.tenant_id == tenant_id,
                    Equipment.category == EquipmentCategory.BATTERY,
                    Equipment.serial.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )


async def _crew(session: AsyncSession, tenant_id: str) -> list[CrewMember]:
    """The studio's crew records. Small, and read for the same reason as above."""
    return list(
        (await session.execute(select(CrewMember).where(CrewMember.tenant_id == tenant_id)))
        .scalars()
        .all()
    )


def _match_battery(serial: str, inventory: list[Equipment]) -> Equipment | None:
    """The registered pack whose serial folds equal to this one, if exactly one does.

    **Two matches match nothing**, which is `routes/flight_papers.py`'s rule about
    pilots applied to hardware for the same reason: two inventory rows with one
    serial is a real state (a duplicate nobody merged), and attributing a pack's
    hours to whichever row came back first would put wear on the wrong row of
    somebody's maintenance book.
    """
    wanted = _folded(serial)
    if not wanted:
        return None
    found = [unit for unit in inventory if _folded(unit.serial) == wanted]
    return found[0] if len(found) == 1 else None


def _battery_row(row, inventory: list[Equipment]) -> BatteryRow:
    """One serial's row, with the inventory match when there is exactly one."""
    unit = _match_battery(row["battery_sn"], inventory)
    return BatteryRow(
        battery_sn=row["battery_sn"],
        equipment_id=unit.id if unit else None,
        name=_equipment_name(unit.brand, unit.model) if unit else None,
        flights=row["flights"],
        minutes=row["minutes"],
        last_flown_on=row["last_flown_on"],
    )


def _fold_pilots(rows: list[dict], crew: list[CrewMember]) -> list[PilotRow]:
    """SQL's groups by RAW name, merged by folded name and matched to the crew.

    Two spellings of one person («Lucía Ortega», «LUCIA ORTEGA») come out of the
    `GROUP BY` as two rows, because SQL grouped by the column. Merging them here is
    what makes the panel say one thing about one pilot, and doing it here rather
    than in the `GROUP BY` is what keeps `_folded` the only fold in the product.

    The name kept for display is the FIRST spelling by minutes, i.e. the one the
    studio has used most. Not a canonical form of our invention: a name is somebody's.
    """
    merged: dict[str, PilotRow] = {}
    for row in rows:
        key = _folded(row["pilot_name"])
        if not key:
            continue
        seen = merged.get(key)
        if seen is None:
            merged[key] = PilotRow(
                pilot_name=row["pilot_name"],
                crew_member_id=None,
                flights_30=row["flights_30"],
                minutes_30=row["minutes_30"],
                flights_90=row["flights_90"],
                minutes_90=row["minutes_90"],
                flights_365=row["flights_365"],
                minutes_365=row["minutes_365"],
            )
            continue
        merged[key] = seen.model_copy(
            update={
                "flights_30": seen.flights_30 + row["flights_30"],
                "minutes_30": seen.minutes_30 + row["minutes_30"],
                "flights_90": seen.flights_90 + row["flights_90"],
                "minutes_90": seen.minutes_90 + row["minutes_90"],
                "flights_365": seen.flights_365 + row["flights_365"],
                "minutes_365": seen.minutes_365 + row["minutes_365"],
            }
        )

    for key, pilot in merged.items():
        matches = [member for member in crew if _folded(member.display_name) == key]
        if len(matches) == 1:
            pilot.crew_member_id = matches[0].id

    return sorted(merged.values(), key=lambda p: (-p.minutes_365, -p.flights_365, p.pilot_name))


def _top_flight(row) -> TopFlight:
    return TopFlight(
        id=row["id"],
        name=row["display_name"] or row["flown_on"].isoformat(),
        flown_on=row["flown_on"],
        duration_min=row["duration_min"],
        distance_from_home_m=row["max_distance_m"],
        has_telemetry=bool(row["has_telemetry"]),
    )


# ---------------------------------------------------------------------------
# 7 · The route
# ---------------------------------------------------------------------------


@router.get("/flights/stats", response_model=FlightStats)
async def flight_stats(
    session: DbSession,
    principal: CurrentPrincipal,
    from_: Annotated[
        date | None,
        Query(
            alias="from",
            description="First day added up, inclusive. Defaults to 364 days before `to`.",
        ),
    ] = None,
    to: Annotated[
        date | None,
        Query(description="Last day added up, inclusive. Defaults to today in Europe/Madrid."),
    ] = None,
) -> FlightStats:
    """The studio's whole logbook added up, over a window.

    **Any member, no plan gate, nothing written, nobody else called.** See the
    module header for all four and for why the arithmetic is in SQL.

    The answer always carries its `range` and its `as_of`: the window is not
    necessarily the one asked for (it can be clamped or empty, and it says which),
    and a panel of figures with no instant on it is a panel somebody will still be
    reading in an hour.
    """
    window = _window(from_, to)
    if window.empty:
        return _empty(window, principal.locale)

    bounds = {"tenant": principal.tenant_id, "from": window.from_, "to": window.to}

    totals_row = (await session.execute(_TOTALS, bounds)).mappings().one()

    by_day: list[DayCount] = []
    by_month: list[MonthCount] = []
    for row in (await session.execute(_ACTIVITY, bounds)).mappings():
        if row["is_month"]:
            by_month.append(
                MonthCount(month=row["month"], flights=row["flights"], minutes=row["minutes"])
            )
        else:
            by_day.append(DayCount(date=row["day"], flights=row["flights"], minutes=row["minutes"]))

    bands: dict[str, int] = dict.fromkeys(DURATION_BANDS, 0)
    hours: dict[int, int] = dict.fromkeys(range(24), 0)
    for row in (await session.execute(_DISTRIBUTION, bounds)).mappings():
        if not row["no_band"] and row["band"] is not None:
            bands[row["band"]] = row["flights"]
        elif not row["no_hour"] and row["hour"] is not None:
            hours[row["hour"]] = row["flights"]

    aircraft_rows = (
        (await session.execute(_BY_AIRCRAFT, {**bounds, "cap": MAX_GROUPS})).mappings().all()
    )
    battery_rows = (
        (await session.execute(_BY_BATTERY, {**bounds, "cap": MAX_GROUPS})).mappings().all()
    )
    inventory = await _battery_rows(session, principal.tenant_id) if battery_rows else []

    cell_rows = (
        (
            await session.execute(
                _HOME_CELLS,
                {**bounds, "cell": CELL_DEGREES, "min_cos": MIN_COSINE, "cap": MAX_CELLS},
            )
        )
        .mappings()
        .all()
    )

    top_rows = (await session.execute(_TOP, {**bounds, "top": TOP_N})).mappings().all()

    pilot_rows = (
        (
            await session.execute(
                _BY_PILOT,
                {
                    "tenant": principal.tenant_id,
                    "to": window.to,
                    "d30": window.to - timedelta(days=29),
                    "d90": window.to - timedelta(days=89),
                    "d365": window.to - timedelta(days=364),
                    "cap": MAX_PILOTS,
                },
            )
        )
        .mappings()
        .all()
    )
    crew = await _crew(session, principal.tenant_id) if pilot_rows else []

    travelled = totals_row["travelled_m"]
    answer = FlightStats(
        as_of=datetime.now(UTC),
        range=window,
        totals=Totals(
            flights=totals_row["flights"],
            minutes=totals_row["minutes"],
            photos=totals_row["photos"],
            video_seconds=totals_row["video_seconds"],
            imported=totals_row["imported"],
            typed=totals_row["typed"],
            travelled_m=None if travelled is None else int(travelled),
        ),
        maxima=Maxima(
            altitude_m=totals_row["max_altitude_m"],
            distance_from_home_m=totals_row["max_distance_m"],
            speed_kmh=None,
            duration_min=totals_row["max_duration_min"],
        ),
        averages=Averages(
            distance_from_home_m=(
                None
                if totals_row["avg_distance_m"] is None
                else round(float(totals_row["avg_distance_m"]), 1)
            ),
            duration_min=(
                None
                if totals_row["avg_duration_min"] is None
                else round(float(totals_row["avg_duration_min"]), 1)
            ),
            speed_kmh=None,
        ),
        coverage=Coverage(
            of_flights=totals_row["flights"],
            altitude_m=totals_row["with_altitude"],
            distance_from_home_m=totals_row["with_distance"],
            travelled_m=totals_row["with_travelled"],
            speed_kmh=0,
            duration_min=totals_row["with_duration"],
            hour_of_day=totals_row["with_start_time"],
            home_point=totals_row["with_home"],
        ),
        notes=_notes(window, principal.locale),
        activity=Activity(by_day=by_day, by_month=by_month),
        by_aircraft=[
            AircraftRow(
                equipment_id=row["equipment_id"],
                name=_equipment_name(row["brand"], row["model"]),
                serial=row["serial"],
                category=row["category"],
                flights=row["flights"],
                minutes=row["minutes"],
                last_flown_on=row["last_flown_on"],
            )
            for row in aircraft_rows
        ],
        aircraft_omitted=max(0, (aircraft_rows[0]["groups"] if aircraft_rows else 0) - MAX_GROUPS),
        by_battery=[_battery_row(row, inventory) for row in battery_rows],
        batteries_omitted=max(0, (battery_rows[0]["groups"] if battery_rows else 0) - MAX_GROUPS),
        by_duration=[BandCount(band=band, flights=bands[band]) for band in DURATION_BANDS],
        by_hour=[HourCount(hour=hour, flights=hours[hour]) for hour in range(24)],
        home_cells=[
            HomeCell(
                lat=round(row["lat"], 6),
                lon=round(row["lon"], 6),
                flights=row["flights"],
                from_track=row["from_track"],
                from_place=row["from_place"],
            )
            for row in cell_rows
        ],
        cells_omitted=max(0, (cell_rows[0]["groups"] if cell_rows else 0) - MAX_CELLS),
        top_longest=sorted(
            (_top_flight(row) for row in top_rows if row["kind"] == "LONGEST"),
            key=lambda f: (-f.duration_min, -f.flown_on.toordinal(), str(f.id)),
        ),
        top_farthest=sorted(
            (_top_flight(row) for row in top_rows if row["kind"] == "FARTHEST"),
            key=lambda f: (-(f.distance_from_home_m or 0), -f.flown_on.toordinal(), str(f.id)),
        ),
        by_pilot=_fold_pilots(list(pilot_rows), crew),
        pilots_omitted=max(0, (pilot_rows[0]["groups"] if pilot_rows else 0) - MAX_PILOTS),
    )
    log.info(
        "flight_stats_computed",
        days=window.days,
        clamped=window.clamped,
        flights=answer.totals.flights,
        aircraft=len(answer.by_aircraft),
        batteries=len(answer.by_battery),
        pilots=len(answer.by_pilot),
        cells=len(answer.home_cells),
    )
    return answer
