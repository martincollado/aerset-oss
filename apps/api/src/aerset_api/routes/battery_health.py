# SPDX-License-Identifier: AGPL-3.0-or-later
"""How one battery is ageing, from the flights it actually flew (issue #245, phase 4).

Migration **0108**. This is not a panel of its own and it is not meant to be: it
answers about ONE row of `equipment`, so it hangs inside Equipo beside
`GET /v1/equipment/{id}/hours` — the aircraft's accumulated time — and it is read
the same way, by the screen that is already showing that piece of kit.

## Where every figure comes from, because they do not come from the same place

| figure | measured by | stored in |
|---|---|---|
| cycles | the pack, `SmartBatteryStatic.loop_times ÷ 256` | `flights.battery_cycles` |
| designed capacity | the pack, `designed_capacity ÷ 256` | `flights.battery_designed_capacity_mah` |
| full capacity | the pack, every frame, plain mAh | `flights.battery_full_capacity_mah` |
| worst cell spread | the frames' `cellVoltageN` series, whole flight | `flights.battery_max_cell_deviation_v` |
| max temperature | the frames' `batteryTemp` series | `flights.battery_max_temperature_c` |
| **health %** | NOTHING — it is `full / designed` | nowhere, see below |

**The percentage is derived on every read and is deliberately not a column.** A
stored percentage is a number whose denominator can go missing without the number
changing, and `0 %` is the one figure on this screen that sends somebody to buy a
battery that is fine. `djilog.BatteryHealth.health_pct` is the only place that
divides, so the series and the summary cannot disagree.

## Why it joins on `battery_id` and not on the serial

`flights.battery_sn` is what the RECORD said and `flights.battery_id` is the row of
`equipment` whose `serial` matched it — written by the confirm, and backfilled for
everything already stored by 0108 itself. Joining on the serial here would mean a
`varchar` comparison on every read and, worse, a battery whose serial somebody
corrected would silently change which flights it had flown. The link is the claim;
the serial is the measurement. See the header of 0108.

## The 404 is about the CATEGORY and it says «batería»

A piece of kit that exists and is a camera is not a 404 about «el equipo» — that
sentence would deny a row the caller is looking at. `NotFoundError("Battery", id)`
is the noun (`messages/es.py`, `NOT_FOUND.nouns`), which is the same shape
`replay.py` uses for a flight that has no telemetry: the resource asked about is
«this battery», and there is no such battery.

**And it is a 404 and not a 422**, although the shape of the request is fine: what
the caller asked for does not exist, and a 422 would say they had built the request
wrongly. It is also the answer that leaks least — the same answer for a camera in
this studio and for a battery in somebody else's.

## The packs that are NOT in the inventory: `batteries_from_the_records`

The route above can only answer about a row of `equipment`, which means it cannot
answer about the pack the records mention and nobody ever registered — and that is
the common case, measured: of the owner's 35 real records the batteries they name
are in the inventory zero times until somebody types them in. So the list below
groups by `flights.battery_sn`, which is what EXISTS, and reports the inventory
row beside it when the serial is registered right now.

**It does not decode a single blob, and that is the whole design.** Every figure
it needs was computed once, by the worker, at import, and stored on `flights` by
0108. Doing it the other way was measured on this machine over a synthetic replay
of the shape the real records have (4.323 points, 29 series plus two cells):
`decode_replay` alone is **23 ms**, and the per-flight battery arithmetic on top of
it another 1,3 ms — so the owner's 34 imported flights would be **0,8 s of CPU per
request**, for numbers that do not change after the import. At 10.812 points, the
longest local record, it is 84 ms a flight. A read-time decode is not a slow
version of this route; it is a different product.

**What the grouping costs, and when a STORED aggregate starts to be worth it.**
Measured on this machine against a throwaway tenant of **2.000 flights over 20
packs** — four years of hard use — rolled back afterwards: planning 0,95 ms,
execution **4,7 ms**, one pass over that studio's flights, grouped and sorted in
205 kB of work memory. The work is O(this studio's flights) and NOT O(packs), so
`MAX_BATTERIES` bounds the ANSWER and not the scan, which is the honest thing to
say about it: a studio with 20.000 flights pays that pass ten times over,
somewhere near 50 ms, and that is the order of magnitude at which the aggregate
wants to stop being computed on every read. Until then a materialised column
would be a second copy of an arithmetic that already has one home, with all the
staleness a second copy brings — and the row this list exists for, the pack nobody
registered, has nowhere to be materialised ONTO.

**The relink, which needed a migration and has one since 0123.**
`flights.battery_id` is written at CONFIRM (`logbook.battery_in_inventory`) and
0108 backfilled what existed then; nothing rewrote that column afterwards, so
registering a pack did NOT reach the flights it had already flown — and that is the
normal order of events, not an edge case. `app_relink_flight_batteries()` closes it
and is called by the two routes that write an inventory row
(`relink_the_flights_of_this_studio`, at the bottom of this module).

**The two answers stay two answers on purpose.** This list keeps resolving the
inventory match ON EVERY READ (the rule `logbook.aircraft_in_inventory` writes
down: «is this in the studio's kit right now» is a question a stored answer goes
stale on) and keeps publishing `linked_flights` beside `flights`. The stored link
and the read-time match are not the same comparison — the stored one is exact
because a migration cannot import the domain's fold, the read-time one folds — so
the difference is still a real number and is still published rather than smoothed
over. What changed is that it is now normally zero.

## Who can (issue #186 audit)

**Any member**, exactly like the inventory it lives in: a pilot who cannot see
whether the pack they are about to fly is down to 84 % cannot use the product.
There is nothing here that the inventory screen does not already show.
"""

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.routes._helpers import get_tenant_owned_or_404

