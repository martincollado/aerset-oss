// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The small amount of spherical trigonometry the replay needs.
 *
 * It imports nothing, on purpose: that is what lets `pnpm test` — plain
 * `node --test`, where the `@/` alias does not resolve — execute it. Same reason
 * `lib/hosts.ts` and `lib/internal-path.ts` import nothing.
 *
 * Everything here works in DEGREES on the way in and out and in metres for
 * distances, because that is what the wire carries and what the screen prints.
 * The sphere is good to about 0,3% over the distances a drone flight covers,
 * which is three centimetres in ten metres: the ellipsoid would be arithmetic
 * nobody can see.
 */

/** Mean Earth radius, metres. */
const R = 6371008.8;

const RAD = Math.PI / 180;
const DEG = 180 / Math.PI;

/** Great-circle distance in metres between two points given in degrees. */
export function distanceM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const dLat = (lat2 - lat1) * RAD;
  const dLon = (lon2 - lon1) * RAD;
  const a =
    Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * RAD) * Math.cos(lat2 * RAD) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

/** The point `metres` away from (lat, lon) on the given compass bearing. */
export function destination(
  lat: number,
  lon: number,
  bearingDeg: number,
  metres: number,
): [number, number] {
  const d = metres / R;
  const b = bearingDeg * RAD;
  const lat1 = lat * RAD;
  const lon1 = lon * RAD;
  const sineLat = Math.sin(lat1) * Math.cos(d) + Math.cos(lat1) * Math.sin(d) * Math.cos(b);
  const lat2 = Math.asin(Math.min(1, Math.max(-1, sineLat)));
  const lon2 =
    lon1 +
    Math.atan2(
      Math.sin(b) * Math.sin(d) * Math.cos(lat1),
      Math.cos(d) - Math.sin(lat1) * Math.sin(lat2),
    );
  // `[lon, lat]`, which is the order GeoJSON writes and the order every caller
  // here hands to MapLibre. Getting it the other way round draws a track in the
  // Indian Ocean and gives no error at all.
  return [lon2 * DEG, lat2 * DEG];
}

/**
 * How far the camera's axis meets the ground, in metres from directly below the
 * aircraft.
 *
 * `pitch` is DJI's: 0 is the horizon and −90 is straight down. The tangent blows
 * up towards the horizon, so anything shallower than five degrees below level is
 * clamped — an aircraft looking at the horizon has no ground intersection worth
 * drawing, and an unclamped cone would shoot to the other side of the province
 * and read as a bug.
 */
export function gimbalReachM(heightM: number, pitchDeg: number, maxM = 600): number {
  const down = -pitchDeg;
  if (!Number.isFinite(heightM) || heightM <= 0 || !Number.isFinite(down) || down < 5) return maxM;
  return Math.min(maxM, heightM / Math.tan(down * RAD));
}

/**
 * The cone the camera is looking down, as a ground polygon.
 *
 * It is drawn FLAT, on the ground, and not as a solid in the air, and that is a
 * decision and not a shortcut: what an operator is reading here is «what was in
 * frame», which is a footprint. A translucent 3D wedge hanging off the aircraft
 * hides the very terrain it is pointing at, which was measured by drawing it.
 *
 * The horizontal field is 70° wide, which is about what the 24 mm equivalent of
 * a Mini/Air covers. It is an ILLUSTRATION of where the camera looked and the
 * screen never dresses it as a coverage calculation.
 */
export function gimbalCone(
  lat: number,
  lon: number,
  heightM: number,
  gimbalYawDeg: number,
  gimbalPitchDeg: number,
  fovDeg = 70,
): [number, number][] {
  const reach = gimbalReachM(heightM, gimbalPitchDeg);
  const half = fovDeg / 2;
  const ring: [number, number][] = [[lon, lat]];
  // Seven rays instead of two: the far edge of a 70° cone is an ARC, and a
  // triangle would put its corners outside the ground the camera actually saw.
  for (let k = 0; k <= 6; k++) {
    ring.push(destination(lat, lon, gimbalYawDeg - half + (half * 2 * k) / 6, reach));
  }
  ring.push([lon, lat]);
  return ring;
}

/** Compass bearing from the first point to the second, degrees. */
export function bearing(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const from = lat1 * RAD;
  const to = lat2 * RAD;
  const dLon = (lon2 - lon1) * RAD;
  const y = Math.sin(dLon) * Math.cos(to);
  const x = Math.cos(from) * Math.sin(to) - Math.sin(from) * Math.cos(to) * Math.cos(dLon);
  return (Math.atan2(y, x) * DEG + 360) % 360;
}

/** The four corners of a box that holds every point handed in, as MapLibre's
 *  `[[west, south], [east, north]]`. Returns null for an empty track. */
