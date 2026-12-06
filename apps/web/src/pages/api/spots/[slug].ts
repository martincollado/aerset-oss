// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';
import { DEFAULT_LOCALE, isLocale } from '@/lib/i18n';
import { panelUpstream } from '@/lib/spots-proxy';

/**
 * The card the map's panel opens.
 *
 * It goes through the Astro server and not straight to the API from the browser
 * for the same reason as everything else in this repo: the browser does not talk
 * to the API. There is no session to forward here —this endpoint is public on
 * purpose— and the day the panel needed to tell somebody with an account apart
 * (their blocks, 0121) it got a door of its own: `/studio/api/spots/panel/[slug]`,
 * `lib/spots-proxy.ts` says why.
 *
 * ## The locale travels, and it is NARROWED here rather than forwarded
 *
 * Since issue #226 the API translates a spot's stored slugs into words, so the
 * pin has to be opened in the same language the two spot forms offered those
 * terms in — a panel that kept answering Spanish would print «Ideal para puesta
 * de sol» at somebody who ticked «Best at sunset», i.e. one vocabulary shown two
 * ways, which is the #65 failure in miniature.
 *
 * What arrives is a query string on a public address, so it is checked against
 * the locales this site serves and anything else becomes the default. The API
 * folds an unknown value in silence too (`language.route_locale`); narrowing it
 * here as well is what keeps the value that reaches `Cache-Control` bounded —
 * forwarding it raw would let anyone mint an unbounded number of cache entries
 * for the same card.
 */
export async function GET(context: APIContext): Promise<Response> {
  const asked = context.url.searchParams.get('locale');
  const locale = asked && isLocale(asked) ? asked : DEFAULT_LOCALE;
  const upstream = panelUpstream(context.params.slug, locale);
  if (!upstream) return new Response('No disponible', { status: 404 });
  const res = await fetch(`${API_URL}${upstream}`);
  if (!res.ok) return new Response('No disponible', { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': 'application/json',
      // Short and shareable: the card changes when somebody uploads a photo or
      // rates it, so one minute absorbs the rush of tapping pins without
      // freezing the content.
      'Cache-Control': 'public, max-age=60',
      // The words change with the language, so a shared cache may not serve one
      // reader's copy to another's. The locale is in the URL, so an intermediary
      // keyed on the full address is already correct; this says it out loud for
      // one that is not.
      Vary: 'Accept-Language',
    },
  });
}
