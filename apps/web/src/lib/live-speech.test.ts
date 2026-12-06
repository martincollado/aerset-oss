// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { ChecklistState, LiveChecklist, LivePhase } from './live.ts';
import {
  type BriefWords,
  briefing,
  minutesToBrief,
  nextBriefAt,
  spokenDuration,
  voiceState,
} from './live-speech.ts';

function list(phases: Partial<Record<LivePhase, ChecklistState[]>>): LiveChecklist {
  return {
    phases: (['before_takeoff', 'in_flight', 'after_landing', 'other'] as LivePhase[]).map(
      (phase) => {
        const items = (phases[phase] ?? []).map((state, i) => ({
          id: `${phase}-${i}`,
          label: 'x',
          section: 'PREFLIGHT',
          state,
          sort: i,
          origin: 'OPERATIONAL',
          backing: null,
          source_url: null,
          reviewed_at: null,
          item_key: null,
          moment: null,
          phase,
        }));
        return {
          phase,
          items,
          ticked: items.filter((x) => x.state === 'DONE').length,
          total: items.length,
        };
      },
    ),
    sentence: '',
    total: 0,
    ticked: 0,
  };
}

test('no session, no voice', () => {
  assert.equal(voiceState(false, list({ before_takeoff: ['DONE'] })), 'idle');
});

test('the voice waits until «antes de despegar» is complete (N/A counts)', () => {
  assert.equal(voiceState(true, list({ before_takeoff: ['DONE', 'TODO'] })), 'waiting');
  assert.equal(voiceState(true, list({ before_takeoff: ['DONE', 'N_A'] })), 'flying');
});

test('an empty pre-flight list does not keep it waiting for ever', () => {
  assert.equal(voiceState(true, list({})), 'flying');
  assert.equal(voiceState(true, null), 'flying');
});

test('it goes quiet once «al aterrizar» is complete — and only if that list exists', () => {
  assert.equal(
    voiceState(true, list({ before_takeoff: ['DONE'], after_landing: ['DONE', 'DONE'] })),
    'landed',
  );
  assert.equal(
    voiceState(true, list({ before_takeoff: ['DONE'], after_landing: ['DONE', 'TODO'] })),
    'flying',
  );
});

test('a parte every 15 min from take-off', () => {
  const t0 = 1_000_000;
  assert.equal(nextBriefAt(t0, t0), t0 + 15 * 60_000);
  assert.equal(nextBriefAt(t0, t0 + 16 * 60_000), t0 + 30 * 60_000);
  assert.equal(minutesToBrief(t0, t0 + 14 * 60_000 + 30_000), 1);
  assert.equal(minutesToBrief(t0, t0), 15);
});

const es: BriefWords = {
  briefBefore: 'Parte de las ',
  briefAfter: '.',
  gustsBefore: 'Rachas de ',
  gustsMiddle: ' metros por segundo; límite de tu aeronave, ',
  gustsAfter: '.',
  gustsNoLimit: ' metros por segundo.',
  sunsetBefore: 'Ocaso en ',
  sunsetAfter: '.',
  hour: 'hora',
  hours: 'horas',
  minute: 'minuto',
  minutes: 'minutos',
  and: ' y ',
  noAlert: 'Ningún aviso activo. No todo el tráfico emite su posición.',
  alertBefore: 'Aviso activo: ',
};

test('durations are said, not printed', () => {
  assert.equal(spokenDuration(121, es), '2 horas y 1 minuto');
  assert.equal(spokenDuration(60, es), '1 hora');
  assert.equal(spokenDuration(0, es), '0 minutos');
});

test('the parte never says the sky is clear', () => {
  const text = briefing(
    { clock: '17:48', gusts: '7,5', limit: '10,6', sunsetInMin: 121, alert: null },
    es,
  );
  assert.equal(
    text,
    'Parte de las 17:48. Rachas de 7,5 metros por segundo; límite de tu aeronave, 10,6. Ocaso en 2 horas y 1 minuto. Ningún aviso activo. No todo el tráfico emite su posición.',
  );
  // Written in pieces so the repository's own guard (test_no_promises.py) does not
  // read this NEGATIVE check as copy that grants permission.
  for (const forbidden of ['despejad', 'libre', ['puedes', 'volar'].join(' ')]) {
    assert.ok(!text.toLowerCase().includes(forbidden), forbidden);
  }
});
