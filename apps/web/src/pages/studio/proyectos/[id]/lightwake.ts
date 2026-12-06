// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';

/**
 * «Pensar ideas en Lightwake» (#615): the button POSTs here, never a link.
 *
 * Asks the API to freeze the brief under an opaque code and answers 303 to the
 * address it returns (Lightwake's host + the code, nothing else). The address is
 * the API's: it comes from the server's configuration and never from this request.
 * A failure comes back to the screen with a flag, never a half-opened tab.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function POST(context: APIContext): Promise<Response> {
  const { id = '' } = context.params;
  const back = `/studio/proyectos/${id}`;
  try {
    const out = await api.post<{ url: string }>(
      '/v1/lightwake/handoffs',
      { project_id: id },
      context.locals.session.token,
    );
    return context.redirect(out.url, 303);
  } catch {
    return context.redirect(`${back}?lightwake=failed`, 303);
  }
}
