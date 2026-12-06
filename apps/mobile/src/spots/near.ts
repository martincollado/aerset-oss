// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { Locale } from '@/i18n';

/**
 * WHAT IS NEAR THIS PHONE — the question the route now answers itself.
 *
 * ## The API HAS a «near», since contract 1.9.0
 *
 * `GET /v1/public/spots` takes `near=<lat>,<lon>` with `radius_km`, measures with
 * PostGIS, ORDERS by distance and puts `distance_km` on every pin. The four box
 * bounds are still there and are now optional, and the two doors are EXCLUSIVE:
 * a corner sent alongside `near` is a 422 with key `spot.bad_near`.
 *
 * So this module stopped drawing a box and stopped sorting. What it had written
 * down as the cost of doing that on the phone —«a dense city can truncate at
 * `MAX_PINS` by rating and leave out something closer»— is gone with it, because
 * the cap now applies to a list the DATABASE has already ordered by distance.
 *
 * What stays here is the arithmetic that is genuinely the phone's: the haversine,
 * which `src/spots/recorder/model.ts` measures a walked leg with, and the
 * formatting of a distance for a reader.
 */
export type SpotPin = components['schemas']['SpotPin'];

/**
 * The radius asked for: fifty kilometres.
 *
 * It is the same figure the box used to be drawn around and it is deliberately
 * NOT raised now that the route could take 150: fifty is about the distance
 * somebody standing in a field would drive to a different one, and a radius three
 * times bigger is three times the rows for a question nobody asked. The edge caps
 * at `MAX_RADIO_KM` (150 km) and a bigger value is its 422, so this is nowhere
 * near the refusal.
 */
export const NEAR_RADIUS_KM = 50;

export type Point = { lat: number; lon: number };

/**
 * The `near` parameter, as the route spells it: `lat,lon` in decimal degrees.
 *
 * Composed in one function rather than interpolated at the call site so the
 * separator and the order live in one place — «lon,lat» is the mistake every
 * geospatial API makes somebody make once, and it fails by returning the wrong
 * spots rather than by erroring.
 */
export function nearParam(at: Point): string {
  return `${at.lat},${at.lon}`;
}

/**
 * Great-circle distance in kilometres. The haversine, on a sphere of 6371 km.
 *
 * It no longer measures anything on the spots screen — the route does that, on
 * the geography and not on a sphere. It stays because
 * `src/spots/recorder/model.ts` adds up a walked route with it, leg by leg, and
 * that is a measurement of what the PHONE recorded: there is no round trip to ask
 * an API about, and a walk is measured while it is happening.
 */
export function distanceKm(from: Point, to: Point): number {
  const radius = 6371;
  const toRad = (degrees: number) => (degrees * Math.PI) / 180;
  const dLat = toRad(to.lat - from.lat);
  const dLon = toRad(to.lon - from.lon);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(from.lat)) * Math.cos(toRad(to.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * radius * Math.asin(Math.min(1, Math.sqrt(a)));
}

/**
 * A distance in the MONO register: metres under a kilometre, kilometres with one
 * decimal above it.
 *
 * One decimal is the register `/studio/volar` already prints an aerodrome's
 * distance in (`{field.distance_km.toFixed(1)} km`, mirrored on this app's fly
 * screen), and the switch to metres below a kilometre is what makes «340 m»
 * possible instead of «0,3 km» — the figure somebody uses to decide whether to
 * walk. The decimal separator follows the language, because this IS a quantity
 * somebody reads and not a code they transcribe: that written exception belongs
 * to the coordinate, four lines further down every card.
 */
export function formatDistance(
  km: number,
  locale: Locale,
  words: { kmShort: string; metresShort: string },
): string {
  const tag = locale === 'es' ? 'es-ES' : 'en-GB';
  if (km < 1) {
    const metres = Math.round(km * 1000);
    try {
      return `${new Intl.NumberFormat(tag, { maximumFractionDigits: 0 }).format(metres)} ${words.metresShort}`;
    } catch {
      return `${metres} ${words.metresShort}`;
    }
  }
  try {
    return `${new Intl.NumberFormat(tag, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(km)} ${words.kmShort}`;
  } catch {
    // The ICU lesson of `src/format.ts`: worse-looking, never wrong.
    return `${km.toFixed(1)} ${words.kmShort}`;
  }
}