export function boundsOf(
  lat: ArrayLike<number>,
  lon: ArrayLike<number>,
): [[number, number], [number, number]] | null {
  let w = Number.POSITIVE_INFINITY;
  let s = Number.POSITIVE_INFINITY;
  let e = Number.NEGATIVE_INFINITY;
  let n = Number.NEGATIVE_INFINITY;
  let seen = false;
  for (let i = 0; i < lat.length; i++) {
    const y = lat[i];
    const x = lon[i];
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    seen = true;
    if (x < w) w = x;
    if (x > e) e = x;
    if (y < s) s = y;
    if (y > n) n = y;
  }
  return seen
    ? [
        [w, s],
        [e, n],
      ]
    : null;
}

/**
 * A shape that is extruded between two heights — what MapLibre needs to draw
 * anything of the flight in the air.
 *
 * `fill-extrusion` is the only elevated primitive this build of MapLibre has
 * (see the header of `FlightMap.tsx`), and it takes a 2D ring plus a base and a
 * top. So every part of the flight that is not on the ground — the ribbon at
 * flight height, the curtain down to the terrain, a drop line — is one of these.
 */
export interface Slab {
  /** The footprint, closed, as `[lon, lat]` pairs. */
  ring: [number, number][];
  /** Metres above the take-off point where the extrusion starts. */
  base: number;
  /** Metres above the take-off point where it ends. Always above `base`. */
  top: number;
  /** The compass course the shape was built along — handed to the NEXT segment
   *  as its fallback, which is what keeps a hover from spinning (see below). */
  course: number;
}

/** How a ribbon is cut: across the track, through it, and its shortest piece. */
export interface RibbonSpec {
  /** Metres across the track. */
  widthM: number;
  /** Metres from the ribbon's underside to its top. */
  thicknessM: number;
  /** The shortest slab drawn, metres along the track. See `ribbonSlab`. */
  minLengthM: number;
}

/** The midpoint of two `[lon, lat]` pairs. Flat arithmetic on purpose: over the
 *  metre or two a decimated segment covers, the great-circle midpoint differs by
 *  less than a micrometre. */
function midpoint(a: readonly [number, number], b: readonly [number, number]): [number, number] {
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
}

/**
 * One piece of the RIBBON: the track itself, flying at the height the log says.
 *
 * ## Why a slab and not a line
 *
 * There is no elevated line in this build, so the track in the air is a very
 * flat box: `base` at `height − thickness` and `top` at `height`. Seen from a
 * tilted camera it reads as a ribbon; seen from above it reads as the track.
 *
 * ## The two traps this function exists to close, both MEASURED on the fixture
 *
 * 1. **A zero-area footprint extrudes to NOTHING, with no error.** Buffering a
 *    segment sideways gives a rectangle only when the segment has length; on the
 *    reference flight the MEDIAN decimated segment is **7 cm** long and 84 % of
 *    them are under 2 m, because the aircraft hovers. Those all collapse. So a
 *    segment shorter than `minLengthM` is drawn as a slab of exactly that
 *    length, centred on it: the aircraft WAS there and the ribbon says so.
 * 2. **A course computed from two points a few centimetres apart is noise.** It
 *    swings through the whole compass over a hover and the slabs come out as a
 *    starburst. So a segment shorter than the ribbon is WIDE takes the course
 *    handed in — the previous segment's — because a piece of track that short
 *    cannot say which way it points.
 */
export function ribbonSlab(
  a: readonly [number, number],
  b: readonly [number, number],
  heightM: number,
  spec: RibbonSpec,
  fallbackCourseDeg: number,
): Slab {
  const length = distanceM(a[1], a[0], b[1], b[0]);
  const course = length >= spec.widthM ? bearing(a[1], a[0], b[1], b[0]) : fallbackCourseDeg;
  const centre = midpoint(a, b);
  const half = Math.max(length, spec.minLengthM) / 2;
  const ahead = destination(centre[1], centre[0], course, half);
  const behind = destination(centre[1], centre[0], course + 180, half);
  const side = spec.widthM / 2;
  const ring: [number, number][] = [
    destination(behind[1], behind[0], course + 90, side),
    destination(ahead[1], ahead[0], course + 90, side),
    destination(ahead[1], ahead[0], course - 90, side),
    destination(behind[1], behind[0], course - 90, side),
  ];
  ring.push(ring[0]);
  // Never `base >= top`: MapLibre draws nothing for that and says nothing about
  // it, and a flight sitting on the ground has `height` 0.
  const top = Math.max(Number.isFinite(heightM) ? heightM : 0, spec.thicknessM);
  return { ring, base: top - spec.thicknessM, top, course };
}

/**
 * The same piece, taken from the ground up to the flight: the CURTAIN and the
 * drop lines are the same shape at two widths.
 *
 * It shares the ribbon's footprint rules for the same two reasons, and its top
 * is the flight height with a floor of one metre — a curtain of zero height is
 * the invisible-and-silent failure again.
 */
