// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { devAuthBypassActive } from '@/lib/config';
import { internalPath } from '@/lib/internal-path';
import { validProvider } from '@/lib/providers';

/**
 * The «entrar con…» button, resolved on the server.
 *
 * It was `entrar/google.ts` and becomes a single one for all three (issue
 * #228). The body does not change: the only thing parameterised is the
 * `provider` handed to Better Auth. Three copies of this function would be
 * three places to fix the `returnHeaders` trap explained below.
 *
 * **The address `/entrar/google` is still the same**: a dynamic route serves it
 * just as well, so no existing link or form breaks.
 *
 * **Why it does not post straight to `/api/auth/sign-in/social`.** An HTML
 * `<form>` sends `application/x-www-form-urlencoded` and Better Auth 1.6 only
 * accepts `application/json`, so that POST dies with
 * `UNSUPPORTED_MEDIA_TYPE` before reaching the provider. Nobody had noticed
 * because in local `DEV_AUTH_BYPASS` hides the whole form: the failure only
 * showed up on turning it off, which is exactly the moment of a real deploy.
 *
 * It is resolved on the server and not with a `fetch` in the browser on
 * purpose: signing in is the last thing that should depend on the page's
 * JavaScript having loaded.
 */
export const POST: APIRoute = async (context) => {
  if (devAuthBypassActive) {
    return new Response('Auth disabled: DEV_AUTH_BYPASS is on', { status: 404 });
  }

  // **CONFIGURED and not merely known.** `validProvider` answers `null` both
  // for an invented name and for one of ours that is missing its credentials,
  // and the two answers have to be the same: registering the provider in Better
  // Auth is what decides whether it exists, and with no credentials it is not
  // registered. Without this, `signInSocial` would answer a plugin error that
  // ends in `/acceso-limitado`, i.e. accusing the account of whoever clicks of
  // a failure of our own configuration.
  const provider = validProvider(context.params.provider);
  if (!provider) {
    return new Response('Unknown provider', { status: 404 });
  }

  const form = await context.request.formData();
  const rawNext = form.get('next');
  // Validated, not inherited: `next` ends up in a redirection, and an absolute
  // URL —or one the browser can re-read as absolute— turns the login into an
  // open redirector borrowing its credibility. See internal-path.ts.
  const next = internalPath(typeof rawNext === 'string' ? rawNext : null, '/studio');

  try {
    // Imported here and not at the top, as session.ts and [...all].ts do: the
    // module opens a Postgres pool on load, and with the bypass on there may not
    // even be an AUTH_DATABASE_URL to give it.
    const { auth } = await import('@/lib/auth');
    // `returnHeaders` is NOT optional here. Better Auth returns the OAuth
    // `state` and the PKCE verifier as Set-Cookie on THIS response, and they are
    // what it compares on the way back from the provider. Keeping only the URL
    // —which is what the first version did— the browser arrives there without
    // those cookies and the callback dies with `state_mismatch`: an error that
    // looks like the provider's and is entirely ours.
    //
    // With Apple it weighs twice as much, and the reason it works is NOT the
    // one that sounds right. Its return is a POST from another origin
    // (`response_mode=form_post`), and a `SameSite=Lax` cookie —which is what
    // Better Auth emits— **does not travel on a cross-site POST**: Lax is a
    // top-level navigation with a SAFE method. Read on the callback of the
    // installed package (`dist/api/routes/callback.mjs`, 1.6.25): its FIRST
    // branch turns a POST into a 302 to the same URL as a GET, **before looking
    // at any state**, and it is that bounce —a top-level GET to our own
    // origin— that the cookie does ride on. `test_apple_meta_console.py` reads
    // that file and fails if an upgrade takes the bounce away, because the
    // symptom would be «no se puede entrar con Apple» in production: Apple
    // admits neither `localhost` nor HTTP, so this path has no rehearsal.
    const { headers, response } = await auth.api.signInSocial({
      returnHeaders: true,
      body: {
        provider,
        callbackURL: next,
        // We redirect ourselves, so those cookies can ride on the 302.
        disableRedirect: true,
      },
    });
    if (!response?.url) throw new Error('Better Auth no devolvió URL de autorización');

    const out = new Headers({ location: response.url });
    // `getSetCookie()` and not `get()`: there are several cookies and `get()`
    // joins them into one comma-separated string, which the browser discards.
    for (const cookie of headers.getSetCookie()) out.append('set-cookie', cookie);
    return new Response(null, { status: 302, headers: out });
  } catch (error) {
    // The reason rides in the query because there is no session yet to keep it
    // in, and it is shown as it is: the typical failure here is configuration
    // (a missing client id, or a return URL not registered with the provider)
    // and that is fixed by precisely whoever is reading it.
    const detail = error instanceof Error ? error.message : 'error desconocido';
    return context.redirect(`/login?error=${encodeURIComponent(detail)}`, 302);
  }
};
