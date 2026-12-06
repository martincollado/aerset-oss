// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THE RECORDS SAY ABOUT ONE BATTERY, read field by field (issue #245).
 *
 * `GET /v1/equipment/{id}/battery-health` is written by another hand in this same
 * wave (agent 58a, `apps/api/src/aerset_api/routes/battery_health.py`), so this
 * is a NORMALISER and not a mirror of a Pydantic model — the same decision, for
 * the same two reasons, as `components/panel/flight-stats.ts` beside it and as
 * `lib/replay/context.ts` before both.
 *
 * ## What this is NOT allowed to say, and it is the whole design
 *
 * A battery's health is arithmetic over what somebody's flight logs happened to
 * record. It is **not** a manufacturer's verdict, not a test bench and not a
 * reason to fly or not to fly. So every sentence this block prints is framed
 * «según los registros importados…» and the threshold notice says what was
 * measured and who decides — never «esta batería está bien» and never «no la
 * uses». `test_no_promises.py` holds that line for the flight; the same criterion
 * applies one aisle over, to a cell.
 *
 * The **THRESHOLD IS THE API's** (58a) and is read out of the payload rather than
 * written here. A number copied into a screen is a second opinion that drifts
 * from the one that raises the notice, and this repository has paid for that twice
 * (`test_plan_limits_web.py`, `test_document_kinds.py` are both about exactly
 * that). With no threshold in the payload there is no notice: a screen that
 * invents the line at which a battery becomes worrying is a screen making an
 * airworthiness call.
 *
 * ## WHAT THIS FILE GOT WRONG FOR A WHOLE WAVE, because it is the lesson
 *
 * Its previous header said, honestly, «measured on 2026-09-09: `battery_health.py`
 * was not in the tree, the names below are the issue checklist's». The route landed
 * the same day with a DIFFERENT shape — flat instead of a `summary` object, VOLTS
 * instead of millivolts, `max_cell_deviation_v` instead of `cell_spread_mv`, and no
 * `as_of` at all — and nothing anywhere went red. `astro check` was happy because
 * the reader returns its own interfaces; the API was happy because a normaliser is
 * not a contract. So `summaryOf` read a `summary` that never arrives, every figure
 * came back `null`, `hasHealth` therefore answered `false`, and **`/studio/equipo`
 * printed «todavía no consta nada de esta batería» over every pack in the
 * inventory, always**. It was invisible in development for one extra reason worth
 * writing down: `src/fixtures/battery-health-sample.json` had been written to match
 * THIS file rather than the route, so `?fixture=1` painted a block that production
 * could never paint.
 *
 * That is the `/modelos` incident with a normaliser in the middle instead of a
 * hand-written type, and the fix is the same one: the wire is declared ONCE, in
 * `lib/api.ts` (`BatteryHealthReading`, `BatteryFlightPoint`), and
 * `packages/shared-domain/tests/test_wire_field_names.py` crosses those names
 * against the Pydantic models field by field. This file reads that declared shape
 * and converts units; it no longer guesses names.
 *
 * ## Volts on the wire, MILLIVOLTS on the screen, converted HERE and once
 *
 * `flights.battery_max_cell_deviation_v` is `numeric(4,3)`, so the API's natural
 * unit is the volt and the column's resolution is exactly one millivolt. A cell
 * spread is read in millivolts by everyone who reads one, so the conversion
 * happens at this boundary — one multiplication, in the only module that spells a
 * wire name — rather than in the component, the chart and the copy separately.
 */

// ---------------------------------------------------------------------------
// 1 · The shapes
// ---------------------------------------------------------------------------

/** One flight's worth of what the record said about this battery. */
export interface BatterySample {
  /** So a point can send the reader to the flight it came from. `null` = the
   *  aggregate carries no flight, which happens for a record whose proposal was
   *  never confirmed into a `flights` row. */
  flightId: string | null;
  flownOn: string | null;
  /** Millivolts between the highest and the lowest cell. THE datum of this
   *  block: capacity fades slowly and evenly, a cell going out of line does not. */
  cellSpreadMv: number | null;
  healthPct: number | null;
  cycles: number | null;
  fullCapacityMah: number | null;
  maxTemperatureC: number | null;
}

