// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';
import { DEFAULT_LOCALE, isLocale } from '@/lib/i18n';
import { panelUpstream } from '@/lib/spots-proxy';

/**
 * A spot's card on the studio's map, with the person's blocks applied.
 *
 * The public card (`/api/spots/[slug]`) carries no credential, so the photos and
 * tracks a blocked person left on somebody else's spot were still on it; this
 * one forwards the session token, and the API's restrictive policies (0121)
 * take them out — and answer 404 for a spot whose author this person blocked,
 * as the full sheet already did. `private, no-store`: it is one person's card.
 *
 * Under `panel/` and not beside `classify.ts`: a `[slug]` next to a literal
 * route would shadow nothing today and would the day a spot is called
 * «classify».
 */
export async function GET(context: APIContext): Promise<Response> {
  const asked = context.url.searchParams.get('locale');
  const locale = asked && isLocale(asked) ? asked : DEFAULT_LOCALE;
  const upstream = panelUpstream(context.params.slug, locale);
  const headers = { 'Cache-Control': 'private, no-store' };
  if (!upstream) return new Response(null, { status: 404, headers });
  const res = await fetch(`${API_URL}${upstream}`, {
    headers: { Authorization: `Bearer ${context.locals.session.token}` },
  });
  if (!res.ok) return new Response(null, { status: res.status, headers });
  return new Response(res.body, {
    status: 200,
    headers: { ...headers, 'Content-Type': 'application/json' },
  });
}
