// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The arithmetic of a recorded flight drawn in 3D (#303), with NO runtime import
 * but the other pure module of the view (`view.ts`, for the zones' geometry).
 *
 * Everything here is pure so it runs under `node --test` and so the analysis
 * screen can reason about the flight without downloading the drawing: MapLibre,
 * the relief and three.js live in `flight-map.ts` and `flight-layer.ts`, reached
 * only through a dynamic `import()` behind `view.ts::canDraw3d`.
 *
 * ## The altitude reference — decided, measured, and said on screen
 *
 * `replay.v1` carries two vertical columns (`djilog.py`, `_SERIES`):
 *
 * - `height`: metres above the TAKE-OFF point, barometric, at 0,1 m. It is the
 *   figure every other screen prints (ADR-026).
 * - `altitude`: what DJI calls the altitude. **It is not usable as a height above
 *   sea level, and that is measured, not assumed**: on the reference record
 *   (`src/fixtures/replay-sample.json`, a Mini 3 Pro in the north of Spain) it
 *   reads **−45,06 m at the take-off**, and in every one of the 4.318 samples
 *   after the first five it is exactly `height − 45,06 m` (spread under a
 *   thousandth of a millimetre). It carries no information `height` does not,
 *   and a take-off 45 m below the sea in the hills is a barometric reference, not
 *   a place on a map: laying the track on the relief with it would bury the
 *   whole flight.
 *
 * So the track is drawn at **take-off relative height + the ground at the take-off
 * point**, and that ground comes from THE SAME DEM the view draws
 * (`map.queryTerrainElevation`, EU-DEM 25 m) so a sample at height 0 sits on the
 * drawn ground and not a metre above or below it. The API's Copernicus GLO-90
 * figure for the same point (`FlightScene.terrain.takeoff_m`) is the fallback
 * when the drawn relief has not answered, and the difference between the two is
 * printed as what it is: the disagreement between two models of the same ground,
 * i.e. the order of the error of the reference.
 *
 * What that does NOT correct, and the screen says: the barometric drift of
 * `height` during the flight (the reference record closes at 0,0 m 0,3 m from its
 * take-off, which is consistent but does not measure the drift mid-flight), the
 * GPS's own horizontal error, and a take-off from a roof or a cliff edge, where
 * «the ground at the take-off point» in a 25 m model is not where the aircraft
 * stood.
 *
 * ## Two rates, and why
 *
 * The track is DECIMATED for drawing (a line of 4.323 vertices paints the same
 * pixels many times over) with Ramer–Douglas–Peucker in metres, so a spike —
 * the one second somebody opened the screen to find — survives, where a stride
 * would step over it. The aircraft is INTERPOLATED for playback between the two
 * samples around the cursor, so at 60 frames a second over a 10 Hz log it moves
 * and does not jump.
 */

import type { SceneBox } from '@/lib/api';
import { insideBox, insideRings } from './view.ts';

// --- Time ---------------------------------------------------------------------

/** The columns this module reads. Typed arrays or plain ones; `NaN` is a hole. */
export interface FlightColumns {
  n: number;
  tMs: ArrayLike<number>;
  lat: ArrayLike<number>;
  lon: ArrayLike<number>;
  /** Metres above the TAKE-OFF point. */
  height: ArrayLike<number>;
  pitch: ArrayLike<number>;
  roll: ArrayLike<number>;
  yaw: ArrayLike<number>;
}

/** The last index whose time is at or before `tMs` (0 before the first). */
export function lowerIndex(tMs: ArrayLike<number>, n: number, t: number): number {
  if (n <= 0 || t <= tMs[0]) return 0;
  if (t >= tMs[n - 1]) return n - 1;
  let lo = 0;
  let hi = n - 1;
  while (lo < hi - 1) {
    const mid = (lo + hi) >> 1;
    if (tMs[mid] <= t) lo = mid;
    else hi = mid;
  }
  return lo;
}

/** Degrees, wrapped to (−180, 180]. */
export function wrap180(deg: number): number {
  const w = ((((deg + 180) % 360) + 360) % 360) - 180;
  return w === -180 ? 180 : w;
}

/** The shortest turn from `a` to `b`, degrees in (−180, 180]. */
export function turn(a: number, b: number): number {
  return wrap180(b - a);
}

/** An angle between two, along the SHORT arc: 170° → −170° passes through 180°. */
export function lerpAngle(a: number, b: number, f: number): number {
  if (!Number.isFinite(a)) return b;
  if (!Number.isFinite(b)) return a;
  return wrap180(a + turn(a, b) * f);
}

function lerp(a: number, b: number, f: number): number {
  if (!Number.isFinite(a)) return b;
  if (!Number.isFinite(b)) return a;
  return a + (b - a) * f;
}

export interface Pose {
  lat: number;
  lon: number;
  /** Metres above the take-off point. */
  height: number;
  pitch: number;
  roll: number;
  yaw: number;
  /** The sample at or before the moment: what the readout names. */
  index: number;
}

/**
 * Where the aircraft was, and how it sat, at a moment between two samples.
 *
 * Positions and height interpolate linearly; the three angles along the SHORT
 * arc (a heading that crosses north must not spin the model the long way
 * round). A hole on one side takes the other side's value; a hole on both stays a
 * hole (`NaN`), which the drawing reads as «not measured» rather than as zero.
 */
export function poseAt(c: FlightColumns, t: number): Pose {
  const i = lowerIndex(c.tMs, c.n, t);
  const j = Math.min(c.n - 1, i + 1);
  const span = c.tMs[j] - c.tMs[i];
  const f = span > 0 ? Math.min(1, Math.max(0, (t - c.tMs[i]) / span)) : 0;
  // A position is a pair: interpolate only between two located samples.
  const bothLocated = located(c.lat[i], c.lon[i]) && located(c.lat[j], c.lon[j]);
  const lat = bothLocated ? lerp(c.lat[i], c.lat[j], f) : pickLocated(c, i, j, 'lat');
  const lon = bothLocated ? lerp(c.lon[i], c.lon[j], f) : pickLocated(c, i, j, 'lon');
  return {
    lat,
    lon,
    height: lerp(c.height[i], c.height[j], f),
    pitch: lerp(c.pitch[i], c.pitch[j], f),
    roll: lerp(c.roll[i], c.roll[j], f),
    yaw: lerpAngle(c.yaw[i], c.yaw[j], f),
    index: i,
  };
}

function pickLocated(c: FlightColumns, i: number, j: number, key: 'lat' | 'lon'): number {
  if (located(c.lat[i], c.lon[i])) return c[key][i];
  if (located(c.lat[j], c.lon[j])) return c[key][j];
  return Number.NaN;
}

/** A sample has a position: finite, and not the `(0, 0)` before the GPS locked. */
export function located(lat: number, lon: number): boolean {
  return Number.isFinite(lat) && Number.isFinite(lon) && (lat !== 0 || lon !== 0);
}

/** The take-off point: the first sample with a position, or `null`. */
export function takeoffIndex(c: FlightColumns): number | null {
  for (let i = 0; i < c.n; i++) if (located(c.lat[i], c.lon[i])) return i;
  return null;
}

// --- Space --------------------------------------------------------------------

const EARTH_RADIUS_M = 6_371_008.8;
const RAD = Math.PI / 180;

/** Metres east and north of an origin. Equirectangular: under 0,1 % at a few km. */
export function toLocal(
  originLat: number,
  originLon: number,
  lat: number,
  lon: number,
): [number, number] {
  const x = (lon - originLon) * RAD * EARTH_RADIUS_M * Math.cos(originLat * RAD);
  const y = (lat - originLat) * RAD * EARTH_RADIUS_M;
  return [x, y];
}

// --- The altitude reference ---------------------------------------------------

export type GroundSource = 'drawn' | 'api' | 'none';

export interface TakeoffGround {
  /** Metres above sea level of the ground at the take-off point, as drawn. */
  metres: number;
  source: GroundSource;
  /** Drawn DEM minus the API's GLO-90 figure, when both answered: the order of
   *  the error of the reference, printed as such. */
  disagreementM: number | null;
}

/**
 * Which figure the track stands on. The DRAWN relief first — so a sample at
 * height 0 sits on the drawn ground —, the API's GLO-90 figure when the relief
 * has not answered, and 0 with `none` when neither did (the track is then drawn
 * relative to sea level and the screen says the reference is missing).
 */
export function takeoffGround(drawnM: number | null, apiM: number | null): TakeoffGround {
  const drawn = drawnM != null && Number.isFinite(drawnM) ? drawnM : null;
  const api = apiM != null && Number.isFinite(apiM) ? apiM : null;
  const disagreementM = drawn != null && api != null ? drawn - api : null;
  if (drawn != null) return { metres: drawn, source: 'drawn', disagreementM };
  if (api != null) return { metres: api, source: 'api', disagreementM };
  return { metres: 0, source: 'none', disagreementM };
}

/** Where a sample is drawn: the ground at the take-off plus its height over it. */
export function absoluteAltitude(ground: TakeoffGround, heightM: number): number {
  return ground.metres + (Number.isFinite(heightM) ? heightM : 0);
}

/**
 * The height over the ground UNDER the aircraft, estimated: its absolute altitude
 * minus the drawn relief below it. An estimate twice over (the relief is a 25 m
 * model, the altitude rides on the take-off's reference) and printed as one;
 * `null` when the relief has not answered there.
 */
export function heightOverGround(
  ground: TakeoffGround,
  heightM: number,
  groundBelowM: number | null,
): number | null {
  if (groundBelowM == null || !Number.isFinite(groundBelowM) || !Number.isFinite(heightM)) {
    return null;
  }
  return absoluteAltitude(ground, heightM) - groundBelowM;
}

// --- Decimation ---------------------------------------------------------------

/**
 * How far, in metres, a drawn vertex may be dropped from the line through its
 * neighbours. Measured on the reference record (4.323 samples): 0,5 m leaves 37
 * vertices, 0,25 m 54, **0,1 m 133** and 0,05 m 264, each in under 8 ms. A tenth
 * of a metre is under a pixel at every zoom the view allows, and the interpolated
 * aircraft never sits visibly off its own line.
 */
export const DRAW_TOLERANCE_M = 0.1;

/**
 * The indices of the samples worth DRAWING, at most `maxVertices`, keeping every
 * vertex that departs more than `toleranceM` from the straight line between its
 * neighbours (Ramer–Douglas–Peucker, in metres, in 3D).
 *
 * Iterative, with an explicit stack: this repository has paid for a recursive RDP
 * once — the depth follows the SHAPE of the path, and a trace whose deviation
 * grows point by point is a `RecursionError` (`geotrack.py`). Samples without a
 * position are skipped. The first and last located samples always stay. When the
 * tolerance leaves too many vertices it doubles until the budget holds, so the
 * cost of a 20.000-sample record is bounded and its extremes still survive.
 */
export function decimateTrack(
  c: FlightColumns,
  maxVertices = 2000,
  toleranceM = DRAW_TOLERANCE_M,
): number[] {
  const idx: number[] = [];
  for (let i = 0; i < c.n; i++) if (located(c.lat[i], c.lon[i])) idx.push(i);
  if (idx.length <= 2) return idx;
  const o = idx[0];
  const xs = new Float64Array(idx.length);
  const ys = new Float64Array(idx.length);
  const zs = new Float64Array(idx.length);
  for (let k = 0; k < idx.length; k++) {
    const [x, y] = toLocal(c.lat[o], c.lon[o], c.lat[idx[k]], c.lon[idx[k]]);
    xs[k] = x;
    ys[k] = y;
    const h = c.height[idx[k]];
    zs[k] = Number.isFinite(h) ? h : 0;
  }
  let tolerance = toleranceM;
  for (let attempt = 0; attempt < 24; attempt++) {
    const keep = rdp(xs, ys, zs, tolerance);
    if (keep.length <= maxVertices) return keep.map((k) => idx[k]);
    tolerance *= 2;
  }
  // Unreachable in practice (the tolerance has grown by 2^24); a stride as the
  // last resort keeps the answer bounded.
  const stride = Math.ceil(idx.length / maxVertices);
  const out = idx.filter((_, k) => k % stride === 0);
  if (out[out.length - 1] !== idx[idx.length - 1]) out.push(idx[idx.length - 1]);
  return out;
}

function rdp(xs: Float64Array, ys: Float64Array, zs: Float64Array, tolerance: number): number[] {
  const n = xs.length;
  const keep = new Uint8Array(n);
  keep[0] = 1;
  keep[n - 1] = 1;
  const stack: [number, number][] = [[0, n - 1]];
  const t2 = tolerance * tolerance;
  while (stack.length) {
    const [a, b] = stack.pop() as [number, number];
    let worst = -1;
    let worstD = t2;
    const dx = xs[b] - xs[a];
    const dy = ys[b] - ys[a];
    const dz = zs[b] - zs[a];
    const len2 = dx * dx + dy * dy + dz * dz;
    for (let k = a + 1; k < b; k++) {
      let px = xs[k] - xs[a];
      let py = ys[k] - ys[a];
      let pz = zs[k] - zs[a];
      if (len2 > 0) {
        const u = Math.max(0, Math.min(1, (px * dx + py * dy + pz * dz) / len2));
        px -= u * dx;
        py -= u * dy;
        pz -= u * dz;
      }
      const d2 = px * px + py * py + pz * pz;
      if (d2 > worstD) {
        worstD = d2;
        worst = k;
      }
    }
    if (worst > 0) {
      keep[worst] = 1;
      stack.push([a, worst], [worst, b]);
    }
  }
  const out: number[] = [];
  for (let k = 0; k < n; k++) if (keep[k]) out.push(k);
  return out;
}

// --- The camera ---------------------------------------------------------------

/**
 * `follow` sits behind the aircraft along its heading; `orbit` keeps it in the
 * centre and leaves the angle to the person; `free` does not move by itself.
 */
export type CameraMode = 'follow' | 'orbit' | 'free';

export const CAMERA_MODES: readonly CameraMode[] = ['follow', 'orbit', 'free'];

/**
 * The view opens STILL, on the overview of the study area (#308): oblique and low
 * enough that the zones' heights read, with the whole track in frame. The owner
 * could not read a chasing camera on the first look — the question the view
 * answers first is «which zones are here, how high, and did the aircraft get
 * in», and that is a picture of the whole flight, not of one second of it. The
 * two moving modes stay one click away; with `prefers-reduced-motion` nothing
 * sweeps by itself either way.
 */
export function defaultCameraMode(): CameraMode {
  return 'free';
}

/**
 * The heading the chasing camera turns towards, smoothed: an exponential step of
 * `dtMs` with time constant `tauMs`, along the SHORT arc. A camera glued to the
 * raw yaw shakes with every correction the autopilot makes; a smoothed one reads
 * as somebody following the aircraft.
 */
export function smoothBearing(current: number, target: number, dtMs: number, tauMs = 600): number {
  if (!Number.isFinite(target)) return current;
  if (!Number.isFinite(current)) return wrap180(target);
  const k = 1 - Math.exp(-Math.max(0, dtMs) / tauMs);
  return wrap180(current + turn(current, target) * k);
}

/**
 * The vertex a click landed on: the nearest of `points` (screen pixels) within
 * `maxPx`, or `null`. It is how the 3D view seeks the shared clock: a click on the
 * track moves the cursor of every chart to that moment.
 */
export function nearestPoint(
  points: ArrayLike<number>,
  x: number,
  y: number,
  maxPx = 12,
): number | null {
  let best: number | null = null;
  let bestD = maxPx * maxPx;
  for (let k = 0; k + 1 < points.length; k += 2) {
    const dx = points[k] - x;
    const dy = points[k + 1] - y;
    const d = dx * dx + dy * dy;
    if (d <= bestD) {
      bestD = d;
      best = k / 2;
    }
  }
  return best;
}

/** The screen size, in pixels, the aircraft model is kept at whatever the zoom. */
export const AIRCRAFT_SCREEN_PX = 44;

/**
 * Metres a screen pixel covers at a latitude and a zoom (MapLibre's 512 px tiles).
 * The aircraft is drawn at a CONSTANT screen size — a 25 cm drone at the scale of
 * a valley is a pixel — and the legend says it is not to scale.
 */
export function metresPerPixel(lat: number, zoom: number): number {
  return (2 * Math.PI * 6_378_137 * Math.cos(lat * RAD)) / (512 * 2 ** zoom);
}

// --- The vertical profile (2026-09-24) -----------------------------------------
//
// The owner over Miengo: «acabo de cargar el mapa 3D y no se entiende nada». A
// tint over the square said «a zone» and never which, at what height, or WHEN the
// aircraft was in it. Under the canvas the analysis now draws the flight's height
// over time with each zone's vertical band painted behind it only while the
// aircraft was inside that zone's published outline. What follows is its
// arithmetic; the drawing is `components/replay/FlightProfile.tsx`.
//
// ## The common reference, decided
//
// A zone's band is published over the GROUND (AGL) or over the sea (AMSL); the
// record's height is over the TAKE-OFF. They are only comparable once both are
// over the same thing, and the one a zone's AGL limit means is the ground UNDER
// THE AIRCRAFT. So the profile plots the aircraft's height over the ground under
// it, estimated as `height + ground(take-off) − ground(under the aircraft)`, both
// grounds read from the SAME model the view draws (Terrain Tiles, EU-DEM 25 m, at
// `DEM_MAXZOOM`), and an AMSL limit is placed per sample as `limit − ground(under
// the aircraft)`. The screen calls it an estimate. When the relief cannot be read
// the profile falls back to the height over the take-off — the ground treated as
// flat — and says so.

/** A published vertical reference, as servAIS writes it, reduced to what can be
 *  placed: over the ground, over the sea, or neither (a flight level, unknown). */
export function referenceKind(raw: string | null | undefined): 'agl' | 'amsl' | null {
  const r = (raw ?? '').trim().toUpperCase();
  if (r === 'AGL' || r === 'SFC' || r === 'GND') return 'agl';
  if (r === 'AMSL' || r === 'MSL' || r === 'ALT') return 'amsl';
  return null;
}

/** Terrarium's encoding (Terrain Tiles): metres = R·256 + G + B/256 − 32768. */
export function terrariumMetres(r: number, g: number, b: number): number {
  return r * 256 + g + b / 256 - 32768;
}

/** The size of a Terrain Tiles tile, pixels. */
export const DEM_TILE_PX = 256;

/** Global pixel coordinates of a point at a zoom, Web Mercator, 256 px tiles. */
export function demPixel(lon: number, lat: number, zoom: number): { x: number; y: number } {
  const size = DEM_TILE_PX * 2 ** zoom;
  const s = Math.sin(lat * RAD);
  return {
    x: ((lon + 180) / 360) * size,
    y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * size,
  };
}

/** The tiles a set of points needs for a bilinear read (each point's four
 *  neighbouring pixels), as `z/x/y` keys. */
export function demTilesFor(points: { lon: number; lat: number }[], zoom: number): string[] {
  const keys = new Set<string>();
  for (const p of points) {
    if (!located(p.lat, p.lon)) continue;
    const { x, y } = demPixel(p.lon, p.lat, zoom);
    for (const px of [Math.floor(x - 0.5), Math.floor(x - 0.5) + 1]) {
      for (const py of [Math.floor(y - 0.5), Math.floor(y - 0.5) + 1]) {
        keys.add(`${zoom}/${Math.floor(px / DEM_TILE_PX)}/${Math.floor(py / DEM_TILE_PX)}`);
      }
    }
  }
  return [...keys];
}

/** The tiles that cover a box at a zoom (every tile from its north-west corner to
 *  its south-east one), as `z/x/y` keys: the relief under a whole study area. */
export function demTilesForBox(box: SceneBox, zoom: number): string[] {
  const nw = demPixel(box.west, box.north, zoom);
  const se = demPixel(box.east, box.south, zoom);
  const keys: string[] = [];
  const x0 = Math.floor((nw.x - 1) / DEM_TILE_PX);
  const x1 = Math.floor((se.x + 1) / DEM_TILE_PX);
  const y0 = Math.floor((nw.y - 1) / DEM_TILE_PX);
  const y1 = Math.floor((se.y + 1) / DEM_TILE_PX);
  for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) keys.push(`${zoom}/${x}/${y}`);
  return keys;
}

