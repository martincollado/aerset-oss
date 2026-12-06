// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The JPEGs a DJI record carries inside it, turned into something a map and a
 * strip can draw (issue #246).
 *
 * Migration 0105 keeps at most four of them per flight: the bytes in the bucket
 * like a document's, and a row with a slot, a position, a size and — sometimes —
 * a millisecond. This file is the whole of what the screen has to work out from
 * that, and it is here rather than in a component for the reason the rest of
 * `lib/replay` is: the map draws these marks, the strip draws the same list, and
 * the viewer walks it. Three readers of one answer is one answer.
 *
 * ## `t_ms` IS NULL on a real record, and that is the interesting half
 *
 * There is no per-photo timestamp in the DJI format. `FlightPhoto`'s docstring
 * says so and refuses to invent one, so the column is `NULL` for every photo of
 * every record imported so far. What the log DOES carry is `isPhoto`, a flag
 * series that goes true for the frames around a shutter — so the moment of a
 * photo is a RISING EDGE of that column, and matching the two lists in order is
 * how a row without a clock gets one.
 *
 * The match is by ORDER and it is deliberately not cleverer than that. The rows
 * come back ordered by `slot`, which is the only thing that orders them, and the
 * pulses come out of the series in time; the first photo is the first shutter.
 * Where the two lists are different lengths the extra photos keep `tMs: null`
 * rather than borrowing the last pulse — a mark on the map at a moment nobody
 * measured is worse than a mark the timeline cannot light up, and the strip
 * still shows it because the picture is real even when the second is not.
 *
 * ## The clustering is in PIXELS and is therefore recomputed on every move
 *
 * Two photos taken from a hover are metres apart, which is one pixel at the
 * opening frame and forty at close range. So «are these the same mark» is a
 * question about the SCREEN and not about the ground, and the answer changes
 * with the zoom. `clusterByPixels` takes projected points and gives back groups;
 * the caller re-runs it when the camera settles. It is O(n²) and stays O(n²) on
 * purpose: the format's ceiling is four photos, and an index over four points
 * costs more to build than the sixteen comparisons it saves.
 */

import type { ReplayPhoto } from './types.ts';

/**
 * One photo, ready to draw: the row, with the moment resolved and the sample it
 * fell on already found.
 */
export interface PhotoMark {
  id: string;
  /** Where to fetch the JPEG. Relative to the API, or a `data:` URI under the
   *  development fixture — the screen never composes it. */
  url: string;
  /** Milliseconds from take-off, or `null` when neither the row nor the series
   *  could say. See the header. */
  tMs: number | null;
  lat: number | null;
  lon: number | null;
  /** Its place in the list, from 1, which is what the viewer counts with. */
  slot: number;
  /**
   * Where the picture came from: the RECORD carried it (0105), or a person
   * matched it from the aircraft's CARD (0155). It decides which address deletes
   * it; everything that draws a mark treats the two alike. Absent means `record`.
   */
  source?: 'record' | 'card';
  /** The card file's id, for `card` marks: what «Quitar» names. */
  mediaId?: string;
}

/** How far apart in milliseconds a mark still counts as «being taken now». */
export const LIVE_WINDOW_MS = 700;

/** How many pixels apart two marks have to be to stay two marks. */
export const CLUSTER_RADIUS_PX = 10;

/**
 * The moments the shutter fired, in milliseconds, from the flag column.
 *
 * A RISING edge and never every true frame: `isPhoto` stays true for as long as
 * the aircraft reports the shutter, which on the reference aircraft is several
 * consecutive samples, and counting those would say a burst of six where the
 * pilot took one.
 *
 * A hole (`null`) is NOT a false. A dropped sample in the middle of a shutter
 * would otherwise close the pulse and open it again on the next frame, which is
 * one photo counted twice — so an unknown frame leaves the state where it was.
 */
export function photoPulses(
  flags: readonly (boolean | null)[] | undefined,
  tMs: ArrayLike<number>,
): number[] {
  if (!flags) return [];
  const out: number[] = [];
  let on = false;
  const n = Math.min(flags.length, tMs.length);
  for (let i = 0; i < n; i++) {
    const value = flags[i];
    if (value === null || value === undefined) continue;
    if (value && !on) out.push(tMs[i]);
    on = value;
  }
  return out;
}

/**
 * The rows the API served, with a moment on each one where there is one to have.
 *
 * The rows keep their own `t_ms` whenever they carry it — a later importer, or
 * another manufacturer, may well fill that column, and a value measured at
 * import beats one matched here. Only the ones that are `null` are paired with
 * the pulses, in order, and only while there are pulses left.
 */
export function resolvePhotos(
  photos: readonly ReplayPhoto[],
  pulses: readonly number[],
): PhotoMark[] {
  let next = 0;
  return photos.map((photo, at) => {
    let tMs = typeof photo.t_ms === 'number' ? photo.t_ms : null;
    if (tMs === null && next < pulses.length) {
      tMs = pulses[next];
      next++;
    }
    return {
      id: photo.id,
      url: photo.url,
      tMs,
      lat: typeof photo.lat === 'number' ? photo.lat : null,
      lon: typeof photo.lon === 'number' ? photo.lon : null,
      slot: at + 1,
      source: 'record' as const,
    };
  });
}

/** A point on screen, as `map.project()` gives it. */
export interface ScreenPoint {
  x: number;
  y: number;
}

/**
 * Which marks share a pin at this zoom.
 *
 * Single-link grouping and not k-means or a grid: what the reader is asking is
 * «is there another mark under this one», and two photos ten pixels apart are
 * one pin whether or not a third joins the chain. The result is a list of
 * groups, each a list of INDICES into the input, and the first index of a group
 * is the one that keeps its pin — the caller draws that one and hides the rest,
 * so the group's position never drifts as the reader zooms.
 *
 * Order is preserved end to end: groups come out in the order their first member
 * appeared, and members in the order they were given. A viewer that opens on
 * «the first photo here» has to mean the same photo twice running.
 */
export function clusterByPixels(
  points: readonly ScreenPoint[],
  radiusPx: number = CLUSTER_RADIUS_PX,
): number[][] {
  const groups: number[][] = [];
  const taken = new Array<boolean>(points.length).fill(false);
  const limit = radiusPx * radiusPx;

  for (let i = 0; i < points.length; i++) {
    if (taken[i]) continue;
    taken[i] = true;
    const group = [i];
    // A queue and not a single pass: a chain A—B—C where A and C are twelve
    // pixels apart is still one pin, because B is under both of them.
    for (let head = 0; head < group.length; head++) {
      const a = points[group[head]];
      for (let j = 0; j < points.length; j++) {
        if (taken[j]) continue;
        const b = points[j];
        const dx = a.x - b.x;
        const dy = a.y - b.y;
        if (dx * dx + dy * dy <= limit) {
          taken[j] = true;
          group.push(j);
        }
      }
    }
    group.sort((a, b) => a - b);
    groups.push(group);
  }
  return groups;
}

/**
 * The mark that is «being taken» at this instant, or `-1`.
 *
 * The NEAREST one inside the window and not the last one passed, because the
 * cursor moves in both directions: a reader dragging backwards over a shutter
 * has to see the same mark light up as the one who played forwards over it.
 * Marks with no moment are never live — they are drawn on the map and listed in
 * the strip, and there is nothing to light them at.
 *
 * The window is a WINDOW and not an equality for the obvious reason and one
 * less obvious: the player ticks ten times a second and the log samples ten
 * times a second, so an exact match would depend on the two grids agreeing,
 * which they do not (`model.ts`'s `indexAt` exists because a log is not evenly
 * spaced).
 */
export function liveMarkAt(
  marks: readonly PhotoMark[],
  tMs: number,
  windowMs: number = LIVE_WINDOW_MS,
): number {
  let best = -1;
  let closest = windowMs;
  for (let i = 0; i < marks.length; i++) {
    const at = marks[i].tMs;
    if (at === null) continue;
    const gap = Math.abs(at - tMs);
    if (gap <= closest) {
      closest = gap;
      best = i;
    }
  }
  return best;
}

/** The marks that have somewhere to be drawn. The strip shows them all; the map
 *  can only show the ones the record placed. */
export function locatedMarks(marks: readonly PhotoMark[]): PhotoMark[] {
  return marks.filter((mark) => mark.lat !== null && mark.lon !== null);
}
