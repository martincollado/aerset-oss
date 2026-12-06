// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Rodando's tower (#372): how a crew call joins the queue and when it is SAID — the
 * owner's two rules — plus the log's order and the note queue. `packages/live-core/crew.ts`
 * is shared with the phone, which pins the same rules with jest.
 */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  applyTranscript,
  CALL_SENT_SHOW_MS,
  type ChannelMessage,
  CREW_HOLD_MS,
  CREW_TYPE,
  callGroupStatus,
  callKey,
  callStatus,
  crewAlertsOf,
  lastId,
  mergeMessages,
  nextNote,
  nextPruneIn,
  PENDING_GIVES_UP_MS,
  pressBegin,
  pressDone,
  pressPrune,
  SHARED_ANSWER_KIND,
  sharedAnswerOf,
  speaks,
  transcriptState,
  unreadCount,
} from '../../../../packages/live-core/crew.ts';
import { byQueueOrder, DEFAULT_POLICY, reconcile } from './live-alerts.ts';

const T0 = Date.parse('2026-10-01T17:00:00Z');

function msg(over: Partial<ChannelMessage> & { id: string }): ChannelMessage {
  return {
    kind: 'alert',
    created_at: new Date(T0).toISOString(),
    by_me: false,
    alert_type: 'stop',
    severity: 'warning',
    reason: 'crew.stop',
    facts: { crew_role: 'observer' },
    message: 'El observador pide parar.',
    ...over,
  };
}

test("only OTHER people's calls enter my queue, and only for the hold", () => {
  const log = [
    msg({ id: 'a' }),
    msg({ id: 'mine', by_me: true }),
    msg({ id: 'chat', kind: 'text', reason: null }),
  ];
  const now = crewAlertsOf(log, T0 + 10_000);
  assert.deepEqual(
    now.map((a) => a.key),
    ['crew.a'],
  );
  assert.equal(now[0]?.type, CREW_TYPE);
  assert.equal(now[0]?.priority, 0);
  assert.deepEqual(crewAlertsOf(log, T0 + CREW_HOLD_MS + 1), []);
  // A device whose clock runs behind still holds the call from when it ARRIVED.
  const late = T0 + CREW_HOLD_MS + 5_000;
  assert.equal(crewAlertsOf(log, late, { a: late - 1_000 }).length, 1);
});

test('a crew call goes on top of traffic and is said once', () => {
  const [call] = crewAlertsOf([msg({ id: 'a' })], T0);
  assert.ok(call);
  const traffic = { key: 'traffic.x', type: 'traffic', priority: 1, severity: 'warning' };
  assert.deepEqual([traffic, call].sort(byQueueOrder)[0], call);
  const first = reconcile([call, traffic], {}, DEFAULT_POLICY, T0);
  assert.deepEqual(
    first.announce.map((a) => a.key),
    ['crew.a', 'traffic.x'],
  );
  // An hour later, still present (a test), it is NOT said again: once per call.
  const later = reconcile([call], first.memories, DEFAULT_POLICY, T0 + 3_600_000);
  assert.deepEqual(later.announce, []);
});

test('a crew call is said in any phase unless muted; the rest only in flight', () => {
  for (const voice of ['idle', 'waiting', 'flying', 'landed']) {
    assert.equal(speaks({ type: 'crew' }, { muted: false, voice }), true, voice);
    assert.equal(speaks({ type: 'crew' }, { muted: true, voice }), false, voice);
    assert.equal(speaks({ type: 'traffic' }, { muted: false, voice }), voice === 'flying');
  }
});

test('the log is ordered by (created_at, id) and a message read twice is one', () => {
  const tie = new Date(T0).toISOString();
  const log = mergeMessages(
    [msg({ id: 'b', created_at: tie }), msg({ id: 'c', created_at: tie })],
    [msg({ id: 'a', created_at: tie }), msg({ id: 'b', created_at: tie, message: 'again' })],
  );
  assert.deepEqual(
    log.map((m) => m.id),
    ['a', 'b', 'c'],
  );
  assert.equal(log[1]?.message, 'again');
  assert.equal(lastId(log), 'c');
  assert.equal(lastId([]), null);
});

test('a transcript updates its note in place', () => {
  const note = msg({ id: 'n', kind: 'voice', transcript_status: 'pending', transcript: null });
  const [done] = applyTranscript([note], {
    id: 'n',
    transcript_status: 'done',
    transcript: 'Aterriza',
  });
  assert.equal(done?.transcript, 'Aterriza');
  assert.equal(transcriptState(done as ChannelMessage, T0), 'done');
  assert.equal(transcriptState(note, T0 + 1_000), 'pending');
  assert.equal(transcriptState(note, T0 + PENDING_GIVES_UP_MS + 1), 'failed');
  assert.equal(transcriptState({ ...note, transcript_status: 'none' }, T0), 'none');
  assert.equal(
    transcriptState({ ...note, transcript_status: 'done', transcript: null }, T0),
    'empty',
  );
});

