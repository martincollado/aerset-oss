// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE GUARD THE FLEET PANEL DID NOT HAVE, and the reason it was dead (wave 77).
 *
 * `flight-stats.ts` was written on 2026-09-09, the day BEFORE
 * `routes/flight_stats.py` existed, against the issue's checklist instead of
 * against a route. Ten of the names it guessed were wrong, and **nothing anywhere
 * went red**: a normaliser returns its OWN interfaces, so `astro check` agreed with
 * whoever wrote it last; the API agreed because a normaliser is not a contract; and
 * the fixture beside it had been written to the READER, so `?fixture=1` painted a
 * perfect panel that production could never paint. Five blocks of `/studio` were
 * empty and six figures were dashes, in production, from wave 58 until wave 77.
 *
 * It is `battery-health.ts`'s incident (wave 76d) by the same hand, in the same
 * wave, on the bigger screen. The lesson the two share is the one this file is:
 *
 * **A name guard would have stayed green throughout.** `test_wire_field_names.py`
 * crosses a Pydantic model's field names against a TypeScript interface's, and the
 * broken reader did not name the API's fields — it named its own (`durationMin`,
 * `distanceM`, `locations`). So the cross that catches this family is over
 * BEHAVIOUR: run the reader on the shape the route really sends and assert the
 * numbers come out.
 *
 * Two properties make it work, and neither is optional:
 *
 * 1. **The fixture is the ROUTE's shape, not the reader's.** That is what
 *    `apps/api/tests/test_panel_fixtures.py` holds in place — it crosses these keys
 *    against the Pydantic models FastAPI serialises, so the fixture cannot drift
 *    back to being a second wrong side that agrees with the first.
 * 2. **The negative half.** Several tests assert that the OLD spelling reads as
 *    NOTHING. Without them somebody teaching the reader to accept both would make
 *    both sides right and leave nothing able to cross them — which is exactly how
 *    the panel came to have two mutually agreeing wrong halves.
 *
 * It runs under `node --test` and **imports nothing but the module under test**
 * (the rule of `packages/numbers`): no Astro, no bundler, no DOM.
 */

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  activityStep,
  activitySteps,
  asHours,
  hasFlights,
  readFlightStats,
} from './flight-stats.ts';

const here = dirname(fileURLToPath(import.meta.url));

/** What `?fixture=1` paints, and what the API's own test crosses against the
 *  Pydantic models. One document, two readers, and that is the point. */
const FIXTURE = JSON.parse(
  readFileSync(resolve(here, '../../fixtures/flight-stats-sample.json'), 'utf-8'),
);

const read = () => {
  const stats = readFlightStats(FIXTURE);
  assert.ok(stats !== null, 'the fixture has to be readable at all');
  return stats;
};

// ---------------------------------------------------------------------------
// The six figures that were dashes
// ---------------------------------------------------------------------------

test('the totals come out, including the three that were blank', () => {
  const { totals } = read();
  assert.equal(totals.flights, 1000);
  // `minutes`, `imported` and `travelled_m` on the wire. Read as `duration_min`,
  // `logged_flights` and `distance_m` until wave 77, i.e. not read at all.
  assert.equal(totals.durationMin, 15105);
  assert.equal(totals.loggedFlights, 742);
  assert.equal(totals.distanceM, 3218400);
  assert.equal(totals.photos, 4211);
  assert.equal(totals.videoSeconds, 39600);
});

test('the average distance is the one from HOME, which is the only one the route means', () => {
  // `averages.distance_from_home_m`. There is no average of the travelled length on
  // the wire on purpose — that sum covers a subset — so a reader asking for
  // `distance_m` got nothing, which is what it should get.
  assert.equal(read().averages.distanceM, 3218);
  assert.equal(read().averages.durationMin, 15.1);
});

test('the maxima survive, because those three were the names that happened to match', () => {
  const { maxima } = read();
  assert.equal(maxima.altitudeM, 118);
  assert.equal(maxima.speedKmh, 71.2);
  assert.equal(maxima.distanceFromHomeM, 1842);
});

// ---------------------------------------------------------------------------
// The five blocks that were EMPTY
// ---------------------------------------------------------------------------

