// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward } from './_forward';

/**
 * Open an upload: `{filename, content_type, size_bytes}` → the API checks the quota,
 * reserves the bytes and answers the session URL the browser uploads to directly.
 * The studio's ORIGIN travels so the session accepts uploads from this page (CORS
 * of the resumable session); the API accepts only the origins it serves.
 */
export const POST: APIRoute = async ({ locals, request, url }) => {
  let body: string;
  try {
    body = JSON.stringify(await request.json());
  } catch {
    return bad();
  }
  return forward('/v1/media/uploads', locals.session.token, {
    method: 'POST',
    body,
    json: true,
    headers: { 'X-Studio-Origin': url.origin },
  });
};
