// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE ZONES AS VOLUMES (#308, 2026-09-25), with NO runtime import but the other
 * pure modules of the view.
 *
 * The owner, after three drawings he could not read (plates that tinted the whole
 * square, walls and then a fence floating along one edge): «ya tienes todas las
 * restricciones de ENAIRE, sería pintarlas en 3D para ver la altura y cómo el dron
 * se mete dentro de esas zonas o no». So each zone is drawn as what it is — a
 * block of air from its floor to its top — and the track says, by its colour,
 * where the aircraft was inside one.
 *
 * ## Why a STUDY AREA, measured
 *
 * The scene square is kilometres wide (±1 km at least around the take-off, up to
 * ±4 km) and a CTR is 245 m thick: a volume the size of the square is a sheet,
 * and a translucent sheet over the square is the tint the owner could not read.
 * Clipped to a box around what the page is about (the track, or the operation)
 * with a margin, each zone becomes a block of a size a person can see as a block.
 * The faces the clipping made are NOT the zone's limits: they are drawn apart
 * (dashed, lighter) and the view says «cortado al área de estudio».
 *
 * ## What lives here
 *
 * The geometry in degrees and the flags — which edge is a real limit, which one
 * the clipping made, where a vertical corner goes, the pieces of the floor and
 * the top surfaces —, the colours by zone, the state of the aircraft against
 * every volume per sample, and the ticks of the pole. The heights of a surface
 * are NOT here: they need the relief, which the drawing reads
 * (`zone-volumes.ts`), and they are placed by the same `limitOverGround` the
 * profile uses, so the block the person sees and the colour of the track agree.
 */

import type { SceneBox, SceneZone } from '@/lib/api';
import { type HeightProfile, limitOverGround, located, type ZoneProfile } from './flight-view.ts';
import { insideRings, metresBetween } from './view.ts';

// --- The study area -------------------------------------------------------------

/** Metres around the track (or the operation) the study area adds. */
export const STUDY_MARGIN_M = 300;

/** The smallest side of the study area, metres: a hover of 20 m still gets a
 *  block of air around it that reads as one. */
export const STUDY_MIN_SIDE_M = 800;

/** The drawing's ceiling, metres over the ground: the API's
 *  `scene3d.DISPLAY_CEILING_M`, which marks a zone `capped` above it. */
export const DISPLAY_CEILING_M = 600;

const EARTH_RADIUS_M = 6_371_008.8;

/** Degrees of latitude and longitude per metre at a latitude. */
function perMetre(lat: number): { lat: number; lon: number } {
  const dLat = 180 / Math.PI / EARTH_RADIUS_M;
  return { lat: dLat, lon: dLat / Math.cos((lat * Math.PI) / 180) };
}

/**
 * The box the zones are clipped to: the bounding box of `points` (the located
 * samples of a track, or an operation's point and areas) plus `marginM`, grown
 * around its centre to at least `minSideM` a side, and never beyond `limit` (the
 * scene's square, where the zones were read). With no located point, the square.
 */
export function studyBox(
  points: { lon: number; lat: number }[],
  limit: SceneBox,
  marginM = STUDY_MARGIN_M,
  minSideM = STUDY_MIN_SIDE_M,
): SceneBox {
  let west = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  for (const p of points) {
    if (!located(p.lat, p.lon)) continue;
    west = Math.min(west, p.lon);
    east = Math.max(east, p.lon);
    south = Math.min(south, p.lat);
    north = Math.max(north, p.lat);
  }
  if (!Number.isFinite(west)) return { ...limit };
  const k = perMetre((south + north) / 2);
  west -= marginM * k.lon;
  east += marginM * k.lon;
  south -= marginM * k.lat;
  north += marginM * k.lat;
  const grow = (lo: number, hi: number, min: number): [number, number] => {
    if (hi - lo >= min) return [lo, hi];
    const mid = (lo + hi) / 2;
    return [mid - min / 2, mid + min / 2];
  };
  [west, east] = grow(west, east, minSideM * k.lon);
  [south, north] = grow(south, north, minSideM * k.lat);
  return {
    west: Math.max(west, limit.west),
    east: Math.min(east, limit.east),
    south: Math.max(south, limit.south),
    north: Math.min(north, limit.north),
  };
}

