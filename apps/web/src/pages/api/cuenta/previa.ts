// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { getSession } from '@/lib/session';

/**
 * What the deletion will take with it, so it can be shown beforehand.
 *
 * It goes through here and not straight to the API by the repo's rule: the
 * browser never talks to the API, because the session token lives on the server
 * and the API's origin is not published.
 */
export async function GET(context: APIContext): Promise<Response> {
  // `locals.session` is only filled in by the middleware under `/studio`, so
  // here it has to be resolved by hand. It cost a silent 401 to find out.
  const session = await getSession(context);
  const token = session?.token;
  if (!token) return new Response('No autorizado', { status: 401 });

  try {
    const previa = await api.get('/v1/account/deletion-preview', token);
    return new Response(JSON.stringify(previa), {
      headers: { 'Content-Type': 'application/json' },
    });
  } catch {
    return new Response('No disponible', { status: 502 });
  }
}
