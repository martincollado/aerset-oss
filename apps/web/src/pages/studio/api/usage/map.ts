// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';

/**
 * One map instantiation, reported by the browser.
 *
 * Counted here and not on the server render because the unit is the INSTANCE,
 * not the page: with view transitions on, a client-side navigation rebuilds the
 * map without any page render to hook, so counting renders would undercount
 * exactly the navigations the studio does most.
 *
 * The unit was chosen because Google billed per `new google.maps.Map()`.
 * `LocationMap.astro` — the shoot's airspace map — runs on MapLibre +
 * OpenFreeMap since issue #212, where there is no per-load bill at all, and it
 * still reports: **counting is not billing**. What this endpoint dimensions is
 * the VOLUME of the screen, which is what would have to be re-priced the day a
 * provider charges for it again, and what `map_budget` watches. The maps under
 * `/studio/spots` are the other callers.
 *
 * Always 204, whatever happens: the caller is `sendBeacon`, which cannot read a
 * response, and a failure to COUNT a map must never look like a failure to SHOW
 * one. A lost count is a slightly low number; a thrown error would be a broken
 * airspace view.
 */
export async function POST(context: APIContext): Promise<Response> {
  try {
    await api.post('/v1/tenant/usage/map-load', {}, context.locals.session.token);
  } catch {
    // Swallowed on purpose — see above.
  }
  return new Response(null, { status: 204 });
}