// --- Clipping -------------------------------------------------------------------

/** A ring without its closing point. */
function open(ring: number[][]): number[][] {
  const n = ring.length;
  if (n > 1 && ring[0][0] === ring[n - 1][0] && ring[0][1] === ring[n - 1][1]) {
    return ring.slice(0, n - 1);
  }
  return ring.slice();
}

/** Twice the signed area of an OPEN ring (the shoelace), degrees². */
function area2(pts: number[][]): number {
  let a = 0;
  for (let k = 0; k < pts.length; k++) {
    const p = pts[k];
    const q = pts[(k + 1) % pts.length];
    a += p[0] * q[1] - q[0] * p[1];
  }
  return a;
}

/**
 * A ring clipped to an axis-aligned box (Sutherland–Hodgman over the box's four
 * sides, which is exact for a convex clip): closed, `[lon, lat]`, winding kept —
 * or `[]` when nothing with an area is left. A vertex the clipping creates lies
 * EXACTLY on the box's side (the crossing is solved for the other coordinate), so
 * an edge along the side is recognised without a tolerance.
 */
export function clipRingToBox(ring: number[][], box: SceneBox): number[][] {
  let pts = open(ring);
  const atX = (a: number[], b: number[], x: number) => [
    x,
    a[1] + ((x - a[0]) * (b[1] - a[1])) / (b[0] - a[0]),
  ];
  const atY = (a: number[], b: number[], y: number) => [
    a[0] + ((y - a[1]) * (b[0] - a[0])) / (b[1] - a[1]),
    y,
  ];
  const sides: [(p: number[]) => boolean, (a: number[], b: number[]) => number[]][] = [
    [(p) => p[0] >= box.west, (a, b) => atX(a, b, box.west)],
    [(p) => p[0] <= box.east, (a, b) => atX(a, b, box.east)],
    [(p) => p[1] >= box.south, (a, b) => atY(a, b, box.south)],
    [(p) => p[1] <= box.north, (a, b) => atY(a, b, box.north)],
  ];
  for (const [inside, cross] of sides) {
    const out: number[][] = [];
    for (let k = 0; k < pts.length; k++) {
      const cur = pts[k];
      const prev = pts[(k + pts.length - 1) % pts.length];
      const ci = inside(cur);
      const pi = inside(prev);
      if (ci) {
        if (!pi) out.push(cross(prev, cur));
        out.push(cur);
      } else if (pi) {
        out.push(cross(prev, cur));
      }
    }
    pts = out;
    if (pts.length === 0) return [];
  }
  const clean: number[][] = [];
  for (const p of pts) {
    const last = clean[clean.length - 1];
    if (!last || last[0] !== p[0] || last[1] !== p[1]) clean.push(p);
  }
  while (
    clean.length > 1 &&
    clean[0][0] === clean[clean.length - 1][0] &&
    clean[0][1] === clean[clean.length - 1][1]
  ) {
    clean.pop();
  }
  if (clean.length < 3 || Math.abs(area2(clean)) < 1e-14) return [];
  return [...clean, clean[0]];
}

/**
 * The API rounds clipped vertices to 6 decimals and sends its square unrounded,
 * so an edge along the SQUARE's side sits up to 5e-7° off it (the trap of
 * 2026-09-24, `view.ts`); 2e-6° is ~0,2 m. The study box's sides are exact.
 */
const SQUARE_EPSILON = 2e-6;
const STUDY_EPSILON = 1e-9;

function alongSide(a: number[], b: number[], box: SceneBox, eps: number): boolean {
  const same = (x: number, y: number) => Math.abs(x - y) < eps;
  return (
    (same(a[0], box.west) && same(b[0], box.west)) ||
    (same(a[0], box.east) && same(b[0], box.east)) ||
    (same(a[1], box.south) && same(b[1], box.south)) ||
    (same(a[1], box.north) && same(b[1], box.north))
  );
}

