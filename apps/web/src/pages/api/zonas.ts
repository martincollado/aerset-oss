// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL, devAuthBypassActive } from '@/lib/config';
import { askedLocale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { getSession } from '@/lib/session';

/**
 * The UAS zones of a viewport, to paint them in the wizard.
 *
 * It goes through the Astro server like everything else. Here there is also a
 * reason of its own: on the other side is servAIS, a third-party service WITH NO
 * reuse authorisation (README ADR-012), and having it behind our route is what
 * allows caching, capping and —if need be— switching it off from one place.
 */

/**
 * With no session there is no way through, and this is NOT a product
 * restriction: it is the bill.
 *
 * This route calls servAIS, of ENAIRE. Open to
 * the internet, a script in a loop can hammer it in our name and get all of us
 * blocked. Martin spotted it (2026-08-05) reading the pricing, not an
 * alert of ours — which is exactly the problem.
 *
 * The public shop window stays with the map's pins, which come out of our own
 * database and cost nothing per query. Everything that pays a third party per
 * request lives behind the account.
 */
/**
 * `context.locals.session` is filled in by the middleware ONLY under `/studio`,
 * so here it always came empty and this answered 401 **to whoever had signed in
 * too** — that is, the route was not closed to the anonymous, it was closed to
 * everybody, and with it the search box of `/studio/volar`. A 401 with the
 * session in place reads just like a 401 without it, hence nothing gave it away.
 *
 * The session is resolved here, the only thing that works outside `/studio`.
 */
async function noSession(context: APIContext): Promise<boolean> {
  if (devAuthBypassActive) return false;
  return !(await getSession(context))?.token;
}

/**
 * ## The locale travels, and it is NARROWED here rather than forwarded
 *
 * `GET /v1/geo/public/zones` takes `locale` as a query parameter since wave 82,
 * for the reason its own docstring gives: its one refusal —
 * `map_query.area_too_wide` — was written in `DEFAULT_LOCALE` while its sister
 * `/public/spots` had taken the reader's language since #226.
 *
 * Narrowed to the locales this site serves, which is the rule of the spot
 * panel's proxy (`pages/api/spots/[slug].ts`) word for word: the API folds an
 * unknown value in silence too, and narrowing it here is what keeps the value
 * that reaches `Cache-Control` bounded — forwarding it raw would let anyone mint
 * an unbounded number of cache entries for the same box. Bounded at two here, so
 * the ten-minute shared cache below at worst holds one entry per served language
 * for byte-identical payloads.
 *
 * **And what that parameter buys on THIS path is honest and small, said out loud
 * so nobody reads it as more.** The refusal's words do not reach the browser
 * through this route: the line below answers the catalogue's «not available» (in
 * the narrowed language, since #520) and throws the API's `detail` away, and the
 * island paints its own `fallo` copy. What travels
 * is the truthful URL — the day this proxy surfaces the refusal, the language is
 * already there — and the readers who do see those words today are the phone and
 * any direct caller of `api.lowlevel.studio`.
 */
export async function GET(context: APIContext): Promise<Response> {
  const q = context.url.searchParams;
  const locale = askedLocale(q.get('locale'));
  const t = copyFor(locale, 'placeSearch');
  if (await noSession(context)) return new Response(t.needAccount, { status: 401 });
  const res = await fetch(
    `${API_URL}/v1/geo/public/zones?north=${q.get('north')}&south=${q.get('south')}&east=${q.get('east')}&west=${q.get('west')}&locale=${locale}`,
  );
  if (!res.ok) return new Response(t.notAvailable, { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': 'application/json',
      // Ten minutes: the zones change from month to month, not from minute to
      // minute, and this avoids re-asking ENAIRE for every person looking at
      // the same piece of map.
      'Cache-Control': 'public, max-age=600',
      // No `Vary: Accept-Language` here, unlike the spot panel's proxy, and the
      // asymmetry is the decision: there the WORDS change with the locale, so a
      // shared cache may not serve one reader's copy to another. Here only the
      // refusal's words differ and a refusal is never cached — a 200 is ENAIRE's
      // geometry, which has no language in it. The locale is in the URL anyway,
      // so an intermediary keyed on the full address is already correct.
    },
  });
}
