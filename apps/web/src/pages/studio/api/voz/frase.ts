// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward } from './_forward';

/**
 * `POST {reason, facts, locale, style}` → one announcer phrase as `audio/mpeg`.
 * The API composes the words itself and refuses anything else (422).
 */
export const POST: APIRoute = async ({ locals, request }) =>
  forward('/v1/live/voice/speak', locals.session.token, {
    method: 'POST',
    body: await request.text(),
    json: true,
  });