test('the monthly activity is not empty, and `2026-03-01` becomes `2026-03`', () => {
  const { byMonth } = read().activity;
  assert.equal(byMonth.length, 13);
  // The route's `month` is a `date`, so it arrives as `YYYY-MM-01`. The reader
  // demanded `^\d{4}-\d{2}$` and dropped all thirteen — the whole block, silently.
  assert.equal(byMonth[0].month, '2025-09');
  assert.equal(byMonth[0].flights, 42);
  assert.equal(byMonth[0].durationMin, 637);
});

test('a month is TRUNCATED and never parsed into a Date', () => {
  // `new Date('2026-03-01')` read back in a western zone is February, and a
  // calendar the API already resolved must not be re-resolved by the runtime's
  // clock. Cutting a prefix cannot move a month; constructing a date can.
  const stats = readFlightStats({
    ...FIXTURE,
    activity: { by_day: [], by_month: [{ month: '2026-01-01', flights: 3, minutes: 30 }] },
  });
  assert.equal(stats?.activity.byMonth[0].month, '2026-01');
});

test('the battery chart has the pack NOBODY registered in it', () => {
  const { byBattery } = read();
  assert.equal(byBattery.length, 5);
  const unregistered = byBattery.find((row) => row.equipmentId === null);
  assert.ok(unregistered, 'the unregistered pack is the row this list exists for');
  // The route sends `name: null` for it and identifies it by `battery_sn`. The
  // reader had no `battery_sn` in its fallback chain, so the row had no name and
  // was DROPPED — and since that is the common case (measured over the owner's 35
  // records: zero registered until somebody types them in), the chart was empty.
  assert.equal(unregistered.name, '4TAA2CE001R9ZZ');
  assert.equal(unregistered.serial, '4TAA2CE001R9ZZ');
  assert.equal(unregistered.durationMin, 1180);
});

test('the duration bands come out as the FOUR the route has, with inclusive minutes', () => {
  const bands = read().byDuration;
  assert.deepEqual(
    bands.map((band) => band.band),
    ['UNDER_5', 'FROM_5_TO_10', 'FROM_10_TO_20', 'OVER_20'],
  );
  // Inclusive, so a label built out of them is true: 4 minutes is in the first band
  // and 20 is in the last. The wire carries a WORD and the reader demanded
  // `from_min`, so every bar was dropped.
  assert.deepEqual(bands[0], { band: 'UNDER_5', fromMin: 1, toMin: 4, flights: 121 });
  assert.equal(bands[3].fromMin, 20);
  assert.equal(bands[3].toMin, null);
});

test('a band the route does not name is dropped rather than drawn without bounds', () => {
  const stats = readFlightStats({ ...FIXTURE, by_duration: [{ band: 'OVER_9000', flights: 4 }] });
  assert.deepEqual(stats?.byDuration, []);
});

test('the locations map reads `home_cells`', () => {
  const cells = read().locations;
  assert.equal(cells.length, 90);
  assert.equal(cells[0].flights, 17);
  // And the old word reads as nothing, so nobody can teach the reader both.
  const { home_cells: _dropped, ...withoutCells } = FIXTURE;
  assert.deepEqual(readFlightStats({ ...withoutCells, locations: _dropped })?.locations, []);
});

test('the two top threes are TOP-LEVEL on the wire, and «farthest» is its spelling', () => {
  const { top } = read();
  assert.equal(top.longest.length, 3);
  assert.equal(top.furthest.length, 3);
  assert.equal(top.longest[0].durationMin, 41);
  // `name` is never empty on the wire: the display name, or the ISO date.
  assert.equal(top.longest[0].name, 'Faro de Cabo Mayor');
  // The furthest point from take-off arrives as `distance_from_home_m`.
  assert.equal(top.furthest[0].maxDistanceM, 1842);
  // The replay link is offered only where there is telemetry, which is why the
  // route gained `has_telemetry` in wave 77 (contract 1.13.0). Before it, this was
  // `false` for all six and the link was never offered.
  assert.equal(top.longest[0].hasTelemetry, true);
});

test('a flight with no telemetry does not get offered a replay', () => {
  const stats = readFlightStats({
    ...FIXTURE,
    top_longest: [{ id: 'x', name: 'y', flown_on: '2026-01-01', duration_min: 3 }],
  });
  assert.equal(stats?.top.longest[0].hasTelemetry, false);
});

// ---------------------------------------------------------------------------
// The lists whose names were right all along, so the fix cannot have moved them
// ---------------------------------------------------------------------------

