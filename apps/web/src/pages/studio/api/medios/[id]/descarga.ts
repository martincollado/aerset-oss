// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward, UUID } from '../_forward';

/**
 * «Ver», «Reproducir» and «Descargar» of the library: ask the API for a signed URL
 * to the original — counted against the month's download cap — and send the
 * browser THERE (302). The bytes come from GCS, never from here (ADR-060).
 *
 * `?inline=1` is the player's (the same bytes, the same count). A refusal — the
 * month's downloads spent (402 `storage.downloads_exhausted`), a file that is no
 * longer there — goes back to the library with the API's sentence in `?error=`,
 * painted there as text. Works with JavaScript off.
 */
export const GET: APIRoute = async ({ locals, params, url }) => {
  if (!UUID.test(params.id ?? '')) return bad();
  const inline = url.searchParams.get('inline') === '1' ? 'true' : 'false';
  const res = await forward(
    `/v1/media/${params.id}/download?inline=${inline}`,
    locals.session.token,
    {
      method: 'GET',
    },
  );
  let body: { url?: string; detail?: string } = {};
  try {
    body = await res.json();
  } catch {
    body = {};
  }
  if (res.ok && body.url) {
    return new Response(null, {
      status: 302,
      headers: { Location: body.url, 'Cache-Control': 'no-store' },
    });
  }
  const back = new URL('/studio/biblioteca', url);
  back.searchParams.set('error', String(body.detail ?? res.statusText ?? res.status).slice(0, 400));
  return new Response(null, {
    status: 303,
    headers: { Location: `${back.pathname}${back.search}`, 'Cache-Control': 'no-store' },
  });
};
