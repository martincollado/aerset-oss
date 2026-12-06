// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  backoffMs,
  CLOSE,
  openLiveSocket,
  type ServerMessage,
  type SocketEnvironment,
  type SocketLike,
  type SocketState,
  socketCovers,
  socketUrl,
  type TicketAnswer,
} from './live-socket.ts';

/** A socket the test drives by hand. */
class FakeSocket implements SocketLike {
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  closed: { code?: number; reason?: string } | null = null;
  onopen: ((ev: unknown) => unknown) | null = null;
  onmessage: ((ev: { data: unknown }) => unknown) | null = null;
  onclose: ((ev: { code?: number; reason?: string }) => unknown) | null = null;
  onerror: ((ev: unknown) => unknown) | null = null;
  readonly url: string;
  constructor(url: string) {
    this.url = url;
  }
  send(data: string) {
    this.sent.push(JSON.parse(data));
  }
  close(code?: number, reason?: string) {
    this.closed = { code, reason };
  }
  // --- what the server does ---
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }
  frame(frame: ServerMessage) {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }
  serverClose(code: number, reason = '') {
    this.readyState = 3;
    this.onclose?.({ code, reason });
  }
}

/** A clock and timers the test advances by hand. */
function world() {
  let now = 0;
  let seq = 0;
  const timers = new Map<number, { at: number; fn: () => void }>();
  const sockets: FakeSocket[] = [];
  const env: SocketEnvironment = {
    open: (url) => {
      const s = new FakeSocket(url);
      sockets.push(s);
      return s;
    },
    setTimeout: (fn, ms) => {
      seq += 1;
      timers.set(seq, { at: now + ms, fn });
      return seq;
    },
    clearTimeout: (h) => {
      timers.delete(h as number);
    },
    now: () => now,
    random: () => 0.5,
  };
  const advance = async (ms: number) => {
    const until = now + ms;
    for (;;) {
      const next = [...timers.entries()]
        .filter(([, t]) => t.at <= until)
        .sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      timers.delete(next[0]);
      now = next[1].at;
      next[1].fn();
      await flush();
    }
    now = until;
  };
  return { env, sockets, advance, pending: () => timers.size };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

/** How a socket was closed, read without letting an earlier assertion narrow it. */
const closedCode = (s: FakeSocket | undefined): number | undefined => s?.closed?.code;

function harness(tickets: TicketAnswer[]) {
  const w = world();
  const states: { state: SocketState; code: number | null }[] = [];
  const messages: ServerMessage[] = [];
  let asked = 0;
  const live = openLiveSocket(
    {
      ticket: async () => tickets[Math.min(asked++, tickets.length - 1)],
      device: 'tablet',
      auth: () => ({ session_id: 's-1', tower_after: 'm-9' }),
      visible: () => true,
      onMessage: (m) => messages.push(m),
      onState: (state, d) => states.push({ state, code: d.code }),
    },
    w.env,
  );
  return { ...w, live, states, messages, asked: () => asked };
}

const OK: TicketAnswer = {
  ok: true,
  ticket: 't',
  url: 'wss://api.example/v1/live/socket',
  heartbeatS: 25,
};

test('the first frame is the auth, with the ticket, the device and the cursors', async () => {
  const h = harness([OK]);
  await flush();
  const socket = h.sockets[0];
  assert.equal(socket.url, OK.ok ? OK.url : '');
  socket.open();
  assert.deepEqual(socket.sent[0], {
    type: 'auth',
    ticket: 't',
    device: 'tablet',
    visible: true,
    session_id: 's-1',
    tower_after: 'm-9',
  });
  assert.equal(h.live.state(), 'connecting');
});

test('a hello opens it, a ping is answered, and everything else reaches the screen', async () => {
  const h = harness([OK]);
  await flush();
  const socket = h.sockets[0];
  socket.open();
  socket.frame({ type: 'hello', heartbeat_s: 25 });
  assert.equal(h.live.state(), 'open');
  socket.frame({ type: 'ping' });
  assert.deepEqual(socket.sent.at(-1), { type: 'pong' });
  socket.frame({ type: 'session', session: null });
  assert.deepEqual(
    h.messages.map((m) => m.type),
    ['hello', 'session'],
  );
});

test('a dropped socket reconnects with backoff and resyncs with a new hello', async () => {
  const h = harness([OK]);
  await flush();
  h.sockets[0].open();
  h.sockets[0].frame({ type: 'hello' });
  h.sockets[0].serverClose(1006);
  assert.equal(h.live.state(), 'reconnecting');
  await h.advance(backoffMs(1, () => 0.5) - 1);
  assert.equal(h.sockets.length, 1, 'not before its pause');
  await h.advance(1);
  assert.equal(h.sockets.length, 2);
  h.sockets[1].open();
  h.sockets[1].frame({ type: 'hello' });
  assert.equal(h.live.state(), 'open');
  assert.equal(h.asked(), 2, 'one ticket per attempt');
});

test('a deploy or a renewal reconnects at once; the switch off or the shoot gone stop', async () => {
  for (const code of [CLOSE.RESTART, CLOSE.RENEW]) {
    const h = harness([OK]);
    await flush();
    h.sockets[0].open();
    h.sockets[0].frame({ type: 'hello' });
    h.sockets[0].serverClose(code);
    await h.advance(700);
    assert.equal(h.sockets.length, 2, `close ${code} reconnects within a second`);
  }
  for (const code of [CLOSE.FORBIDDEN, CLOSE.NOT_FOUND]) {
    const h = harness([OK]);
    await flush();
    h.sockets[0].open();
    h.sockets[0].frame({ type: 'hello' });
    h.sockets[0].serverClose(code);
    assert.equal(h.live.state(), 'closed');
    await h.advance(120_000);
    assert.equal(h.sockets.length, 1, `close ${code} is final`);
  }
});

test('a ticket refused for good stops; one refused for now waits its Retry-After', async () => {
  const forbidden = harness([{ ok: false, status: 403 }]);
  await flush();
  assert.equal(forbidden.live.state(), 'closed');
  const busy = harness([{ ok: false, status: 429, retryAfterS: 20 }, OK]);
  await flush();
  assert.equal(busy.live.state(), 'reconnecting');
  await busy.advance(19_999);
  assert.equal(busy.sockets.length, 0);
  await busy.advance(1);
  assert.equal(busy.sockets.length, 1);
});

test('silence past two pings is a dead socket: closed and reopened', async () => {
  const h = harness([OK]);
  await flush();
  h.sockets[0].open();
  h.sockets[0].frame({ type: 'hello', heartbeat_s: 25 });
  await h.advance(59_999);
  assert.equal(closedCode(h.sockets[0]), undefined);
  await h.advance(1);
  assert.equal(closedCode(h.sockets[0]), CLOSE.SILENT);
  assert.equal(h.live.state(), 'reconnecting');
});

test('no hello after the auth is a failed attempt', async () => {
  const h = harness([OK]);
  await flush();
  h.sockets[0].open();
  await h.advance(10_000);
  assert.equal(h.sockets[0].closed?.code, CLOSE.PROTOCOL);
  assert.equal(h.live.state(), 'reconnecting');
});

test('stop closes it for good and nothing is scheduled after', async () => {
  const h = harness([OK]);
  await flush();
  h.sockets[0].open();
  h.sockets[0].frame({ type: 'hello' });
  h.live.stop();
  assert.equal(h.sockets[0].closed?.code, CLOSE.NORMAL);
  assert.equal(h.live.state(), 'closed');
  assert.equal(h.pending(), 0);
});

test('sync and visible are sent only on an open socket', async () => {
  const h = harness([OK]);
  await flush();
  h.sockets[0].open();
  h.live.sync();
  assert.equal(h.sockets[0].sent.length, 1, 'only the auth before the hello');
  h.sockets[0].frame({ type: 'hello' });
  h.live.sync();
  h.live.setVisible(false);
  assert.deepEqual(h.sockets[0].sent.slice(1), [
    { type: 'sync' },
    { type: 'visible', value: false },
  ]);
});

test('the socket URL is the API base with its scheme turned', () => {
  assert.equal(
    socketUrl('https://api.aerset.com', '/v1/live/socket'),
    'wss://api.aerset.com/v1/live/socket',
  );
  assert.equal(
    socketUrl('http://localhost:8000/', 'v1/live/socket'),
    'ws://localhost:8000/v1/live/socket',
  );
});

test('the backoff grows to thirty seconds and no further', () => {
  const mid = () => 0.5;
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6, 7].map((n) => backoffMs(n, mid)),
    [1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000],
  );
});

test('the socket covers the polling when open, and on its FIRST attempt inside the grace', () => {
  assert.equal(socketCovers('open', true, true), true);
  assert.equal(socketCovers('connecting', false, false), true);
  // the grace is over: the fallback starts even though the first attempt goes on
  assert.equal(socketCovers('connecting', false, true), false);
  // a RE-connection never covers: data may have moved while it was down
  assert.equal(socketCovers('connecting', true, false), false);
  assert.equal(socketCovers('reconnecting', true, false), false);
  assert.equal(socketCovers('closed', false, false), false);
});
