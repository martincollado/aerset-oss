// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Read a point out of whatever a person pasted (issue #309).
 *
 * The owner, adding Ucieda on 2026-09-28, had to split Google Maps'
 * `43.235495, -4.219424` into two fields by hand. This reads the whole thing —
 * and the other shapes a coordinate arrives in — into ONE `{ lat, lon }`:
 *
 * - decimal degrees with a dot or a comma (`43,2354, -4,2194`);
 * - degrees, minutes and seconds with N/S/E/W — and O, «oeste» — as Google Maps
 *   prints them when one copies the pin (`43°14'07.8"N 4°13'10.0"W`);
 * - a Google Maps URL (`/@43.23,-4.21,15z` or `!3d43.23!4d-4.21`);
 * - the two numbers in lon/lat order (GeoJSON, a GPX exported the other way),
 *   detected when the first cannot be a latitude or when, for a point in Spain,
 *   the pair only makes sense swapped. `swapped` says so, and the screen says it.
 *
 * Nothing is guessed that could be wrong silently: a text with no pair, three
 * numbers or a value out of range is `null`, and the field says it could not
 * read it. No imports, so `node --test` runs it and the island bundles nothing.
 */

export interface ParsedPoint {
  lat: number;
  lon: number;
  /** The pair came as «lon, lat» and was turned round. */
  swapped: boolean;
}

/** Spain, with the Canaries: where a turned-round pair is recognisable. */
const SPAIN_LAT: readonly [number, number] = [27, 44.5];
const SPAIN_LON: readonly [number, number] = [-18.5, 4.5];

const within = (v: number, [lo, hi]: readonly [number, number]) => v >= lo && v <= hi;

function valid(lat: number, lon: number): boolean {
  return (
    Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
  );
}

function ordered(a: number, b: number, fromUrl = false): ParsedPoint | null {
  if (fromUrl) return valid(a, b) ? { lat: a, lon: b, swapped: false } : null;
  // A first number that cannot be a latitude is a longitude.
  if (Math.abs(a) > 90 && Math.abs(b) <= 90) {
    return valid(b, a) ? { lat: b, lon: a, swapped: true } : null;
  }
  // In Spain the two ranges do not overlap, so «-4.2, 43.2» can only be
  // lon/lat. Outside Spain the order as written stands.
  if (
    !within(a, SPAIN_LAT) &&
    within(a, SPAIN_LON) &&
    within(b, SPAIN_LAT) &&
    !within(b, SPAIN_LON)
  ) {
    return { lat: b, lon: a, swapped: true };
  }
  return valid(a, b) ? { lat: a, lon: b, swapped: false } : null;
}

const HEMISPHERE = /[NSEWO]/i;

/** `43°14'07.8"N` and friends: one DMS group per coordinate, each with its letter. */
function fromDms(text: string): ParsedPoint | null {
  const group =
    /(-?\d+(?:[.,]\d+)?)\s*[°º]\s*(?:(\d+(?:[.,]\d+)?)\s*['′’]\s*)?(?:(\d+(?:[.,]\d+)?)\s*(?:["″”]|'')\s*)?([NSEWO])/gi;
  const found = [...text.matchAll(group)];
  if (found.length !== 2) return null;
  let lat: number | null = null;
  let lon: number | null = null;
  for (const m of found) {
    const n = (s: string | undefined) => (s ? Number(s.replace(',', '.')) : 0);
    let value = Math.abs(n(m[1])) + n(m[2]) / 60 + n(m[3]) / 3600;
    const h = m[4].toUpperCase();
    if (h === 'S' || h === 'W' || h === 'O') value = -value;
    if (h === 'N' || h === 'S') lat = value;
    else lon = value;
  }
  return lat != null && lon != null && valid(lat, lon) ? { lat, lon, swapped: false } : null;
}

/** Decimal degrees that carry a hemisphere letter: `43.23 N, 4.21 W`. */
function fromLettered(text: string): ParsedPoint | null {
  const lettered = /(-?\d+(?:[.,]\d+)?)\s*([NSEWO])\b|\b([NSEWO])\s*(-?\d+(?:[.,]\d+)?)/gi;
  const found = [...text.matchAll(lettered)];
  if (found.length !== 2) return null;
  let lat: number | null = null;
  let lon: number | null = null;
  for (const m of found) {
    const raw = m[1] ?? m[4];
    const h = (m[2] ?? m[3]).toUpperCase();
    let value = Math.abs(Number(raw.replace(',', '.')));
    if (h === 'S' || h === 'W' || h === 'O') value = -value;
    if (h === 'N' || h === 'S') lat = value;
    else lon = value;
  }
  return lat != null && lon != null && valid(lat, lon) ? { lat, lon, swapped: false } : null;
}

function fromUrl(text: string): ParsedPoint | null {
  const bang = text.match(/!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)/);
  if (bang) return ordered(Number(bang[1]), Number(bang[2]), true);
  const at = text.match(/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/);
  if (at) return ordered(Number(at[1]), Number(at[2]), true);
  const q = text.match(/[?&](?:q|query|ll)=(-?\d+(?:\.\d+)?)(?:,|%2C)\s*(-?\d+(?:\.\d+)?)/i);
  if (q) return ordered(Number(q[1]), Number(q[2]), true);
  return null;
}

export function parseCoordinates(input: string): ParsedPoint | null {
  const text = (input ?? '').trim();
  if (!text || text.length > 400) return null;
  if (/^https?:\/\//i.test(text)) return fromUrl(text);
  if (/[°º]/.test(text)) return fromDms(text);
  if (HEMISPHERE.test(text.replace(/\d/g, ''))) {
    const lettered = fromLettered(text);
    if (lettered) return lettered;
    // Letters that are not hemispheres («Ucieda 43.2, -4.2») fall through.
  }
  // A decimal comma is a comma followed by a digit; a comma followed by a space
  // or a sign separates the pair. So `43,2354, -4,2194` is two numbers.
  const numbers = text.match(/-?\d+(?:[.,]\d+)?/g) ?? [];
  if (numbers.length !== 2) return null;
  const [a, b] = numbers.map((n) => Number(n.replace(',', '.')));
  return ordered(a, b);
}

/** A point the way it is written back: dot and six decimals, lat first. */
export function formatPoint(point: { lat: number; lon: number }): string {
  return `${point.lat.toFixed(6)}, ${point.lon.toFixed(6)}`;
}
