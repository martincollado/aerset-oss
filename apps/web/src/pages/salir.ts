// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { devAuthBypassActive } from '@/lib/config';

/**
 * Signing out. POST, never GET.
 *
 * An `<a href="/salir">` looks simpler and is a security hole: any
 * `<img src="https://lowlevel.now/salir">` on another page signs out whoever
 * visits it. Worse, browsers and link scanners follow GETs on their own, so the
 * session would drop without anybody touching anything. That is why it is a
 * form, and why Astro checks the `Origin` — the same CSRF protection that
 * already covers the studio's mutations.
 *
 * It is resolved on the server, just like `entrar/[provider].ts`: signing out is
 * the last thing that should depend on the page's JavaScript having loaded.
 */
export const POST: APIRoute = async (context) => {
  // With the bypass there is no cookie to delete: the session is synthesised on
  // every request. It goes to the home page instead of pretending anything did.
  if (devAuthBypassActive) {
    return context.redirect('/', 303);
  }

  // Imported here and not at the top, same as in session.ts and
  // entrar/[provider].ts: the module opens a Postgres pool on load.
  const { auth } = await import('@/lib/auth');

  // `returnHeaders` is what brings the Set-Cookie that DELETES the session
  // cookie. Without it the session row is revoked in the database but the
  // browser keeps the cookie: the user "signs out", comes back, and the studio
  // answers a 401 on every screen instead of sending them cleanly to the login.
  const { headers } = await auth.api.signOut({
    headers: context.request.headers,
    returnHeaders: true,
  });

  // 303 and not 302: it forces the browser to turn the POST into a GET. With
  // 302 some clients re-send the POST to the destination, here the home page.
  const response = context.redirect('/', 303);
  for (const cookie of headers.getSetCookie()) {
    response.headers.append('set-cookie', cookie);
  }
  return response;
};
