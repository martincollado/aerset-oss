// SPDX-License-Identifier: AGPL-3.0-or-later
import { webBaseUrl } from '@/web';

/**
 * The addresses a spot has OUTSIDE this app.
 *
 * They live here and not in `src/web.ts` for a boring reason and a good one: that
 * module is shared chrome edited by other lanes, and a spot's addresses belong to
 * the spot. `webBaseUrl()` is imported rather than re-derived, so there is still
 * ONE place that decides where the studio lives.
 *
 * ## What LEFT this file on 2026-09-10 (wave 69, lane m)
 *
 * `studioSpotUrl()` — «the full sheet, on the web». The sheet is now a screen of
 * this app (`app/(app)/studio/spots/[slug].tsx`), read from the same four routes
 * the web reads, so handing a person to a browser that may make them sign in is no
 * longer the honest answer to «ver la ficha completa»: it was a hole and not a
 * decision. What stayed then were the three addresses that were genuinely
 * elsewhere — the FORM that uploads a spot, the FORM that corrects one, and a
 * person's public page.
 *
 * ## And what LEFT on 2026-09-10 too (wave 71, lane a)
 *
 * `newSpotUrl()`, with its test, because the form is a screen of this app now:
 * `app/(app)/studio/spots/nuevo.tsx`. The argument that kept it here — «eleven
 * fields, seven controlled vocabularies and a pin dragged over a photograph is
 * not the same gesture on a phone» — stopped being true on its own: `MapPicker`
 * drops the pin with a crosshair and `/v1/public/spots/vocabulary` serves the
 * seven lists already translated. It was the same hole «ver la ficha completa»
 * had, on the writing side.
 *
 * `spotEditorUrl()` went with it in the same wave, once `SpotSheet.tsx` pointed
 * «Editar» at `app/(app)/studio/spots/[slug]/editar.tsx` instead of at a browser.
 * It is deleted rather than kept for later, which is this repository's own rule:
 * a dead export breaks nothing while it sits there and breaks something the day
 * somebody copies it — and what this one would hand over is a person with an API
 * credential to a page that may ask them to sign in.
 *
 * **So what is left here are the two addresses that are genuinely elsewhere**: a
 * person's public community page and the way to Maps. Neither is a screen this
 * app draws, and neither is one it could.
 */

/**
 * Somebody's public community page, `/u/{handle}`.
 *
 * A handle only exists for whoever switched their page ON, so this is called
 * behind that check and never composed from a name: the API sends `author_handle`
 * as `null` for everybody else, and inventing one out of a display name would
 * publish a page its owner decided not to have.
 */
export function communityProfileUrl(handle: string): string {
  return `${webBaseUrl()}/u/${handle}`;
}

/**
 * «Cómo llegar»: the SAME address the web's spot panel uses, verbatim
 * (`components/spots/SpotPanel.tsx`).
 *
 * Not `maps.apple.com`, even on iOS: one product, one address for the same
 * action. This one universal-links into the Google Maps app when it is installed
 * and falls back to the browser when it is not, which is exactly what happens on
 * the web today.
 */
export function directionsUrl(lat: number, lon: number): string {
  return `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
}
