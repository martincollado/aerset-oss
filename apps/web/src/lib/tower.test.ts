// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  BACKOFF_CAP_MS,
  backoffMs,
  openTowerPoller,
  POLL_MS,
  type PollEnvironment,
  stopsTheChannel,
  type TowerAnswer,
  type TowerConnection,
  type TowerLog,
} from './tower.ts';

/**
 * The web tower's FALLBACK comes back by itself. Build 6 smoke: during the #375 deploy
 * the API answered 404 for the channel for a minute; the screen said «Sin conexión con la
 * torre» and stayed there until the page was reloaded, because a 404 stopped the poll for
 * good. Since ADR-059 the news rides the live socket and this poller only runs while the
 * socket is down — the same rule holds for it.
 */

function world() {
  let clock = 0;
  let nextId = 1;
  const timers = new Map<number, { at: number; fn: () => void }>();
  let presenceIntervals = 0;
  const env: PollEnvironment = {
    setTimeout: (fn, ms) => {
      const id = nextId++;
      timers.set(id, { at: clock + ms, fn });
      return id;
    },
    clearTimeout: (id) => {
      timers.delete(id);
    },
    setInterval: () => {
      presenceIntervals += 1;
      return nextId++;
    },
    clearInterval: () => {
      presenceIntervals -= 1;
    },
    random: () => 0.5,
  };
  /** Run the next timer (a poll), moving the clock to it. */
  const tick = async () => {
    const [id, t] = [...timers.entries()].sort((a, b) => a[1].at - b[1].at)[0] ?? [];
    if (id === undefined || !t) return null;
    timers.delete(id);
    const pause = Math.max(0, t.at - clock);
    clock = Math.max(clock, t.at);
    t.fn();
    await new Promise((r) => setImmediate(r));
    return pause;
  };
  return { env, tick, presenceIntervals: () => presenceIntervals };
}

const LOG = (over: Partial<TowerLog> = {}): TowerAnswer<TowerLog> => ({
  ok: true,
  body: {
    session_id: 's',
    open: true,
    messages: [],
    presence: [],
    transcribes: false,
    transcription_reason: null,
    alert_types: [],
    sectors: [],
    max_text_chars: 500,
    max_custom_alert_chars: 80,
    max_voice_note_ms: 20000,
    voice_note_retention_days: 30,
    window_s: 25,
    heartbeat_s: 10,
    presence_ttl_s: 45,
    ...over,
  },
});
const REFUSED = (status: number): TowerAnswer<TowerLog> => ({
  ok: false,
  status,
  detail: null,
  code: null,
});

function client(answers: Array<TowerAnswer<TowerLog>>) {
  const asked: Array<string | null | undefined> = [];
  return {
    asked,
    log: async (after?: string | null) => {
      asked.push(after);
      return answers.shift() ?? LOG();
    },
    presence: async () => ({ ok: true as const, body: undefined }),
  };
}

function handlers() {
  const states: TowerConnection[] = [];
  let ended = 0;
  return {
    states,
    ended: () => ended,
    on: {
      message: () => undefined,
      presence: () => undefined,
      ended: () => {
        ended += 1;
      },
      connection: (c: TowerConnection) => {
        if (states.at(-1) !== c) states.push(c);
      },
    },
  };
}

test('only what asking again cannot change stops it — never a 404', () => {
  assert.ok([400, 401, 403, 409, 410, 422].every(stopsTheChannel));
  assert.ok(![404, 408, 429, 500, 502, 503, 0].some(stopsTheChannel));
});

test('the pause doubles from one second and never passes thirty', () => {
  const mid = () => 0.5;
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6, 9].map((n) => backoffMs(n, mid)),
    [1000, 2000, 4000, 8000, 16000, 30000, 30000],
  );
  assert.equal(
    backoffMs(9, () => 1),
    BACKOFF_CAP_MS,
  );
});

test('a 404 → 200 deploy: polls with a growing pause and recovers by itself', async () => {
  const w = world();
  const c = client([REFUSED(404), REFUSED(404), REFUSED(404), LOG()]);
  const h = handlers();
  const stop = openTowerPoller(c, () => 'm-1', h.on, w.env);
  await new Promise((r) => setImmediate(r));
  const pauses = [await w.tick(), await w.tick()];
  assert.ok((pauses[0] ?? 0) >= POLL_MS);
  assert.ok((pauses[1] ?? 0) > (pauses[0] ?? 0), 'the pause grows while it fails');
  assert.ok(!h.states.includes('off'), 'a 404 is not a verdict');
  await w.tick();
  assert.equal(h.states.at(-1), 'polling');
  assert.deepEqual(h.states, ['reconnecting', 'polling']);
  assert.equal(c.asked[0], 'm-1', 'it reads after what the screen holds');
  stop();
  assert.equal(w.presenceIntervals(), 0, 'stopping stops the presence beat too');
  assert.equal(await w.tick(), null);
});

test('a session that ended (409) or a studio session gone (401) stops it', async () => {
  for (const [status, ended] of [
    [409, 1],
    [401, 0],
  ] as const) {
    const w = world();
    const h = handlers();
    openTowerPoller(client([REFUSED(status)]), () => null, h.on, w.env);
    await new Promise((r) => setImmediate(r));
    assert.equal(h.ended(), ended);
    if (!ended) assert.equal(h.states.at(-1), 'off');
    assert.equal(await w.tick(), null, 'nothing is scheduled after a stop');
  }
});