test('the aircraft keep their names and gain their minutes', () => {
  const rows = read().byAircraft;
  assert.equal(rows[0].name, 'DJI Mini 3 Pro');
  assert.equal(rows[0].flights, 512);
  // `minutes` and not `duration_min`: the readout under every bar of four charts.
  assert.equal(rows[0].durationMin, 7553);
});

test('the twenty-four hours are filled, and an empty list stays empty', () => {
  const hours = read().byHour;
  assert.equal(hours.length, 24);
  assert.equal(hours[7].flights, 18);
  // An hour nobody flew in IS zero — the set is closed and we own both ends — but a
  // payload that carries no hours at all is a hole and must not become a flat day.
  assert.deepEqual(readFlightStats({ ...FIXTURE, by_hour: [] })?.byHour, []);
});

test('the pilots read the 365-day window, which is the one the panel shows', () => {
  const pilots = read().byPilot;
  assert.equal(pilots[0].name, 'Lucía Ortega');
  assert.equal(pilots[0].flights, 812);
  assert.equal(pilots[0].durationMin, 12235);
});

// ---------------------------------------------------------------------------
// What degrading has to look like
// ---------------------------------------------------------------------------

test('an unreadable body is `null` and never a panel of zeros', () => {
  // `null` is «hoy no puedo decir cuántos son» and the section prints its
  // unavailable state. Zeros would read as «no has volado nunca», which is a claim
  // about the studio instead of a report about us.
  assert.equal(readFlightStats(null), null);
  assert.equal(readFlightStats('nope'), null);
  assert.equal(readFlightStats([]), null);
});

test('a body whose lists all failed is still a studio WITH flights', () => {
  // The question is asked over the count the API sent and not over the length of a
  // list: answering «no has volado» here would blame the studio for our own bug —
  // which is precisely what the broken reader did for five blocks.
  assert.equal(hasFlights(readFlightStats({ totals: { flights: 40 } })), true);
  assert.equal(hasFlights(readFlightStats({ totals: { flights: 0 } })), false);
  assert.equal(hasFlights(null), false);
});

test('a figure that is not a finite number is nothing, not zero', () => {
  const stats = readFlightStats({
    totals: { flights: 5, minutes: null, photos: 'many', video_seconds: Number.NaN },
  });
  assert.equal(stats?.totals.durationMin, null);
  assert.equal(stats?.totals.photos, null);
  assert.equal(stats?.totals.videoSeconds, null);
});

test('a camelCase client is read too, and it could not have saved any of the ten', () => {
  // Kept because a client that camelises is a shape this reader survives — and
  // useless against the incident, because a wrong WORD has no right spelling.
  assert.equal(
    readFlightStats({ totals: { flights: 2 }, asOf: '2026-09-12T00:00:00Z' })?.asOf,
    '2026-09-12T00:00:00Z',
  );
});

// ---------------------------------------------------------------------------
// The arithmetic the screen asks of the numbers
// ---------------------------------------------------------------------------

test('the activity scale is this studio’s own year and the busiest day is always darkest', () => {
  const steps = activitySteps(read().activity.byDay);
  assert.ok(
    steps.every((step, i) => i === 0 || step >= steps[i - 1]),
    'monotonic',
  );
  const busiest = Math.max(...read().activity.byDay.map((day) => day.flights));
  assert.equal(activityStep(busiest, steps), 4);
  assert.equal(activityStep(0, steps), 0);
});

test('a year with one flight a day collapses to two tones, which is all it can say', () => {
  const steps = activitySteps([
    { date: '2026-01-01', flights: 1, durationMin: 6 },
    { date: '2026-01-02', flights: 1, durationMin: 6 },
  ]);
  assert.deepEqual(steps, [1, 1, 1, 1]);
  assert.equal(activityStep(1, steps), 1);
});

test('an empty year paints every day as nothing', () => {
  assert.deepEqual(activitySteps([]), [0, 0, 0, 0]);
});

test('minutes become hours in the catalogue’s own words, and a hole stays a hole', () => {
  assert.equal(asHours(754, 'h', 'min'), '12 h 34 min');
  assert.equal(asHours(0, 'h', 'min'), '0 h 00 min');
  assert.equal(asHours(null, 'h', 'min'), null);
  assert.equal(asHours(-1, 'h', 'min'), null);
});
