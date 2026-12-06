# SPDX-License-Identifier: AGPL-3.0-or-later
"""Warn when a battery pack stops being a good one — before a shoot, not after.

Issue **#245**, phase 4, migration **0108**. Runs daily, per tenant, and writes an
in-app notification so the warning is waiting on the panel instead of depending on
somebody opening Equipo and reading a chart.

## THE THRESHOLDS ARE MEASURED AND THEY ARE NOT HERE

They live in `aerset_domain.djilog` — `CELL_DEVIATION_ALERT_V` (0,090 V) and
`HEALTH_ALERT_PCT` (80 %) — with the distribution they came from written beside
them: thirty-five real records of the owner's, five different packs, 2022-10 to
2026-05, decrypted against DJI on 2026-09-09.

The short version, because it is the reason this job can be trusted:

    worst cell spread per flight   min 0,012 · p50 0,039 · p95 0,057 · max 0,070 V
    health (full / designed)       84,4 % … 99,8 %

So 0,090 V is the fleet's worst healthy flight plus one interquartile range of the
same population, and it fires on **0 of the 35**. And 80 % is below every pack
measured, about thirteen months of the measured fade (0,35 points a month) beyond
where the oldest pack is now — so the warning arrives with a season of flying left
in it. **`GET /v1/equipment/{id}/battery-health` reads the same two constants**, so
the panel and this notification cannot disagree about whether a pack is in trouble.

## THREE THINGS THAT ARE EASY TO GET WRONG HERE

1. **RLS.** `flights` and `equipment` are FORCE ROW LEVEL SECURITY, so even the
   owner role this worker connects as sees ZERO rows unless the tenant context is
   set. A job that forgets it does not crash — it quietly reports nothing to warn
   about, which is the worst possible failure for a warning system. Hence the
   explicit `set_config` per tenant, and the count logged per run so an empty run
   is visible rather than silent. This is the same shape as `document_expiry` and
   deliberately NOT the shape of `dji_import`: that one claims from a queue that
   belongs to every tenant at once and therefore needs the `app_platform_*`
   definers and the switch of 0052, and this one asks one studio at a time.

2. **Noise, and it is worse here than for a certificate.** A daily job that
   inserts a row per run buries the real warning within a week. The `dedupe_key` is
   `battery:{equipment_id}:{reason}` — **battery and reason, with no date and no
   stage in it**, so each pack warns ONCE per problem for as long as the row is
   there. That is the brief's rule and it is also the right one: unlike an expiry,
   a capacity does not come back, so «se acerca» and «ya está» are not two stages
   of one fact, they are the same fact seen twice.

3. **The LAST flight and not the worst ever.** A pack that had one bad flight in
   2022 and has been fine for three years is not a pack to warn about. What is read
   is the most recent flight that REPORTED each figure, which is not the same as the
   most recent flight: 1 of the owner's 35 records carries no `SmartBatteryStatic`,
   so taking «the last row» would report a pack as having no cycles when the flight
   before knows them perfectly well.

## What it does NOT do

**No mail.** `document_expiry` sends one because a certificate expiring on the day
of a booked shoot is a legal wall with a date on it; a pack at 79 % is a
maintenance decision with weeks of slack, and the honest place for it is the panel.
Adding mail later is one function, and the wording for it is already in the
catalogue in both languages (`messages.BATTERY_HEALTH`), which is what stops the
English half being written against a Spanish string already in the database.

**It does not warn about retired kit.** `equipment.status = 'RETIRED'` is the
operator saying the pack is out of service, and telling them their retired battery
has lost capacity is how a warning system teaches people to close the panel.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.djilog import CELL_DEVIATION_ALERT_V, HEALTH_ALERT_PCT, BatteryHealth
from aerset_domain.language import DEFAULT_LOCALE
from aerset_domain.messages import battery_notice
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: Where the panel shows a battery. It is the inventory and not a screen of its
#: own, which is the whole point of this phase: the pack is one more piece of kit.
HREF = "/studio/equipo"

#: `notifications.kind`. A family of its own beside `DOCUMENT_EXPIRY` and
#: `FLIGHT_IMPORT`: what it is about is a piece of kit's condition, and folding it
#: into either of those would make «caduca un papel» and «se está desequilibrando
#: una batería» one thing a screen cannot style differently.
KIND = "BATTERY_HEALTH"

#: The two reasons, and they are part of the `dedupe_key`. Written out because the
#: key is a contract with rows already in the database: renaming one re-warns every
#: pack in the product once.
REASON_DEVIATION = "cell_deviation"
REASON_HEALTH = "health"

#: `WARN` for the spread and `INFO` for the capacity, and the difference is what
#: the operator has to do about it. A pack whose cells drift apart is the one that
#: can stop delivering current in the air, so it is worth a coloured line before
#: the next flight; a pack down to 78 % just flies for less time, which is a
#: purchase to plan and not a flight to cancel. Neither is `CRITICAL`: nothing here
#: grounds an aircraft, and a red sign on both would make the red sign meaningless
#: — the lesson `document_expiry`'s three stages already wrote down.
SEVERITY = {REASON_DEVIATION: "WARN", REASON_HEALTH: "INFO"}


@dataclass(frozen=True)
class BatteryWarning:
    """One pack, one reason, and everything the sentence needs.

    A named type rather than a tuple for the reason `ExpiryNotice` gives: the
    anonymous version carried `(tenant, title, body)` and with that the wording
    could say no more than the name. Here the figures ARE the message — a warning
    that says the cells drifted apart without saying by how much, from when, and
    against which threshold is a warning nobody can act on.
    """

    tenant_id: str
    equipment_id: str
    reason: str
    name: str
    #: The date of the flight the figure was measured on, not the date of the run.
    #: «En el último vuelo (31/05/2026)» is checkable; «hoy» is not.
    measured_on: date | None
    deviation_v: Decimal | None = None
    health_pct: float | None = None
    full_capacity_mah: int | None = None
    designed_capacity_mah: int | None = None
    cycles: int | None = None


def spanish_number(value: float | Decimal | None, decimals: int) -> str:
    """A figure the way a Spanish reader writes it, and it never raises.

    The comma, done here and not by `packages/numbers`: that one governs what a
    BROWSER draws, and a `notifications` row is text by the time anybody reads it —
    so the formatting has to happen where the row is written. `0.09` printed as
    «0.09 V» inside a Spanish sentence is the trap `test_locale_numbers` already
    caught once in `toLocaleString` without ICU.

    It cannot raise: the caller is a nightly job and a missing figure has to give an
    ugly sentence, never an exception.
    """
    if value is None:
        return "—"
    try:
        return f"{float(value):.{decimals}f}".replace(".", ",")
    except TypeError, ValueError:
        return "—"


def fmt_date(value: object) -> str:
    """Date in Spanish, and it never raises. Same rule and same shape as
    `document_expiry.fmt_date` — deliberately not imported from it, because that
    module is about certificates and a shared helper between the two would be the
    seam along which one of them changes for the other's reason."""
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def compose(warning: BatteryWarning, locale=DEFAULT_LOCALE) -> tuple[str, str]:
    """(title, body) for one warning, in one language.

    **At the DEFAULT locale from the job**, exactly like `document_expiry`: what
    goes into the row is what the studio's panel paints, and the panel is Spanish.
    The English is in the catalogue for the day this also goes out as mail.
    """
    title = battery_notice(f"battery.{warning.reason}_title", locale, name=warning.name)
    if warning.reason == REASON_DEVIATION:
        body = battery_notice(
            "battery.cell_deviation_body",
            locale,
            date=fmt_date(warning.measured_on),
            deviation=spanish_number(warning.deviation_v, 3),
            threshold=spanish_number(CELL_DEVIATION_ALERT_V, 3),
        )
    else:
        body = battery_notice(
            "battery.health_body",
            locale,
            health=spanish_number(warning.health_pct, 1),
            full=warning.full_capacity_mah if warning.full_capacity_mah is not None else "—",
            designed=(
                warning.designed_capacity_mah if warning.designed_capacity_mah is not None else "—"
            ),
            # A WORD and not `0`: a pack whose cycle count the record did not carry
            # has not done zero cycles, and zero is the one figure that would read
            # as «nueva» under a sentence about capacity loss. It comes out of the
            # catalogue like everything else a person reads — a Spanish literal
            # here would be the only copy in this process a translation could not
            # reach.
            cycles=(
                warning.cycles
                if warning.cycles is not None
                else battery_notice("battery.cycles_unknown", locale)
            ),
            threshold=spanish_number(HEALTH_ALERT_PCT, 0),
        )
    return title, body