/**
 * A bilinear read of the relief at global pixel coordinates, pixel centres at
 * `i + 0.5`. `pixel(ix, iy)` answers the metres of one pixel or `null` when its
 * tile is missing, and one missing neighbour makes the read `null`: an average
 * with a hole in it would be a number nobody measured.
 */
export function sampleDem(
  x: number,
  y: number,
  pixel: (ix: number, iy: number) => number | null,
): number | null {
  const u = x - 0.5;
  const v = y - 0.5;
  const i0 = Math.floor(u);
  const j0 = Math.floor(v);
  const fx = u - i0;
  const fy = v - j0;
  const a = pixel(i0, j0);
  const b = pixel(i0 + 1, j0);
  const c = pixel(i0, j0 + 1);
  const d = pixel(i0 + 1, j0 + 1);
  if (a == null || b == null || c == null || d == null) return null;
  return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
}

/** The relief under every sample, read once from the drawn model. */
export interface GroundUnderTrack {
  /** Metres above the sea at the take-off point. */
  takeoffM: number;
  /** Metres above the sea under each sample; `NaN` where there is no position. */
  belowM: Float32Array;
}

export interface HeightProfile {
  /** Metres over the ground under the aircraft (estimated), or over the take-off
   *  when `reference` is `takeoff`; `NaN` where the sample has no height. */
  metres: Float32Array;
  reference: 'ground' | 'takeoff';
  /** The largest |ground(take-off) − ground(under the aircraft)|: how far apart
   *  the two references are on this flight. */
  maxShiftM: number;
}

