// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  applyAskEvent,
  currentStep,
  parseAskFrames,
  progressRows,
  readAskFrame,
  STEP_KEYS,
  startProgress,
  toolStepKey,
} from './live-ask-progress.ts';

const frame = (payload: object) => `data: ${JSON.stringify(payload)}\n\n`;

test('the frames are read field by field, and what is not ours is dropped', () => {
  assert.deepEqual(readAskFrame('{"type":"transcribing"}'), { type: 'transcribing' });
  assert.deepEqual(readAskFrame('{"type":"heard","question":"¿Viento?"}'), {
    type: 'heard',
    question: '¿Viento?',
  });
  assert.deepEqual(
    readAskFrame('{"type":"call","name":"search_regulation","id":"c1","state":"running","ms":0}'),
    { type: 'call', id: 'c1', name: 'search_regulation', state: 'running', ms: 0, shared: false },
  );
  assert.equal(readAskFrame('{"type":"turn","answer":"x"}'), null);
  assert.equal(readAskFrame('not json'), null);
  assert.equal(readAskFrame('{"type":"call"}'), null, 'a call with no name is not a step');
  const error = readAskFrame('{"type":"error","message":"No","code":"voice.answer_failed"}');
  assert.deepEqual(error, {
    type: 'error',
    message: 'No',
    code: 'voice.answer_failed',
    status: 500,
  });
});

test('done carries the whole answer, as the JSON route gives it', () => {
  const read = readAskFrame(
    JSON.stringify({
      type: 'done',
      question: 'q',
      answer: 'a',
      conversation_id: 'c',
      message_id: 'm',
      truncated: false,
      audio_b64: null,
      audio_mime: null,
      voice_reason: 'not_in_plan',
      seconds_remaining: 0,
    }),
  );
  assert.ok(read && read.type === 'done');
  assert.equal(read.result.voice_reason, 'not_in_plan');
  assert.equal(read.result.audio_b64, null);
});

test('a frame split across two chunks is not lost', () => {
  const wire = frame({ type: 'heard', question: 'hola' }) + frame({ type: 'answer', answer: 'á' });
  const cut = wire.length - 7;
  const first = parseAskFrames(wire.slice(0, cut));
  assert.deepEqual(
    first.events.map((e) => e.type),
    ['heard'],
  );
  const second = parseAskFrames(first.rest + wire.slice(cut));
  assert.deepEqual(second.events, [{ type: 'answer', answer: 'á' }]);
  assert.equal(second.rest, '');
});

test('the progress follows the stream: transcription, the tools by id, the voice', () => {
  let p = startProgress(1000, true);
  assert.equal(currentStep(p), 'transcribing');
  p = applyAskEvent(p, { type: 'transcribing' });
  p = applyAskEvent(p, { type: 'heard', question: '¿Puedo volar?' });
  assert.equal(p.transcribing, 'done');
  assert.equal(p.heard, '¿Puedo volar?');
  assert.equal(currentStep(p), 'thinking');
  const call = (id: string, name: string, state: string, ms = 0) =>
    ({ type: 'call', id, name, state, ms, shared: false }) as const;
  p = applyAskEvent(p, call('a', 'search_regulation', 'running'));
  p = applyAskEvent(p, call('b', 'search_regulation', 'running'));
  assert.equal(p.steps.length, 2, 'the same tool twice is two steps, keyed by id');
  assert.equal(currentStep(p), 'lawCatalogue');
  p = applyAskEvent(p, call('a', 'search_regulation', 'done', 420));
  p = applyAskEvent(p, call('b', 'search_regulation', 'done', 380));
  assert.equal(currentStep(p), 'writing');
  p = applyAskEvent(p, call('c', 'flight_requirements', 'running'));
  assert.equal(currentStep(p), 'sky');
  // The answer arrives: a step still marked running is over.
  p = applyAskEvent(p, { type: 'answer', answer: 'Texto.' });
  assert.equal(p.steps.find((s) => s.id === 'c')?.state, 'done');
  p = applyAskEvent(p, { type: 'synthesising' });
  assert.equal(currentStep(p), 'voicing');
  assert.deepEqual(
    progressRows(p).map((r) => [r.key, r.state]),
    [
      ['transcribing', 'done'],
      ['lawCatalogue', 'done'],
      ['lawCatalogue', 'done'],
      ['sky', 'done'],
      ['voicing', 'running'],
    ],
  );
});

test('a typed question has no transcription row', () => {
  const p = startProgress(0, false);
  assert.deepEqual(progressRows(p), []);
  assert.equal(currentStep(p), 'thinking');
});

test('every tool of the agent has a label key, and an unknown one is a lookup', () => {
  // The tools of `apps/agent/src/aerset_agent/tools.py` that READ something
  // (`ask_user` is a dialogue and never a step).
  for (const name of [
    'list_projects',
    'list_shoots',
    'operator_profile',
    'list_equipment',
    'expiring_documents',
    'flight_hours',
    'flight_lookup',
    'search_regulation',
    'find_aerodromes',
    'drone_specs',
    'flight_requirements',
  ]) {
    assert.ok(name in STEP_KEYS, `${name} has no step label`);
  }
  assert.equal(toolStepKey('a_tool_born_tomorrow'), 'lookup');
});
