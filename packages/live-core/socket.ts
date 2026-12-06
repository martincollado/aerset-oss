// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» in real time (ADR-059): the shoot's live WebSocket, one per device.
 *
 * The owner (2026-10-02): «todo tiene que ser muchísimo más realtime […] para saber que
 * el rodaje empezó en el móvil desde el ipad tuve que salir del rodaje y volver a
 * entrar para verlo». And the rule that came with it: the WebSocket is THE channel —
 * while it is connected nothing polls, everything is pushed (the session, the
 * checklist, the tower, the videos, who is watching, and the forecast, the NOTAM and
 * the traffic, which the SERVER refreshes) — and only while it is down or
 * reconnecting may a screen fall back to polling, which stops the moment it is back.
 *
 * This module is the CONNECTION, PURE and shared by the web and the phone: the
 * vocabulary of the frames (THE SAME WORDS as `aerset_domain/live_socket.py`,
 * crossed by `test_live_socket_vocabulary.py`), the ticket → open → `auth` → `hello`
 * sequence, the replies to `ping`, the watchdog that notices a half-open socket, and
 * the reconnection with backoff. What each frame MEANS for a screen is the screen's;
 * the world (the socket constructor, the clock, the timers) is handed in, so `node
 * --test` and jest drive it with a fake.
 *
 * ## The states, and what a screen says for each
 *
 * - `connecting` — the first attempt;
 * - `open` — a `hello` arrived: «en directo», and the screen stops polling;
 * - `reconnecting` — the socket dropped or could not open: «respaldo (sin conexión en
 *   directo)», and the screen polls until the next `hello`;
 * - `closed` — a refusal no retry can fix (the switch off, the shoot gone) or `stop()`.
 *
 * A `hello` is the WHOLE state, so every reconnection is a resync by construction.
 */

/** What the SERVER sends, by `type`. */
export const SERVER_MESSAGES = [
  'hello',
  'session',
  'checklist',
  'tower',
  'videos',
  'live',
  'traffic',
  'presence',
  'ping',
  'bye',
] as const;
export type ServerMessageType = (typeof SERVER_MESSAGES)[number];

/** What a CLIENT sends. */
export const CLIENT_MESSAGES = ['auth', 'pong', 'sync', 'visible'] as const;

/** Who is watching, as the client declares it. */
export const DEVICES = ['web', 'phone', 'tablet'] as const;
export type SocketDevice = (typeof DEVICES)[number];

/** The close codes (= `live_socket.Close`). 4xxx are ours. */
export const CLOSE = {
  NORMAL: 1000,
  GOING_AWAY: 1001,
  RESTART: 1012,
  TRY_LATER: 1013,
  RENEW: 4000,
  PROTOCOL: 4400,
  UNAUTHORIZED: 4401,
  FORBIDDEN: 4403,
  NOT_FOUND: 4404,
  SILENT: 4408,
  TOO_MANY: 4429,
} as const;

/** After these the client does NOT reconnect by itself: nothing a retry can fix. */
export const FINAL_CLOSES: ReadonlySet<number> = new Set([CLOSE.FORBIDDEN, CLOSE.NOT_FOUND]);
/** After these it reconnects AT ONCE: the server asked it to (a deploy, a renewal). */
const PROMPT_CLOSES: ReadonlySet<number> = new Set([CLOSE.RESTART, CLOSE.RENEW]);

/** Ticket statuses no retry can change (no switch, not this studio's shoot). */
const FINAL_TICKET_STATUSES: ReadonlySet<number> = new Set([403, 404]);

/** How long the first `hello` may take after the socket opens (ms). */
export const HELLO_TIMEOUT_MS = 10_000;
/** The server's `ping` period when no ticket says otherwise (= `live_socket.HEARTBEAT_S`). */
export const DEFAULT_HEARTBEAT_S = 25;
/** Too many sockets of this person: wait this long before trying again (ms). */
export const TOO_MANY_PAUSE_MS = 60_000;
/**
 * On a screen's FIRST connection the socket is given this long to say `hello` before
 * the fallback polling starts (ms). Without it every page load fired the whole
 * fallback (a REST read per panel) in the 100–200 ms the socket takes to open.
 */
export const FIRST_CONNECT_GRACE_MS = 5_000;

/**
 * Whether the socket covers what the fallback would poll: it is open, or it is still
 * on its first attempt and inside the grace. A RE-connection never covers: data may
 * have moved while it was down.
 */