# The ONE normalizer, imported and not rewritten, for the reason `flight_stats`
# writes down where it imports the same name: a second fold is a second answer to
# «is this the pack in the inventory», and the two would part company silently.
from aerset_api.routes.flight_papers import _folded
from aerset_domain.djilog import (
    CELL_DEVIATION_ALERT_V,
    HEALTH_ALERT_PCT,
    BatteryHealth,
)
from aerset_domain.enums import EquipmentCategory
from aerset_domain.errors import NotFoundError
from aerset_domain.persistence.models import Equipment, Flight

router = APIRouter(tags=["equipment"])


class BatteryFlightPoint(BaseModel):
    """One flight of this pack, with what the pack said during it.

    Every measured field is optional and they go missing INDEPENDENTLY, which is
    why this is not one nullable object: a record whose raw half did not arrive
    carries the spread and the temperature and no cycles at all (measured: 1 of the
    owner's 35 records has no `SmartBatteryStatic`), so a screen has to be able to
    draw the spread line over a flight whose cycle count is a gap.
    """

    flight_id: uuid.UUID
    flown_on: date
    #: What a person called this flight, when they called it something (0106).
    #: `None` is the normal state and is not an empty name.
    display_name: str | None = None
    duration_min: int
    cycles: int | None = None
    full_capacity_mah: int | None = None
    designed_capacity_mah: int | None = None
    #: `full / designed`, derived here and never stored. `None` when either is
    #: missing — never 0.
    health_pct: float | None = None
    max_cell_deviation_v: float | None = None
    max_temperature_c: float | None = None


