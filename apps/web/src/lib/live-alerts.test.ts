// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { LiveAlert } from './live.ts';
import {
  byQueueOrder,
  connectionLost,
  DEFAULT_POLICY,
  emptyFacts,
  mergeAlerts,
  reconcile,
  splitSentence,
  toneOf,
} from './live-alerts.ts';

function alert(key: string, over: Partial<LiveAlert> = {}): LiveAlert {
  const type = (over.type ?? key.split('.')[0]) as LiveAlert['type'];
  const priority = DEFAULT_POLICY.find((p) => p.type === type)?.priority ?? 6;
  return {
    key,
    type,
    priority,
    severity: 'caution',
    source: 'aerset',
    message: key,
    reason: `live.${key}`,
    facts: emptyFacts(),
    ...over,
  };
}

const S = 1000;

test('a key is announced the first time it appears, and not again inside its cooldown', () => {
  const traffic = alert('traffic.approaching');
  const first = reconcile([traffic], {}, DEFAULT_POLICY, 0);
  assert.deepEqual(
    first.announce.map((a) => a.key),
    ['traffic.approaching'],
  );
  const second = reconcile([traffic], first.memories, DEFAULT_POLICY, 30 * S);
  assert.equal(second.announce.length, 0);
  // Traffic repeats after 60 s while still present.
  const third = reconcile([traffic], second.memories, DEFAULT_POLICY, 61 * S);
  assert.equal(third.announce.length, 1);
});

test('a rise in severity is announced at once, inside the cooldown', () => {
  const far = alert('traffic.approaching', { severity: 'caution' });
  const near = alert('traffic.approaching', { severity: 'warning' });
  const first = reconcile([far], {}, DEFAULT_POLICY, 0);
  const rose = reconcile([near], first.memories, DEFAULT_POLICY, 5 * S);
  assert.equal(rose.announce.length, 1);
  // …and a fall is not.
  const fell = reconcile([far], rose.memories, DEFAULT_POLICY, 10 * S);
  assert.equal(fell.announce.length, 0);
});

test('«once per session» (NOTAM, light) is said once, even if it flickers', () => {
  const notam = alert('notam.active:e2841', { type: 'notam' });
  let r = reconcile([notam], {}, DEFAULT_POLICY, 0);
  assert.equal(r.announce.length, 1);
  r = reconcile([], r.memories, DEFAULT_POLICY, 60 * S);
  r = reconcile([notam], r.memories, DEFAULT_POLICY, 3600 * S);
  assert.equal(r.announce.length, 0);
});

test('a key that comes back after its cooldown is new; before it, it is the same', () => {
  const wind = alert('wind.next_hour', { type: 'wind' });
  let r = reconcile([wind], {}, DEFAULT_POLICY, 0);
  r = reconcile([], r.memories, DEFAULT_POLICY, 60 * S);
  const soon = reconcile([wind], r.memories, DEFAULT_POLICY, 120 * S);
  assert.equal(soon.announce.length, 0, 'flicker inside 15 min must not chatter');
  const late = reconcile([wind], r.memories, DEFAULT_POLICY, (60 + 15 * 60) * S);
  assert.equal(late.announce.length, 1);
});

test('before the session nothing is said, and the first tick of the session says what is there', () => {
  const kp = alert('kp.storm:G2', { type: 'kp' });
  const before = reconcile([kp], {}, DEFAULT_POLICY, 0, false);
  assert.equal(before.announce.length, 0);
  assert.equal(before.queue.length, 1, 'it is still on screen');
  const started = reconcile([kp], before.memories, DEFAULT_POLICY, 10 * S, true);
  assert.equal(started.announce.length, 1);
});

test('the queue is the owner order: traffic, wind, NOTAM, light, Kp, data', () => {
  const list = [
    alert('data.stale:weather', { severity: 'advisory' }),
    alert('light.sunset.30', { type: 'light' }),
    alert('kp.storm:G1', { type: 'kp' }),
    alert('traffic.approaching'),
    alert('notam.soon:x', { type: 'notam' }),
    alert('wind.now', { type: 'wind', severity: 'warning' }),
  ];
  const r = reconcile(list, {}, DEFAULT_POLICY, 0);
  assert.deepEqual(
    r.queue.map((e) => e.alert.type),
    ['traffic', 'wind', 'notam', 'light', 'kp', 'data'],
  );
  // Same type: the worse severity first.
  assert.ok(byQueueOrder(alert('wind.now', { severity: 'warning' }), alert('wind.next_hour')) < 0);
});

test('lists merged by key keep the worse severity', () => {
  const merged = mergeAlerts(
    [alert('data.unavailable:traffic')],
    [alert('data.unavailable:traffic', { severity: 'warning' }), alert('traffic.approaching')],
  );
  assert.equal(merged.length, 2);
  assert.equal(merged[0].key, 'traffic.approaching');
  assert.equal(merged[1].severity, 'warning');
});

test('the tone: data is ink, wind already over the limit is destructive, the rest warn', () => {
  assert.equal(toneOf(alert('data.connection_lost')), 'ink');
  assert.equal(toneOf(alert('wind.now', { type: 'wind', severity: 'warning' })), 'destructive');
  assert.equal(toneOf(alert('wind.next_hour', { type: 'wind' })), 'warn');
  assert.equal(toneOf(alert('traffic.approaching', { severity: 'warning' })), 'warn');
  // «ok» / green is not a tone that exists here.
  assert.ok(!['ok', 'success'].includes(toneOf(alert('light.sunset.10', { type: 'light' }))));
});

test('the sentence splits after its first sentence and never inside a number', () => {
  assert.deepEqual(
    splitSentence(
      'Tráfico visible a 3 km al norte, 1.500 pies, acercándose. No todo el tráfico emite su posición.',
    ),
    {
      title: 'Tráfico visible a 3 km al norte, 1.500 pies, acercándose.',
      body: 'No todo el tráfico emite su posición.',
    },
  );
  assert.deepEqual(splitSentence('Faltan 10 min para la puesta de sol (20:16).'), {
    title: 'Faltan 10 min para la puesta de sol (20:16).',
    body: '',
  });
  assert.equal(splitSentence('Kp 6,5. Comprueba los satélites.').title, 'Kp 6,5.');
});

test('the connection alert comes from the served sentence, or not at all', () => {
  const served = alert('data.connection_lost');
  assert.equal(connectionLost([served])?.key, 'data.connection_lost');
  assert.equal(connectionLost(null), null);
});