export function socketCovers(
  state: SocketState,
  everOpen: boolean,
  graceOver: boolean,
): boolean {
  return state === 'open' || (state === 'connecting' && !everOpen && !graceOver);
}
const BACKOFF_CAP_MS = 30_000;

/** The pause before attempt `failures + 1`: 1 s, 2 s, 4 s… ≤ 30 s, ±20 % of jitter. */
export function backoffMs(failures: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_CAP_MS, 1_000 * 2 ** Math.max(0, failures - 1));
  const jitter = 0.8 + 0.4 * Math.min(1, Math.max(0, random()));
  return Math.min(BACKOFF_CAP_MS, Math.round(base * jitter));
}

/** A frame from the server, typed only by its `type` (each client has its wire types). */
export interface ServerMessage {
  type: string;
  [key: string]: unknown;
}

export type SocketState = 'connecting' | 'open' | 'reconnecting' | 'closed';

/** The slice of a WebSocket this module uses (the browser's and React Native's agree). */
export interface SocketLike {
  readonly readyState: number;
  onopen: ((ev: unknown) => unknown) | null;
  onmessage: ((ev: { data: unknown }) => unknown) | null;
  onclose: ((ev: { code?: number; reason?: string }) => unknown) | null;
  onerror: ((ev: unknown) => unknown) | null;
  send(data: string): void;
  close(code?: number, reason?: string): void;
}

export type TicketAnswer =
  | { ok: true; ticket: string; url: string; heartbeatS?: number }
  | { ok: false; status: number | null; retryAfterS?: number | null };

export interface SocketEnvironment {
  open(url: string): SocketLike;
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
  now(): number;
  random(): number;
}

export interface SocketOptions {
  /** Ask OUR API for a ticket (the web through its BFF, the phone with its credential). */
  ticket(): Promise<TicketAnswer>;
  device: SocketDevice;
  /** Extra fields of the `auth` frame, read at each attempt (`session_id`, `tower_after`). */
  auth?: () => Record<string, unknown>;
  /** Whether the screen is in front, read at each attempt. */
  visible?: () => boolean;
  onMessage(message: ServerMessage): void;
  onState(state: SocketState, detail: { code: number | null; reason: string | null }): void;
  /** Any frame at all arrived, the `ping`s included: the line is alive. */
  onAlive?: () => void;
}

export interface LiveSocket {
  /** Close for good (the screen is leaving). */
  stop(): void;
  /** Ask for a fresh `hello` (back from the background). */
  sync(): void;
  /** Tell the server whether the screen is in front. */
  setVisible(visible: boolean): void;
  /** Drop the current attempt's wait and try now (the network came back). */
  reconnectNow(): void;
  state(): SocketState;
}

