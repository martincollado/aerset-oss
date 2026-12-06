// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CONNECTIVITY_NEEDS, knownNeeds, knownObserved } from './mobile-coverage.ts';

test('the needs keep the vocabulary order, drop repeats and drop strangers', () => {
  assert.deepEqual(knownNeeds(['telemetry', 'satellite', 'network_rtk', 'telemetry']), [
    'network_rtk',
    'telemetry',
  ]);
  assert.deepEqual(knownNeeds([]), []);
  assert.deepEqual(knownNeeds([...CONNECTIVITY_NEEDS].reverse()), [...CONNECTIVITY_NEEDS]);
});

test('an observation is one of three or nothing', () => {
  assert.equal(knownObserved('intermittent'), 'intermittent');
  assert.equal(knownObserved(''), null);
  assert.equal(knownObserved(null), null);
  assert.equal(knownObserved('maybe'), null);
});