// --- The blocks -----------------------------------------------------------------

export interface BlockEdge {
  a: number[];
  b: number[];
  /** The clipping made it (the study area's side, or the square's): not a limit
   *  of the zone, and never drawn as one. */
  cut: boolean;
}

export interface BlockCorner {
  at: number[];
  /** Between two cut edges (a corner of the study area): drawn dashed. */
  cut: boolean;
}

/** A piece of the floor or the top surface: an OPEN contour and its holes. */
export interface SurfacePiece {
  contour: number[][];
  holes: number[][][];
}

export interface ZoneBlock {
  /** Index in the scene's zone list. */
  i: number;
  /** The zone's rings clipped to the study area, closed. */
  rings: number[][][];
  edges: BlockEdge[];
  corners: BlockCorner[];
  /** The footprint in cells of at most `cellM` a side, so a surface can follow
   *  the relief vertex by vertex (see `zone-volumes.ts`). */
  surface: SurfacePiece[];
  /** Where the block's label stands on the ground plan: the middle of its
   *  longest run of real edges, or the middle of its footprint when it has none. */
  label: { lon: number; lat: number; onEdge: boolean };
  /** No real edge inside the study area: the zone covers all of it. */
  coversStudy: boolean;
}

/** A turn sharper than this at a vertex is a corner: a vertical edge goes there. */
export const CORNER_TURN_DEG = 30;

/** Side of the cells a surface is cut into, metres (the relief model is 25 m). */
export const SURFACE_CELL_M = 40;

function drawable(z: SceneZone): boolean {
  return z.drawn && z.base_m != null && z.top_m != null && z.rings.length > 0;
}

/** The turn at `b` between `a→b` and `b→c`, degrees, in metres on the ground. */
function turnDeg(a: number[], b: number[], c: number[]): number {
  const k = perMetre(b[1]);
  const ux = (b[0] - a[0]) / k.lon;
  const uy = (b[1] - a[1]) / k.lat;
  const vx = (c[0] - b[0]) / k.lon;
  const vy = (c[1] - b[1]) / k.lat;
  const nu = Math.hypot(ux, uy);
  const nv = Math.hypot(vx, vy);
  if (nu === 0 || nv === 0) return 0;
  const cos = Math.max(-1, Math.min(1, (ux * vx + uy * vy) / (nu * nv)));
  return (Math.acos(cos) * 180) / Math.PI;
}

/**
 * Every DRAWN zone that reaches into the study area, as a block: its rings
 * clipped to the area, each edge flagged real or cut, the corners where a
 * vertical edge is drawn (a sharp turn, or where a real edge meets the clipping),
 * the pieces of its footprint, and where its label goes.
 */
