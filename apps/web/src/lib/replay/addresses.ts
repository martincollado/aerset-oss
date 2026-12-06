// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHERE THE BROWSER FETCHES A FLIGHT'S PICTURES — doors of THIS site, never the API.
 *
 * The API writes `photos[].url` and `media[].thumb_url` as paths on itself
 * (`/v1/flights/{id}/photos/{photo}`), relative so they work «behind whichever
 * hostname the web is proxying from». **No hostname proxies `/v1` for the web**:
 * measured on 2026-10-01, `GET /v1/flights` on the studio's origin is the site's
 * own 404, and the browser holds no bearer to call the API host either. So every
 * embedded photo of the record would have been a broken image — inert only
 * because no flight in production carries one (the owner's Mini 3 Pro embeds
 * none). The card's thumbnails (0155) would have been the first to show it.
 *
 * The page — which holds the token — rewrites both before the island sees the
 * payload, onto doors that forward with the caller's session
 * (`pages/studio/vuelos/[id]/fotos/[photo].ts`, `…/medios/[media].ts`) or with
 * the link's token (`pages/p/vuelo/[token]/fotos/…`, `…/medios/…`). The ids are
 * taken from the rows and encoded; nothing of the API's path survives.
 *
 * Pure and import-free, so `node --test` reads it.
 */

import type { ReplayPayload } from './types.ts';

const enc = encodeURIComponent;

export function studioPhotoAddress(flightId: string, photoId: string): string {
  return `/studio/vuelos/${enc(flightId)}/fotos/${enc(photoId)}`;
}

export function studioMediaAddress(flightId: string, mediaId: string): string {
  return `/studio/vuelos/${enc(flightId)}/medios/${enc(mediaId)}`;
}

/** Where the island POSTs a matched file and DELETEs them all. */
export function studioMediaCollection(flightId: string): string {
  return `/studio/vuelos/${enc(flightId)}/medios`;
}

export function sharedPhotoAddress(token: string, photoId: string): string {
  return `/p/vuelo/${enc(token)}/fotos/${enc(photoId)}`;
}

export function sharedMediaAddress(token: string, mediaId: string): string {
  return `/p/vuelo/${enc(token)}/medios/${enc(mediaId)}`;
}

function rewrite(
  payload: ReplayPayload,
  photo: (id: string) => string,
  media: (id: string) => string,
): ReplayPayload {
  return {
    ...payload,
    photos: (payload.photos ?? []).map((p) => ({ ...p, url: photo(p.id) })),
    media: (payload.media ?? []).map((m) => ({
      ...m,
      thumb_url: m.thumb_url ? media(m.id) : null,
    })),
  };
}

/** The member's replay: the doors behind the session. */
export function addressedForStudio(payload: ReplayPayload, flightId: string): ReplayPayload {
  return rewrite(
    payload,
    (id) => studioPhotoAddress(flightId, id),
    (id) => studioMediaAddress(flightId, id),
  );
}

/** A shared link: the doors behind the same token. */
export function addressedForShare(payload: ReplayPayload, token: string): ReplayPayload {
  return rewrite(
    payload,
    (id) => sharedPhotoAddress(token, id),
    (id) => sharedMediaAddress(token, id),
  );
}