#: The one query, per tenant. `array_agg … FILTER … [1]` and not `DISTINCT ON`, and
#: that is point 3 of the header: it takes the most recent flight that REPORTED
#: each figure rather than the most recent flight, so a record with no static
#: battery row does not erase a cycle count the flight before knows.
#:
#: `flown_on DESC, created_at DESC` is the same ordering the API's series uses
#: reversed, so «el último vuelo» means the same thing in the notification and on
#: the screen.
#:
#: **`f.tenant_id = :tenant` is written out although the policy already forbids the
#: crossing, and this is point 4 of the header rather than a house habit.** The
#: first version of this query had only the `set_config` above it, and it produced
#: every studio's packs on every studio's turn — because the role this connects as
#: is the table owner, and in local development that role is `SUPERUSER` with
#: `BYPASSRLS`, for which `FORCE ROW LEVEL SECURITY` is not enforced at all. So the
#: warnings of seventeen studios landed in seventeen studios, once each, with no
#: error anywhere; measured on 2026-09-09 by `test_battery_health_sweep.py`. The
#: code filters, the RLS is the backstop and not the excuse — which is the rule
#: `routes/replay.py` already writes down for exactly the queries that walk several
#: tables hanging off each other.
_LATEST_PER_BATTERY = """
SELECT f.battery_id                                        AS equipment_id,
       e.brand, e.model, e.serial,
       (array_agg(f.flown_on ORDER BY f.flown_on DESC, f.created_at DESC))[1] AS flown_on,
       (array_agg(f.battery_max_cell_deviation_v
                  ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_max_cell_deviation_v IS NOT NULL))[1]         AS deviation,
       (array_agg(f.flown_on ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_max_cell_deviation_v IS NOT NULL))[1]         AS deviation_on,
       (array_agg(f.battery_full_capacity_mah
                  ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_full_capacity_mah IS NOT NULL))[1]            AS full_mah,
       (array_agg(f.battery_designed_capacity_mah
                  ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_designed_capacity_mah IS NOT NULL))[1]        AS designed_mah,
       (array_agg(f.battery_cycles ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_cycles IS NOT NULL))[1]                       AS cycles
  FROM flights f
  JOIN equipment e
    ON e.id = f.battery_id
   AND e.tenant_id = f.tenant_id
 WHERE f.tenant_id = :tenant
   AND f.battery_id IS NOT NULL
   AND e.status <> 'RETIRED'
 GROUP BY f.battery_id, e.brand, e.model, e.serial
"""


