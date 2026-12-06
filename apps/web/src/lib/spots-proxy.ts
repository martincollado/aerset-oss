// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What the two spot proxies forward to the API, written ONCE.
 *
 * There are two doors to the same API routes, and the difference between them
 * is the whole of the fix for App Review guideline 1.2 (2026-09-30):
 *
 *  - `/api/spots` and `/api/spots/[slug]` — the PUBLIC map (the home page's
 *    shop window). No credential is forwarded, ever, and the answer is shared:
 *    `public, max-age=30, s-maxage=60`, cached by Cloud CDN at the edge.
 *  - `/studio/api/spots` and `/studio/api/spots/panel/[slug]` — the studio's
 *    community map. Behind the session gate, so the middleware has already
 *    resolved `locals.session`, and the session token IS forwarded: the API
 *    binds the viewer and the restrictive policies of 0121 take out the authors
 *    that person blocked. The answer is `no-store` (the whole private area is,
 *    `security.ts`), because it is filtered for one person.
 *
 * Why two doors and not one that forwards the cookie when there is one: Cloud
 * CDN keys on the URL and does not look at the `Cookie` of the request, so a
 * shared copy warmed by an anonymous visitor would be served to the person who
 * blocked somebody — the block silently undone at the edge. A response that
 * says `Vary: Cookie` is not cached by Cloud CDN at all (`infra/gcp/lb-cdn.sh`),
 * which would cost the public map its edge cache. Two addresses is the shape
 * that keeps both properties, and the studio host is where the cookie lives
 * anyway (`APP_HOST_SPLIT`).
 *
 * No imports, so `node --test` reads it and a browser bundle could.
 */

/** The query parameters a viewport or a filter may carry; nothing else is forwarded. */
export const FORWARDED_PARAMS = ['north', 'south', 'east', 'west', 'difficulty', 'drone_type'];

/**
 * The API path and query for a list of spots.
 *
 * `format=map` is the COMPACT answer the clustered maps read (issue #299): rows
 * of five values, no 500 cap, `MAP_CEILING` in the API. Anything else is the
 * original object list, byte for byte. Only the one known value is honoured,
 * so the parameter cannot mint cache entries of its own.
 */
export function spotsUpstream(incoming: URLSearchParams): string {
  const params = new URLSearchParams();
  for (const key of FORWARDED_PARAMS) {
    const value = incoming.get(key);
    if (value) params.set(key, value);
  }
  const path = incoming.get('format') === 'map' ? '/v1/public/spots/map' : '/v1/public/spots';
  return `${path}?${params}`;
}

/**
 * The API path of a spot's card, or `null` for a slug that is not one.
 *
 * The slug arrives from a URL a person can edit; a value with a `/` or a `?` in
 * it would be a request to another route of the API — with the person's token,
 * on the studio door. A slug is what `slugify` produces: lowercase letters,
 * digits and hyphens (python-slugify, `routes/spots.py::_unique_slug`).
 *
 * The locale is narrowed by the caller against the locales the site serves
 * (the API folds an unknown one in silence too); forwarding it raw would let
 * anyone mint an unbounded number of cache entries for the same card.
 */
export function panelUpstream(slug: string | undefined, locale: string): string | null {
  if (!slug || !/^[a-z0-9-]+$/.test(slug)) return null;
  return `/v1/public/spots/${slug}/panel?locale=${encodeURIComponent(locale)}`;
}
