// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';
import { spotsUpstream } from '@/lib/spots-proxy';

/**
 * The studio's community map, with the person's blocks applied.
 *
 * The same API routes as the public `/api/spots` (the list and the compact map),
 * asked WITH the session token: the API binds the viewer, and the restrictive
 * policies of migration 0121 take out the spots of every author this person
 * blocked (App Review guideline 1.2). Without it the studio map kept a blocked
 * author's pins, and opening one said «No encontrado».
 *
 * Behind the session gate (`/studio`), so `locals.session` is already resolved
 * and there is no second lookup here. The answer is `private, no-store`: it is
 * filtered for one person, and a copy stored before they blocked somebody would
 * show that author again. `lib/spots-proxy.ts` says why this is a second address
 * and not the public proxy reading the cookie.
 *
 * The API's status travels as it comes: the map already reads a non-200 as
 * «could not load», never as an empty map.
 */
export async function GET(context: APIContext): Promise<Response> {
  const upstream = await fetch(`${API_URL}${spotsUpstream(context.url.searchParams)}`, {
    headers: { Authorization: `Bearer ${context.locals.session.token}` },
  });
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'private, no-store' },
  });
}