/**
 * The height the profile plots, per sample. Over the ground under the aircraft
 * when the relief was read for every located sample; otherwise over the take-off
 * for all of them (a profile that mixes the two would have steps that are not the
 * flight's).
 */
export function heightProfile(c: FlightColumns, ground: GroundUnderTrack | null): HeightProfile {
  const metres = new Float32Array(c.n);
  let complete = ground != null && Number.isFinite(ground.takeoffM);
  if (complete && ground) {
    for (let i = 0; i < c.n; i++) {
      if (located(c.lat[i], c.lon[i]) && !Number.isFinite(ground.belowM[i])) {
        complete = false;
        break;
      }
    }
  }
  let maxShiftM = 0;
  for (let i = 0; i < c.n; i++) {
    const h = c.height[i];
    if (!Number.isFinite(h)) {
      metres[i] = Number.NaN;
      continue;
    }
    if (complete && ground && located(c.lat[i], c.lon[i])) {
      const shift = ground.takeoffM - ground.belowM[i];
      maxShiftM = Math.max(maxShiftM, Math.abs(shift));
      metres[i] = h + shift;
    } else {
      metres[i] = h;
    }
  }
  return { metres, reference: complete ? 'ground' : 'takeoff', maxShiftM };
}

/**
 * One published limit over the ground under the aircraft: an AGL limit as it is;
 * an AMSL limit minus the relief under the aircraft, or minus the terrain figure
 * the API placed the zone with when the relief was not read (`fallbackGroundM`,
 * the zone's `terrain_m`). `null` when it cannot be placed.
 */