export function zoneBlocks(
  zones: SceneZone[],
  square: SceneBox,
  study: SceneBox,
  cellM = SURFACE_CELL_M,
): ZoneBlock[] {
  const out: ZoneBlock[] = [];
  zones.forEach((z, i) => {
    if (!drawable(z)) return;
    const rings = z.rings.map((r) => clipRingToBox(r, study)).filter((r) => r.length > 0);
    if (rings.length === 0) return;
    const edges: BlockEdge[] = [];
    const corners: BlockCorner[] = [];
    let bestRun: number[][] = [];
    let bestLength = 0;
    for (const ring of rings) {
      const pts = open(ring);
      const n = pts.length;
      const cut = pts.map((_, k) => {
        const a = pts[k];
        const b = pts[(k + 1) % n];
        return alongSide(a, b, study, STUDY_EPSILON) || alongSide(a, b, square, SQUARE_EPSILON);
      });
      for (let k = 0; k < n; k++) edges.push({ a: pts[k], b: pts[(k + 1) % n], cut: cut[k] });
      for (let k = 0; k < n; k++) {
        const before = cut[(k + n - 1) % n];
        const after = cut[k];
        const sharp = turnDeg(pts[(k + n - 1) % n], pts[k], pts[(k + 1) % n]) > CORNER_TURN_DEG;
        if (before !== after) corners.push({ at: pts[k], cut: false });
        else if (sharp) corners.push({ at: pts[k], cut: before && after });
      }
      // The longest run of consecutive real edges, where the label goes. A ring
      // whose every edge is real closes on itself and its run starts anywhere.
      const start = cut.indexOf(true);
      let run: number[][] = [];
      let length = 0;
      const flush = () => {
        if (length > bestLength) {
          bestRun = run;
          bestLength = length;
        }
        run = [];
        length = 0;
      };
      for (let s = 0; s < n; s++) {
        const k = ((start < 0 ? 0 : start) + s) % n;
        if (cut[k]) {
          flush();
          continue;
        }
        const a = pts[k];
        const b = pts[(k + 1) % n];
        if (run.length === 0) run.push(a);
        run.push(b);
        length += metresBetween(a, b);
      }
      flush();
    }
    const coversStudy = edges.every((e) => e.cut || metresBetween(e.a, e.b) < 0.5);
    let label: ZoneBlock['label'];
    if (!coversStudy && bestLength > 0) {
      const [lon, lat] = alongPath(bestRun, bestLength / 2);
      label = { lon, lat, onEdge: true };
    } else {
      const largest = rings.reduce((a, b) =>
        Math.abs(area2(open(b))) > Math.abs(area2(open(a))) ? b : a,
      );
      const [lon, lat] = centroid(open(largest));
      label = { lon, lat, onEdge: false };
    }
    out.push({
      i,
      rings,
      edges,
      corners,
      surface: surfacePieces(rings, study, cellM),
      label,
      coversStudy,
    });
  });
  return out;
}

/**
 * The footprint cut into cells of at most `cellM` a side. A cell every ring
 * clips to the WHOLE cell is inside by even–odd (a hole that covers it cancels
 * the outline that does); a cell cut by a ring keeps the cut pieces, as holes of
 * the cell when the cell is otherwise inside, as islands when it is not.
 */
export function surfacePieces(rings: number[][][], study: SceneBox, cellM: number): SurfacePiece[] {
  let west = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  for (const ring of rings) {
    for (const [x, y] of ring) {
      west = Math.min(west, x);
      east = Math.max(east, x);
      south = Math.min(south, y);
      north = Math.max(north, y);
    }
  }
  west = Math.max(west, study.west);
  east = Math.min(east, study.east);
  south = Math.max(south, study.south);
  north = Math.min(north, study.north);
  if (!(east > west && north > south)) return [];
  const k = perMetre((south + north) / 2);
  const nx = Math.max(1, Math.ceil((east - west) / (cellM * k.lon)));
  const ny = Math.max(1, Math.ceil((north - south) / (cellM * k.lat)));
  const dx = (east - west) / nx;
  const dy = (north - south) / ny;
  const out: SurfacePiece[] = [];
  for (let iy = 0; iy < ny; iy++) {
    for (let ix = 0; ix < nx; ix++) {
      const cell: SceneBox = {
        west: west + ix * dx,
        east: ix === nx - 1 ? east : west + (ix + 1) * dx,
        south: south + iy * dy,
        north: iy === ny - 1 ? north : south + (iy + 1) * dy,
      };
      const whole = Math.abs((cell.east - cell.west) * (cell.north - cell.south));
      let full = 0;
      const partial: number[][][] = [];
      for (const ring of rings) {
        const piece = clipRingToBox(ring, cell);
        if (piece.length === 0) continue;
        const a = Math.abs(area2(open(piece))) / 2;
        if (Math.abs(a - whole) <= whole * 1e-6) full++;
        else partial.push(open(piece));
      }
      const square = [
        [cell.west, cell.south],
        [cell.east, cell.south],
        [cell.east, cell.north],
        [cell.west, cell.north],
      ];
      if (full % 2 === 1) out.push({ contour: square, holes: partial });
      else for (const p of partial) out.push({ contour: p, holes: [] });
    }
  }
  return out;
}

