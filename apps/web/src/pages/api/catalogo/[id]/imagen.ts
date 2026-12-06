// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { api } from '@/lib/api';
import { getSession } from '@/lib/session';

/**
 * The photo of a catalogue model, for the browser.
 *
 * The studio talks to the API **only from the server**, so an `<img>` tag cannot
 * point straight at it: it does not know its address and would not carry the
 * session token. This forwards the request with the session of whoever is
 * looking.
 *
 * Under `/api/`, which is one of the prefixes allowed on a tenant host — the
 * catalogue card lives in `/studio`, but a new prefix would be forgotten in
 * `hosts.ts` and would 404 on customer domains only.
 */
export const GET: APIRoute = async (context) => {
  const session = await getSession(context);
  if (!session) return new Response(null, { status: 401 });

  try {
    const res = await api.raw(`/v1/equipment-models/${context.params.id}/image`, session.token);
    if (!res.ok) return new Response(null, { status: res.status });
    return new Response(res.body, {
      status: 200,
      headers: {
        'content-type': res.headers.get('content-type') ?? 'image/png',
        // The object key changes on every upload, so this URL always serves
        // the same content and there is nothing to revalidate.
        'cache-control': 'public, max-age=31536000, immutable',
      },
    });
  } catch {
    return new Response(null, { status: 502 });
  }
};