export function limitOverGround(
  metres: number | null,
  reference: string | null,
  groundBelowM: number | null,
  fallbackGroundM: number | null,
): number | null {
  if (metres == null || !Number.isFinite(metres)) return null;
  const kind = referenceKind(reference);
  if (kind === 'agl') return metres;
  if (kind !== 'amsl') return null;
  const g =
    groundBelowM != null && Number.isFinite(groundBelowM)
      ? groundBelowM
      : fallbackGroundM != null && Number.isFinite(fallbackGroundM)
        ? fallbackGroundM
        : null;
  return g == null ? null : metres - g;
}

/** Where a sample sits against a zone's band. */
export type BandSide = 'below' | 'within' | 'above';

export function bandSide(heightM: number, lowerM: number, upperM: number): BandSide {
  if (heightM < lowerM) return 'below';
  if (heightM > upperM) return 'above';
  return 'within';
}

/**
 * Near a limit, the estimate cannot tell the sides apart: the barometer drifts a
 * few metres, the relief is a 25 m model (the drawn DEM and Copernicus GLO-90
 * disagreed by 3,6 m at the reference take-off) and the GPS has its own error.
 * Ten metres is the margin a stretch closer than that to a limit is flagged with.
 */
export const ESTIMATE_MARGIN_M = 10;