/** The point `distanceM` metres along a path of `[lon, lat]` points. */
function alongPath(path: number[][], distanceM: number): [number, number] {
  let left = distanceM;
  for (let k = 0; k + 1 < path.length; k++) {
    const d = metresBetween(path[k], path[k + 1]);
    if (left <= d && d > 0) {
      const f = left / d;
      return [
        path[k][0] + (path[k + 1][0] - path[k][0]) * f,
        path[k][1] + (path[k + 1][1] - path[k][1]) * f,
      ];
    }
    left -= d;
  }
  const last = path[path.length - 1];
  return [last[0], last[1]];
}

/** The centroid of an OPEN ring, or the mean of its points when it has no area. */
function centroid(pts: number[][]): [number, number] {
  const a = area2(pts);
  if (Math.abs(a) < 1e-14) {
    const n = Math.max(1, pts.length);
    return [pts.reduce((s, p) => s + p[0], 0) / n, pts.reduce((s, p) => s + p[1], 0) / n];
  }
  let cx = 0;
  let cy = 0;
  for (let k = 0; k < pts.length; k++) {
    const p = pts[k];
    const q = pts[(k + 1) % pts.length];
    const cross = p[0] * q[1] - q[0] * p[1];
    cx += (p[0] + q[0]) * cross;
    cy += (p[1] + q[1]) * cross;
  }
  return [cx / (3 * a), cy / (3 * a)];
}

/** Points from `a` to `b`, both included, at most `stepM` metres apart: a wall
 *  follows the relief at the model's own resolution. */
export function densify(a: number[], b: number[], stepM: number): number[][] {
  const pieces = Math.max(1, Math.ceil(metresBetween(a, b) / stepM));
  const out: number[][] = [];
  for (let p = 0; p <= pieces; p++) {
    const t = p / pieces;
    out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
  }
  return out;
}

// --- The heights of a block at a point --------------------------------------------

export interface BandAt {
  /** Metres over the ground at the point; 0 when the zone starts at the ground. */
  floor: number;
  /** Metres over the ground, at most `DISPLAY_CEILING_M`. */
  top: number;
  /** The top is the drawing's ceiling, not the zone's. */
  capped: boolean;
}

/**
 * A zone's band over the ground at one point, placed by the SAME rule as the
 * profile (`limitOverGround`): an AGL limit as it is, an AMSL one minus the
 * relief there (or the zone's terrain figure when the relief is unknown). The top
 * stops at the drawing's ceiling and says so. `null` when it cannot be placed.
 */
export function bandAt(z: SceneZone, groundM: number | null): BandAt | null {
  const lower = limitOverGround(z.lower_m, z.lower_reference, groundM, z.terrain_m);
  const upper = limitOverGround(z.upper_m, z.upper_reference, groundM, z.terrain_m);
  if (lower == null || upper == null) return null;
  const floor = Math.max(0, lower);
  const capped = upper > DISPLAY_CEILING_M;
  const top = Math.max(floor, Math.min(upper, DISPLAY_CEILING_M));
  return { floor, top, capped };
}

// --- Colours ----------------------------------------------------------------------

/**
 * The brand's colours a zone is painted in, one per zone. The chromatic tokens
 * of the design system, in this order; `--ok` is left out on purpose — a green
 * block of air reads as «you may fly here», which the product never says (#223).
 * A fifth zone repeats the first colour: its label and its card still name it.
 */
export const ZONE_COLOUR_TOKENS = [
  '--destructive',
  '--info',
  '--warn',
  '--muted-foreground',
] as const;

/**
 * The colour token of each DRAWN zone, by index in the list (`null` for a zone
 * that is not drawn): lowest floor first, so the zone nearest the ground — the
 * one a small drone meets — always gets the first colour, and the same zone gets
 * the same colour in the 3D view, its label, the profile and the legend.
 */
