// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  compassIndex,
  DEFAULT_PARTS,
  dayBar,
  frameLightLine,
  lightSays,
  MAX_DENSE_ROWS,
  middle,
  minutesOf,
  partsFor,
  project,
  type SaysSample,
  tableRows,
  towards,
} from './light.ts';

test('an angle names the nearest of eight points, clockwise from north', () => {
  assert.equal(compassIndex(0), 0);
  assert.equal(compassIndex(359), 0);
  assert.equal(compassIndex(22), 0);
  assert.equal(compassIndex(23), 1);
  assert.equal(compassIndex(90), 2);
  assert.equal(compassIndex(180), 4);
  assert.equal(compassIndex(240), 5);
  assert.equal(compassIndex(-90), 6);
  assert.equal(compassIndex(720 + 315), 7);
});

test('the plan view puts north up and the zenith in the centre', () => {
  const centre = 100;
  const radius = 90;
  // At the horizon, due east: on the circle, to the right.
  const east = project({ elevation_deg: 0.001, azimuth_deg: 90 }, centre, radius);
  assert.ok(east);
  assert.ok(Math.abs(east.x - 190) < 0.01 && Math.abs(east.y - 100) < 0.01);
  // 45° high due south: half way down.
  const south = project({ elevation_deg: 45, azimuth_deg: 180 }, centre, radius);
  assert.ok(south);
  assert.ok(Math.abs(south.x - 100) < 1e-9 && Math.abs(south.y - 145) < 1e-9);
  // Overhead: the centre.
  assert.deepEqual(project({ elevation_deg: 90, azimuth_deg: 10 }, centre, radius), {
    x: 100,
    y: 100,
  });
  // Below the horizon nothing is drawn — not a point on the rim.
  assert.equal(project({ elevation_deg: 0, azimuth_deg: 90 }, centre, radius), null);
  assert.equal(project({ elevation_deg: -3, azimuth_deg: 90 }, centre, radius), null);
});

test('the shadow arrow points where it is told, from the centre', () => {
  const north = towards(0, 50, 100);
  assert.ok(Math.abs(north.x - 100) < 1e-9 && Math.abs(north.y - 50) < 1e-9);
  const west = towards(270, 50, 100);
  assert.ok(Math.abs(west.x - 50) < 1e-9 && Math.abs(west.y - 100) < 1e-9);
});

const sample = (time: string, elevation_deg = 10) => ({ time, elevation_deg, azimuth_deg: 180 });

test('a short slot is printed whole, a long one keeps its ends and the hours', () => {
  const short = ['19:30', '19:45', '20:00', '20:15', '20:30'].map((t) => sample(t));
  assert.deepEqual(tableRows(short, true), short);

  const long: ReturnType<typeof sample>[] = [];
  for (let h = 8; h <= 18; h++)
    for (const m of ['00', '15', '30', '45'])
      long.push(sample(`${String(h).padStart(2, '0')}:${m}`));
  long.unshift(sample('07:45'));
  assert.ok(long.length > MAX_DENSE_ROWS);
  const rows = tableRows(long, true).map((s) => s.time);
  assert.equal(rows[0], '07:45');
  assert.equal(rows.at(-1), '18:45');
  assert.ok(rows.includes('12:00') && !rows.includes('12:15'));
});

test('with no slot, only the lit hours on the hour', () => {
  const day = [sample('06:00', -5), sample('07:00', 2), sample('07:15', 4), sample('08:00', 9)];
  assert.deepEqual(
    tableRows(day, false).map((s) => s.time),
    ['07:00', '08:00'],
  );
});

test('the middle of a list, and nothing for an empty one', () => {
  assert.equal(middle([1, 2, 3]), 2);
  assert.equal(middle([1, 2, 3, 4]), 2);
  assert.equal(middle([]), null);
});

test('a frame is shown the hours its own time of day is about', () => {
  assert.deepEqual(partsFor('hora_dorada'), ['bothGolden']);
  assert.deepEqual(partsFor('atardecer'), ['eveningGolden', 'sunset', 'eveningBlue']);
  assert.deepEqual(partsFor('amanecer'), ['morningBlue', 'sunrise', 'morningGolden']);
  assert.deepEqual(partsFor('noche'), ['civilDusk']);
  // A slug the table does not know, or none: what is true of any day.
  assert.deepEqual(partsFor('mediodia'), DEFAULT_PARTS);
  assert.deepEqual(partsFor(null), DEFAULT_PARTS);
});