/** The zone fields the profile reads (a structural subset of `SceneZone`). */
export interface ProfileZone {
  drawn: boolean;
  rings: number[][][];
  lower_m: number | null;
  lower_reference: string | null;
  upper_m: number | null;
  upper_reference: string | null;
  terrain_m: number | null;
}

/** One stretch of the flight inside a zone's published outline. */
export interface ZoneStretch {
  /** First and last sample index, inclusive. */
  from: number;
  to: number;
  tFromMs: number;
  tToMs: number;
  /** The highest estimated height in the stretch. */
  maxM: number;
  /** Which sides of the band the aircraft was on during it. */
  sides: BandSide[];
  /** Milliseconds at the height of the band. */
  withinMs: number;
  /** The closest the aircraft came to either limit, metres. */
  closestM: number;
}

export interface ZoneProfile {
  /** Index in the scene's zone list. */
  i: number;
  /** Per sample, the band over the ground under the aircraft while inside the
   *  outline; `NaN` outside it. */
  lowerM: Float32Array;
  upperM: Float32Array;
  stretches: ZoneStretch[];
}

/**
 * Point in polygon per sample against every DRAWN zone's rings, and the band at
 * each sample inside. The rings are clipped to the square, so a sample outside
 * the square is not «outside the zone»: it is unknown, and it is reported apart
 * (`outsideSquare`), never folded into a stretch.
 */