async def check_battery_health(session_factory: async_sessionmaker[AsyncSession]) -> None:
    created = 0
    looked_at = 0

    async with session_factory() as session:
        # Only the studios somebody is INSIDE. A studio with no member has no
        # reader for anything this job writes, and the measurement that made this a
        # `WHERE` —7.658 of 8.535 local studios— is in `aerset_worker.tenants`
        # together with the reason it is correct rather than an optimisation.
        walk = await studios_to_walk(session)
        tenants = walk.studios

        warnings: list[BatteryWarning] = []
        for tenant_id in tenants:
            # Without this the query below returns nothing and the job would report
            # "all clear" for every studio on the platform. See point 1.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )
            rows = (
                (await session.execute(text(_LATEST_PER_BATTERY), {"tenant": tenant_id}))
                .mappings()
                .all()
            )
            looked_at += len(rows)

            found: list[BatteryWarning] = []
            for row in rows:
                name = _name_of(row)
                health = BatteryHealth(
                    full_capacity_mah=row["full_mah"], designed_capacity_mah=row["designed_mah"]
                ).health_pct

                if row["deviation"] is not None and float(row["deviation"]) > (
                    CELL_DEVIATION_ALERT_V
                ):
                    found.append(
                        BatteryWarning(
                            tenant_id=tenant_id,
                            equipment_id=str(row["equipment_id"]),
                            reason=REASON_DEVIATION,
                            name=name,
                            measured_on=row["deviation_on"],
                            deviation_v=row["deviation"],
                        )
                    )
                if health is not None and health < HEALTH_ALERT_PCT:
                    found.append(
                        BatteryWarning(
                            tenant_id=tenant_id,
                            equipment_id=str(row["equipment_id"]),
                            reason=REASON_HEALTH,
                            name=name,
                            measured_on=row["flown_on"],
                            health_pct=health,
                            full_capacity_mah=row["full_mah"],
                            designed_capacity_mah=row["designed_mah"],
                            cycles=row["cycles"],
                        )
                    )

            warnings.extend(found)
            # **Written INSIDE the tenant's turn, and that is not tidiness.**
            # `notifications` is `FORCE ROW LEVEL SECURITY` with a tenant policy in
            # both directions (0099 has no platform policy at all), so the `INSERT`
            # is only visible to the studio whose `app.tenant_id` is set right now.
            # Collecting every studio's warnings and writing them after the loop —
            # which is what the first version of this job did — writes them all
            # under the LAST tenant's context: rows land in the wrong studio or in
            # none, and neither raises. `document_expiry` writes inside its loop for
            # exactly this reason, and the two probes of
            # `test_battery_health_sweep.py` are what caught it here.
            created += await _write(session, found)

        await session.commit()

    # Logged per run so an empty result is visible: silence from a warning job is
    # indistinguishable from an outage otherwise. `batteries` is what was LOOKED at,
    # which is the number that shows the RLS context is being set — a zero there with
    # tenants above it is the silent failure of point 1.
    # `skipped_without_members` is the studios this pass did NOT open, and it is
    # logged for the reason `aerset_worker.tenants` gives: `member` carries no RLS
    # today, and the day it gains `FORCE` this number becomes the whole platform
    # while every other number here goes to zero. That shape is the only symptom
    # that failure has.
    log.info(
        "battery_health_checked",
        tenants=len(tenants),
        skipped_without_members=walk.skipped_without_members,
        batteries=looked_at,
        warnings=len(warnings),
        notifications=created,
    )


