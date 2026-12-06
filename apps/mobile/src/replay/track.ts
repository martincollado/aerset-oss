// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Bounds, boundsOfRings, type Grid, project } from '@/locations/tiles';
import type { TrackPoint } from './telemetry';

/**
 * THE TRACK AS A LINE ON A SQUARE — the geometry, apart from the drawing.
 *
 * `src/locations/tiles.ts` already answers every hard question here: which nine
 * PNOA tiles cover a box, at what zoom, and where a coordinate lands inside the
 * resulting grid. This module is the two things a FLIGHT needs that a stored area
 * does not — a path that is open rather than closed, and far fewer points than
 * the aircraft recorded.
 *
 * It is separate from the component so it can be tested as arithmetic, which is
 * the same split `tiles.ts` and `StaticMap.tsx` already have.
 */

/**
 * How many points of the track reach the SVG.
 *
 * A DJI record is four to seven thousand positions. At the size this square is
 * drawn — a phone's width less four gutters, so about 330 pt — a 4.323-point path
 * is roughly thirteen points per point of screen: twelve of every thirteen land
 * on a pixel a neighbour already painted, and all of them cross the bridge to the
 * native side as text on every render (`ringPath`'s own argument for two decimals,
 * one step further). Three hundred is about one vertex per point of screen, which
 * is the most a 330 pt square can show.
 *
 * It is a cap and not a ratio: a 200-point track is drawn whole.
 */
export const TRACK_MAX_POINTS = 300;

/**
 * Every nth point, plus the LAST one whatever n falls on.
 *
 * The last is kept explicitly because dropping it moves where the flight ended,
 * and the end of a track is the half a reader looks at — «did it come back». A
 * plain stride ends wherever the arithmetic lands, which on a 4.001-point track
 * is four points early.
 *
 * This is a uniform stride and NOT Douglas–Peucker: the second keeps the corners
 * and would draw a better line, and it is a hundred lines of recursion to test
 * for a picture that is 330 pt wide and never zoomed. If this square ever becomes
 * interactive, that is the moment to reach for it.
 */
export function downsample(points: readonly TrackPoint[], max = TRACK_MAX_POINTS): TrackPoint[] {
  if (points.length <= max || max < 2) return [...points];
  const stride = Math.ceil(points.length / max);
  const kept: TrackPoint[] = [];
  for (let i = 0; i < points.length; i += stride) {
    const point = points[i];
    if (point) kept.push(point);
  }
  const last = points[points.length - 1];
  const tail = kept[kept.length - 1];
  if (last && tail !== last) kept.push(last);
  return kept;
}

/**
 * The box that holds the track, or `null` when there is not one usable position.
 *
 * It goes through `boundsOfRings`, which takes `[[lon, lat], …]` — **lon first**,
 * the order the API stores an area's ring in and the opposite of what a point
 * wants. Converting here rather than writing a second box-finder is what keeps
 * one answer to «what is the extent of these coordinates».
 */
export function boundsOfTrack(points: readonly TrackPoint[]): Bounds | null {
  return boundsOfRings([points.map((point) => [point.lon, point.lat])]);
}

/**
 * The track as an OPEN SVG path, or `null` when there is nothing to draw.
 *
 * `ringPath` closes its path with `Z` and refuses fewer than three vertices,
 * because an area is a surface. A flight is not: two positions are a legitimate
 * line, and closing it would draw a leg home the aircraft never flew.
 *
 * Two decimals, for `ringPath`'s own reason — the string crosses the bridge on
 * every render and a display has no pixels for the fifteenth digit.
 */
export function trackPath(points: readonly TrackPoint[], grid: Grid): string | null {
  const steps: string[] = [];
  for (const point of points) {
    const { x, y } = project(point.lon, point.lat, grid);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    steps.push(`${steps.length === 0 ? 'M' : 'L'}${x.toFixed(2)} ${y.toFixed(2)}`);
  }
  return steps.length < 2 ? null : steps.join(' ');
}
