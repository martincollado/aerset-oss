// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { arrowRotation, factorRanges, rangeText, spokenHour } from './weather-timeline.ts';

const h = (hour: string, factors: string[] = [], stop: string[] = []) => ({
  hour,
  factors,
  stop_factors: stop,
});

test('consecutive hours of one factor make one range; a gap starts another', () => {
  const out = factorRanges([
    h('11:00'),
    h('12:00', ['WIND']),
    h('13:00', ['WIND']),
    h('14:00'),
    h('15:00', ['WIND']),
  ]);
  assert.deepEqual(out, [
    {
      factor: 'WIND',
      stop: false,
      ranges: [
        ['12:00', '13:00'],
        ['15:00', '15:00'],
      ],
    },
  ]);
});

test('a factor that reached STOP anywhere comes first and says so', () => {
  const out = factorRanges([h('10:00', ['RAIN']), h('11:00', ['GUSTS', 'RAIN'], ['GUSTS'])]);
  assert.equal(out[0].factor, 'GUSTS');
  assert.equal(out[0].stop, true);
  assert.equal(out[1].factor, 'RAIN');
  assert.equal(out[1].stop, false);
});

test('nothing crossed means nothing to say, never «clear skies»', () => {
  assert.deepEqual(factorRanges([h('10:00'), h('11:00')]), []);
});

test('a range reads as speech', () => {
  const words = { at: 'a las', from: 'de', to: 'a' };
  assert.equal(rangeText(['17:00', '17:00'], words), 'a las 17:00');
  assert.equal(rangeText(['09:00', '11:00'], words), 'de 9:00 a 11:00');
  assert.equal(spokenHour('10:00'), '10:00');
});

test('the arrow points where the wind goes', () => {
  assert.equal(arrowRotation(0), 180);
  assert.equal(arrowRotation(270), 90);
  assert.equal(arrowRotation(null), null);
});
