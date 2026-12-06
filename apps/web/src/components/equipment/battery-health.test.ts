// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The battery reader, against the shape the API really sends (issue #245).
 *
 * ## Why this file exists, and it is not «coverage»
 *
 * `battery-health.ts` was written a day before `routes/battery_health.py` landed,
 * against the issue checklist rather than against the route, and it guessed
 * wrong: a `summary` object that never arrives and millivolt field names where the
 * API sends volts. **Nothing went red.** A normaliser returns its own interfaces,
 * so `astro check` agreed with whoever wrote it last; the API was content because a
 * normaliser is not a contract; and the only observable effect was that
 * `hasHealth()` answered `false` for every payload, so `/studio/equipo` printed
 * «todavía no consta nada de esta batería» over every pack in every studio, in
 * production, until somebody read the two files side by side.
 *
 * Two guards close that, and neither is enough alone:
 *
 * - `packages/shared-domain/tests/test_wire_field_names.py` crosses the NAMES —
 *   `battery_health.py::BatteryHealthOut` against `lib/api.ts::BatteryHealthReading`
 *   — so a rename on either end goes red.
 * - **This file crosses the BEHAVIOUR**: given a payload of that shape, does the
 *   reader actually produce figures? A name guard alone would have stayed green
 *   through the whole incident, because the broken reader did not mention the
 *   API's names at all — it mentioned its own.
 *
 * ## The fixture is the subject and not a convenience
 *
 * It reads `src/fixtures/battery-health-sample.json`, which is what `?fixture=1`
 * paints in development. That file used to be written to match THIS reader rather
 * than the route, which is precisely why the bug was invisible on a laptop: the
 * fixture and the reader agreed with each other and both disagreed with the
 * server. Pinning the fixture here is what stops that pair drifting off together
 * again.
 *
 * It imports nothing, like `packages/numbers`, which is what lets `node --test`
 * run it with no bundler.
 */

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { hasHealth, readBatteryHealth, spreadColumns } from './battery-health.ts';

const here = dirname(fileURLToPath(import.meta.url));
const sample = JSON.parse(
  readFileSync(resolve(here, '../../fixtures/battery-health-sample.json'), 'utf-8'),
);

test('the development fixture is the shape the ROUTE serves, not the reader s', () => {
  // The four names the broken version read, none of which the API ever sent. They
  // are asserted ABSENT so that «fixing» the fixture back towards the reader goes
  // red instead of quietly restoring the incident.
  assert.equal(sample.summary, undefined, 'the payload is flat: there is no `summary`');
  assert.equal(sample.as_of, undefined, 'the route stamps no date');
  assert.equal(sample.cell_spread_mv, undefined, 'the wire is in VOLTS');
  assert.equal(sample.series[0].cell_spread_mv, undefined, 'the wire is in VOLTS');

  // And the names it does send, spelled once here so a rename has to be deliberate.
  for (const key of [
    'health_pct',
    'cycles',
    'full_capacity_mah',
    'designed_capacity_mah',
    'cell_deviation_last_v',
    'cell_deviation_trend_v',
    'cell_deviation_threshold_v',
    'cell_deviation_alert',
    'total_minutes',
    'flights',
  ]) {
    assert.ok(key in sample, `the fixture lost \`${key}\``);
  }
});

test('a real payload HAS health, which is the whole of the incident', () => {
  const health = readBatteryHealth(sample);
  assert.notEqual(health, null);
  // The assertion that was false for a whole wave. Everything below is detail;
  // this line is the bug.
  assert.equal(hasHealth(health), true);
});

