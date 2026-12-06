// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT A PERSON MAY DELETE FROM A FLIGHT, written once for the TWO ends of the
 * same wire (issues #243 and #248, wave 82b).
 *
 * ## Why this file exists: the address was implemented and composed by nobody
 *
 * `pages/studio/vuelos/[id]/index.ts` has accepted `?series=photos&photo=<id>`
 * since wave 64 and `DELETE /v1/flights/{id}/photos/{photo_id}` has answered it
 * since the same wave, with six tests over the ASGI stack. What did not exist was
 * anything that SENT it: the only caller, `FlightIdentity`, composes
 * `?series=${series}` and stops there. So the finest cut the API offers — one
 * frame, the shot with the neighbour in it — was a capability nobody could press,
 * which is `DESIGN.md`'s rule inside out and §6.7 of the deletion dossier.
 *
 * The fix is not a second string in a component. The query is now BUILT by
 * `seriesAddress` and READ by `readSeriesAsk`, both here, and
 * `deletions.test.ts` crosses them: every address a screen can compose is an
 * address the endpoint accepts, and the one-frame address round-trips with its
 * id. Two literals in two files agreeing today is exactly how this branch became
 * unreachable in the first place.
 *
 * ## What is NOT here
 *
 * The API paths. The endpoint maps a series onto `/v1/flights/…` because it is
 * the only half that holds a token and the only half that may name the API; a
 * browser that could compose an API path is a browser that was handed a bearer.
 */

/**
 * The three things a person may ask to have deleted from a flight.
 *
 * A closed union and not a string: `?series=everything` has to be a 400 and never
 * a wider deletion than the caller asked for.
 */
export type DeletableSeries = 'telemetry' | 'pilot' | 'photos';

/** A uuid and nothing else may reach the path of an API call composed from this
 *  parameter. Shape only — whether that id names a photo of this studio is the
 *  API's answer, and it says 404 either way. */
export const PHOTO_ID = /^[0-9a-f-]{36}$/i;

/** A deletion somebody asked for, as the endpoint understood it. */
export interface SeriesAsk {
  series: DeletableSeries;
  /** One frame instead of the whole set, and `null` for the whole set. Only ever
   *  set under `photos`. */
  photo: string | null;
}

/**
 * The address the browser calls to delete a series of this flight.
 *
 * It is a page of this site and never the API: the token lives on the server and
 * the document never holds one, which is why `[id]/index.ts` exists at all.
 *
 * `photo` narrows it to ONE frame. Both ids are encoded even though both come
 * back off the API as uuids: an address composed from a value is an address whose
 * shape is not this function's to assume.
 */
export function seriesAddress(
  flightId: string,
  series: DeletableSeries,
  photo?: string | null,
): string {
  const base = `/studio/vuelos/${encodeURIComponent(flightId)}?series=${series}`;
  return photo ? `${base}&photo=${encodeURIComponent(photo)}` : base;
}

/**
 * What the endpoint accepts, read off the query, or `null` for a 400.
 *
 * `?photo=` only means anything under `?series=photos`, and a caller that sends
 * it anywhere else is refused rather than ignored — the same rule `?series=`
 * itself follows: **a parameter that is quietly dropped is a deletion somebody
 * thinks they narrowed.**
 */
export function readSeriesAsk(params: URLSearchParams): SeriesAsk | null {
  const asked = params.get('series');
  const photo = params.get('photo');

  if (asked !== 'telemetry' && asked !== 'pilot' && asked !== 'photos') return null;
  if (photo !== null && (asked !== 'photos' || !PHOTO_ID.test(photo))) return null;
  return { series: asked, photo };
}
