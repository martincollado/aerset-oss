// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { DEFERRED_GATES, gateCloses, isDeferredGate } from './plan-gates.ts';

test('with the switch OFF no deferred gate closes: the closed beta', () => {
  for (const gate of DEFERRED_GATES) assert.equal(gateCloses(gate, false), false, gate);
});

test('with the switch ON every deferred gate closes where the plan table closes it', () => {
  for (const gate of DEFERRED_GATES) assert.equal(gateCloses(gate, true), true, gate);
});

test('the gates that were already enforced ignore the switch in both states', () => {
  for (const gate of ['extended_forecast', 'custom_permit_rules', 'job_postings', 'storyboards']) {
    assert.equal(isDeferredGate(gate), false, gate);
    assert.equal(gateCloses(gate, false), true, `${gate} must stay closed with the switch off`);
    assert.equal(gateCloses(gate, true), true, gate);
  }
});

test('the five September gates are the deferred ones and nothing else', () => {
  assert.deepEqual([...DEFERRED_GATES].sort(), [
    'advanced_weather',
    'cadastre_heights',
    'equipment_labels',
    'flight_3d',
    'gnss_terrain',
  ]);
});