export function zoneProfiles(
  c: FlightColumns,
  zones: ProfileZone[],
  box: SceneBox,
  profile: HeightProfile,
  ground: GroundUnderTrack | null,
): { zones: ZoneProfile[]; outsideSquare: { from: number; to: number }[] } {
  const outsideSquare: { from: number; to: number }[] = [];
  const inBox = new Uint8Array(c.n);
  for (let i = 0; i < c.n; i++) {
    const ok = located(c.lat[i], c.lon[i]) && insideBox(box, c.lon[i], c.lat[i]);
    inBox[i] = ok ? 1 : 0;
    if (!ok && located(c.lat[i], c.lon[i])) {
      const last = outsideSquare[outsideSquare.length - 1];
      if (last && last.to === i - 1) last.to = i;
      else outsideSquare.push({ from: i, to: i });
    }
  }
  const out: ZoneProfile[] = [];
  zones.forEach((z, zi) => {
    if (!z.drawn || z.rings.length === 0) return;
    const lowerM = new Float32Array(c.n).fill(Number.NaN);
    const upperM = new Float32Array(c.n).fill(Number.NaN);
    const stretches: ZoneStretch[] = [];
    let open: ZoneStretch | null = null;
    const close = () => {
      if (open) stretches.push(open);
      open = null;
    };
    for (let i = 0; i < c.n; i++) {
      const inside = inBox[i] === 1 && insideRings(z.rings, c.lon[i], c.lat[i]);
      if (!inside) {
        close();
        continue;
      }
      const below = ground && profile.reference === 'ground' ? ground.belowM[i] : null;
      const lower = limitOverGround(z.lower_m, z.lower_reference, below, z.terrain_m);
      const upper = limitOverGround(z.upper_m, z.upper_reference, below, z.terrain_m);
      if (lower == null || upper == null) {
        close();
        continue;
      }
      const lo = Math.max(0, lower);
      lowerM[i] = lo;
      upperM[i] = upper;
      const h = profile.metres[i];
      if (!open) {
        open = {
          from: i,
          to: i,
          tFromMs: c.tMs[i],
          tToMs: c.tMs[i],
          maxM: Number.NEGATIVE_INFINITY,
          sides: [],
          withinMs: 0,
          closestM: Number.POSITIVE_INFINITY,
        };
      }
      const s: ZoneStretch = open;
      if (Number.isFinite(h)) {
        const side = bandSide(h, lo, upper);
        if (!s.sides.includes(side)) s.sides.push(side);
        s.maxM = Math.max(s.maxM, h);
        // A floor on the ground is not a limit anybody can be below.
        const limits = lo > 0 ? [lo, upper] : [upper];
        for (const limit of limits) s.closestM = Math.min(s.closestM, Math.abs(h - limit));
        if (side === 'within' && i > s.from) s.withinMs += c.tMs[i] - c.tMs[i - 1];
      }
      s.to = i;
      s.tToMs = c.tMs[i];
    }
    close();
    out.push({ i: zi, lowerM, upperM, stretches });
  });
  return { zones: out, outsideSquare };
}

