// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The arithmetic of the shoot's 3D view (issue #292), with NO runtime import.
 *
 * Everything here is pure so it runs under `node --test` and so the phone —which
 * by the owner's rule of 2026-09-23 never loads MapLibre, three.js or the terrain—
 * can use the gate below without downloading a byte of the drawing. The drawing
 * itself lives in `map.ts`, reached only through a dynamic `import()` behind
 * `canDraw3d`.
 */

// Type-only: erased at runtime, so this module still imports nothing.
import type { SceneBox, SceneCadastre, SceneCadastrePart, SceneZone, SunSample } from '@/lib/api';

// --- The gate -------------------------------------------------------------------

/** The `md` breakpoint of the design system, and the hero's own rule (#275). */
export const MIN_WIDTH_PX = 768;

export interface DeviceFacts {
  /** `window.innerWidth`. */
  width: number;
  /** The smaller side of `window.screen`, which a rotated phone does not change. */
  screenShortSide: number;
  /** `matchMedia('(any-pointer: fine)').matches`: a mouse or a trackpad somewhere. */
  finePointer: boolean;
  webgl2: boolean;
}

export type GateAnswer = 'draw' | 'narrow' | 'touch-only' | 'no-webgl2';

/**
 * Whether this device gets the 3D view, and if not, why.
 *
 * The owner's rule (2026-09-23): the 3D view is for the web on a computer or a
 * tablet; a phone gets the same facts as text and downloads nothing of the view.
 * So: a window narrower than `md` does not draw; neither does a touch-only device
 * whose SCREEN is phone-sized even if it is held sideways (a phone in landscape
 * is 800+ px wide); and without WebGL2 MapLibre cannot draw at all. A tablet —
 * touch-only, but a short side of 768 px or more — draws.
 */
export function canDraw3d(d: DeviceFacts): GateAnswer {
  if (d.width < MIN_WIDTH_PX) return 'narrow';
  if (!d.finePointer && d.screenShortSide < MIN_WIDTH_PX) return 'touch-only';
  if (!d.webgl2) return 'no-webgl2';
  return 'draw';
}

// --- Zones ----------------------------------------------------------------------

export type ZoneTone = 'prohibited' | 'notice' | 'info' | 'other';

/**
 * What each ED-318 `type` SAYS, with the same three steps as the «dónde volar»
 * map (`VolarMap.tsx`) so a zone is not red on one screen and amber on another.
 * A type servAIS does not publish today is grey: tinting it would assert
 * something we do not know.
 */
const ZONE_TONES: Record<string, ZoneTone> = {
  PROHIBITED: 'prohibited',
  REQ_AUTHORIZATION: 'prohibited',
  RESTRICTED: 'notice',
  REQ_NOTIFICATION: 'notice',
  CONDITIONAL: 'notice',
  INFORMATION: 'info',
};

export function zoneTone(type: string | null | undefined): ZoneTone {
  return (type && ZONE_TONES[type]) || 'other';
}

/**
 * The zones the TAKE-OFF point falls inside (the API's `over_point`, measured
 * against the whole published outline), drawn or not: a zone the view cannot
 * place still has a published band, and whether the point is inside it is the
 * first thing a pilot asks. The chip over the canvas prints them.
 */
export function zonesOverTakeoff(zones: SceneZone[]): number[] {
  return zones.flatMap((z, i) => (z.over_point ? [i] : []));
}

/** Metres between two `[lon, lat]` points. Equirectangular: exact enough inside
 *  a square of a few kilometres. */
export function metresBetween(a: number[], b: number[]): number {
  const k = perMetre((a[1] + b[1]) / 2);
  return Math.hypot((b[0] - a[0]) / k.lon, (b[1] - a[1]) / k.lat);
}

/**
 * Even–odd point in polygon over EVERY ring of a zone: a hole subtracts and a
 * second island adds, which is how MapLibre and the API (`scene3d.contains`)
 * read the same rings. `[lon, lat]`, LON FIRST.
 */
