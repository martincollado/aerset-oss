// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { ApiError, api, type LiveSocketTicket } from '@/lib/api';
import { PUBLIC_API_URL } from '@/lib/config';
import { errorMessage } from '@/lib/forms';
import type { Locale } from '@/lib/i18n';
import { NOT_ENABLED } from '@/lib/live';
import { normalizeCode } from '@/lib/live-scan';
import { socketUrl } from '@/lib/live-socket';

/**
 * «Rodando» (#341): the live view's door to the API.
 *
 * Same reason as `trafico.ts` beside it: the CSP is `connect-src 'self'` and the
 * browser holds no bearer, so the island asks HERE and this asks the API with the
 * session's token. It adds nothing and decides nothing — it forwards.
 *
 * - `GET ?shoot=&what=live|checklist|session` → the live answer (polled every
 *   `refresh_s`), the checklist by phase, and the open session (`{session: null}`
 *   when there is none).
 * - `GET ?shoot=&what=piece&code=` → the piece a scanned label names (#371), to say
 *   WHICH piece is not assigned to the shoot; another studio's code is a 404 like a
 *   code nobody has. The code is folded and checked for shape before it goes into a
 *   path.
 * - `POST {action, shoot, …}` → `start`, `event` (an alert said or a mark, with the
 *   DEVICE's `occurred_at`), `end`, `tick` (a mark with no session open, through
 *   the checklist screen's own route), `kit` (#371: one «está aquí» line per
 *   assigned piece, idempotent, answering the checklist) and `socket` (ADR-059: a
 *   one-minute ticket for the live WebSocket, answered WITH the socket's URL on the
 *   API's public host — the browser opens it there, since this server cannot proxy
 *   a WebSocket; the ticket is the only thing that crosses, never the session).
 * - `GET ?shoot=&what=read&session=` → one session by id: the device that did not
 *   press «Terminar» reads the proposal while its socket is down.
 *
 * ## What a failure answers
 *
 * The API's status with its sentence (`{detail, code}`), so the screen can say
 * WHY — a 403 from these routes is `live.not_enabled` (the switch per account) and
 * is painted as the explanation, not as an error. When the API does not answer at
 * all this is **502 with no body**: the screen's signal that the signal is gone,
 * which it says as «Sin datos desde las HH:MM» and never as an empty sky.
 *
 * Ids are checked for SHAPE before they go into a path — a value with a `/` would
 * be a request to another API route with this person's token.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const STATES = new Set(['TODO', 'DONE', 'N_A']);
const NO_STORE = { 'Cache-Control': 'no-store' };

function failure(e: unknown, locale: Locale): Response {
  if (e instanceof ApiError) {
    return Response.json(
      { detail: errorMessage(e, locale), code: e.status === 403 ? NOT_ENABLED : null },
      { status: e.status, headers: NO_STORE },
    );
  }
  return new Response(null, { status: 502, headers: NO_STORE });
}

function bad(): Response {
  return new Response(null, { status: 400, headers: NO_STORE });
}

export const GET: APIRoute = async ({ locals, url }) => {
  const shoot = url.searchParams.get('shoot') ?? '';
  const what = url.searchParams.get('what') ?? '';
  if (!UUID.test(shoot)) return bad();
  if (what === 'piece') {
    const code = normalizeCode(url.searchParams.get('code'));
    if (!code) return bad();
    try {
      const body = await api.get<unknown>(`/v1/equipment/by-code/${code}`, locals.session.token);
      return Response.json(body, { headers: NO_STORE });
    } catch (e) {
      return failure(e, locals.session.locale);
    }
  }
  const path =
    what === 'live'
      ? `/v1/shoots/${shoot}/live`
      : what === 'checklist'
        ? `/v1/shoots/${shoot}/live/checklist`
        : what === 'session'
          ? `/v1/shoots/${shoot}/sessions/active`
          : what === 'read' && UUID.test(url.searchParams.get('session') ?? '')
            ? `/v1/shoots/${shoot}/sessions/${url.searchParams.get('session')}`
            : null;
  if (!path) return bad();
  try {
    const body = await api.get<unknown>(path, locals.session.token);
    return Response.json(body, { headers: NO_STORE });
  } catch (e) {
    return failure(e, locals.session.locale);
  }
};

export const POST: APIRoute = async ({ locals, request }) => {
  let input: Record<string, unknown>;
  try {
    input = (await request.json()) as Record<string, unknown>;
  } catch {
    return bad();
  }
  const shoot = typeof input.shoot === 'string' ? input.shoot : '';
  if (!UUID.test(shoot)) return bad();
  const token = locals.session.token;
  const session = typeof input.session === 'string' ? input.session : '';
  try {
    switch (input.action) {
      case 'start':
        return Response.json(await api.post(`/v1/shoots/${shoot}/sessions`, {}, token), {
          status: 201,
          headers: NO_STORE,
        });
      case 'event': {
        if (!UUID.test(session) || typeof input.event !== 'object' || input.event === null) {
          return bad();
        }
        const body = await api.post(
          `/v1/shoots/${shoot}/sessions/${session}/events`,
          input.event,
          token,
        );
        return Response.json(body, { status: 201, headers: NO_STORE });
      }
      case 'end':
        if (!UUID.test(session)) return bad();
        return Response.json(
          await api.post(`/v1/shoots/${shoot}/sessions/${session}/end`, {}, token),
          { headers: NO_STORE },
        );
      case 'socket': {
        const device = input.device === 'tablet' || input.device === 'phone' ? input.device : 'web';
        const ticket = await api.post<LiveSocketTicket>(
          `/v1/shoots/${shoot}/live/socket`,
          { device },
          token,
        );
        return Response.json(
          {
            ticket: ticket.ticket,
            url: socketUrl(PUBLIC_API_URL, ticket.path),
            heartbeat_s: ticket.heartbeat_s,
          },
          { headers: NO_STORE },
        );
      }
      case 'kit':
        return Response.json(await api.post(`/v1/shoots/${shoot}/live/checklist/kit`, {}, token), {
          headers: NO_STORE,
        });
      case 'tick': {
        const item = typeof input.item === 'string' ? input.item : '';
        const state = typeof input.state === 'string' ? input.state : '';
        if (!UUID.test(item) || !STATES.has(state)) return bad();
        const body = await api.patch(
          `/v1/shoots/${shoot}/operational-checklist/items/${item}?state=${state}`,
          {},
          token,
        );
        return Response.json(body, { headers: NO_STORE });
      }
      default:
        return bad();
    }
  } catch (e) {
    return failure(e, locals.session.locale);
  }
};
