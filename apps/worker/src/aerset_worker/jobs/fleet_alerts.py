# SPDX-License-Identifier: AGPL-3.0-or-later
"""Three things about a FLEET that no single screen can see. Issue **#249**, phase 7.

Runs daily, per tenant, and writes an in-app notification so the warning is
waiting on the panel instead of depending on somebody opening Equipo and
comparing two rows by hand. **No migration**: the three findings are read out of
`flights` and `equipment` and written into `notifications`, which is what a
scheduled job of this repository already does.

## Why it is not three more `battery.*` keys inside `battery_health_sweep`

That job is about ONE pack's condition, measured on the flights that pack flew.
These three are about the fleet: two aircraft of the same model disagreeing
about their firmware, a pack that has done many charge cycles, and an aircraft
whose logbook stopped being fed by its own records. Folding them together would
put «una batería se está desequilibrando» and «dos aeronaves iguales llevan
firmware distinto» under one `kind`, which is a screen that cannot style them
apart and a `dedupe_key` family nobody can reason about.

## THE THRESHOLDS, and the one that is NOT ours

`CELL_DEVIATION_ALERT_V` and `HEALTH_ALERT_PCT` came off thirty-five real
records (`djilog`, wave 58a). **The cycle threshold could not**, and saying so is
half of what this module is for — see `BATTERY_CYCLES_ALERT`. The other two
conditions carry no measured threshold at all: a firmware split is a comparison
and not a number, and the import gap is a rhythm chosen against two failure
modes rather than derived from a distribution.

## FOUR THINGS THAT ARE EASY TO GET WRONG HERE

1. **RLS.** `flights` and `equipment` are FORCE ROW LEVEL SECURITY, so even the
   owner role this worker connects as sees ZERO rows unless the tenant context is
   set. A job that forgets it does not crash — it quietly reports nothing to warn
   about. Hence the explicit `set_config` per tenant and the counts logged per
   run. Same shape as `document_expiry` and `battery_health_sweep`.

2. **`tenant_id` is written out in every `WHERE` although the policy already
   forbids the crossing, and that is point 4 of `battery_health_sweep`'s header
   rather than a house habit.** The role this connects as is the table owner, and
   in local development that role is `SUPERUSER` with `BYPASSRLS`, for which
   `FORCE ROW LEVEL SECURITY` is not enforced at all — so a query relying on the
   `set_config` alone produces every studio's fleet on every studio's turn, with
   no error anywhere. The code filters; the RLS is the backstop and not the
   excuse.

3. **The rows are written INSIDE the tenant's turn.** `notifications` is `FORCE`
   with a tenant policy in both directions and no platform policy at all (0099),
   so an `INSERT` is only visible to the studio whose `app.tenant_id` is set right
   now. Collecting every studio's findings and writing them after the loop writes
   them all under the LAST tenant's context.

4. **Noise, and each condition dedupes differently because each one comes back
   differently.** See `_KEYS` below: a capacity does not recover, a firmware split
   is a specific pair of versions, and an import gap is measured from the last
   record that WAS imported.

## What it does NOT do

**No mail.** None of the three is a wall with a date on it — a firmware split is
a maintenance conversation, a cycle count is a purchase to plan, and an import
gap is a housekeeping task — so the honest place for all three is the panel.
`document_expiry` mails because a certificate expiring on the day of a booked
shoot is a legal wall; nothing here is. The English copy is in the catalogue
already for the day this also goes out as mail.

**It does not warn about retired kit.** `equipment.status = 'RETIRED'` is the
operator saying that unit is out of service, and telling them their retired
aircraft is on old firmware is how a warning system teaches people to close the
panel.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.djilog import BatteryHealth
from aerset_domain.enums import DRONE_CATEGORIES
from aerset_domain.language import DEFAULT_LOCALE
from aerset_domain.messages import fleet_alert_notice
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: Where the panel shows a piece of kit. The inventory and not a screen of its
#: own, exactly like `battery_health_sweep`: what these three are about is kit.
HREF = "/studio/equipo"

#: `notifications.kind`. A family of its own beside `BATTERY_HEALTH`: what it is
#: about is the FLEET and not one pack, and a screen has to be able to style them
#: apart.
KIND = "FLEET_ALERT"

#: The three reasons, part of every `dedupe_key`. Written out because the key is a
#: contract with rows already in the database: renaming one re-warns every studio
#: in the product once.
REASON_FIRMWARE = "firmware"
REASON_CYCLES = "cycles"
REASON_IMPORT_GAP = "import_gap"

#: `WARN` for the firmware split and `INFO` for the other two, and the difference
#: is what the operator has to do about it. Two aircraft of one model on different
#: firmware is a thing to settle before the next shoot — one of the two is flying
#: with something the other is not — while a cycle count and a stale logbook are
#: both housekeeping with weeks of slack. **Nothing here is `CRITICAL`**: none of
#: the three grounds an aircraft, and a red sign on everything makes the red sign
#: meaningless (the lesson `document_expiry`'s three stages already wrote down).
SEVERITY = {REASON_FIRMWARE: "WARN", REASON_CYCLES: "INFO", REASON_IMPORT_GAP: "INFO"}

#: Charge cycles above which a pack is warned about. **200, AND IT IS THE ONE
#: FIGURE OF THIS FEATURE THAT DOES NOT COME OFF OUR OWN FLEET.** Saying that is
#: the point of this comment, because the two thresholds next door
#: (`CELL_DEVIATION_ALERT_V`, `HEALTH_ALERT_PCT`) do, and a reader who assumes
#: this one is the same kind of number would trust it more than it deserves.
#:
#: **What was measured, and why it cannot produce a threshold.** The thirty-five
#: real records of wave 58a give `loop_times` of exactly `0 · 1 · 2 · 3 · 4 · 6 ·
#: 8` cycles across five packs and three and a half years (see the fixed-point
#: table in `djilog`). The whole population fits under NINE cycles, so «the worst
#: healthy value plus one interquartile range» — the arithmetic that produced
#: 0,090 V — would land at about ten, which would fire on every pack in the
#: product on its first month. Worse, on this fleet the cycles do not explain the
#: fade: the pack with fifteen records lost 15,2 points of capacity while going
#: from 0 to 8 cycles, i.e. the calendar and not the charging (0,35 points a
#: month, `HEALTH_ALERT_PCT`). **A distribution that never approaches the
#: condition cannot set its threshold**, and using it anyway would be inventing a
#: measurement.
#:
#: **The catalogue cannot answer it either, measured on 2026-09-09**:
#: `equipment_models` has no cycle-life column at all — its nineteen columns are
#: weights, speeds, temperatures, class marking, IP rating and flight time — and
#: the seven `BATTERY` rows cite spec pages that publish none. So «the service
#: life the manufacturer publishes for the catalogue's battery» is a fact this
#: product does not hold, and writing one from memory is exactly what the rule of
#: `source_url` forbids.
#:
#: **So it is a written, conservative floor and it is declared as such in the
#: warning itself** (`fleet_alert.cycles_body` says the threshold is not ours).
#: 200 is twenty-five times the worst count this fleet has produced, so it fires
#: on 0 of the 35 and cannot be reached by kit in normal service; what it catches
#: is a pack that has genuinely been round the block, which is invisible in a
#: logbook otherwise. **It is a floor for «this pack has done a lot», never a
#: service life**, and the warning carries the measured capacity beside it
#: precisely so the actionable half of the sentence is the half we measured.
#:
#: The day a catalogue row publishes a cycle life, that row's figure wins over
#: this constant and this comment is what says the constant was a placeholder.
BATTERY_CYCLES_ALERT = 200

#: The worst cycle count this product has ever read, quoted inside the warning so
#: the sentence can say what the threshold is NOT derived from. Same thirty-five
#: records as `BATTERY_CYCLES_ALERT`.
BATTERY_CYCLES_MEASURED_MAX = 8

#: Days since an aircraft's last IMPORTED record, above which its hand-typed hours
#: are worth a line. **Forty-five, and it is a rhythm and not a measurement** — the
#: honest label, same as the constant above.
#:
#: What it is chosen against, in both directions. Below it: `document_expiry`'s
#: widest stage is 30 days, which is this product's existing unit of «worth
#: saying», and a month between shoots is ordinary for a small studio — warning
#: there would fire on a normal calendar. Above it: what hangs off these hours is
#: `maintenance_logs`'s next-service date, computed from the minutes in the
#: logbook, so a drift that runs for a season moves a service date by a season.
#: Forty-five days is a month and a half: past any ordinary gap and well short of
#: a maintenance interval.
IMPORT_GAP_DAYS = 45

#: Hand-typed flights since the last imported record, below which nothing is said.
#: **Three and not one**, and this is the `battery_health_sweep` argument about
#: retired kit applied here: one typed flight is the NORMAL state — a test hop, a
#: flight whose record was lost, a CSV import — and a warning that fires on the
#: normal state is how a warning system teaches people to close the panel. Three
#: is a habit rather than an accident.
IMPORT_GAP_FLIGHTS = 3


@dataclass(frozen=True)
class FleetWarning:
    """One finding, with everything its sentence needs.

    A named type rather than a tuple for the reason `ExpiryNotice` and
    `BatteryWarning` give: here the FIGURES are the message, and a warning that
    says two aircraft disagree without saying which versions and measured when is
    a warning nobody can act on.
    """

    tenant_id: str
    reason: str
    #: What the `dedupe_key` is built from. It is NOT always an equipment id — see
    #: `_KEYS` and the firmware case, whose subject is a MODEL and not a unit.
    subject: str
    title: str
    body: str


def fmt_date(value: object) -> str:
    """Date in Spanish, and it never raises.

    Same rule and same shape as `document_expiry.fmt_date` and
    `battery_health_sweep.fmt_date` — deliberately not imported from either,
    because those modules are about certificates and about one pack, and a shared
    helper between three of them is the seam along which one changes for another's
    reason.
    """
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def spanish_number(value: object, decimals: int) -> str:
    """A figure the way a Spanish reader writes it, and it never raises.

    The comma, done here and not by `packages/numbers`: that one governs what a
    BROWSER draws, and a `notifications` row is text by the time anybody reads it.
    """
    if value is None:
        return "—"
    try:
        return f"{float(value):.{decimals}f}".replace(".", ",")
    except TypeError, ValueError:
        return "—"


def _folded(value: object) -> str:
    """Lower-cased and whitespace-collapsed, for grouping two rows of one model.

    NOT the accent-folding of `routes/flight_papers.py::_folded`, and the
    difference is deliberate: this groups a MODEL NAME typed twice into the same
    inventory by the same person, where the realistic variation is caps and double
    spaces. Folding accents here would merge two models whose names differ only by
    one — and unlike a person's name, a model name is a manufacturer's string.
    """
    return " ".join(str(value or "").split()).casefold()


def _name_of(row: Any) -> str:
    """What to call one unit in a warning.

    Brand and model when they are there, because that is what the operator reads
    on the inventory screen. When neither is filled in, the SERIAL — which is what
    is physically stuck on the airframe — and never an invented model.
    """
    parts = [p for p in (row["brand"], row["model"]) if p and str(p).strip()]
    if parts:
        return " ".join(str(p).strip() for p in parts)
    if row["serial"]:
        return fleet_alert_notice("fleet_alert.unnamed", DEFAULT_LOCALE, serial=row["serial"])
    return fleet_alert_notice(
        "fleet_alert.unnamed", DEFAULT_LOCALE, serial=str(row["equipment_id"])[:8]
    )


def _digest(*parts: str) -> str:
    """A short, stable id for a subject that has no id of its own.

    The firmware finding is about a MODEL and a specific pair of versions, and
    neither is a uuid; `notifications.dedupe_key` is `varchar(200)` and a model
    name alone can be 200 characters, so the composed subject is hashed. Sixteen
    hexadecimal characters is 64 bits, which for a per-tenant key is a collision
    nobody will see; what it costs is that the key is no longer readable, and the
    row's own title says which model it is about.
    """
    return hashlib.sha256(" ".join(parts).encode()).hexdigest()[:16]


#: How each condition dedupes, written out because it is the whole of point 4.
#:
#: · **`cycles`** is keyed by the pack and nothing else: cycles do not come back,
#:   so «se acerca» and «ya está» are the same fact seen twice — `battery_health`'s
#:   own argument for its capacity warning.
#: · **`firmware`** is keyed by the model AND the versions found. A split is not a
#:   permanent property of a model: it is THIS pair of versions. Once they are
#:   aligned the finding stops; if a later update splits them differently, that is
#:   a different fact and it is worth saying again. Keying on the model alone would
#:   warn once in the life of the studio and stay silent for ever after.
#: · **`import_gap`** is keyed by the aircraft AND the date of the last imported
#:   record. That is what makes it recoverable: importing something new moves the
#:   date, so a studio that catches up and drifts again is told again — while a
#:   studio that never imports keeps exactly one row instead of one a day.
_KEYS = {
    REASON_FIRMWARE: "fleet:firmware:{subject}",
    REASON_CYCLES: "fleet:cycles:{subject}",
    REASON_IMPORT_GAP: "fleet:import_gap:{subject}",
}


# ---------------------------------------------------------------------------
# 1 · Firmware: the last version each unit of one model reported about itself
# ---------------------------------------------------------------------------

#: One row per aircraft, with the most recent firmware ANY of its imported records
#: carried. `array_agg … FILTER … [1]` and not `DISTINCT ON`, which is point 3 of
#: `battery_health_sweep`'s header: it takes the most recent flight that REPORTED
#: a firmware rather than the most recent flight, so a hand-typed row after an
#: import does not erase what the record before knows perfectly well.
_FIRMWARE_PER_AIRCRAFT = """
SELECT e.id AS equipment_id, e.brand, e.model, e.serial,
       (array_agg(f.firmware ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.firmware IS NOT NULL AND btrim(f.firmware) <> ''))[1]  AS firmware,
       (array_agg(f.flown_on ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.firmware IS NOT NULL AND btrim(f.firmware) <> ''))[1]  AS reported_on
  FROM flights f
  JOIN equipment e
    ON e.id = f.equipment_id
   AND e.tenant_id = f.tenant_id
 WHERE f.tenant_id = :tenant
   AND e.status <> 'RETIRED'
   AND e.category = ANY(:drones)
 GROUP BY e.id, e.brand, e.model, e.serial