test('the next note waits for silence and never plays twice', () => {
  const queued = ['n1', 'n2'];
  assert.equal(nextNote(queued, new Set(), { muted: false, busy: false }), 'n1');
  assert.equal(nextNote(queued, new Set(['n1']), { muted: false, busy: false }), 'n2');
  assert.equal(nextNote(queued, new Set(), { muted: false, busy: true }), null);
  assert.equal(nextNote(queued, new Set(), { muted: true, busy: false }), null);
  assert.equal(nextNote(queued, new Set(['n1', 'n2']), { muted: false, busy: false }), null);
});

test('unread counts other people since the last one seen', () => {
  const log = [msg({ id: 'a' }), msg({ id: 'b', by_me: true }), msg({ id: 'c' })];
  assert.equal(unreadCount(log, null), 2);
  assert.equal(unreadCount(log, 'a'), 1);
  assert.equal(unreadCount(log, 'c'), 0);
});

// ---- one tap, one button (build 7: «marca todo el bloque») ------------------------------

const ALL_CALLS = ['stop', 'land', 'hold', 'traffic', 'people', 'battery', 'custom'];

test('a tap marks ONLY the call that was tapped; every other key stays idle', () => {
  const presses = pressBegin({}, callKey('hold'), T0);
  assert.equal(callStatus(presses.hold ?? null, 'hold', T0), 'sending');
  for (const other of ALL_CALLS.filter((c) => c !== 'hold')) {
    assert.equal(callStatus(presses[other] ?? null, other, T0), 'idle', other);
    assert.equal(callGroupStatus(Object.values(presses), other, T0), 'idle', other);
  }
});

test('sent shows on that call for its moment, then rests; refused never reads as sent', () => {
  let presses = pressBegin({}, 'stop', T0);
  presses = pressBegin(presses, 'land', T0 + 10);
  presses = pressDone(presses, 'stop', true, T0 + 300);
  presses = pressDone(presses, 'land', false, T0 + 400);
  assert.equal(callStatus(presses.stop ?? null, 'stop', T0 + 400), 'sent');
  assert.equal(callStatus(presses.land ?? null, 'land', T0 + 400), 'idle');
  assert.equal(nextPruneIn(presses, T0 + 400), CALL_SENT_SHOW_MS - 100);
  const later = T0 + 300 + CALL_SENT_SHOW_MS;
  assert.equal(callStatus(presses.stop ?? null, 'stop', later), 'idle');
  assert.deepEqual(pressPrune(presses, later), {});
  assert.equal(nextPruneIn(pressPrune(presses, later), later), null);
  // Nothing to drop: the very same object, so React does not render again.
  assert.equal(pressPrune(presses, T0 + 500), presses);
});

test('traffic: the sector in flight is drawn on «Tráfico», and sending wins over sent', () => {
  let presses = pressBegin({}, callKey('traffic', 'ne'), T0);
  assert.equal(callKey('traffic', 'ne'), 'traffic:ne');
  assert.equal(callGroupStatus(Object.values(presses), 'traffic', T0), 'sending');
  presses = pressDone(presses, 'traffic:ne', true, T0 + 200);
  assert.equal(callGroupStatus(Object.values(presses), 'traffic', T0 + 300), 'sent');
  presses = pressBegin(presses, 'traffic:s', T0 + 400);
  assert.equal(callGroupStatus(Object.values(presses), 'traffic', T0 + 500), 'sending');
  // «tráfico» is not a prefix of another call's key.
  assert.equal(callGroupStatus(Object.values(presses), 'traffi', T0 + 500), 'idle');
});

// ---- a «Preguntar» answer shared with the crew (migration 0160) -------------------------

test('the card knows its answer is shared once the log holds MY share of THAT answer', () => {
  const ask = (id: string, over: Partial<ChannelMessage> = {}): ChannelMessage => ({
    id,
    kind: SHARED_ANSWER_KIND,
    created_at: '2026-10-02T10:00:00Z',
    by_me: true,
    answer_message_id: 'turn-1',
    ...over,
  });
  const log: ChannelMessage[] = [
    { id: 'm1', kind: 'text', created_at: '2026-10-02T09:58:00Z', by_me: true },
    ask('m2'),
  ];
  assert.equal(sharedAnswerOf(log, 'turn-1')?.id, 'm2');
  // Another answer, no answer, an empty log: not shared.
  assert.equal(sharedAnswerOf(log, 'turn-2'), null);
  assert.equal(sharedAnswerOf(log, null), null);
  assert.equal(sharedAnswerOf([], 'turn-1'), null);
  // Somebody else's row naming the same id is not MY share (a belt: the API forbids it).
  assert.equal(sharedAnswerOf([ask('m3', { by_me: false })], 'turn-1'), null);
  // A chat line that happens to carry the field is not a share.
  assert.equal(sharedAnswerOf([ask('m4', { kind: 'text' })], 'turn-1'), null);
});

test('a shared answer never enters the alert queue and is never said', () => {
  const now = Date.parse('2026-10-02T10:00:30Z');
  const shared: ChannelMessage = {
    id: 'm9',
    kind: SHARED_ANSWER_KIND,
    created_at: '2026-10-02T10:00:00Z',
    by_me: false,
    answer_message_id: 'turn-9',
  };
  assert.deepEqual(crewAlertsOf([shared], now), []);
  // It still counts as news on the tower's badge: somebody shared something.
  assert.equal(unreadCount([shared], null), 1);
});