export function insideRings(rings: number[][][], lon: number, lat: number): boolean {
  let inside = false;
  for (const ring of rings) {
    for (let k = 0; k + 1 < ring.length; k++) {
      const [x0, y0] = ring[k];
      const [x1, y1] = ring[k + 1];
      if (y0 > lat !== y1 > lat) {
        const x = x0 + ((lat - y0) * (x1 - x0)) / (y1 - y0);
        if (x > lon) inside = !inside;
      }
    }
  }
  return inside;
}

/** Whether a point lies inside the square (edges included). */
export function insideBox(box: SceneBox, lon: number, lat: number): boolean {
  return lon >= box.west && lon <= box.east && lat >= box.south && lat <= box.north;
}

/**
 * A zone's name and its band AS ENAIRE PUBLISHES IT, the one line the label, the
 * chip, the hover card and the profile all print: «CTR SANTANDER · 60 M AGL – 305 M
 * AGL». The published text, never our conversion: the conversion is the drawing's.
 */
export function zoneBandLine(z: SceneZone, unnamed: string): string {
  return `${z.name ?? unnamed} · ${z.lower_text ?? '—'} – ${z.upper_text ?? '—'}`;
}

// --- Shapes ---------------------------------------------------------------------

const EARTH_RADIUS_M = 6_371_008.8;

/** Degrees of latitude and longitude per metre at a latitude. */
function perMetre(lat: number): { lat: number; lon: number } {
  const dLat = 180 / Math.PI / EARTH_RADIUS_M;
  return { lat: dLat, lon: dLat / Math.cos((lat * Math.PI) / 180) };
}

/** A closed ring approximating a circle, `[lon, lat]` pairs, counter-clockwise. */
export function circle(lon: number, lat: number, radiusM: number, steps = 48): number[][] {
  const k = perMetre(lat);
  const ring: number[][] = [];
  for (let s = 0; s < steps; s++) {
    const a = (2 * Math.PI * s) / steps;
    ring.push([lon + Math.cos(a) * radiusM * k.lon, lat + Math.sin(a) * radiusM * k.lat]);
  }
  ring.push(ring[0]);
  return ring;
}

/**
 * The square split into cells, each a closed ring.
 *
 * It is how the 120 m plane follows the relief: MapLibre lifts a whole
 * extrusion by the terrain at ITS centroid, so one big slab would be flat at
 * the height of the middle of the square, and «120 m from the nearest point of
 * the surface» is a height over the GROUND. Cells of a few hundred metres make
 * it a stepped surface that follows the ground — an approximation, and the
 * legend says so.
 */
export function cells(box: SceneBox, cellM: number): number[][][] {
  const mid = (box.south + box.north) / 2;
  const k = perMetre(mid);
  const stepLat = cellM * k.lat;
  const stepLon = cellM * k.lon;
  const out: number[][][] = [];
  for (let s = box.south; s < box.north - 1e-12; s += stepLat) {
    const n = Math.min(s + stepLat, box.north);
    for (let w = box.west; w < box.east - 1e-12; w += stepLon) {
      const e = Math.min(w + stepLon, box.east);
      out.push([
        [w, s],
        [e, s],
        [e, n],
        [w, n],
        [w, s],
      ]);
    }
  }
  return out;
}

/** The cells whose centre lies within `radiusM` of a point. */
export function cellsWithin(
  grid: number[][][],
  lon: number,
  lat: number,
  radiusM: number,
): number[][][] {
  const k = perMetre(lat);
  return grid.filter((ring) => {
    const cx = (ring[0][0] + ring[2][0]) / 2;
    const cy = (ring[0][1] + ring[2][1]) / 2;
    return Math.hypot((cx - lon) / k.lon, (cy - lat) / k.lat) <= radiusM;
  });
}