"""


def firmware_findings(tenant_id: str, rows: list[Any]) -> list[FleetWarning]:
    """Models whose units report different firmware. Pure, so it can be read.

    **The comparison is on the string the flight controller declared and nothing
    is normalised into it**: `1.00.0400` and `01.00.0400` would be reported as a
    split, and that is the honest answer — we do not know the manufacturer's
    version grammar and inventing one is how a real split gets folded away.

    A model with one unit cannot split, and a unit with no imported record has no
    version to compare, so both drop out before anything is compared.
    """
    by_model: dict[str, list[Any]] = {}
    for row in rows:
        if not row["firmware"]:
            continue
        by_model.setdefault(f"{_folded(row['brand'])}|{_folded(row['model'])}", []).append(row)

    findings: list[FleetWarning] = []
    for units in by_model.values():
        versions = {str(u["firmware"]).strip() for u in units}
        if len(units) < 2 or len(versions) < 2:
            continue
        # Ordered by NAME and not by version: what the operator has to find is the
        # aircraft, and two units of one model are told apart by their serial.
        ordered = sorted(units, key=lambda u: (_name_of(u), str(u["equipment_id"])))
        model = _name_of(ordered[0])
        described = " · ".join(
            f"{_name_of(u)} ({u['serial'] or '—'}): {str(u['firmware']).strip()}"
            f", {fmt_date(u['reported_on'])}"
            for u in ordered
        )
        findings.append(
            FleetWarning(
                tenant_id=tenant_id,
                reason=REASON_FIRMWARE,
                subject=_digest(
                    f"{_folded(ordered[0]['brand'])}|{_folded(ordered[0]['model'])}",
                    *sorted(versions),
                ),
                title=fleet_alert_notice("fleet_alert.firmware_title", DEFAULT_LOCALE, model=model),
                body=fleet_alert_notice(
                    "fleet_alert.firmware_body", DEFAULT_LOCALE, units=described
                ),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# 2 · Cycles: the most recent record that carried a count
# ---------------------------------------------------------------------------

#: The same `array_agg … FILTER … [1]` shape and for the same reason: one of the
#: owner's thirty-five records carries no `SmartBatteryStatic` at all, so «the last
#: row» would report a pack as having no cycles when the flight before knows them.
_CYCLES_PER_BATTERY = """
SELECT f.battery_id AS equipment_id, e.brand, e.model, e.serial,
       (array_agg(f.battery_cycles ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_cycles IS NOT NULL))[1]                       AS cycles,
       (array_agg(f.flown_on ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_cycles IS NOT NULL))[1]                       AS counted_on,
       (array_agg(f.battery_full_capacity_mah
                  ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_full_capacity_mah IS NOT NULL))[1]            AS full_mah,
       (array_agg(f.battery_designed_capacity_mah
                  ORDER BY f.flown_on DESC, f.created_at DESC)
        FILTER (WHERE f.battery_designed_capacity_mah IS NOT NULL))[1]        AS designed_mah
  FROM flights f
  JOIN equipment e
    ON e.id = f.battery_id
   AND e.tenant_id = f.tenant_id
 WHERE f.tenant_id = :tenant
   AND f.battery_id IS NOT NULL
   AND e.status <> 'RETIRED'
 GROUP BY f.battery_id, e.brand, e.model, e.serial