/** The block's headline figures. */
export interface BatterySummary {
  /** Full charge against design charge, as the record's own percentage when it
   *  carries one. */
  healthPct: number | null;
  cycles: number | null;
  fullCapacityMah: number | null;
  designCapacityMah: number | null;
  /** The most recent reading. */
  cellSpreadMv: number | null;
  /**
   * How that spread MOVED, in millivolts, from the first flight that measured it
   * to the last. It is a DIFFERENCE and not a fitted slope — `battery_health.py`
   * publishes three numbers rather than a word precisely so that deciding how much
   * of a rise is a rise is not something a route does about somebody's kit.
   *
   * Positive is getting worse. `null` when fewer than two flights measured it: one
   * measurement is a reading, and `0` would be drawn as «estable».
   */
  cellSpreadTrendMv: number | null;
  /** The line 58a raises the notice at. `null` = no notice. See the header. */
  cellSpreadThresholdMv: number | null;
  /** Whether the API says the latest reading is past that line. */
  overThreshold: boolean;
  flights: number | null;
  durationMin: number | null;
  maxTemperatureC: number | null;
  /**
   * The serial, as the INVENTORY has it typed — which is what `battery_health.py`
   * publishes and is not the same claim the field name suggests. The record's own
   * `battery_sn` is not on this endpoint at all, so the «two serials disagree»
   * case cannot be detected from here and the screen's comparison can never fire.
   * Said out loud rather than faked: the endpoint that DOES carry both is
   * `GET /v1/equipment/batteries`, which groups by the serial the record wrote.
   */
  serial: string | null;
}

export interface BatteryHealth {
  equipmentId: string | null;
  summary: BatterySummary;
  series: BatterySample[];
  asOf: string | null;
}

// ---------------------------------------------------------------------------
// 2 · Reading, field by field
// ---------------------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null;
}

function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function either(raw: unknown, snake: string, camel: string): unknown {
  if (!isRecord(raw)) return undefined;
  return raw[snake] ?? raw[camel];
}

/** Volts on the wire to millivolts on the screen. `null` stays `null` — a missing
 *  spread is not a spread of zero, which is the distinction `seriesOf` exists for. */
function millivolts(value: unknown): number | null {
  const volts = figure(value);
  // `Math.round` and not a raw multiplication: 0.049 * 1000 is 48.99999999999999
  // through binary floats, which travels as that and is drawn as that. The stored
  // column is `numeric(4,3)`, so the millivolt is a whole number by construction.
  return volts === null ? null : Math.round(volts * 1000);
}

/**
 * The headline figures, read off the FLAT payload `battery_health.py` publishes.
 *
 * There is no `summary` object on this wire and there never was; reading one is
 * exactly the bug this file's header records. `either` is kept on every field for
 * the reason `flight-stats.ts` keeps it — a camelCase client is a shape this
 * repository has served before — and not as a second guess at the name.
 */
function summaryOf(raw: unknown): BatterySummary {
  return {
    healthPct: figure(either(raw, 'health_pct', 'healthPct')),
    cycles: figure(either(raw, 'cycles', 'cycles')),
    fullCapacityMah: figure(either(raw, 'full_capacity_mah', 'fullCapacityMah')),
    designCapacityMah: figure(either(raw, 'designed_capacity_mah', 'designedCapacityMah')),
    cellSpreadMv: millivolts(either(raw, 'cell_deviation_last_v', 'cellDeviationLastV')),
    cellSpreadTrendMv: millivolts(either(raw, 'cell_deviation_trend_v', 'cellDeviationTrendV')),
    cellSpreadThresholdMv: millivolts(
      either(raw, 'cell_deviation_threshold_v', 'cellDeviationThresholdV'),
    ),
    overThreshold: either(raw, 'cell_deviation_alert', 'cellDeviationAlert') === true,
    flights: figure(either(raw, 'flights', 'flights')),
    durationMin: figure(either(raw, 'total_minutes', 'totalMinutes')),
    maxTemperatureC: figure(either(raw, 'max_temperature_c', 'maxTemperatureC')),
    serial: text(either(raw, 'serial', 'serial')),
  };
}