/** A WebSocket URL from an API base: `https://api.x` + path → `wss://api.x/path`. */
export function socketUrl(apiBase: string, path: string): string {
  const base = apiBase.replace(/\/+$/, '');
  const ws = base.replace(/^http(s?):\/\//i, (_m, s: string) => `ws${s ? 's' : ''}://`);
  return `${ws}${path.startsWith('/') ? path : `/${path}`}`;
}

export function openLiveSocket(o: SocketOptions, env: SocketEnvironment): LiveSocket {
  let current: SocketLike | null = null;
  let state: SocketState = 'connecting';
  let stopped = false;
  let failures = 0;
  let retry: unknown = null;
  let helloTimer: unknown = null;
  let watchdog: unknown = null;
  let heartbeatS = DEFAULT_HEARTBEAT_S;
  let attempt = 0;

  const setState = (next: SocketState, code: number | null = null, reason: string | null = null) => {
    if (next === state && next !== 'reconnecting') return;
    state = next;
    o.onState(next, { code, reason });
  };

  const clear = (handle: unknown) => {
    if (handle !== null) env.clearTimeout(handle);
  };

  const send = (frame: Record<string, unknown>) => {
    try {
      current?.send(JSON.stringify(frame));
    } catch {
      /* a socket mid-close: the next attempt resyncs */
    }
  };

  const armWatchdog = () => {
    clear(watchdog);
    // Two missed pings and a margin: a half-open TCP (a phone that changed network)
    // never errors, so silence is the only sign.
    watchdog = env.setTimeout(() => {
      current?.close(CLOSE.SILENT, 'silent');
      drop(CLOSE.SILENT, 'silent');
    }, (heartbeatS * 2 + 10) * 1000);
  };

  const schedule = (ms: number) => {
    clear(retry);
    retry = env.setTimeout(() => {
      retry = null;
      void connect();
    }, ms);
  };

  /** The current socket is gone: decide whether and when to try again. */
  const drop = (code: number | null, reason: string | null) => {
    clear(helloTimer);
    clear(watchdog);
    helloTimer = null;
    watchdog = null;
    const was = current;
    current = null;
    if (was) {
      was.onopen = null;
      was.onmessage = null;
      was.onclose = null;
      was.onerror = null;
    }
    if (stopped) return;
    if (code !== null && FINAL_CLOSES.has(code)) {
      setState('closed', code, reason);
      return;
    }
    setState('reconnecting', code, reason);
    if (code !== null && PROMPT_CLOSES.has(code)) {
      failures = 0;
      schedule(200 + Math.round(env.random() * 400));
      return;
    }
    failures += 1;
    schedule(code === CLOSE.TOO_MANY ? TOO_MANY_PAUSE_MS : backoffMs(failures, env.random));
  };

  const connect = async () => {
    if (stopped) return;
    attempt += 1;
    const mine = attempt;
    let answer: TicketAnswer;
    try {
      answer = await o.ticket();
    } catch {
      answer = { ok: false, status: null };
    }
    if (stopped || mine !== attempt) return;
    if (!answer.ok) {
      if (answer.status !== null && FINAL_TICKET_STATUSES.has(answer.status)) {
        setState('closed', null, `ticket_${answer.status}`);
        return;
      }
      failures += 1;
      setState('reconnecting', null, answer.status === null ? 'network' : `ticket_${answer.status}`);
      const wait = answer.retryAfterS ? answer.retryAfterS * 1000 : backoffMs(failures, env.random);
      schedule(wait);
      return;
    }
    heartbeatS = answer.heartbeatS ?? heartbeatS;
    let socket: SocketLike;
    try {
      socket = env.open(answer.url);
    } catch {
      drop(null, 'open_failed');
      return;
    }
    current = socket;
    const ticket = answer.ticket;
    socket.onopen = () => {
      send({
        type: 'auth',
        ticket,
        device: o.device,
        visible: o.visible ? o.visible() : true,
        ...(o.auth ? o.auth() : {}),
      });
      helloTimer = env.setTimeout(() => {
        socket.close(CLOSE.PROTOCOL, 'no_hello');
        if (current === socket) drop(null, 'no_hello');
      }, HELLO_TIMEOUT_MS);
    };
    socket.onmessage = (ev) => {
      if (current !== socket) return;
      let frame: ServerMessage;
      try {
        frame = JSON.parse(String(ev.data)) as ServerMessage;
      } catch {
        return;
      }
      if (!frame || typeof frame.type !== 'string') return;
      armWatchdog();
      o.onAlive?.();
      if (frame.type === 'hello') {
        clear(helloTimer);
        helloTimer = null;
        failures = 0;
        if (typeof frame.heartbeat_s === 'number') heartbeatS = frame.heartbeat_s;
        setState('open');
      } else if (frame.type === 'ping') {
        send({ type: 'pong' });
        return;
      }
      o.onMessage(frame);
    };
    socket.onclose = (ev) => {
      if (current !== socket) return;
      drop(typeof ev?.code === 'number' ? ev.code : null, ev?.reason ? String(ev.reason) : null);
    };
    socket.onerror = () => {
      // `onclose` follows an error in both runtimes; deciding twice would double the
      // backoff. Nothing here.
    };
  };

  void connect();

  return {
    stop() {
      stopped = true;
      clear(retry);
      clear(helloTimer);
      clear(watchdog);
      const was = current;
      current = null;
      if (was) {
        was.onclose = null;
        was.onmessage = null;
        try {
          was.close(CLOSE.NORMAL, 'leaving');
        } catch {
          /* already closing */
        }
      }
      if (state !== 'closed') {
        state = 'closed';
        o.onState('closed', { code: CLOSE.NORMAL, reason: 'leaving' });
      }
    },
    sync() {
      if (state === 'open') send({ type: 'sync' });
    },
    setVisible(visible: boolean) {
      if (state === 'open') send({ type: 'visible', value: visible });
    },
    reconnectNow() {
      if (stopped || state === 'open' || state === 'closed') return;
      failures = 0;
      schedule(0);
    },
    state: () => state,
  };
}
