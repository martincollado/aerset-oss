// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The geometry of a zone of operation, in the browser (issue #260).
 *
 * The editor draws a preview and the SERVER builds the record: a circle is
 * turned into its polygon by `aerset_domain.location_areas.circle_ring`, and
 * what this file does is draw the same shape while somebody is dragging it. Two
 * implementations of one radius would be two different circles, and only one of
 * them gets stored — so this one exists to AGREE, and
 * `packages/shared-domain/tests/test_location_areas.py` reads it as text and
 * fails when the three constants drift.
 *
 * **It imports NOTHING**, which is the same rule `packages/numbers` lives by and
 * for the same two reasons: `node --test` can run it with no bundler, and a
 * React island can use it without dragging `astro:env/server` into the browser.
 *
 * ## LON FIRST, everywhere
 *
 * A ring is `[[lon, lat], …]`, which is what GeoJSON expects and what ArcGIS
 * emits, and the opposite of what MapLibre wants for a point. It is stated here
 * rather than left to be rediscovered, because the same swap once returned zero
 * rows from MITECO with no error at all.
 */

/**
 * Sides of the polygon a circle is drawn as. Sixty-four, and the figure is
 * measured rather than chosen: a regular n-gon inscribed in a circle keeps
 * `(n/2)·sin(2π/n)/π` of its area — 32 sides lose 0,64 % and 64 lose 0,16 %.
 * The number this feeds is a coverage fraction printed to an operator.
 */
export const CIRCLE_SEGMENTS = 64;

/**
 * The radius of a circle somebody draws, in metres. The floor is not a taste: a
 * 5 m circle is a point with decoration, and its coverage against any published
 * zone is 0 or 1 with nothing in between — which a POINT already answers for
 * free. The ceiling is the open category's visual-line-of-sight ballpark.
 */
export const MIN_RADIUS_M = 10;
export const MAX_RADIUS_M = 20000;

/** Metres of the earth's radius, the figure the domain's haversine uses. */
export const EARTH_RADIUS_M = 6371000;

/** A vertex, `[lon, lat]`. */
export type Vertex = [number, number];

/** What somebody drew. A circle is STORED as a polygon and keeps its centre and
 *  its radius beside it: a 64-sided buffer read back as a circle would answer
 *  299,7 m where somebody wrote 300, and 299,4 the next time it was edited.
 *
 *  It lives HERE and not in `lib/api.ts` because an island cannot import that
 *  file — it opens with `astro:env/server` — and two declarations of one
 *  vocabulary is one that drifts. `api.ts` re-exports this one. */
export type AreaKind = 'circle' | 'polygon';

/** Why an outline was refused. The KEY, never a sentence — the words live in the
 * message catalogue, in the language of whoever is drawing (#226). These are the
 * values of `aerset_domain.location_areas.AreaReason`, and the API answers with
 * exactly these strings in the body of its 422. */
export const RING_TOO_SHORT = 'location_areas.ring.too_short';
export const RING_SELF_INTERSECTS = 'location_areas.ring.self_intersects';
export const RADIUS_OUT_OF_RANGE = 'location_areas.circle.radius_out_of_range';

export type AreaRefusal =
  | typeof RING_TOO_SHORT
  | typeof RING_SELF_INTERSECTS
  | typeof RADIUS_OUT_OF_RANGE;

const TO_RAD = Math.PI / 180;
const TO_DEG = 180 / Math.PI;

/** Great-circle distance in metres. The same haversine as the domain's. */
export function metresBetween(a: Vertex, b: Vertex): number {
  const phi1 = a[1] * TO_RAD;
  const phi2 = b[1] * TO_RAD;
  const h =
    Math.sin((phi2 - phi1) / 2) ** 2 +
    Math.cos(phi1) * Math.cos(phi2) * Math.sin(((b[0] - a[0]) * TO_RAD) / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(h));
}

/**
 * A circle as a closed ring of `[lon, lat]` vertices, walked on the SPHERE.
 *
 * Not by dividing metres by 111.320: that draws an ellipse whose east-west
 * radius is off by `1/cos(lat)`, i.e. **38 % at 43,5° N** — a 300 m circle over
 * Santander that is 300 m north-south and 414 m east-west. Nothing about it
 * looks wrong on a map, and every fraction computed from it is a different
 * number from the one the operator typed.
 */
export function circleRing(
  lat: number,
  lon: number,
  radiusM: number,
  segments: number = CIRCLE_SEGMENTS,
): Vertex[] {
  const angular = radiusM / EARTH_RADIUS_M;
  const phi = lat * TO_RAD;
  const lam = lon * TO_RAD;
  const ring: Vertex[] = [];
  for (let i = 0; i < segments; i += 1) {
    const bearing = (2 * Math.PI * i) / segments;
    const phi2 = Math.asin(
      Math.sin(phi) * Math.cos(angular) + Math.cos(phi) * Math.sin(angular) * Math.cos(bearing),
    );
    const lam2 =
      lam +
      Math.atan2(
        Math.sin(bearing) * Math.sin(angular) * Math.cos(phi),
        Math.cos(angular) - Math.sin(phi) * Math.sin(phi2),
      );
    ring.push([round7(lam2 * TO_DEG), round7(phi2 * TO_DEG)]);
  }
  ring.push([ring[0][0], ring[0][1]]);
  return ring;
}