/**
 * The top of the profile's vertical axis, metres: the flight with room above it,
 * never under the open category's 120 m plus a margin, so the one reference line
 * every pilot knows is always on it and a hover at 20 m is not a full-height
 * scribble. Rounded up to a step a person reads (10, 20, 25, 50, 100…). A band
 * that starts above it is marked at the top edge, not stretched to fit.
 */
export function profileAxisTop(maxM: number, openCeilingM = 120): number {
  const want = Math.max(Number.isFinite(maxM) ? maxM * 1.2 : 0, openCeilingM * 1.2);
  return niceCeil(want);
}

/** The smallest number at or above `value` made of one of `steps` × 10ⁿ. */
export function niceCeil(value: number, steps = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8]): number {
  if (!(value > 0)) return 1;
  const exp = 10 ** Math.floor(Math.log10(value));
  for (const step of steps) {
    if (step * exp >= value - 1e-9) return step * exp;
  }
  return 10 * exp;
}

/** Ticks from 0 to `top` inclusive at a step of 1, 2, 2.5 or 5 × 10ⁿ, about
 *  `count` of them. */
export function axisTicks(top: number, count = 4): number[] {
  const step = niceCeil(top / count, [1, 2, 2.5, 5]);
  const out: number[] = [];
  for (let v = 0; v <= top + 1e-9; v += step) out.push(Math.round(v * 1000) / 1000);
  return out;
}

