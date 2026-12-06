// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The hourly timeline of a shoot's weather, as arithmetic (issue #312).
 *
 * The owner, on the Ucieda shoot: «son solo números… no tener un máster para ver
 * el rodaje». The panel keeps the numbers, behind; in front goes a line of hours
 * and ONE sentence that says which factor, and when. Nothing is judged here:
 * each hour arrives with the engine's `worst`, its `factors` and its
 * `stop_factors`; this file only groups consecutive hours of the same factor
 * into ranges so the sentence can name them. No imports, so `node --test` runs
 * it and the page bundles nothing.
 */

export interface TimelineHour {
  hour: string;
  factors: readonly string[];
  stop_factors: readonly string[];
}

export interface FactorRange {
  factor: string;
  /** Whether any hour of the range reached this factor's STOP threshold. */
  stop: boolean;
  /** First and last hour of each run of consecutive hours, `HH:MM`. */
  ranges: [string, string][];
}

/**
 * One entry per factor that crossed a threshold anywhere in the strip, STOP
 * factors first, then by the first hour they appear. Consecutive means
 * consecutive IN THE STRIP (the strip is already one row per hour).
 */
export function factorRanges(hours: readonly TimelineHour[]): FactorRange[] {
  const byFactor = new Map<string, { stop: boolean; ranges: [string, string][]; first: number }>();
  hours.forEach((h, i) => {
    for (const factor of h.factors) {
      let entry = byFactor.get(factor);
      if (!entry) {
        entry = { stop: false, ranges: [], first: i };
        byFactor.set(factor, entry);
      }
      if (h.stop_factors.includes(factor)) entry.stop = true;
      const previous = hours[i - 1];
      const last = entry.ranges.at(-1);
      if (last && previous && previous.factors.includes(factor)) last[1] = h.hour;
      else entry.ranges.push([h.hour, h.hour]);
    }
  });
  return [...byFactor.entries()]
    .sort(([, a], [, b]) => Number(b.stop) - Number(a.stop) || a.first - b.first)
    .map(([factor, e]) => ({ factor, stop: e.stop, ranges: e.ranges }));
}

/** `09:00` → `9:00`: the sentence reads as speech, the grid keeps the zero. */
export const spokenHour = (hhmm: string) => hhmm.replace(/^0(\d)/, '$1');

/** A range in words: `a las 17:00` or `de 15:00 a 18:00` (the words come in). */
export function rangeText(
  [from, to]: [string, string],
  words: { at: string; from: string; to: string },
): string {
  return from === to
    ? `${words.at} ${spokenHour(from)}`
    : `${words.from} ${spokenHour(from)} ${words.to} ${spokenHour(to)}`;
}

/** Where an arrow points: the wind blows FROM `deg`, so it travels to +180°. */
export const arrowRotation = (deg: number | null) => (deg == null ? null : (deg + 180) % 360);