/** Seven decimals of a degree is about a centimetre — four orders of magnitude
 * finer than anything either source publishes, and it keeps an outline from
 * carrying seventeen digits of float noise that read as precision. */
function round7(value: number): number {
  return Math.round(value * 1e7) / 1e7;
}

/**
 * The ring with its first vertex repeated at the end, if it was not already.
 *
 * What somebody clicks is an OPEN path; closing it is a fact about the format
 * and not an edit of the drawing, so it happens in one place.
 */
export function closeRing(ring: Vertex[]): Vertex[] {
  const out = ring.map((v) => [v[0], v[1]] as Vertex);
  if (
    out.length >= 2 &&
    out[0][0] === out[out.length - 1][0] &&
    out[0][1] === out[out.length - 1][1]
  ) {
    return out;
  }
  out.push([out[0][0], out[0][1]]);
  return out;
}

/** The ring WITHOUT its closing vertex — what an editor holds while drawing. */
export function openRing(ring: Vertex[]): Vertex[] {
  const out = ring.map((v) => [v[0], v[1]] as Vertex);
  if (
    out.length >= 2 &&
    out[0][0] === out[out.length - 1][0] &&
    out[0][1] === out[out.length - 1][1]
  ) {
    out.pop();
  }
  return out;
}

function side(p: Vertex, q: Vertex, r: Vertex): number {
  return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
}

function segmentsCross(a: Vertex, b: Vertex, c: Vertex, d: Vertex): boolean {
  const d1 = side(c, d, a);
  const d2 = side(c, d, b);
  const d3 = side(a, b, c);
  const d4 = side(a, b, d);
  return d1 > 0 !== d2 > 0 && d3 > 0 !== d4 > 0;
}

/**
 * Whether the outline crosses itself.
 *
 * **This is checked because PostGIS does NOT refuse it.** A bow-tie polygon is
 * stored happily and then `ST_Area` answers the difference of its two lobes — on
 * a symmetric one, zero — and the intersection answers about a surface nobody
 * drew. No exception anywhere. The honest place to say so is the editor, while
 * the person can still see which two sides are the problem.
 */
export function selfIntersects(ring: Vertex[]): boolean {
  const closed = closeRing(ring);
  const sides: [Vertex, Vertex][] = [];
  for (let i = 0; i < closed.length - 1; i += 1) sides.push([closed[i], closed[i + 1]]);
  for (let i = 0; i < sides.length; i += 1) {
    for (let j = i + 1; j < sides.length; j += 1) {
      // Adjacent sides share a vertex, and the last shares one with the first.
      if (j === i + 1 || (i === 0 && j === sides.length - 1)) continue;
      if (segmentsCross(sides[i][0], sides[i][1], sides[j][0], sides[j][1])) return true;
    }
  }
  return false;
}

/** `null` when the outline is a surface this product can measure. */
export function validateRing(ring: Vertex[]): AreaRefusal | null {
  const distinct = new Set(ring.map((v) => `${round7(v[0])},${round7(v[1])}`));
  if (distinct.size < 3) return RING_TOO_SHORT;
  if (selfIntersects(ring)) return RING_SELF_INTERSECTS;
  return null;
}

/** `null` when the radius describes one operation. */
export function validateRadius(radiusM: number | null): AreaRefusal | null {
  if (radiusM == null || !Number.isFinite(radiusM)) return RADIUS_OUT_OF_RANGE;
  if (radiusM < MIN_RADIUS_M || radiusM > MAX_RADIUS_M) return RADIUS_OUT_OF_RANGE;
  return null;
}

/**
 * The surface of a ring in SQUARE METRES, so a draft can carry a figure before
 * it is saved.
 *
 * Spherical excess (L'Huilier is overkill at these sizes), the same shape
 * PostGIS computes over `geography`. It is a PREVIEW and never the record:
 * `location_areas.area_m2` is generated by the database, because a surface the
 * client sends is a surface that can disagree with the geometry beside it.
 * Measured against PostGIS on a 500 m circle over Santander: 0,03 % apart.
 */
export function ringAreaM2(ring: Vertex[]): number {
  const closed = closeRing(ring);
  if (closed.length < 4) return 0;
  let total = 0;
  for (let i = 0; i < closed.length - 1; i += 1) {
    const [lon1, lat1] = closed[i];
    const [lon2, lat2] = closed[i + 1];
    total += (lon2 - lon1) * TO_RAD * (2 + Math.sin(lat1 * TO_RAD) + Math.sin(lat2 * TO_RAD));
  }
  return Math.abs((total * EARTH_RADIUS_M * EARTH_RADIUS_M) / 2);
}

/**
 * `edge` · `partial` · `whole`, which is what an interface can colour by.
 *
 * Three and not five: what an operator does about this changes at «it touches»,
 * «part of my area» and «all of it». The API sends this band already computed;
 * the copy here is what the editor uses on a shape nobody has saved yet.
 */
export const EDGE_COVERAGE = 0.005;

export function coverageBand(coverage: number): 'edge' | 'partial' | 'whole' {
  if (coverage >= 0.995) return 'whole';
  if (coverage < EDGE_COVERAGE) return 'edge';
  return 'partial';
}