"""


def cycle_findings(tenant_id: str, rows: list[Any]) -> list[FleetWarning]:
    """Packs past `BATTERY_CYCLES_ALERT`, with the capacity we DID measure beside it.

    The health half is what makes this warning actionable — the threshold is
    borrowed, the percentage is ours — so when the record does not carry both
    capacities the sentence says so rather than leaving a gap that reads as a zero.
    """
    findings: list[FleetWarning] = []
    for row in rows:
        cycles = row["cycles"]
        if cycles is None or int(cycles) < BATTERY_CYCLES_ALERT:
            continue
        health = BatteryHealth(
            full_capacity_mah=row["full_mah"], designed_capacity_mah=row["designed_mah"]
        ).health_pct
        said = (
            fleet_alert_notice(
                "fleet_alert.cycles_health_known",
                DEFAULT_LOCALE,
                health=spanish_number(health, 1),
            )
            if health is not None
            else fleet_alert_notice("fleet_alert.cycles_health_unknown", DEFAULT_LOCALE)
        )
        findings.append(
            FleetWarning(
                tenant_id=tenant_id,
                reason=REASON_CYCLES,
                subject=str(row["equipment_id"]),
                title=fleet_alert_notice(
                    "fleet_alert.cycles_title", DEFAULT_LOCALE, name=_name_of(row)
                ),
                body=fleet_alert_notice(
                    "fleet_alert.cycles_body",
                    DEFAULT_LOCALE,
                    date=fmt_date(row["counted_on"]),
                    cycles=int(cycles),
                    threshold=BATTERY_CYCLES_ALERT,
                    measured_max=BATTERY_CYCLES_MEASURED_MAX,
                    health=said,
                ),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# 3 · The logbook that stopped being fed by its own records
# ---------------------------------------------------------------------------

#: Per aircraft: the last day an IMPORTED record was flown, and how many flights
#: were typed by hand after it. `log_source IS NULL` is what «typed» means — the
#: whole block of import columns is NULL on a hand-written row, which
#: `models.Flight` writes down as its normal state.
#:
#: `current_date - max(...)` is computed in SQL so the age is the database's clock
#: and not the worker's: two processes with two clocks disagreeing about «45 days»
#: is a warning that appears and disappears.
_IMPORT_GAP_PER_AIRCRAFT = """
SELECT e.id AS equipment_id, e.brand, e.model, e.serial,
       max(f.flown_on) FILTER (WHERE f.log_source IS NOT NULL)                AS last_import,
       count(*) FILTER (
           WHERE f.log_source IS NULL
             AND (f.flown_on > (SELECT max(g.flown_on)
                                  FROM flights g
                                 WHERE g.tenant_id = f.tenant_id
                                   AND g.equipment_id = f.equipment_id
                                   AND g.log_source IS NOT NULL)
                  OR NOT EXISTS (SELECT 1
                                   FROM flights g
                                  WHERE g.tenant_id = f.tenant_id
                                    AND g.equipment_id = f.equipment_id
                                    AND g.log_source IS NOT NULL))
       )                                                                      AS typed_since,
       current_date - max(f.flown_on) FILTER (WHERE f.log_source IS NOT NULL) AS days_since
  FROM flights f
  JOIN equipment e
    ON e.id = f.equipment_id
   AND e.tenant_id = f.tenant_id
 WHERE f.tenant_id = :tenant
   AND e.status <> 'RETIRED'
   AND e.category = ANY(:drones)
 GROUP BY e.id, e.brand, e.model, e.serial
