// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '@/lib/api';

/**
 * The demo point of the GIS funnel on `/producto`, and the ONE layer of it that
 * is asked LIVE (issue #106).
 *
 * ## Why only one of the five layers is live, and it is this one
 *
 * The funnel shows five layers (UAS zones, protected areas, NOTAM,
 * obstacles/aerodromes, terrain) and exactly one of them has a PUBLIC route:
 * `GET /v1/geo/public/zones`. Measured against the local API on 2026-09-12,
 * anonymously: `geo/protected-areas` and `geo/airspace` answer **401**, and the
 * OpenAPI document lists `geo/public/zones` as the only geo path a visitor can
 * reach. So the choice was never «live or static» across the board — it was
 * «live where a public door exists, and say so where it does not».
 *
 * And the door that exists is the one it is safe to knock on, which is the whole
 * of carril D1 (`CLAUDE.md`, «El mapa público deja de ser un proxy gratis contra
 * ENAIRE»): since 2026-09-11 that route sits behind an in-process cache keyed on
 * a box snapped to a 0,05° grid, with a global bucket that DEGRADES instead of
 * cutting. A fixed demo box therefore costs **one call to servAIS per TTL of ten
 * minutes**, shared with every other surface looking at the same grid cell — the
 * phone's fly screen and the public map included. Opening a second public route
 * for the other four layers would be re-creating the free proxy that chapter
 * closed, and it is not this lane's to open.
 *
 * ## It is asked on the SERVER, so the section adds no browser request
 *
 * `apps/web` is `output: 'server'`, so this runs in the Astro process exactly
 * where `getStats()` already runs, and the answer ships inside the HTML. There is
 * no island, no `fetch` from the page and no hydration: the alternative —a client
 * island calling `/api/zonas`— cannot work anyway and the reason is worth
 * knowing, because it is the same one as above: that route answers **401 without
 * a session**, deliberately («todo lo que paga a un tercero por petición vive
 * detrás de la cuenta»). A public marketing page calling it would either be a
 * 401 on screen or a hole punched in that rule.
 *
 * ## `null` is «hoy no lo sabemos», and an EMPTY list is a different sentence
 *
 * Same discipline as `lib/stats.ts`, and here it is load-bearing rather than
 * tidy. Three answers, three sentences:
 *
 *   - `null` — the route said `available: false`, or it could not be reached at
 *     all. The section says we could not ask. It must never be painted as «no
 *     hay zonas», which is the one lie this data cannot tell.
 *   - `zones: []` — ENAIRE answered and nothing is on record for that box. That
 *     is «no consta», with its date, and never «no hay».
 *   - a non-empty list — what ENAIRE published, printed as it came.
 */

/** One polygon of the answer, in the API's own field names. */
export interface FunnelZone {
  name: string;
  /** `REQ_AUTHORIZATION`, `PROHIBITED`, `REQ_NOTIFICATION`, `INFORMATION`… */
  kind: string | null;
  /** Already assembled by the API («0 M AGL»), never three loose fields. */
  lower_limit: string | null;
  upper_limit: string | null;
  /** ENAIRE's own `updateDateTime`. Ours is not a date we get to invent. */
  updated_at: string | null;
}

interface ZonesInBoxResponse {
  zones: FunnelZone[];
  truncated: boolean;
  available: boolean;
  attribution: string;
  viewer_url: string;
}

/**
 * Cabo Mayor, Santander — a real headland, and one of the most photographed
 * points of the Cantabrian coast.
 *
 * It is fixed on purpose: a marketing page that let a visitor move the point
 * would be a geocoder plus one call to a third party per keystroke, which is the
 * shape carril D1 exists to prevent. Choosing the visitor's own point is what
 * `/studio/volar` is for, and that is where the CTA goes.
 *
 * **It was chosen because the answer is INTERESTING and that was measured, not
 * hoped.** Five polygons of ENAIRE's answer contain this point — checked with a
 * box of 0,004° (~440 m), which returns the same five — and they stack from
 * 0 m AGL to 4.633 m with four different height bands. One point under five
 * overlapping zones is the argument this section exists to make; a point with
 * nothing on record would have made it with a blank space.
 */
export const DEMO_POINT = { lat: 43.4917, lon: -3.7925 } as const;

/**
 * The box asked for around the point: 0,05°, ~5,5 km tall at this latitude.
 *
 * **Not a number of ours.** It is `ZONE_BOX_DEGREES` of
 * `apps/mobile/src/fly/point.ts` — what the phone asks for around a GPS fix —
 * and it is also `GRID_DEGREES` of the API's `zone_cache.py`, i.e. the cell the
 * cache snaps to. Asking for exactly one cell is what makes this section share
 * its upstream call with the phone and the public map instead of adding one, and
 * it is the box the D1 measurement table is written about (Santander: 5 zones,
 * 28.819 upstream bytes).
 *
 * The price is written where it is paid: the answer is about the ENVIRONMENT of
 * the point and not about the point alone, and the section says so. Which
 * polygon contains the coordinate exactly, and at what height it reaches a given
 * flight, is the per-point cross `/v1/geo/airspace` does inside the studio.
 */
export const DEMO_BOX_DEGREES = 0.05;

export interface FunnelZones {
  /** As ENAIRE returned them: not folded, not merged, not re-ordered. */
  zones: readonly FunnelZone[];
  /**
   * ENAIRE's publication dates, distinct and sorted.
   *
   * Distinct and not «the first one»: the five polygons over Santander all carry
   * `2026-06-08` today, and the day two of them disagree, printing one of the two
   * would attribute a currency to data that does not have it.
   */
  updated: readonly string[];
  /**
   * ENAIRE's own viewer, echoed from the answer rather than written here.
   *
   * `attribution` is deliberately NOT carried across: the section does not paint
   * it, and the reason is written where that decision is taken (`Embudo.astro`).
   * A field nobody reads is decoration, and decoration that looks like an
   * attribution is the kind somebody later takes for one.
   */
  viewerUrl: string;
}

/**
 * The live layer, or `null` when today we cannot say.
 *
 * The box is built the way the phone builds it, and clamped for the same reason:
 * `north`/`south` are validated `ge=-90, le=90` upstream, so an unclamped value
 * would be a 422 rather than an answer.
 */
export async function getFunnelZones(): Promise<FunnelZones | null> {
  const half = DEMO_BOX_DEGREES / 2;
  const box = new URLSearchParams({
    north: String(Math.min(90, DEMO_POINT.lat + half)),
    south: String(Math.max(-90, DEMO_POINT.lat - half)),
    east: String(Math.min(180, DEMO_POINT.lon + half)),
    west: String(Math.max(-180, DEMO_POINT.lon - half)),
  });
  const answer = await api.get<ZonesInBoxResponse>(`/v1/geo/public/zones?${box}`).catch(() => null);
  if (!answer?.available) return null;
  return {
    zones: answer.zones,
    updated: [...new Set(answer.zones.map((zone) => zone.updated_at).filter(Boolean))]
      .sort()
      .reverse() as readonly string[],
    viewerUrl: answer.viewer_url,
  };
}
