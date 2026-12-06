// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';
import { spotsUpstream } from '@/lib/spots-proxy';

/**
 * The public map's data, proxied.
 *
 * Public and unauthenticated on purpose — this is the endpoint the shop-window
 * map calls on every pan. It still goes through us rather than letting the
 * browser talk to the API directly, for the same reason every other studio
 * route does: the API's origin is not published, and keeping one door means one
 * place to rate-limit the day somebody points a script at it.
 *
 * **It forwards NO credential, and that is what lets it be shared.** The
 * studio's community map, which must apply the viewer's blocks (0121, App
 * Review 1.2), asks `/studio/api/spots` instead — see `lib/spots-proxy.ts` for
 * why that is a second address and not a cookie read here.
 *
 * The bbox is passed through untouched. Validating it here as well as in the
 * API would be two places to keep a rule that already fails closed upstream
 * (`Rectángulo de búsqueda no válido`).
 */
export async function GET(context: APIContext): Promise<Response> {
  const upstream = await fetch(`${API_URL}${spotsUpstream(context.url.searchParams)}`);
  const body = await upstream.text();

  return new Response(body, {
    status: upstream.status,
    headers: {
      'Content-Type': 'application/json',
      // Pins change when somebody adds a spot, which is rare, but a stale map
      // is a map that hides the thing the last person just contributed. A short
      // shared cache absorbs a pan-and-zoom session without hiding new work.
      'Cache-Control': 'public, max-age=30, s-maxage=60',
    },
  });
}
