// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import {
  DEFAULT_LOCALE,
  isLocale,
  LOCALE_COOKIE,
  LOCALE_COOKIE_DAYS,
  localizedPath,
  pathIn,
} from '@/lib/i18n';
import { internalPath } from '@/lib/internal-path';

/**
 * CHOOSING A LANGUAGE, on the public web. One act: it remembers and it navigates.
 *
 * Issue **#226**, wave 81. It is what every option of the language selector links
 * to, and what the offer band's two buttons link to — the accept and the dismiss
 * alike, which is the point of it being one endpoint: «I want English» and «I am
 * staying in Castellano» are the same act with two arguments, and writing them as
 * two mechanisms is how one of them ends up not recording anything.
 *
 * ## GET and not POST, decided and not inherited
 *
 * `/salir` is a POST and its header explains why: an `<img src="/salir">` on
 * anybody's page would end a session, and scanners follow GETs on their own. The
 * question is what a stranger's click COSTS, and here it costs the reading
 * language of one browser, undone by one more click, with nothing deleted, nothing
 * bought and no session touched. A link scanner that walks every option ends up
 * setting a cookie on a client that has no reader.
 *
 * What a GET buys is the reason to prefer it: **the switcher works with no
 * JavaScript at all.** The alternative is a form per option, or a click handler
 * writing `document.cookie` — which would need the cookie to be readable by
 * scripts, and would silently do nothing on a page whose islands have not
 * hydrated. A language switch that depends on hydration is a language switch that
 * fails for exactly the reader who is having the worst time of it.
 *
 * The links carry `rel="nofollow"`, because this address is not the canonical way
 * to reach a translated page — `<link rel="alternate" hreflang>` is, and it has
 * not moved.
 *
 * ## `next` goes through `internalPath`, and by hand it was already WRONG
 *
 * The first version of this file wrote the obvious check —
 * `startsWith('/') && !startsWith('//')` — and `test_internal_redirect.py` caught
 * it, which is exactly what that guard exists for: review #160 measured in a real
 * browser that the loose check lets through `/\evil.com`, `/<TAB>/evil.com` and
 * `/<LF>/evil.com`, all of which a browser re-reads as `http://evil.com/`. This
 * endpoint is linked from the chrome of every marketing page, so by hand it would
 * have been an open redirector on all of them. There is ONE validator (issue #220)
 * and this goes through it.
 *
 * And it is not taken at its word either: what is honoured is the `next` path
 * **rendered in the chosen language** (`pathIn`), so pressing «English» from a
 * page that has no English version lands on the Spanish one it already was, with
 * the choice recorded — and never on a 404.
 */
export const GET: APIRoute = (context) => {
  const asked = context.params.locale ?? '';
  // An unknown language writes NOTHING and goes to the default home. It can only
  // be a hand-typed address or a stale link; refusing loudly would be a 404 over
  // a question that has a perfectly good answer, and writing the value would put
  // whatever arrived in the cookie the middleware redirects on.
  if (!isLocale(asked)) return context.redirect(pathIn(DEFAULT_LOCALE, '/'), 302);

  const safe = internalPath(context.url.searchParams.get('next'), '/');
  // The path is stripped of whatever language prefix it arrived with before being
  // rendered in the chosen one: the switcher links from an English page carry
  // `next=/en/precios`, and `pathIn` answers about the unprefixed address.
  const target = pathIn(asked, localizedPath(DEFAULT_LOCALE, safe));

  context.cookies.set(LOCALE_COOKIE, asked, {
    path: '/',
    // Nothing in the browser reads it: what redirects on it is the middleware.
    httpOnly: true,
    // `Lax` and not `Strict`, the same argument the `?ref=` cookie writes down:
    // arriving from a search engine or coming back from Google's sign-in is a
    // top-level navigation, and `Strict` would drop the choice at the one moment
    // it has to be read.
    sameSite: 'lax',
    secure: context.url.protocol === 'https:',
    maxAge: LOCALE_COOKIE_DAYS * 24 * 60 * 60,
  });

  // 302 and not 301: the choice is a person's and it changes. A 301 would be
  // cached by the browser and would keep sending them to the same place after
  // they chose otherwise.
  return context.redirect(target, 302);
};