/** Time ticks for a flight of `durationMs`: a step a person reads (15 s, 30 s,
 *  1, 2, 5, 10 min…), at most `max` of them, from 0. */
export function timeTicks(durationMs: number, max = 8): number[] {
  const steps = [15, 30, 60, 120, 300, 600, 900, 1800, 3600].map((s) => s * 1000);
  const step = steps.find((s) => durationMs / s <= max) ?? steps[steps.length - 1];
  const out: number[] = [];
  for (let t = 0; t <= durationMs + 1e-9; t += step) out.push(t);
  return out;
}

// --- The chasing camera, outside every block (#308, 2026-09-25) -----------------
//
// The owner, on the first captures: «Seguir» sat INSIDE the CTR and showed a pink
// plane over half the screen. The chasing camera now keeps above the highest top
// of the blocks drawn around the aircraft: it looks down on them from outside,
// so the nearest block reads as a block.

/** The chasing camera's distance to the aircraft, metres: far enough along the
 *  view, at `pitchDeg` from the vertical, for its altitude to clear
 *  `clearAbsM`; never under `minM`. */
export function followDistanceM(
  aircraftAbsM: number,
  clearAbsM: number,
  pitchDeg: number,
  minM: number,
): number {
  const rise = clearAbsM - aircraftAbsM;
  const cos = Math.cos((pitchDeg * Math.PI) / 180);
  if (!(rise > 0) || !(cos > 1e-6)) return minM;
  return Math.max(minM, rise / cos);
}

/** The map zoom that puts the camera `distanceM` from the point it looks at:
 *  MapLibre keeps the camera `cameraToCenterPx` screen pixels from its centre,
 *  and a pixel at a zoom covers `metresPerPixel` (512 px tiles). */
export function zoomForCameraDistance(
  distanceM: number,
  lat: number,
  cameraToCenterPx: number,
): number {
  const circumference = 2 * Math.PI * 6_378_137 * Math.cos(lat * RAD);
  return Math.log2((cameraToCenterPx * circumference) / (512 * distanceM));
}
