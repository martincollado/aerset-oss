// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» in real time (ADR-059): the web's door to the SHARED live socket.
 *
 * The connection — the frames, the ticket → `auth` → `hello` sequence, the watchdog
 * and the reconnection with backoff — lives once, in `packages/live-core/socket.ts`,
 * because the phone opens the same socket on the same shoot and both must behave
 * alike. What stays here is what only the browser has: its WebSocket, its timers, and
 * the ticket asked through OUR route (`/studio/api/rodando`, the session's BFF), which
 * answers the URL of the API's own host (`PUBLIC_API_URL`).
 */

import type {
  SocketEnvironment,
  SocketLike,
  TicketAnswer,
} from '../../../../packages/live-core/socket.ts';

export {
  backoffMs,
  CLIENT_MESSAGES,
  CLOSE,
  DEVICES,
  FINAL_CLOSES,
  FIRST_CONNECT_GRACE_MS,
  type LiveSocket,
  openLiveSocket,
  SERVER_MESSAGES,
  type ServerMessage,
  type SocketDevice,
  type SocketEnvironment,
  type SocketLike,
  type SocketOptions,
  type SocketState,
  socketCovers,
  socketUrl,
  type TicketAnswer,
} from '../../../../packages/live-core/socket.ts';

/** The browser's world: its WebSocket and its timers. */
export function browserSocketEnvironment(): SocketEnvironment {
  return {
    open: (url) => new WebSocket(url) as unknown as SocketLike,
    setTimeout: (fn, ms) => window.setTimeout(fn, ms),
    clearTimeout: (handle) => window.clearTimeout(handle as number),
    now: () => Date.now(),
    random: () => Math.random(),
  };
}

/** A ticket through the BFF: `{ticket, url, heartbeat_s}` or the API's status. */
export async function askTicket(
  shootId: string,
  device: 'web' | 'phone' | 'tablet',
): Promise<TicketAnswer> {
  let res: Response;
  try {
    res = await fetch('/studio/api/rodando', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'socket', shoot: shootId, device }),
    });
  } catch {
    return { ok: false, status: null };
  }
  if (!res.ok) {
    const after = Number(res.headers.get('Retry-After'));
    return {
      ok: false,
      // A 502 from our route is the API not answering: as good as no network.
      status: res.status === 502 || res.status === 504 ? null : res.status,
      retryAfterS: Number.isFinite(after) && after > 0 ? after : null,
    };
  }
  try {
    const body = (await res.json()) as { ticket?: string; url?: string; heartbeat_s?: number };
    if (!body.ticket || !body.url) return { ok: false, status: res.status };
    return { ok: true, ticket: body.ticket, url: body.url, heartbeatS: body.heartbeat_s };
  } catch {
    return { ok: false, status: res.status };
  }
}