class BatteryHealthOut(BaseModel):
    """The pack, its series, and the two thresholds it is read against.

    **The thresholds travel.** Without them the screen either hard-codes 0,090 V —
    a fourth copy of a number this product measured once — or paints a line with no
    scale. They are `djilog.CELL_DEVIATION_ALERT_V` and `djilog.HEALTH_ALERT_PCT`,
    both derived from thirty-five real records, and the worker's nightly warning
    reads the same two constants: one number, three readers.
    """

    equipment_id: uuid.UUID
    #: The serial as the inventory has it typed. It is what the log's
    #: `battery_sn` was matched against, so a screen can show why these flights
    #: are this pack's.
    serial: str | None = None
    brand: str | None = None
    model: str

    flights: int
    total_minutes: int

    #: From the MOST RECENT flight that reported them. Not an average over the
    #: pack's life: a battery's health is what it is today, and the mean of four
    #: years is a figure that describes no moment.
    cycles: int | None = None
    full_capacity_mah: int | None = None
    designed_capacity_mah: int | None = None
    health_pct: float | None = None

    #: The trend of the cell spread, as three numbers rather than a word: the
    #: first flight that measured it, the last, and the difference. A word
    #: («subiendo») would be this route deciding how much of a rise is a rise,
    #: which is a judgement about somebody's kit that the threshold below already
    #: makes once.
    cell_deviation_first_v: float | None = None
    cell_deviation_last_v: float | None = None
    cell_deviation_trend_v: float | None = None
    #: The worst spread this pack ever reached, over every flight.
    cell_deviation_worst_v: float | None = None
    max_temperature_c: float | None = None

    #: True when the LAST flight crossed the threshold, which is the same
    #: condition the nightly sweep warns on — so the screen and the notification
    #: cannot disagree about whether this pack is in trouble.
    cell_deviation_alert: bool = False
    health_alert: bool = False

    cell_deviation_threshold_v: float = CELL_DEVIATION_ALERT_V
    health_threshold_pct: float = HEALTH_ALERT_PCT

    series: list[BatteryFlightPoint]


def _as_float(value) -> float | None:
    """`Decimal` → JSON number, the reason `_helpers.wind_as_number` exists.

    Pydantic serialises a `Decimal` as a STRING, and a chart that receives
    `"0.052"` where it declared `number` draws nothing and reports nothing —
    measured once already on `max_wind_ms` (review #166, B2). It is done here and
    not in the browser because this is the side that would be wrong.
    """
    return float(value) if value is not None else None


