// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  ageShort,
  clockOf,
  countdown,
  countdownText,
  elapsed,
  liveFrequency,
  serverOffset,
  sessionClock,
  sizeShort,
  windFigure,
  windScale,
} from './live-format.ts';

const units = { seconds: 's', minutes: 'min', hours: 'h' };

test('ages are short and grow in units', () => {
  assert.equal(ageShort(4, units), '4 s');
  assert.equal(ageShort(180, units), '3 min');
  assert.equal(ageShort(3 * 3600, units), '3 h');
  assert.equal(ageShort(null, units), null);
});

test('a countdown is hours and zero-padded minutes, and nothing once past', () => {
  const c = countdown(2 * 3600 + 60 + 30);
  assert.deepEqual(c, { h: 2, m: 1 });
  assert.equal(countdownText(c as { h: number; m: number }, units), '2 h 01 min');
  assert.equal(countdownText({ h: 0, m: 45 }, units), '45 min');
  assert.equal(countdown(-5), null);
});

test('the clock is the shoot’s, not the machine’s', () => {
  assert.equal(clockOf('2026-10-01T15:48:00Z'), '17:48');
  assert.equal(clockOf('nonsense'), '—');
});

test('elapsed session time', () => {
  const start = '2026-10-01T15:00:00Z';
  assert.equal(elapsed(start, Date.parse('2026-10-01T15:12:40Z')), '00:12:40');
});

test('the session clock counts on the SERVER’s time, and keeps it offline (#369)', () => {
  const start = '2026-10-01T15:00:00Z';
  // The device runs 90 s fast: the reply stamped 15:12:40 arrived at 15:14:10 local.
  const offset = serverOffset('2026-10-01T15:12:40Z', Date.parse('2026-10-01T15:14:10Z'), 0);
  assert.equal(offset, -90_000);
  assert.equal(sessionClock(start, Date.parse('2026-10-01T15:14:10Z'), offset), '00:12:40');
  // No reply since: the device's clock moves, the offset stays.
  assert.equal(sessionClock(start, Date.parse('2026-10-01T16:14:10Z'), offset), '01:12:40');
  // An unreadable stamp, or one a day away, keeps the previous offset.
  assert.equal(serverOffset('nonsense', 0, offset), offset);
  assert.equal(serverOffset('2026-10-03T15:00:00Z', Date.parse(start), offset), offset);
  // A start in the future (a skewed device with no reply yet) never goes negative.
  assert.equal(sessionClock(start, Date.parse('2026-10-01T14:59:00Z'), 0), '00:00:00');
});

test('wind with the reader’s mark, frequencies always with a dot', () => {
  assert.equal(windFigure(7.5, 'es'), '7,5');
  assert.equal(windFigure(7.5, 'en'), '7.5');
  assert.equal(windFigure(null, 'es'), '—');
  // The exception: copied onto the radio, so as the AIP prints it.
  assert.equal(liveFrequency('118.705'), '118.705');
  assert.equal(liveFrequency('118.1'), '118.100');
  assert.equal(liveFrequency('121'), '121.000');
  assert.equal(liveFrequency('8.33 kHz'), '8.33 kHz');
});

test('the wind bar keeps the limit off the edge and a value over it on the track', () => {
  const s = windScale(7.5, 10);
  assert.ok(s.limitAt !== null && s.limitAt < 1);
  const over = windScale(14, 10);
  assert.ok(Math.abs((over.valueAt ?? 0) - 1 / 1.2) < 1e-9);
});

test('package sizes', () => {
  assert.equal(sizeShort(2 * 1024 * 1024, 'es'), '2,0 MB');
  assert.equal(sizeShort(3000, 'es'), '3 KB');
});