async def _write(session: AsyncSession, warnings: list[BatteryWarning]) -> int:
    """The rows for ONE studio, with `app.tenant_id` already set to it.

    Returns how many this call actually created — which is the only number worth
    logging: a run that changed nothing has to be visibly different from a run that
    warned about six packs. Nothing is mailed on a new row today; see the header.
    """
    created = 0
    for warning in warnings:
        title, body = compose(warning)
        # `RETURNING id` tells us whether this run created the row or hit the
        # conflict, which is the only number worth logging: a run that changed
        # nothing has to be visibly different from a run that warned about six
        # packs. Nothing is sent on a new row today; see the header.
        inserted = await session.execute(
            text(
                """
                    INSERT INTO notifications
                        (tenant_id, kind, severity, title, body, href, dedupe_key)
                    VALUES
                        (:tenant, :kind, :severity, :title, :body, :href, :key)
                    ON CONFLICT (tenant_id, dedupe_key) DO NOTHING
                    RETURNING id
                    """
            ),
            {
                "tenant": warning.tenant_id,
                "kind": KIND,
                "severity": SEVERITY[warning.reason],
                # `notifications.title` is `varchar(200)`; a pack's name is a
                # brand and a model somebody typed, so the slice is here rather
                # than left to PostgreSQL, where it is a
                # `StringDataRightTruncationError` and a 500 for the job.
                "title": title[:200],
                "body": body,
                "href": HREF,
                # Battery and reason, with NO date in it: once per pack per
                # problem. See point 2 of the header.
                "key": f"battery:{warning.equipment_id}:{warning.reason}",
            },
        )
        if inserted.first() is not None:
            created += 1
    return created


def _name_of(row) -> str:
    """What to call this pack in a warning.

    Brand and model when they are there, because that is what the operator reads on
    the inventory screen. When neither is filled in, the SERIAL — which is what is
    physically stuck on the pack — and never an invented model. `model` is `NOT
    NULL` in the schema, so the last fallback is for the empty string a form can
    store, not for a missing column.
    """
    parts = [p for p in (row["brand"], row["model"]) if p and str(p).strip()]
    if parts:
        return " ".join(parts)
    if row["serial"]:
        return battery_notice("battery.unnamed", DEFAULT_LOCALE, serial=row["serial"])
    return battery_notice("battery.unnamed", DEFAULT_LOCALE, serial=str(row["equipment_id"])[:8])