test('volts on the wire become whole millivolts on the screen', () => {
  const health = readBatteryHealth(sample);
  assert.notEqual(health, null);
  if (health === null) return;

  // 0,099 V is 99 mV and never 98.99999999999999, which is what the raw
  // multiplication yields through binary floats.
  assert.equal(health.summary.cellSpreadMv, Math.round(sample.cell_deviation_last_v * 1000));
  assert.equal(health.summary.cellSpreadMv, 99);
  assert.ok(Number.isInteger(health.summary.cellSpreadMv));

  // The threshold travels too, so no screen carries a fourth copy of it.
  assert.equal(health.summary.cellSpreadThresholdMv, 90);
  assert.equal(health.summary.overThreshold, true);

  // And the trend is the DIFFERENCE the API publishes, not a slope invented here.
  assert.equal(health.summary.cellSpreadTrendMv, Math.round(sample.cell_deviation_trend_v * 1000));
});

test('the figures come off the FLAT payload', () => {
  const health = readBatteryHealth(sample);
  assert.notEqual(health, null);
  if (health === null) return;

  assert.equal(health.summary.healthPct, sample.health_pct);
  assert.equal(health.summary.cycles, sample.cycles);
  assert.equal(health.summary.fullCapacityMah, sample.full_capacity_mah);
  assert.equal(health.summary.designCapacityMah, sample.designed_capacity_mah);
  assert.equal(health.summary.flights, sample.flights);
  // `total_minutes` on the wire, `durationMin` on the screen: the screen prints
  // `X h YY min`, and the two names are apart on purpose.
  assert.equal(health.summary.durationMin, sample.total_minutes);
  assert.equal(health.summary.maxTemperatureC, sample.max_temperature_c);
  assert.equal(health.summary.serial, sample.serial);
  // Not on this wire at all, so it is `null` and never `Date.now()`: a date printed
  // there would be «when this page rendered» sold as «when this was computed».
  assert.equal(health.asOf, null);
});

test('a record with no SmartBatteryStatic keeps its spread and loses its cycles', () => {
  // Measured: 1 of the owner's 35 real records carries no static battery record.
  // The halves go missing INDEPENDENTLY, which is why they are five columns and
  // not one nullable object.
  const health = readBatteryHealth(sample);
  assert.notEqual(health, null);
  if (health === null) return;

  const gap = health.series.find((point) => point.cycles === null);
  assert.ok(gap, 'the fixture no longer carries the 1-in-35 record');
  assert.equal(gap.healthPct, null, 'no denominator means `null`, NEVER 0 %');
  assert.notEqual(gap.cellSpreadMv, null, 'the spread is measured by the FRAMES and survives');
});

test('the series is in flight order and its holes stay holes', () => {
  const health = readBatteryHealth(sample);
  assert.notEqual(health, null);
  if (health === null) return;

  const dates = health.series.map((point) => point.flownOn);
  assert.deepEqual(dates, [...dates].sort(), 'a trend drawn out of order says the opposite');

  const columns = spreadColumns(health.series);
  assert.equal(columns.y.length, health.series.length);
  // A missing spread is not a spread of zero: zero is a brand-new pack and a hole
  // is a record that did not carry the column. Drawn as zero it reads as a fault.
  assert.ok(columns.y.every((value) => value === null || Number.isInteger(value)));
});

test('nothing readable is `null`, and an all-holes payload has no health', () => {
  assert.equal(readBatteryHealth(null), null);
  assert.equal(readBatteryHealth('nope'), null);
  assert.equal(hasHealth(null), false);

  // A block of six dashes says less than no block at all: it reads as a broken
  // feature rather than as a thin record.
  const empty = readBatteryHealth({ equipment_id: 'x', series: [] });
  assert.notEqual(empty, null);
  assert.equal(hasHealth(empty), false);
});

test('THE REGRESSION: the shape the reader used to expect now has no health', () => {
  // The old payload, exactly as the old fixture wrote it. If this ever answers
  // `true` again, somebody has taught the reader to read both shapes — which is
  // how the two ends stop being crossable at all.
  const old = {
    equipment_id: 'x',
    as_of: '2026-09-09T06:12:41Z',
    summary: { health_pct: 90.4, cycles: 238, cell_spread_mv: 109, flights: 142 },
    series: [{ flight_id: 'f', flown_on: '2025-09-20', cell_spread_mv: 30 }],
  };
  assert.equal(hasHealth(readBatteryHealth(old)), false);
});
