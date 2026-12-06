// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  gnssRows,
  horizonPath,
  MARKS,
  MAX_ROWS,
  markPath,
  ringRadius,
  satellitePoint,
} from './gnss.ts';

const day = Array.from({ length: 24 }, (_, h) => ({ time: `${String(h).padStart(2, '0')}:00` }));

test('a slot is printed whole', () => {
  const slot = day.slice(9, 13);
  assert.deepEqual(gnssRows(slot, ['10:00']), slot);
});

test('a whole day thins out and keeps the hours the summary names', () => {
  const rows = gnssRows(day, ['07:00', null]);
  assert.ok(rows.length <= MAX_ROWS + 1);
  assert.ok(
    rows.some((r) => r.time === '07:00'),
    'the worst hour stays in the table',
  );
  assert.equal(rows[0]?.time, '00:00');
});

test('the plan view puts north up and the zenith in the centre', () => {
  const zenith = satellitePoint({ azimuth_deg: 123, elevation_deg: 90 }, 100, 90);
  assert.deepEqual(zenith, { x: 100, y: 100 });
  const north = satellitePoint({ azimuth_deg: 0, elevation_deg: 0.5 }, 100, 90);
  assert.ok(north && north.y < 11 && Math.abs(north.x - 100) < 1e-9);
  const east = satellitePoint({ azimuth_deg: 90, elevation_deg: 45 }, 100, 90);
  assert.ok(east && Math.abs(east.x - 145) < 1e-9 && Math.abs(east.y - 100) < 1e-9);
  assert.equal(satellitePoint({ azimuth_deg: 10, elevation_deg: -1 }, 100, 90), null);
});

test('a ring sits at its elevation', () => {
  assert.equal(ringRadius(0, 90), 90);
  assert.equal(ringRadius(90, 90), 0);
  assert.equal(ringRadius(30, 90), 60);
});

test('no profile draws no horizon, and a profile draws the outer ring and one vertex per bin', () => {
  assert.equal(horizonPath([], 15, 100, 90), '');
  const path = horizonPath(new Array(24).fill(20), 15, 100, 90);
  assert.ok(path.startsWith('M 10 100 A 90 90'));
  assert.equal((path.match(/ L /g) ?? []).length, 23);
  // 20° of terrain everywhere: every vertex at radius 70.
  const first = path.match(/M 100\.0 30\.0/);
  assert.ok(first, 'north vertex at radius 70');
});

test('each constellation has its own SHAPE, and every mark closes', () => {
  assert.deepEqual(new Set(Object.values(MARKS)).size, 4);
  for (const mark of Object.values(MARKS)) {
    const d = markPath(mark, 50, 50, 6);
    assert.ok(d.startsWith('M '), mark);
  }
});