@router.get("/equipment/{equipment_id}/battery-health", response_model=BatteryHealthOut)
async def battery_health(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> BatteryHealthOut:
    """Every flight this pack flew, oldest first, with what it said each time.

    Oldest first because a health series is read in the order it was flown — the
    same choice, for the same reason, as the logbook's export.

    One query and not one per flight: the series is the rows, and the summary is
    computed from the newest row that reported each figure. Two queries would be
    two truths about one pack.
    """
    item = await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    if item.category != EquipmentCategory.BATTERY:
        # The noun is «la batería» and not «el equipo»: see the header. A camera
        # in this studio and a battery in another one get the same answer.
        raise NotFoundError("Battery", equipment_id)

    rows = (
        await session.execute(
            select(
                Flight.id,
                Flight.flown_on,
                Flight.display_name,
                Flight.duration_min,
                Flight.battery_cycles,
                Flight.battery_full_capacity_mah,
                Flight.battery_designed_capacity_mah,
                Flight.battery_max_cell_deviation_v,
                Flight.battery_max_temperature_c,
            )
            # `tenant_id` beside the foreign key although the composite FK of 0108
            # and the RLS both forbid the crossing: the code filters, the policy is
            # the backstop and not the excuse. House rule.
            .where(Flight.tenant_id == principal.tenant_id, Flight.battery_id == equipment_id)
            .order_by(Flight.flown_on, Flight.created_at)
        )
    ).all()

    series = [
        BatteryFlightPoint(
            flight_id=r[0],
            flown_on=r[1],
            display_name=r[2],
            duration_min=r[3],
            cycles=r[4],
            full_capacity_mah=r[5],
            designed_capacity_mah=r[6],
            health_pct=BatteryHealth(full_capacity_mah=r[5], designed_capacity_mah=r[6]).health_pct,
            max_cell_deviation_v=_as_float(r[7]),
            max_temperature_c=_as_float(r[8]),
        )
        for r in rows
    ]

    spreads = [p.max_cell_deviation_v for p in series if p.max_cell_deviation_v is not None]
    temperatures = [p.max_temperature_c for p in series if p.max_temperature_c is not None]

    def newest(field: str):
        """The most recent flight that ANSWERED this figure, not the most recent
        flight.

        The difference is the 1-in-35 record with no static battery record: taking
        `series[-1].cycles` would report «sin ciclos» for a pack whose cycle count
        is perfectly well known from the flight before, which is a gap invented by
        the order of the list.
        """
        for point in reversed(series):
            value = getattr(point, field)
            if value is not None:
                return value
        return None

    last_spread = newest("max_cell_deviation_v")
    last_health = newest("health_pct")
    full = newest("full_capacity_mah")
    designed = newest("designed_capacity_mah")

    return BatteryHealthOut(
        equipment_id=equipment_id,
        serial=item.serial,
        brand=item.brand,
        model=item.model,
        flights=len(series),
        total_minutes=sum(p.duration_min for p in series),
        cycles=newest("cycles"),
        full_capacity_mah=full,
        designed_capacity_mah=designed,
        health_pct=BatteryHealth(full_capacity_mah=full, designed_capacity_mah=designed).health_pct,
        cell_deviation_first_v=spreads[0] if spreads else None,
        cell_deviation_last_v=last_spread,
        # `round` because the subtraction of two three-decimal numbers through
        # binary floats produces `0.020000000000000004`, which travels as that and
        # is drawn as that.
        cell_deviation_trend_v=(round(spreads[-1] - spreads[0], 3) if len(spreads) >= 2 else None),
        cell_deviation_worst_v=max(spreads) if spreads else None,
        max_temperature_c=max(temperatures) if temperatures else None,
        # Both alerts read the LAST measured value and not the worst ever: a pack
        # that had one bad flight in 2022 and has been fine since is not a pack to
        # warn about, and the nightly sweep asks the same question — one condition,
        # two readers, so the panel and the notification cannot disagree.
        cell_deviation_alert=last_spread is not None and last_spread > CELL_DEVIATION_ALERT_V,
        health_alert=last_health is not None and last_health < HEALTH_ALERT_PCT,
        series=series,
    )


# ---------------------------------------------------------------------------
# Every pack the records name, registered or not (issue #245, phase 4)
# ---------------------------------------------------------------------------

#: Rows this list answers with at most. The same number as `flight_stats`'s own
#: cap and for the same reason — two hundred packs is already a fleet nobody reads
#: in one screen — and what falls outside it is REPORTED (`omitted`) rather than
#: dropped in silence. It is not a plan limit: nothing is counted and nothing
#: resets, the flight log is free on all four plans (`entitlements.py`).
MAX_BATTERIES = 200

#: Grouped by the SERIAL the record left, because that is the thing that exists
#: for a pack nobody registered.
#:
#: **The grouping key is not folded and the inventory match is**, which is a
#: deliberate asymmetry: `battery_sn` is written by the aircraft into its own
#: record and never by a person into a form, so «two spellings of one pack» is not
#: a state that arises here the way it does for a pilot's name (`_fold_pilots`).
#: `equipment.serial` IS typed by a person, so the comparison against it folds.
#:
#: `(array_agg(x ORDER BY … DESC) FILTER (WHERE x IS NOT NULL))[1]` is «the most
#: recent flight that ANSWERED this figure», which is not the same as the most
#: recent flight: 1 of the owner's 35 records carries no `SmartBatteryStatic`, and
#: reading the last row flat would report «sin ciclos» for a pack whose cycle count
#: the flight before knows perfectly well. It is the SQL of `battery_health`'s
#: `newest()`, kept identical on purpose so the panel and the list cannot disagree.
#:
#: `count(*) OVER ()` runs after the grouping, so it counts GROUPS and not flights:
#: that is what makes `omitted` honest under the `LIMIT` instead of a guess.
_BATTERIES_SEEN = text("""
    SELECT
      btrim(f.battery_sn)                                  AS battery_sn,
      count(*)                                             AS flights,
      coalesce(sum(f.duration_min), 0)                     AS minutes,
      min(f.flown_on)                                      AS first_flown_on,
      max(f.flown_on)                                      AS last_flown_on,
      count(*) FILTER (WHERE f.battery_id IS NOT NULL)     AS linked_flights,
      count(f.battery_max_cell_deviation_v)                AS deviation_samples,
      (array_agg(f.battery_cycles ORDER BY f.flown_on DESC, f.created_at DESC)
         FILTER (WHERE f.battery_cycles IS NOT NULL))[1]   AS cycles,
      (array_agg(f.battery_full_capacity_mah ORDER BY f.flown_on DESC, f.created_at DESC)
         FILTER (WHERE f.battery_full_capacity_mah IS NOT NULL))[1]
                                                           AS full_capacity_mah,
      (array_agg(f.battery_designed_capacity_mah ORDER BY f.flown_on DESC, f.created_at DESC)
         FILTER (WHERE f.battery_designed_capacity_mah IS NOT NULL))[1]
                                                           AS designed_capacity_mah,
      (array_agg(f.battery_max_cell_deviation_v ORDER BY f.flown_on, f.created_at)
         FILTER (WHERE f.battery_max_cell_deviation_v IS NOT NULL))[1]
                                                           AS deviation_first,
      (array_agg(f.battery_max_cell_deviation_v ORDER BY f.flown_on DESC, f.created_at DESC)
         FILTER (WHERE f.battery_max_cell_deviation_v IS NOT NULL))[1]
                                                           AS deviation_last,
      max(f.battery_max_cell_deviation_v)                  AS deviation_worst,
      max(f.battery_max_temperature_c)                     AS max_temperature_c,
      count(*) OVER ()                                     AS groups
    FROM flights f
    WHERE f.tenant_id = :tenant
      AND f.battery_sn IS NOT NULL
      AND btrim(f.battery_sn) <> ''
    GROUP BY btrim(f.battery_sn)
    ORDER BY max(f.flown_on) DESC, minutes DESC, btrim(f.battery_sn)
    LIMIT :cap
""")


class BatterySeen(BaseModel):
    """One pack the flight records name, whether or not anybody registered it.

    The two identifiers are kept APART on purpose. `battery_sn` is what the
    aircraft wrote down — a measurement, always present, the reason this row
    exists. `equipment_id` is the inventory row whose typed serial folds equal to
    it RIGHT NOW, which is a claim and can be `None` for a pack that flew a hundred
    times. Collapsing them into one «battery» would make an unregistered pack
    either invisible or a fiction.
    """

    battery_sn: str
    #: The registered pack this serial belongs to, resolved on THIS read. `None`
    #: is «vista en los registros, no en el inventario» and is a normal state, not
    #: a failure: the screen offers to add it and nothing is created here (#78,
    #: #134 — a row in somebody's inventory is a person's act).
    equipment_id: uuid.UUID | None = None
    #: «DJI Intelligent Flight Battery», when there is an inventory row to name.
    name: str | None = None

    flights: int
    total_minutes: int
    first_flown_on: date
    last_flown_on: date
    #: How many of those flights carry the STORED link (`flights.battery_id`).
    #: Equal to `flights` for a pack registered before its records were confirmed,
    #: and 0 for one registered afterwards — see the module header: until a
    #: backfill lands, that difference is exactly what
    #: `GET /equipment/{id}/battery-health` cannot see.
    linked_flights: int = 0

    cycles: int | None = None
    full_capacity_mah: int | None = None
    designed_capacity_mah: int | None = None
    #: Derived, never stored, and `None` rather than 0 when either capacity is
    #: missing. One divider in the product: `djilog.BatteryHealth.health_pct`.
    health_pct: float | None = None

    cell_deviation_first_v: float | None = None
    cell_deviation_last_v: float | None = None
    #: `last - first`, and only when at least TWO flights measured it: one
    #: measurement is a reading and not a trend, and `0,000` would read as «flat».
    cell_deviation_trend_v: float | None = None
    cell_deviation_worst_v: float | None = None
    max_temperature_c: float | None = None

    #: The same two conditions the panel and the nightly sweep ask, on the LAST
    #: measured value and not on the worst ever.
    cell_deviation_alert: bool = False
    health_alert: bool = False


class BatteriesSeenOut(BaseModel):
    """Every pack the records name, newest flight first, and the two thresholds.

    Newest first because the question this list answers is «what has been flying»,
    which is read from the top — the opposite order from one pack's own series,
    which is a history and is read in the order it happened.
    """

    batteries: list[BatterySeen]
    #: Packs beyond `MAX_BATTERIES`. Published rather than dropped quietly.
    omitted: int = 0
    #: How many of THESE rows are not in the inventory — scoped to the page, like
    #: `batteries` itself, and not a count of the studio. It is computed here so
    #: that a second reader cannot come to count «no registrada» a second way; the
    #: studio screen paints a card per row and does not need the figure today, and
    #: saying so is cheaper than a comment that invents a reader.
    not_in_inventory: int = 0

    cell_deviation_threshold_v: float = CELL_DEVIATION_ALERT_V
    health_threshold_pct: float = HEALTH_ALERT_PCT


async def _registered_batteries(session: AsyncSession, tenant_id: str) -> list[Equipment]:
    """The studio's registered packs that carry a serial. Tens of rows, one query.

    Read into Python rather than joined in SQL because the comparison folds, and a
    fold that lived in SQL would be the second normalizer `flight_stats` refuses
    for the same reason.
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


def _registered_as(serial: str, inventory: list[Equipment]) -> Equipment | None:
    """The registered pack whose serial folds equal to this one — if exactly ONE does.

    **Two matches match nothing.** It is `flight_papers`'s rule about pilots applied
    to hardware: two inventory rows carrying one serial is a real state (duplicated
    kit does get registered twice), and attributing a pack's wear to whichever row
    came back first would put it on the wrong row of somebody's maintenance book.
    """
    wanted = _folded(serial)
    if not wanted:
        return None
    found = [unit for unit in inventory if _folded(unit.serial) == wanted]
    return found[0] if len(found) == 1 else None


def _name_of(unit: Equipment | None) -> str | None:
    """«DJI Intelligent Flight Battery». The model alone when nobody typed a brand,
    and `None` when there is no inventory row to name at all — which is a different
    answer from an empty string and is the normal one here."""
    if unit is None:
        return None
    return f"{unit.brand} {unit.model}".strip() if unit.brand else unit.model


def _trend(first: float | None, last: float | None, samples: int) -> float | None:
    """`last - first`, and ONLY with at least two measurements.

    One reading is not a trend, and the wrong answer is `0.000`, which a screen
    draws as «estable» — a claim about a pack nobody measured twice. `round`
    because subtracting two three-decimal numbers through binary floats yields
    `0.020000000000000004`, and that is what would travel and what would be drawn.
    """
    if samples < 2 or first is None or last is None:
        return None
    return round(last - first, 3)


def _row_as_battery(row, inventory: list[Equipment]) -> BatterySeen:
    """One grouped row, with the inventory match when there is exactly one."""
    unit = _registered_as(row["battery_sn"], inventory)
    full = row["full_capacity_mah"]
    designed = row["designed_capacity_mah"]
    health = BatteryHealth(full_capacity_mah=full, designed_capacity_mah=designed).health_pct
    first = _as_float(row["deviation_first"])
    last = _as_float(row["deviation_last"])
    return BatterySeen(
        battery_sn=row["battery_sn"],
        equipment_id=unit.id if unit else None,
        name=_name_of(unit),
        flights=int(row["flights"]),
        total_minutes=int(row["minutes"]),
        first_flown_on=row["first_flown_on"],
        last_flown_on=row["last_flown_on"],
        linked_flights=int(row["linked_flights"]),
        cycles=row["cycles"],
        full_capacity_mah=full,
        designed_capacity_mah=designed,
        health_pct=health,
        cell_deviation_first_v=first,
        cell_deviation_last_v=last,
        cell_deviation_trend_v=_trend(first, last, int(row["deviation_samples"])),
        cell_deviation_worst_v=_as_float(row["deviation_worst"]),
        max_temperature_c=_as_float(row["max_temperature_c"]),
        cell_deviation_alert=last is not None and last > CELL_DEVIATION_ALERT_V,
        health_alert=health is not None and health < HEALTH_ALERT_PCT,
    )


async def batteries_from_the_records(session: AsyncSession, tenant_id: str) -> BatteriesSeenOut:
    """Every pack the studio's flight records name, with what they said about it.

    **The route that publishes this is declared in `equipment.py` and not here**,
    and that is not tidiness: `equipment.router` carries `GET /equipment/{id}`
    and is included BEFORE this module's router, so a `/equipment/batteries`
    declared in this file would never be reached — the literal path would be
    matched by the UUID parameter and answered with a 422 about a malformed id.
    Route shadowing gives no error and no log line; it gives a wrong answer. The
    only order that cannot be broken by an edit to `main.py` is the declaration
    order INSIDE one router, so the route is declared there, above `/{id}`, and
    the arithmetic stays here with the rest of the battery's.
    """
    rows = (
        (await session.execute(_BATTERIES_SEEN, {"tenant": tenant_id, "cap": MAX_BATTERIES}))
        .mappings()
        .all()
    )
    inventory = await _registered_batteries(session, tenant_id) if rows else []
    batteries = [_row_as_battery(row, inventory) for row in rows]
    return BatteriesSeenOut(
        batteries=batteries,
        omitted=max(0, (int(rows[0]["groups"]) if rows else 0) - MAX_BATTERIES),
        not_in_inventory=sum(1 for b in batteries if b.equipment_id is None),
    )


# ---------------------------------------------------------------------------
# Registering a pack reaches the flights it ALREADY flew (migration 0123)
# ---------------------------------------------------------------------------

#: The ONE statement that writes `flights.battery_id` outside a confirmation, and
#: the reason it is a function in the database rather than an `UPDATE` here: the
#: migration that created it runs the same rule once per studio, and the same
#: `UPDATE` transcribed into two places is the failure family this repository keeps
#: paying for. Its header (0123) argues the three properties this caller depends
#: on — it only ever fills a `NULL`, it compares the serial exactly, and two
#: registered packs carrying one serial match nothing.
#:
#: It is `SECURITY INVOKER`, so it runs under this request's own RLS: the studio it
#: relinks is the studio whose `app.tenant_id` the session already carries, and
#: there is no tenant to pass and none that could be passed.
_RELINK = text("SELECT app_relink_flight_batteries()")


async def relink_the_flights_of_this_studio(session: AsyncSession) -> int:
    """Give the studio's already-recorded flights the pack that now exists, and say
    how many.

    **Why this is called from a WRITE of the inventory and not from a sweep.**
    `flights.battery_id` is written when an import is confirmed, so the only state
    that leaves it behind is the opposite order of events: the records were
    confirmed first and the pack was registered afterwards — which, measured over
    the owner's 35 real records, is the normal case and not the exception
    (`batteries_from_the_records`'s header: the packs they name are in the inventory
    zero times until somebody types them in). That is a person's act, in a request,
    on one studio, and the moment it happens is the only moment there is new work to
    do. A nightly pass over every studio would be a pass looking for work the write
    path has already done.

    **What it does NOT do is decide anything.** It fills a column that was NULL with
    the pack whose serial the record already named; it creates no inventory row
    (#78, #134), corrects no serial, and moves no existing link. The read-time match
    (`_registered_as`) keeps folding and keeps being recomputed, so a studio whose
    typed serial differs from the record's only in case still SEES its pack named —
    it is `linked_flights` that stays short, and that number is in the response for
    exactly this reason.

    Measured on this machine as the application role with the policy in force:
    **6,3 ms** — and the cost is O(the pages of `equipment`) rather than O(this
    studio's packs), because RLS is a filter and not an index, so the grouping reads
    the table and discards what is not the caller's. On a human action that happens
    once per piece of kit registered, that is not a price worth an index; on a read
    path it would be.
    """
    return int((await session.execute(_RELINK)).scalar_one())
