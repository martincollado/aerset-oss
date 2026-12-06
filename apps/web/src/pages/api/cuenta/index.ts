// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { auth } from '@/lib/auth';
import { devAuthBypassActive } from '@/lib/config';
import { errorMessage } from '@/lib/forms';
import { getSession } from '@/lib/session';

/**
 * Deleting the account of whoever asks for it.
 *
 * ## Why it also closes the session here
 *
 * The API takes the `session` row with it by CASCADE, so the token is dead at
 * that very moment. But the COOKIE is still in the browser, and a cookie
 * pointing at a session that does not exist is the class of state that produces
 * half-drawn screens and redirection loops. It is deleted explicitly so that
 * what is left in the browser is what was left in the database: nothing.
 *
 * It is done afterwards and without letting a failure here cover the result: if
 * the deletion went well, the answer is 204 even if clearing the cookie fails.
 *
 * ## And why this is a DELETE and not a form
 *
 * It is the exception to the studio's rule. A POST to the page itself would have
 * to render it afterwards, and by then there is no session with which to render
 * anything. The island calls here and takes the person away.
 */
export async function DELETE(context: APIContext): Promise<Response> {
  // `locals.session` is only filled in by the middleware under `/studio`, so
  // here it has to be resolved by hand. It cost a silent 401 to find out.
  const session = await getSession(context);
  const token = session?.token;
  if (!token) return new Response('No autorizado', { status: 401 });

  if (devAuthBypassActive) {
    // The development session is synthetic and its tenant is seeded: letting
    // this go ahead would wipe the local database of whoever is working.
    return new Response(
      JSON.stringify({ detail: 'Sesión de desarrollo: no hay cuenta real que borrar.' }),
      { status: 409, headers: { 'Content-Type': 'application/json' } },
    );
  }

  try {
    await api.del('/v1/account', token);
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, 'es', 'No se pudo borrar la cuenta');
    return new Response(JSON.stringify({ detail }), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  try {
    const { headers } = await auth.api.signOut({
      headers: context.request.headers,
      returnHeaders: true,
    });
    return new Response(null, { status: 204, headers });
  } catch {
    // The account is gone; the cookie expires alone and points at nothing.
    return new Response(null, { status: 204 });
  }
}