export function zoneColourTokens(zones: SceneZone[]): (string | null)[] {
  const order = zones
    .map((z, i) => ({ z, i }))
    .filter(({ z }) => drawable(z))
    .sort((a, b) => (a.z.base_m ?? 0) - (b.z.base_m ?? 0) || a.i - b.i);
  const out: (string | null)[] = zones.map(() => null);
  order.forEach(({ i }, k) => {
    out[i] = ZONE_COLOUR_TOKENS[k % ZONE_COLOUR_TOKENS.length];
  });
  return out;
}

// --- The aircraft against the volumes ---------------------------------------------

/** No zone: the aircraft outside every drawn volume (or its height unknown). */
export const OUTSIDE = -1;

/**
 * Per sample, the zone (index in the list) whose VOLUME held the aircraft:
 * horizontally inside its published outline AND between its floor and its top,
 * with the profile's own estimate of the height over the ground and its own
 * bands (`zoneProfiles`), so the track's colour and the profile never disagree.
 * Two volumes at once: the first in the list. `OUTSIDE` otherwise.
 */
export function volumeStates(profile: HeightProfile, bands: ZoneProfile[]): Int16Array {
  const n = profile.metres.length;
  const out = new Int16Array(n).fill(OUTSIDE);
  const ordered = [...bands].sort((a, b) => a.i - b.i);
  for (let s = 0; s < n; s++) {
    const h = profile.metres[s];
    if (!Number.isFinite(h)) continue;
    for (const zp of ordered) {
      const lo = zp.lowerM[s];
      const hi = zp.upperM[s];
      if (Number.isFinite(lo) && Number.isFinite(hi) && h >= lo && h <= hi) {
        out[s] = zp.i;
        break;
      }
    }
  }
  return out;
}

/**
 * The decimated vertices plus the samples on both sides of every change of
 * state, sorted: RDP keeps the shape of the path, not the moment it crossed a
 * floor, and a colour that changes between two kept vertices far apart would
 * paint metres of the wrong colour.
 */
export function withTransitions(kept: number[], states: ArrayLike<number>): number[] {
  const set = new Set(kept);
  for (let i = 1; i < states.length; i++) {
    if (states[i] !== states[i - 1]) {
      set.add(i - 1);
      set.add(i);
    }
  }
  return [...set].sort((a, b) => a - b);
}

export interface PoleTick {
  /** Index in the zone list. */
  i: number;
  /** The zone's floor over the ground under the aircraft, metres. */
  floorM: number;
}

/**
 * The floors the pole under the aircraft is marked at: every drawn zone whose
 * published outline holds the point and that does not start at the ground,
 * lowest first, placed with the relief under the aircraft like the profile.
 */
export function poleTicks(
  zones: SceneZone[],
  lon: number,
  lat: number,
  groundBelowM: number | null,
): PoleTick[] {
  if (!located(lat, lon)) return [];
  const out: PoleTick[] = [];
  zones.forEach((z, i) => {
    if (!drawable(z) || !insideRings(z.rings, lon, lat)) return;
    const band = bandAt(z, groundBelowM);
    if (band && band.floor > 0) out.push({ i, floorM: band.floor });
  });
  return out.sort((a, b) => a.floorM - b.floorM);
}

/** The margin around a SHOOT's point and areas: the 120 m disc the shoot's view
 *  draws reaches 600 m from the point (`map.ts::CEILING_RADIUS_M`), and a zone
 *  cut inside that disc would read as ending where the disc still goes on. */
export const SHOOT_STUDY_MARGIN_M = 600;

/** The study area of a shoot's view: its point and its drawn areas, with the
 *  shoot's margin. Pure, so the page (the chip and the legend) and the drawing
 *  cut the zones to the same box. */
export function shootStudyBox(
  point: { lon: number; lat: number },
  areas: { ring: number[][] }[],
  square: SceneBox,
): SceneBox {
  const points = [point];
  for (const a of areas) for (const [lon, lat] of a.ring) points.push({ lon, lat });
  return studyBox(points, square, SHOOT_STUDY_MARGIN_M);
}
