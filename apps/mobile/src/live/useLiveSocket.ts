// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { type AersetClient, apiBaseUrl } from '@/api/client';
import { socketTicket } from './api';
import {
  FIRST_CONNECT_GRACE_MS,
  type LiveSocket,
  openLiveSocket,
  type ServerMessage,
  type SocketEnvironment,
  type SocketLike,
  type SocketState,
  socketCovers,
  socketUrl,
  type TicketAnswer,
} from './core';
import type {
  LiveWatcher,
  SocketChecklistPush,
  SocketFeedPush,
  SocketHello,
  SocketPresencePush,
  SocketSessionPush,
  SocketTowerPush,
  SocketVideosPush,
} from './model';

/**
 * «Rodando» in real time on the phone (ADR-059): the screen's ONE live WebSocket.
 *
 * The connection itself — the ticket → `auth` → `hello` sequence, the replies to
 * `ping`, the watchdog and the reconnection with backoff — is the SHARED one
 * (`packages/live-core/socket.ts`, through `core.ts`), the same the web runs. What is
 * the phone's:
 *
 * - **The ticket goes through the typed client** (`socketTicket`), so the device
 *   credential that signs it is the one every call presents, renewed by the same
 *   pre-flight. A renewed token is simply the one the NEXT ticket is asked with: the
 *   server closes a socket after an hour (`RENEW`) and on a revoked device, and this
 *   reconnects with a fresh ticket.
 * - **iOS suspends an app in the background and its socket with it**, so on the way
 *   to the background the socket is CLOSED on purpose and on the way back it is opened
 *   again — and its first frame, `hello`, is the whole state: the resync is the
 *   reconnection. (The screen's banner says how long it was away.)
 * - The URL is this API's own host (`apiBaseUrl()`, `https` → `wss`).
 *
 * The screen's rule, the owner's: while `state` is `open` NOTHING polls; only while it
 * is not may the screen fall back to polling, which stops at the next `hello`.
 */

export interface LiveSocketHandlers {
  hello(h: SocketHello): void;
  session(m: SocketSessionPush): void;
  checklist(m: SocketChecklistPush): void;
  tower(m: SocketTowerPush): void;
  videos(m: SocketVideosPush): void;
  feed(m: SocketFeedPush): void;
  presence(m: SocketPresencePush): void;
}

export interface LiveSocketStatus {
  state: SocketState;
  watchers: LiveWatcher[];
  /**
   * The socket covers what the fallback would poll (`socketCovers`). Each return
   * to the foreground is a first connection again, with its grace: the `hello` of
   * the new socket is the resync.
   */
  covering: boolean;
}

/** React Native's world: its `WebSocket` and its timers. */
export function phoneSocketEnvironment(): SocketEnvironment {
  return {
    open: (url) => new WebSocket(url) as unknown as SocketLike,
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
    now: () => Date.now(),
    random: () => Math.random(),
  };
}

export function useLiveSocket(o: {
  client: AersetClient;
  shootId: string;
  device: 'phone' | 'tablet';
  /** `false` = no socket (a frozen fixture, the switch off, not ready yet). */
  enabled: boolean;
  /** Extra `auth` fields read at each attempt: the session it holds, the tower's cursor. */
  auth: () => Record<string, unknown>;
  on: LiveSocketHandlers;
  /** Any frame arrived (the `ping`s too): the line is alive. */
  onAlive?: () => void;
  /** The tests' world; the app's is `phoneSocketEnvironment()`. */
  environment?: SocketEnvironment;
}): LiveSocketStatus {
  const [state, setState] = useState<SocketState>(o.enabled ? 'connecting' : 'closed');
  const [watchers, setWatchers] = useState<LiveWatcher[]>([]);
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  const opts = useRef(o);
  opts.current = o;
  const socket = useRef<LiveSocket | null>(null);
  const [everOpen, setEverOpen] = useState(false);
  const [graceOver, setGraceOver] = useState(false);

  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      setForeground(next !== 'background');
      socket.current?.setVisible(next === 'active');
    });
    return () => sub.remove();
  }, []);

  const running = o.enabled && foreground;
  useEffect(() => {
    if (!running) {
      setState('closed');
      return;
    }
    setEverOpen(false);
    setGraceOver(false);
    const grace = setTimeout(() => setGraceOver(true), FIRST_CONNECT_GRACE_MS);
    const dispatch = (frame: ServerMessage) => {
      const on = opts.current.on;
      switch (frame.type) {
        case 'hello': {
          const hello = frame as unknown as SocketHello;
          setWatchers(hello.watchers);
          on.hello(hello);
          break;
        }
        case 'session':
          on.session(frame as unknown as SocketSessionPush);
          break;
        case 'checklist':
          on.checklist(frame as unknown as SocketChecklistPush);
          break;
        case 'tower':
          on.tower(frame as unknown as SocketTowerPush);
          break;
        case 'videos':
          on.videos(frame as unknown as SocketVideosPush);
          break;
        case 'live':
        case 'traffic':
          on.feed(frame as unknown as SocketFeedPush);
          break;
        case 'presence': {
          const push = frame as unknown as SocketPresencePush;
          setWatchers(push.watchers);
          on.presence(push);
          break;
        }
        default:
          break;
      }
    };
    const ticket = async (): Promise<TicketAnswer> => {
      const r = await socketTicket(opts.current.client, opts.current.shootId, opts.current.device);
      if (!r.ok) return { ok: false, status: r.status };
      return {
        ok: true,
        ticket: r.data.ticket,
        url: socketUrl(apiBaseUrl(), r.data.path),
        heartbeatS: r.data.heartbeat_s,
      };
    };
    const live = openLiveSocket(
      {
        ticket,
        device: opts.current.device,
        auth: () => opts.current.auth(),
        visible: () => AppState.currentState === 'active',
        onMessage: dispatch,
        onAlive: () => opts.current.onAlive?.(),
        onState: (next) => {
          setState(next);
          if (next === 'open') setEverOpen(true);
        },
      },
      opts.current.environment ?? phoneSocketEnvironment(),
    );
    socket.current = live;
    return () => {
      clearTimeout(grace);
      live.stop();
      socket.current = null;
    };
  }, [running]);

  return { state, watchers, covering: socketCovers(state, everOpen, graceOver) };
}
