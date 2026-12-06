// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The geometry of the GNSS section (issue #288): which hours the table prints,
 * where the terrain's horizon is drawn on the sky plot, and the mark each
 * constellation gets. NO imports on purpose, so `node --test` runs it without a
 * bundler — the shape of `light.ts`.
 *
 * NOTHING ORBITAL IS COMPUTED HERE. Every azimuth, elevation and DOP arrives
 * from the API, which propagates the orbits with SGP4 (`aerset_domain.gnss`);
 * a second propagator in the browser would be a second opinion about the same
 * sky.
 */

/** The minimal shape of an hour this module reads (`api.ts::GnssHour`). */
export interface Hour {
  time: string;
}

/** The most rows the table prints before it thins itself out. */
export const MAX_ROWS = 13;

/**
 * The rows of the table.
 *
 * A slot is short and printed whole. A whole day is 23 to 25 hours, and a table
 * that long is not read: it keeps every other hour AND the two hours the
 * summary names — the worst geometry and the first without a fix — so the
 * figure above the table is always a row inside it.
 */
export function gnssRows<T extends Hour>(
  hours: T[],
  keep: (string | null | undefined)[] = [],
): T[] {
  if (hours.length <= MAX_ROWS) return hours;
  const named = new Set(keep.filter((t): t is string => Boolean(t)));
  return hours.filter((h, i) => i % 2 === 0 || named.has(h.time));
}

/** A plan-view point: north up, the zenith at `centre`, the horizon at `radius`. */
function point(azimuthDeg: number, elevationDeg: number, centre: number, radius: number) {
  const r = (radius * (90 - Math.max(0, Math.min(elevationDeg, 90)))) / 90;
  const a = (azimuthDeg * Math.PI) / 180;
  return { x: centre + r * Math.sin(a), y: centre - r * Math.cos(a) };
}

/**
 * The SVG path of the sky the terrain hides: the ring between the flat horizon
 * and the terrain's horizon, one vertex per azimuth bin. Drawn with
 * `fill-rule: evenodd`, so the outer circle minus the inner polygon is what
 * paints. A bin at or below 0° touches the outer circle and hides nothing.
 * Empty when there is no profile.
 */
export function horizonPath(
  horizonDeg: number[],
  stepDeg: number,
  centre: number,
  radius: number,
): string {
  if (horizonDeg.length === 0) return '';
  const outer =
    `M ${centre - radius} ${centre} ` +
    `A ${radius} ${radius} 0 1 0 ${centre + radius} ${centre} ` +
    `A ${radius} ${radius} 0 1 0 ${centre - radius} ${centre} Z`;
  const inner = horizonDeg
    .map((elevation, i) => {
      const p = point(i * stepDeg, elevation, centre, radius);
      return `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
    })
    .join(' ');
  return `${outer} ${inner} Z`;
}

/** The radius, on the plan view, of a ring at `elevationDeg`. */
export function ringRadius(elevationDeg: number, radius: number): number {
  return (radius * (90 - elevationDeg)) / 90;
}

/**
 * The mark of each constellation. SHAPES, never colours: a colour on this
 * product means a state (`DESIGN.md`), and four colours for four systems would
 * invent four meanings. Ink fill for a satellite in view, an outline for one
 * the terrain hides.
 */
export type Mark = 'circle' | 'square' | 'triangle' | 'diamond';

export const MARKS: Record<string, Mark> = {
  GPS: 'circle',
  GALILEO: 'square',
  GLONASS: 'triangle',
  BEIDOU: 'diamond',
};

/** The SVG path of a mark of size `s` centred on (`x`, `y`). */
export function markPath(mark: Mark, x: number, y: number, s: number): string {
  const h = s / 2;
  switch (mark) {
    case 'square':
      return `M ${x - h} ${y - h} h ${s} v ${s} h ${-s} Z`;
    case 'triangle':
      return `M ${x} ${y - h} L ${x + h} ${y + h} L ${x - h} ${y + h} Z`;
    case 'diamond':
      return `M ${x} ${y - h} L ${x + h} ${y} L ${x} ${y + h} L ${x - h} ${y} Z`;
    default:
      return `M ${x - h} ${y} a ${h} ${h} 0 1 0 ${s} 0 a ${h} ${h} 0 1 0 ${-s} 0`;
  }
}

/** Where a satellite lands on the plan view. Below the horizon: `null`. */
export function satellitePoint(
  sat: { azimuth_deg: number; elevation_deg: number },
  centre: number,
  radius: number,
): { x: number; y: number } | null {
  if (sat.elevation_deg <= 0) return null;
  return point(sat.azimuth_deg, sat.elevation_deg, centre, radius);
}