/**
 * The series, in flight order and with the points that carry no spread DROPPED.
 *
 * A point with no spread is not a spread of zero — a zero millivolt spread is a
 * brand-new pack and a hole is a record that did not carry the column. Keeping it
 * would draw a dive to the floor, which on this chart reads as a fault.
 */
function seriesOf(raw: unknown): BatterySample[] {
  const out: BatterySample[] = [];
  for (const entry of list(raw)) {
    if (!isRecord(entry)) continue;
    out.push({
      flightId: text(either(entry, 'flight_id', 'flightId')),
      flownOn: text(either(entry, 'flown_on', 'flownOn')),
      cellSpreadMv: millivolts(either(entry, 'max_cell_deviation_v', 'maxCellDeviationV')),
      healthPct: figure(either(entry, 'health_pct', 'healthPct')),
      cycles: figure(either(entry, 'cycles', 'cycles')),
      fullCapacityMah: figure(either(entry, 'full_capacity_mah', 'fullCapacityMah')),
      maxTemperatureC: figure(either(entry, 'max_temperature_c', 'maxTemperatureC')),
    });
  }
  // By date, because the API's order is its own business and a trend drawn out of
  // order is a trend that says the opposite. Rows with no date keep their
  // relative position at the end rather than being thrown away: they are real
  // readings and the chart simply cannot place them in time.
  return out.sort((a, b) => {
    if (a.flownOn === null) return 1;
    if (b.flownOn === null) return -1;
    return a.flownOn < b.flownOn ? -1 : a.flownOn > b.flownOn ? 1 : 0;
  });
}

/** The whole payload, or `null` when there is nothing readable — «no consta», and
 *  the block is not painted rather than painted empty. */
export function readBatteryHealth(raw: unknown): BatteryHealth | null {
  if (!isRecord(raw)) return null;
  return {
    equipmentId: text(either(raw, 'equipment_id', 'equipmentId')),
    // The payload itself, because it IS the summary: flat, one object, no nesting.
    summary: summaryOf(raw),
    series: seriesOf(raw.series),
    // Not on this wire, and it is not a hole to be filled with `Date.now()`: the
    // route stamps nothing, so a date printed here would be «when this page was
    // rendered» sold as «when this was computed».
    asOf: null,
  };
}

/**
 * Is there anything worth painting?
 *
 * One figure is enough — a battery whose records carried cycles and nothing else
 * still has something true to say. What is refused is a payload that is nothing
 * but holes: a block of six dashes says less than no block at all, and it would
 * read as a feature that is broken rather than as a record that is thin.
 */
export function hasHealth(health: BatteryHealth | null): boolean {
  if (health === null) return false;
  const { summary } = health;
  return (
    summary.healthPct !== null ||
    summary.cycles !== null ||
    summary.cellSpreadMv !== null ||
    summary.fullCapacityMah !== null ||
    health.series.some((sample) => sample.cellSpreadMv !== null)
  );
}

/** The spread points, ready for the chart: `[x, y]` columns with the holes kept
 *  as `null` so uPlot draws a GAP and never a line across one. */
export function spreadColumns(series: readonly BatterySample[]): {
  x: number[];
  y: (number | null)[];
  dates: (string | null)[];
} {
  return {
    x: series.map((_, index) => index),
    y: series.map((sample) => sample.cellSpreadMv),
    dates: series.map((sample) => sample.flownOn),
  };
}