const SANTANDER_DAY = {
  sunrise: '08:03',
  sunset: '20:11',
  civil_dusk: '20:40',
  golden_hours: [
    { start: '07:46', end: '08:41', part: 'morning' as const },
    { start: '19:33', end: '20:28', part: 'evening' as const },
  ],
  blue_hours: [
    { start: '07:35', end: '07:46', part: 'morning' as const },
    { start: '20:28', end: '20:40', part: 'evening' as const },
  ],
};
const WORDS = {
  label: 'Luz ese día',
  golden: 'dorada',
  blue: 'azul',
  sunrise: 'amanece',
  sunset: 'puesta',
  civilDusk: 'fin del crepúsculo civil',
  and: 'y',
};

test('the line under a frame names the hours its time of day is about', () => {
  assert.equal(
    frameLightLine('atardecer', SANTANDER_DAY, WORDS),
    'Luz ese día · dorada 19:33–20:28 · puesta 20:11 · azul 20:28–20:40',
  );
  assert.equal(
    frameLightLine('hora_dorada', SANTANDER_DAY, WORDS),
    'Luz ese día · dorada 07:46–08:41 y 19:33–20:28',
  );
  assert.equal(
    frameLightLine('amanecer', SANTANDER_DAY, WORDS),
    'Luz ese día · azul 07:35–07:46 · amanece 08:03 · dorada 07:46–08:41',
  );
  assert.equal(
    frameLightLine(null, SANTANDER_DAY, WORDS),
    'Luz ese día · amanece 08:03 · puesta 20:11',
  );
});

test('a day with none of those hours writes nothing, not a bare label', () => {
  const empty = { sunrise: null, sunset: null, civil_dusk: null, golden_hours: [], blue_hours: [] };
  assert.equal(frameLightLine('hora_dorada', empty, WORDS), null);
  assert.equal(frameLightLine('noche', empty, WORDS), null);
  // Only the evening half known: the morning is left out, never invented.
  const evening = { ...empty, golden_hours: [SANTANDER_DAY.golden_hours[1]] };
  assert.equal(frameLightLine('amanecer', evening, WORDS), null);
  assert.equal(frameLightLine('atardecer', evening, WORDS), 'Luz ese día · dorada 19:33–20:28');
});

/* ── The day at a glance (#338) ─────────────────────────────────────────── */

// Santander, 2026-10-03, as `/v1/geo/light` serves it (hours rounded).
const DAY = {
  sunrise: '08:14',
  sunset: '19:48',
  civil_dawn: '07:47',
  civil_dusk: '20:15',
  solar_noon: '14:01',
  noon_elevation_deg: 42.6,
  golden_hours: [
    { start: '08:02', end: '08:58', part: 'morning' as const },
    { start: '19:04', end: '20:00', part: 'evening' as const },
  ],
  blue_hours: [
    { start: '07:47', end: '08:02', part: 'morning' as const },
    { start: '20:00', end: '20:15', part: 'evening' as const },
  ],
};

const at = (time: string, elevation_deg: number, shadow_ratio: number | null): SaysSample => ({
  time,
  elevation_deg,
  shadow_ratio,
});

test('the bar runs from an hour before the first light to an hour after the last, on whole hours', () => {
  const bar = dayBar({ ...DAY, window: { start: '17:30', end: '19:30' } });
  assert.ok(bar);
  assert.equal(bar.from, 6 * 60);
  assert.equal(bar.to, 22 * 60);
  // The night is painted first, under everything.
  assert.equal(bar.segments[0].kind, 'night');
  assert.equal(bar.segments[0].left, 0);
  assert.equal(bar.segments[0].width, 100);
  const kinds = bar.segments.map((s) => s.kind);
  assert.deepEqual(kinds, ['night', 'day', 'golden', 'golden', 'blue', 'blue']);
  // The slot sits where its hours are.
  assert.ok(bar.slot);
  assert.ok(Math.abs(bar.slot.left - ((17.5 - 6) / 16) * 100) < 1e-9);
  assert.ok(Math.abs(bar.slot.width - (2 / 16) * 100) < 1e-9);
  // Ticks every two hours inside the bar.
  assert.deepEqual(
    bar.ticks.map((t) => t.label),
    ['06:00', '08:00', '10:00', '12:00', '14:00', '16:00', '18:00', '20:00', '22:00'],
  );
});

