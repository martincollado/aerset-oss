// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» in real time (ADR-059): the screen's ONE live WebSocket, as a hook.
 *
 * Opens the shoot's socket (`lib/live-socket.ts` over `packages/live-core/socket.ts`)
 * with a ticket the BFF signs, hands every frame to the screen through `on`, and says
 * where it stands. The screen's rule, the owner's: while `state` is `open` NOTHING
 * polls — the session, the checklist, the tower, the videos, who is watching and the
 * forecast, the NOTAM and the traffic the server refreshes, all arrive here — and only
 * while it is not may the screen fall back to polling, which it stops at the next
 * `hello` (a full resync).
 *
 * The tab going to the background KEEPS the socket (a crew call still arrives and is
 * said) and tells the server, which stops computing the forecast and the traffic for a
 * screen nobody looks at; back in front, the server resyncs it. The network coming
 * back tries at once instead of waiting out the backoff.
 */

import { useEffect, useRef, useState } from 'react';
import type {
  LiveWatcher,
  SocketChecklistPush,
  SocketFeedPush,
  SocketHello,
  SocketPresencePush,
  SocketSessionPush,
} from '@/lib/live';
import {
  askTicket,
  browserSocketEnvironment,
  FIRST_CONNECT_GRACE_MS,
  type LiveSocket,
  openLiveSocket,
  type ServerMessage,
  type SocketState,
  socketCovers,
} from '@/lib/live-socket';
import type { SocketVideosPush } from '@/lib/preflight-video';
import type { SocketTowerPush } from '@/lib/tower';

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
  /** Who has «Rodando» open on this shoot, as the last push said. */
  watchers: LiveWatcher[];
  /** When the socket last became `open` (ms), or `null` if it never did. */
  openSince: number | null;
  /**
   * The socket covers what the fallback would poll (`socketCovers`): the screen's
   * rule is «no polling while this is true».
   */
  covering: boolean;
}

interface Options {
  shootId: string;
  device: 'web' | 'phone' | 'tablet';
  /** `false` = no socket at all (a frozen fixture, an account without the switch). */
  enabled: boolean;
  /** Extra `auth` fields read at each attempt: the session it holds, the tower's cursor. */
  auth: () => Record<string, unknown>;
  on: LiveSocketHandlers;
  /** Any frame arrived (the `ping`s too): the line is alive. */
  onAlive?: () => void;
}

export function useLiveSocket(o: Options): LiveSocketStatus {
  const [state, setState] = useState<SocketState>(o.enabled ? 'connecting' : 'closed');
  const [watchers, setWatchers] = useState<LiveWatcher[]>([]);
  const [openSince, setOpenSince] = useState<number | null>(null);
  const opts = useRef(o);
  opts.current = o;
  const socket = useRef<LiveSocket | null>(null);
  const [graceOver, setGraceOver] = useState(false);

  // biome-ignore lint/correctness/useExhaustiveDependencies: another shoot is another socket.
  useEffect(() => {
    if (!o.enabled) {
      setState('closed');
      return;
    }
    setOpenSince(null);
    setGraceOver(false);
    const grace = window.setTimeout(() => setGraceOver(true), FIRST_CONNECT_GRACE_MS);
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
          // `bye` and anything newer: the socket module already acted on what matters.
          break;
      }
    };
    const live = openLiveSocket(
      {
        ticket: () => askTicket(opts.current.shootId, opts.current.device),
        device: o.device,
        auth: () => opts.current.auth(),
        visible: () => document.visibilityState === 'visible',
        onMessage: dispatch,
        onAlive: () => opts.current.onAlive?.(),
        onState: (next) => {
          setState(next);
          if (next === 'open') setOpenSince(Date.now());
        },
      },
      browserSocketEnvironment(),
    );
    socket.current = live;
    const onVisibility = () => live.setVisible(document.visibilityState === 'visible');
    const onOnline = () => live.reconnectNow();
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('online', onOnline);
    return () => {
      window.clearTimeout(grace);
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('online', onOnline);
      live.stop();
      socket.current = null;
    };
  }, [o.enabled, o.shootId, o.device]);

  return {
    state,
    watchers,
    openSince,
    covering: socketCovers(state, openSince !== null, graceOver),
  };
}