export function groundSlab(
  a: readonly [number, number],
  b: readonly [number, number],
  heightM: number,
  widthM: number,
  minLengthM: number,
  fallbackCourseDeg: number,
): Slab {
  const slab = ribbonSlab(a, b, heightM, { widthM, thicknessM: 1, minLengthM }, fallbackCourseDeg);
  return { ring: slab.ring, base: 0, top: Math.max(1, slab.top), course: slab.course };
}

/**
 * Which segments get a drop line — the thin verticals that tie the ribbon to the
 * ground without covering it.
 *
 * TWO conditions and not one, and the second is what a hovering drone makes
 * necessary: every `everyMs`, AND never within `minGapM` of the last one drawn.
 * On the reference flight the aircraft spends minutes over the same spot, so a
 * rule of «one every eight seconds» alone would stack fifty drop lines on one
 * point — which is the ocre wall again, one width down. Asking for ground
 * distance as well means a hover contributes ONE line and a transit contributes
 * one every eight seconds, which is what the reader is actually asking about:
 * «was it high and far, or low and near».
 *
 * The first segment is always taken: a flight has to start somewhere visible.
 */
export function dropAnchors(
  ends: readonly (readonly [number, number])[],
  times: ArrayLike<number>,
  everyMs: number,
  minGapM: number,
): number[] {
  const picked: number[] = [];
  let lastT = Number.NEGATIVE_INFINITY;
  let last: readonly [number, number] | null = null;
  for (let i = 0; i < ends.length; i++) {
    const here = ends[i];
    if (!Number.isFinite(here[0]) || !Number.isFinite(here[1])) continue;
    if (last !== null) {
      if (times[i] - lastT < everyMs) continue;
      if (distanceM(last[1], last[0], here[1], here[0]) < minGapM) continue;
    }
    picked.push(i);
    lastT = times[i];
    last = here;
  }
  return picked;
}

/** Metres per pixel at zoom 0 on the equator, Web Mercator with 256 px tiles. */
const EQUATOR_M_PER_PIXEL = 156543.03392;

/** Where the camera goes to hold a box on screen: the centre and the zoom. */
export interface Framing {
  /** `[lon, lat]`, the middle of the box. */
  center: [number, number];
  zoom: number;
}

/**
 * The frame that holds a bounding box, worked out here instead of asked for.
 *
 * **This exists because MapLibre's own `fitBounds` is not deterministic over
 * terrain, and that was measured rather than assumed.** On the reference flight
 * of #254 — the same 132 × 45 m box, the same 1.180 × 360 canvas, the same
 * window, three fresh loads — it answered **z15,54 · z15,54 · z17,50**, and the
 * first of those puts a 132 m flight into 76 pixels with nothing on screen to
 * say why. The container was re-measured before each call and was identical, so
 * it is not a layout race; what changes between runs is how much of the DEM has
 * arrived, and this screen frames the flight exactly once.
 *
 * The arithmetic is Web Mercator's and nothing more: the metres a pixel covers
 * at zoom `z` and latitude `lat` are `156543.03392 · cos(lat) / 2^z`, so the
 * zoom that fits a box is the log of the ratio. Both axes are asked and the
 * tighter one wins.
 *
 * `tiltAllowance` is subtracted at the end and is a ZOOM step, i.e. a factor of
 * two per unit: a tilted camera covers less ground near the bottom of the canvas
 * than a flat one, so a frame computed flat and then tilted clips the near edge.
 * Half a step is a margin of about 40 %.
 */
export function frameFor(
  bounds: [[number, number], [number, number]],
  widthPx: number,
  heightPx: number,
  paddingPx: number,
  maxZoom: number,
  tiltAllowance = 0.5,
): Framing {
  const [[west, south], [east, north]] = bounds;
  const center: [number, number] = [(west + east) / 2, (south + north) / 2];
  const usableW = Math.max(1, widthPx - 2 * paddingPx);
  const usableH = Math.max(1, heightPx - 2 * paddingPx);
  const acrossM = distanceM(center[1], west, center[1], east);
  const upM = distanceM(south, center[0], north, center[0]);
  // A box with no extent at all — a flight that never moved, or one sample —
  // has no zoom that fits it, so it takes the ceiling rather than an infinity.
  const perPixel = Math.max(acrossM / usableW, upM / usableH);
  if (!(perPixel > 0) || !Number.isFinite(perPixel)) return { center, zoom: maxZoom };
  const flat = Math.log2((EQUATOR_M_PER_PIXEL * Math.cos(center[1] * RAD)) / perPixel);
  return { center, zoom: Math.max(1, Math.min(maxZoom, flat - tiltAllowance)) };
}