/** The point `distanceM` metres from `(lon, lat)` along a bearing from true north. */
export function towardsBearing(
  lon: number,
  lat: number,
  bearingDeg: number,
  distanceM: number,
): [number, number] {
  const k = perMetre(lat);
  const a = (bearingDeg * Math.PI) / 180;
  return [lon + Math.sin(a) * distanceM * k.lon, lat + Math.cos(a) * distanceM * k.lat];
}

// --- The sun --------------------------------------------------------------------

/** `HH:MM` → minutes of the day, or null. */
function minutes(hhmm: string | null | undefined): number | null {
  const m = /^(\d{1,2}):(\d{2})/.exec(hhmm ?? '');
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

/**
 * The sample nearest the shoot's start time; with no start time, the one
 * nearest solar noon. `null` when there are no samples (the sky could not be
 * worked out, never «no sun»).
 */
export function sunAt(
  samples: SunSample[],
  start: string | null | undefined,
  solarNoon: string | null | undefined,
): SunSample | null {
  const target = minutes(start) ?? minutes(solarNoon);
  if (!samples.length || target == null) return null;
  let best: SunSample | null = null;
  let bestGap = Number.POSITIVE_INFINITY;
  for (const s of samples) {
    const t = minutes(s.time);
    if (t == null) continue;
    const gap = Math.abs(t - target);
    if (gap < bestGap) {
      best = s;
      bestGap = gap;
    }
  }
  return best;
}

/**
 * MapLibre's `light.position` for the sun: `[radial, azimuthal, polar]`.
 *
 * With `anchor: 'map'` the azimuthal angle is degrees clockwise from true north,
 * which is exactly the solar azimuth; the polar angle is measured from the
 * ZENITH, so it is 90° minus the elevation. With the sun at or below the horizon
 * there is no direction to light from, and the answer is `null` (the view keeps
 * its default light and says so).
 */
export function lightPosition(sun: SunSample | null): [number, number, number] | null {
  if (!sun || sun.elevation_deg <= 0) return null;
  const polar = Math.max(0, Math.min(90, 90 - sun.elevation_deg));
  return [1.5, ((sun.azimuth_deg % 360) + 360) % 360, polar];
}

// --- The Catastro's heights (#303) -----------------------------------------------

/**
 * The Catastro's building parts as extrusions: one Polygon feature per polygon,
 * carrying the ESTIMATED height (`floors × metres per floor`, from the API). A
 * part without a height (no count, or zero floors above ground) is not drawn —
 * the API already leaves those out, and this does not trust that.
 */
export function cadastreFeatures(parts: SceneCadastrePart[]) {
  const features = [];
  for (const part of parts) {
    if (part.height_m == null || !(part.height_m > 0)) continue;
    for (const polygon of part.polygons) {
      features.push({
        type: 'Feature' as const,
        properties: { height: part.height_m, floors: part.floors },
        geometry: { type: 'Polygon' as const, coordinates: polygon },
      });
    }
  }
  return { type: 'FeatureCollection' as const, features };
}

/** Whether a Catastro answer has anything to swap in: parts with a height, and
 *  the box they replace OpenStreetMap inside. */
export function cadastreDrawable(answer: SceneCadastre | null): answer is SceneCadastre {
  return !!answer?.available && !!answer.box && answer.parts.some((p) => (p.height_m ?? 0) > 0);
}

/**
 * The box the Catastro was asked, as a GeoJSON Polygon — what the OpenStreetMap
 * buildings are filtered against: one that TOUCHES it is hidden (MapLibre's
 * `distance` to a polygon is 0 when they intersect), because the Catastro answers
 * every part that intersects the same box and would stand in the same place.
 */
export function boxPolygon(box: SceneBox) {
  return {
    type: 'Polygon' as const,
    coordinates: [
      [
        [box.west, box.south],
        [box.east, box.south],
        [box.east, box.north],
        [box.west, box.north],
        [box.west, box.south],
      ],
    ],
  };
}