test('a slot outside the light widens the bar; one crossing midnight stops at midnight', () => {
  const late = dayBar({ ...DAY, window: { start: '22:30', end: '01:00' } });
  assert.ok(late);
  assert.equal(late.to, 24 * 60);
  assert.ok(late.slot);
  assert.ok(Math.abs(late.slot.left + late.slot.width - 100) < 1e-9);
  const early = dayBar({ ...DAY, window: { start: '05:10', end: '06:00' } });
  assert.ok(early);
  assert.equal(early.from, 4 * 60);
});

test('no sunrise or sunset is no bar, never an empty night', () => {
  assert.equal(dayBar({ ...DAY, sunrise: null, window: null }), null);
  assert.equal(minutesOf('19:48'), 19 * 60 + 48);
});

test('the sun sentence reads the slot’s first and last served samples', () => {
  const says = (samples: SaysSample[]) =>
    lightSays({
      ...DAY,
      samples: [],
      window: { start: samples[0].time, end: samples.at(-1)?.time ?? '', samples },
    }).sun;
  assert.deepEqual(says([at('17:30', 35.2, 1.4), at('19:00', 12.1, 4.7)]), {
    kind: 'descends',
    from: 35.2,
    to: 12.1,
  });
  assert.deepEqual(says([at('09:00', 8, 7), at('10:00', 17, 3.3)]).kind, 'rises');
  assert.deepEqual(says([at('13:30', 42.4, 1.1), at('14:30', 42.1, 1.1)]), {
    kind: 'steady',
    at: 42.25,
  });
  assert.deepEqual(says([at('19:00', 6, 9.5), at('20:30', -3, null)]), {
    kind: 'sets',
    from: 6,
    at: '19:48',
  });
  assert.deepEqual(says([at('07:00', -5, null), at('09:00', 9, 6.3)]), {
    kind: 'comesUp',
    at: '08:14',
    to: 9,
  });
  assert.deepEqual(says([at('22:00', -20, null), at('23:00', -25, null)]), { kind: 'below' });
});

test('the shadows are the served ratios of the LIT samples of the slot', () => {
  const slot = [at('17:30', 35.2, 1.43), at('18:00', 30, 1.73), at('19:00', 12.1, 4.66)];
  const says = lightSays({
    ...DAY,
    samples: [],
    window: { start: '17:30', end: '19:00', samples: slot },
  });
  assert.deepEqual(says.shadows, { kind: 'range', min: 1.43, max: 4.66 });
  const dark = lightSays({
    ...DAY,
    samples: [],
    window: { start: '21:00', end: '22:00', samples: [at('21:00', -10, null)] },
  });
  assert.deepEqual(dark.shadows, { kind: 'none' });
});

test('the golden hour is the one of the slot’s half of the day', () => {
  const evening = lightSays({
    ...DAY,
    samples: [],
    window: { start: '17:30', end: '19:30', samples: [at('17:30', 30, 1.7)] },
  });
  assert.deepEqual(evening.golden, { kind: 'evening', start: '19:04', end: '20:00' });
  const morning = lightSays({
    ...DAY,
    samples: [],
    window: { start: '08:30', end: '10:00', samples: [at('08:30', 3, 19)] },
  });
  assert.deepEqual(morning.golden, { kind: 'morning', start: '08:02', end: '08:58' });
  assert.deepEqual(lightSays({ ...DAY, golden_hours: [], samples: [], window: null }).golden, {
    kind: 'none',
  });
});

test('without a slot: the sun at solar noon, the shadow of the sample nearest to it', () => {
  const says = lightSays({
    ...DAY,
    samples: [at('13:45', 42.3, 1.09), at('14:00', 42.6, 1.08), at('20:30', -2, null)],
    window: null,
  });
  assert.deepEqual(says.sun, { kind: 'noon', at: '14:01', elevation: 42.6 });
  assert.deepEqual(says.shadows, { kind: 'noon', ratio: 1.08 });
  assert.equal(says.golden.kind, 'evening');
});
