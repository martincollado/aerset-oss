// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward, NO_STORE } from '../voz/_forward';

/**
 * Rodando's TOWER (#372): the log of the crew's channel, a call, a chat line, presence.
 *
 * Same reason as `rodando.ts` and `voz/*`: the CSP is `connect-src 'self'` and the
 * browser holds no bearer, so the island asks HERE and this asks the API with the
 * session's token. It adds nothing and decides nothing — the API's status and body
 * travel back as they came (the island reads the refusal's `code`), and a dead API is
 * 502 with no body.
 *
 * - `GET ?shoot=&session=[&after=]` → `GET /v1/shoots/{s}/sessions/{x}/messages`.
 * - `POST {action:'send', shoot, session, message}` → `POST …/messages`.
 * - `POST {action:'share', shoot, session, message_id}` → `POST …/shared-answers` — a
 *   «Preguntar» answer of mine, shared with the crew (the API reads its words).
 * - `POST {action:'presence', shoot, session, state}` → `POST …/presence` — also what
 *   `navigator.sendBeacon` sends when the page goes away.
 *
 * Ids are checked for SHAPE before they go into a path: a value with a `/` would be a
 * request to another API route with this person's token.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function bad(): Response {
  return new Response(null, { status: 400, headers: NO_STORE });
}

function base(shoot: unknown, session: unknown): string | null {
  if (typeof shoot !== 'string' || typeof session !== 'string') return null;
  if (!UUID.test(shoot) || !UUID.test(session)) return null;
  return `/v1/shoots/${shoot}/sessions/${session}`;
}

export const GET: APIRoute = async ({ locals, url }) => {
  const path = base(url.searchParams.get('shoot'), url.searchParams.get('session'));
  if (!path) return bad();
  const after = url.searchParams.get('after');
  if (after !== null && !UUID.test(after)) return bad();
  return forward(`${path}/messages${after ? `?after=${after}` : ''}`, locals.session.token, {
    method: 'GET',
  });
};

export const POST: APIRoute = async ({ locals, request }) => {
  let input: Record<string, unknown>;
  try {
    input = (await request.json()) as Record<string, unknown>;
  } catch {
    return bad();
  }
  const path = base(input.shoot, input.session);
  if (!path) return bad();
  const token = locals.session.token;
  switch (input.action) {
    case 'send': {
      if (typeof input.message !== 'object' || input.message === null) return bad();
      return forward(`${path}/messages`, token, {
        method: 'POST',
        body: JSON.stringify(input.message),
        json: true,
      });
    }
    case 'share': {
      if (typeof input.message_id !== 'string' || !UUID.test(input.message_id)) return bad();
      return forward(`${path}/shared-answers`, token, {
        method: 'POST',
        body: JSON.stringify({ message_id: input.message_id }),
        json: true,
      });
    }
    case 'presence': {
      if (input.state !== 'here' && input.state !== 'left') return bad();
      return forward(`${path}/presence`, token, {
        method: 'POST',
        body: JSON.stringify({ state: input.state }),
        json: true,
      });
    }
    default:
      return bad();
  }
};
