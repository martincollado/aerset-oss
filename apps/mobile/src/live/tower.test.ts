// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Reply } from './api';
import type { TowerChannel, TowerMessage } from './model';
import {
  BACKOFF_CAP_MS,
  backoffMs,
  fallbackPauseMs,
  POLL_EVERY_MS,
  type PollerDeps,
  runTowerPoller,
  stopsTheChannel,
  type TowerConnection,
} from './tower';

/**
 * The tower's FALLBACK (#372, ADR-059): since the live socket carries the news, this
 * poller only runs while that socket is down. Its three behaviours, with the poll, the
 * presence beat and the sleep handed in: the log read after the last message held,
 * the stop on an ended session or a refusal no retry can change, and a pause that
 * grows while the API fails and resets when it answers — never «off» for a 404 (a
 * route mid-deploy, build 6).
 */

const MSG = (id: string, over: Partial<TowerMessage> = {}): TowerMessage => ({
  id,
  session_id: 's-1',
  kind: 'text',
  created_at: '2026-10-01T17:00:00Z',
  by_me: false,
  sender_name: 'Lucía',
  crew_role: 'observer',
  audio_available: false,
  text: 'hola',
  ...over,
});

describe('which refusals stop the channel', () => {
  it('only what asking again cannot change: the switch, an ended session, a bad address', () => {
    expect([400, 403, 409, 410, 422].every(stopsTheChannel)).toBe(true);
  });

  it('a 404 does NOT stop it: during a deploy the route answers 404 for a minute (build 6)', () => {
    expect([401, 404, 408, 429, 500, 502, 503].some(stopsTheChannel)).toBe(false);
  });
});

describe('the pause between attempts', () => {
  it('doubles from one second and never passes thirty, with ±20 % of jitter', () => {
    const mid = () => 0.5;
    expect([1, 2, 3, 4, 5, 6, 7, 20].map((n) => backoffMs(n, mid))).toEqual([
      1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000,
    ]);
    expect(backoffMs(1, () => 0)).toBe(800);
    expect(backoffMs(1, () => 1)).toBe(1200);
    expect(backoffMs(9, () => 1)).toBe(BACKOFF_CAP_MS);
  });

  it('the fallback starts at its own pace and backs off to thirty seconds', () => {
    const mid = () => 0.5;
    expect([1, 2, 3, 4, 9].map((n) => fallbackPauseMs(n, mid))).toEqual([
      POLL_EVERY_MS,
      10_000,
      20_000,
      30_000,
      30_000,
    ]);
    expect(fallbackPauseMs(1, () => 0)).toBe(POLL_EVERY_MS);
  });
});

/** A poller whose polls and sleeps are scripted, and that records itself. */
function harness(script: {
  polls: Array<Reply<TowerChannel> | (() => Reply<TowerChannel>)>;
  now?: () => number;
}) {
  const connections: TowerConnection[] = [];
  const delivered: string[] = [];
  const sleeps: number[] = [];
  const pollsAfter: Array<string | null> = [];
  let log: string | null = 'm0';
  let pollAt = 0;
  const here = jest.fn(async () => true);
  const refused = jest.fn();
  const ended = jest.fn();
  let resolveDone: () => void = () => undefined;
  const done = new Promise<void>((r) => {
    resolveDone = r;
  });
  const deps: PollerDeps = {
    poll: async (after) => {
      pollsAfter.push(after);
      const next = script.polls[pollAt++];
      if (!next) {
        resolveDone();
        return new Promise<Reply<TowerChannel>>(() => undefined);
      }
      return typeof next === 'function' ? next() : next;
    },
    here,
    pollAfter: () => log,
    onMessages: (list) => {
      for (const m of list) {
        delivered.push(m.id);
        log = m.id;
      }
    },
    onPresence: () => undefined,
    onEnded: ended,
    onConnection: (c) => {
      connections.push(c);
      if (c === 'off') resolveDone();
    },
    onRefused: refused,
    sleep: async (ms) => {
      sleeps.push(ms);
    },
    now: script.now,
    random: () => 0.5,
  };
  const runner = runTowerPoller(deps);
  return { runner, done, connections, delivered, sleeps, pollsAfter, here, refused, ended };
}

const channel = (over: Partial<TowerChannel> = {}): Reply<TowerChannel> => ({
  ok: true,
  data: {
    session_id: 's-1',
    open: true,
    messages: [],
    presence: [],
    transcribes: false,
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

describe('the fallback poller', () => {
  it('reads after the last message held, at its own pace, and says «polling»', async () => {
    const h = harness({
      polls: [channel({ messages: [MSG('m1')] }), channel({ messages: [MSG('m2')] })],
    });
    await h.done;
    h.runner.stop();
    expect(h.pollsAfter).toEqual(['m0', 'm1', 'm2']);
    expect(h.delivered).toEqual(['m1', 'm2']);
    expect(h.connections).toEqual(['polling']);
    expect(h.sleeps).toEqual([POLL_EVERY_MS, POLL_EVERY_MS]);
    expect(h.here).toHaveBeenCalledTimes(1);
  });

  it('an ended session stops it and says so', async () => {
    const h = harness({ polls: [channel({ open: false })] });
    await h.done;
    expect(h.ended).toHaveBeenCalledTimes(1);
    expect(h.connections).toEqual(['polling', 'off']);
  });

  it('a refusal no retry can change stops it at once', async () => {
    const h = harness({
      polls: [{ ok: false, status: 403, detail: null, code: 'live.not_enabled' }],
    });
    await h.done;
    expect(h.connections).toEqual(['off']);
    expect(h.refused).toHaveBeenCalledWith(403, 'live.not_enabled');
  });

  it('recovers BY ITSELF from a 404 → 200, the pause growing while it fails', async () => {
    const notYet: Reply<TowerChannel> = { ok: false, status: 404, detail: null, code: null };
    const h = harness({ polls: [notYet, notYet, notYet, channel({ messages: [MSG('m9')] })] });
    await h.done;
    h.runner.stop();
    expect(h.refused).not.toHaveBeenCalled();
    expect(h.connections).toEqual(['reconnecting', 'polling']);
    expect(h.sleeps.slice(0, 3)).toEqual([POLL_EVERY_MS, 10_000, 20_000]);
    expect(h.sleeps[3]).toBe(POLL_EVERY_MS);
    expect(h.delivered).toEqual(['m9']);
  });

  it('keeps knocking — never «off» — while the API keeps failing, at most every 30 s', async () => {
    const down: Reply<TowerChannel> = { ok: false, status: 503, detail: null, code: null };
    const h = harness({ polls: Array.from({ length: 12 }, () => down) });
    await h.done;
    h.runner.stop();
    expect(h.connections).not.toContain('off');
    expect(h.connections.at(-1)).toBe('reconnecting');
    expect(Math.max(...h.sleeps)).toBeLessThanOrEqual(BACKOFF_CAP_MS);
  });

  it('stop() ends it: nothing is asked after', async () => {
    const h = harness({ polls: [channel(), channel(), channel()] });
    h.runner.stop();
    await new Promise((r) => setTimeout(r, 0));
    expect(h.pollsAfter.length).toBeLessThanOrEqual(1);
  });
});