"""


def import_gap_findings(tenant_id: str, rows: list[Any]) -> list[FleetWarning]:
    """Aircraft whose recent hours are all typed, past both thresholds.

    **Both conditions, never one.** The count on its own fires on a studio that
    types everything on purpose and has done so for a week; the age on its own
    fires on an aircraft that has not flown at all, which is not a gap, it is a
    quiet month.

    An aircraft with typed flights and NO imported record ever is a real case and
    gets its own sentence: there is no «last import» date to name, and printing «—»
    where a date goes reads as a bug.
    """
    findings: list[FleetWarning] = []
    for row in rows:
        typed = int(row["typed_since"] or 0)
        if typed < IMPORT_GAP_FLIGHTS:
            continue
        last = row["last_import"]
        days = row["days_since"]
        if last is not None and (days is None or int(days) < IMPORT_GAP_DAYS):
            continue
        body = (
            fleet_alert_notice(
                "fleet_alert.import_gap_body",
                DEFAULT_LOCALE,
                typed=typed,
                last=fmt_date(last),
                days=int(days),
            )
            if last is not None
            else fleet_alert_notice("fleet_alert.import_gap_never", DEFAULT_LOCALE, typed=typed)
        )
        findings.append(
            FleetWarning(
                tenant_id=tenant_id,
                reason=REASON_IMPORT_GAP,
                # The date of the last import is IN the key: see `_KEYS`.
                subject=f"{row['equipment_id']}:{last.isoformat() if last else 'never'}",
                title=fleet_alert_notice(
                    "fleet_alert.import_gap_title", DEFAULT_LOCALE, name=_name_of(row)
                ),
                body=body,
            )
        )
    return findings


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------


@dataclass
class _Counts:
    tenants: int = 0
    #: Studios this pass did NOT open because nobody is inside them. Reported and
    #: not merely skipped: `member` carries no row-level security today, so the day
    #: it gains `FORCE` this number becomes the whole platform while `tenants` goes
    #: to zero — and that shape is the only symptom that failure has. See
    #: `aerset_worker.tenants`.
    skipped_without_members: int = 0
    aircraft: int = 0
    batteries: int = 0
    findings: dict[str, int] = field(default_factory=dict)
    created: int = 0


async def check_fleet_alerts(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    """One pass over every studio's fleet. Returns the counts for `job_runs.detail`.

    Returning a `dict` and not `None` is deliberate: `recorded()` writes it into
    the run's `detail`, and a zero that can be told apart from «nothing was looked
    at» is the only thing that makes an empty run readable. See the `dict`/`jsonb`
    trap in the header of `aerset_worker.recording`.
    """
    counts = _Counts()
    drones = [c.value for c in DRONE_CATEGORIES]

    async with session_factory() as session:
        # Only the studios somebody is INSIDE. A studio with no member has no
        # reader for anything this job writes, and the measurement that made this a
        # `WHERE` —7.658 of 8.535 local studios— is in `aerset_worker.tenants`
        # together with the reason it is correct rather than an optimisation.
        walk = await studios_to_walk(session)
        tenants = walk.studios
        counts.tenants = len(tenants)
        counts.skipped_without_members = walk.skipped_without_members

        for tenant_id in tenants:
            # Without this every query below returns nothing and the job would
            # report "all clear" for every studio on the platform. See point 1.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )

            firmware_rows = (
                (
                    await session.execute(
                        text(_FIRMWARE_PER_AIRCRAFT), {"tenant": tenant_id, "drones": drones}
                    )
                )
                .mappings()
                .all()
            )
            cycle_rows = (
                (await session.execute(text(_CYCLES_PER_BATTERY), {"tenant": tenant_id}))
                .mappings()
                .all()
            )
            gap_rows = (
                (
                    await session.execute(
                        text(_IMPORT_GAP_PER_AIRCRAFT), {"tenant": tenant_id, "drones": drones}
                    )
                )
                .mappings()
                .all()
            )
            counts.aircraft += len(firmware_rows)
            counts.batteries += len(cycle_rows)

            found = [
                *firmware_findings(tenant_id, list(firmware_rows)),
                *cycle_findings(tenant_id, list(cycle_rows)),
                *import_gap_findings(tenant_id, list(gap_rows)),
            ]
            for warning in found:
                counts.findings[warning.reason] = counts.findings.get(warning.reason, 0) + 1

            # **Written INSIDE the tenant's turn.** See point 3 of the header.
            counts.created += await _write(session, found)

        await session.commit()

    detail = {
        "tenants": counts.tenants,
        "skipped_without_members": counts.skipped_without_members,
        "aircraft": counts.aircraft,
        "batteries": counts.batteries,
        "findings": counts.findings,
        "notifications": counts.created,
    }
    # Logged per run so an empty result is visible: silence from a warning job is
    # indistinguishable from an outage otherwise. `aircraft` is what was LOOKED at,
    # which is the number that shows the RLS context is being set — a zero there
    # with tenants above it is the silent failure of point 1.
    log.info("fleet_alerts_checked", **detail)
    return detail


async def _write(session: AsyncSession, warnings: list[FleetWarning]) -> int:
    """The rows for ONE studio, with `app.tenant_id` already set to it.

    Returns how many this call actually created, which is the only number worth
    logging: a run that changed nothing has to be visibly different from a run that
    found six things.
    """
    created = 0
    for warning in warnings:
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
                # `notifications.title` is `varchar(200)` and a model name is
                # whatever somebody typed, so the slice is here rather than left to
                # PostgreSQL, where it is a `StringDataRightTruncationError` and a
                # 500 for the job.
                "title": warning.title[:200],
                "body": warning.body,
                "href": HREF,
                "key": _KEYS[warning.reason].format(subject=warning.subject)[:200],
            },
        )
        if inserted.first() is not None:
            created += 1
    return created
