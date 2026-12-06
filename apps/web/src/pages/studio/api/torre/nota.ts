// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward, NO_STORE } from '../voz/_forward';

/**
 * Rodando's TOWER (#372): a push-to-talk voice note up, and its audio down.
 *
 * - `POST ?shoot=&session=` multipart (`audio`, `duration_ms`) → `POST …/voice-notes`.
 *   The form travels as the browser built it (its own boundary); the API validates
 *   every field — format, length, size.
 * - `GET ?shoot=&session=&id=` → `GET …/messages/{id}/audio`: the bytes with their type,
 *   or the API's refusal (`410 shoot_session.voice_note_expired` after 30 days).
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function path(url: URL): string | null {
  const shoot = url.searchParams.get('shoot') ?? '';
  const session = url.searchParams.get('session') ?? '';
  if (!UUID.test(shoot) || !UUID.test(session)) return null;
  return `/v1/shoots/${shoot}/sessions/${session}`;
}

export const POST: APIRoute = async ({ locals, request, url }) => {
  const base = path(url);
  if (!base) return new Response(null, { status: 400, headers: NO_STORE });
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return new Response(null, { status: 400, headers: NO_STORE });
  }
  return forward(`${base}/voice-notes`, locals.session.token, { method: 'POST', body: form });
};

export const GET: APIRoute = async ({ locals, url }) => {
  const base = path(url);
  const id = url.searchParams.get('id') ?? '';
  if (!base || !UUID.test(id)) return new Response(null, { status: 400, headers: NO_STORE });
  return forward(`${base}/messages/${id}/audio`, locals.session.token, { method: 'GET' });
};
