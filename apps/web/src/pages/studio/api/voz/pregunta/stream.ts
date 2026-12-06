// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward } from '../_forward';

/**
 * `POST` multipart (the same form as `pregunta.ts`) → «Preguntar» told AS IT HAPPENS:
 * `/v1/live/voice/ask/stream`'s Server-Sent Events, piped through untouched (the
 * upstream `Response.body` is handed straight on, never buffered). A refusal before
 * the stream opens — the switch, the rate, the quota — comes back with its status
 * and its problem+json, exactly as `pregunta.ts` passes it; a 404 tells the island
 * the API does not have the stream yet, and it asks the old way.
 */
export const POST: APIRoute = async ({ locals, request }) => {
  const form = await request.formData();
  const res = await forward('/v1/live/voice/ask/stream', locals.session.token, {
    method: 'POST',
    body: form,
  });
  if (res.headers.get('content-type')?.startsWith('text/event-stream')) {
    // No proxy may compress (and so hold) the frames, nor buffer them.
    res.headers.set('Cache-Control', 'no-cache, no-store, no-transform');
    res.headers.set('X-Accel-Buffering', 'no');
  }
  return res;
};
