// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The order of the logbook: by date, by how long, by how far (issue #245).
 *
 * ## It is a QUERY PARAMETER and the controls are links
 *
 * Same decision as the «con telemetría» filter of wave 56, written at the page:
 * the screen re-renders on the server, so an order survives a reload, can be
 * bookmarked, can be shared and can be gone back from — and it costs no
 * JavaScript, which on this screen matters because the row it sorts is the row a
 * pilot reads on a phone at the end of a shoot.
 *
 * ## Every order is DESCENDING and there is no second click that flips it
 *
 * The three questions this answers are «what did I fly last», «what was my
 * longest flight» and «how far have I been» — all three are asked from the top.
 * An ascending order would answer «which was my shortest», which nobody has
 * asked for, and offering it would double the states this screen can be in for a
 * question that has not come up. When it does, it arrives as its own parameter.
 *
 * ## A flight with nothing measured goes LAST and never first
 *
 * `max_distance_m` is `null` on every row somebody typed, which is most of a
 * logbook. Sorted as a zero those rows would take the bottom anyway, but sorted
 * by a comparator that treats `null` as smaller than everything they would take
 * the TOP the day somebody asks for the shortest — so the absence is handled
 * explicitly here rather than being an accident of arithmetic.
 *
 * The tie-breaker is always the date, newest first. Without one, two flights of
 * the same duration swap places between renders of the same list, which is the
 * kind of movement a reader reads as data changing.
 *
 * This module imports NOTHING so `pnpm test` can execute it: see `tags.ts`.
 */

/** The orders this screen serves, and the values its address accepts. */
export const SORT_KEYS = ['date', 'duration', 'distance'] as const;

export type SortKey = (typeof SORT_KEYS)[number];

/** The order a logbook is in when nobody asked: what was flown last. */
export const DEFAULT_SORT: SortKey = 'date';

/** Is this what the address said, or is it something somebody typed? An
 *  unrecognised value is the DEFAULT and never an error: a bad parameter must not
 *  cost somebody their logbook, and there is nothing to correct — the screen is
 *  simply in the order it is in when nothing is asked. */
export function isSortKey(value: string | null | undefined): value is SortKey {
  return typeof value === 'string' && (SORT_KEYS as readonly string[]).includes(value);
}

export function sortKeyFrom(value: string | null | undefined): SortKey {
  return isSortKey(value) ? value : DEFAULT_SORT;
}

/** The shape this comparator needs, and no more of a flight than that. */
export interface Sortable {
  flown_on: string;
  duration_min: number;
  max_distance_m: number | null;
}

/** Descending, absences last, the date as the tie-breaker. A COPY is returned:
 *  sorting the array the page holds would reorder the list the count, the filter
 *  bar and the edit lookup all read. */
export function sortFlights<T extends Sortable>(flights: readonly T[], key: SortKey): T[] {
  const byDate = (a: T, b: T) => b.flown_on.localeCompare(a.flown_on);
  if (key === 'date') return [...flights].sort(byDate);
  const measure = (flight: T): number | null =>
    key === 'duration' ? flight.duration_min : flight.max_distance_m;
  return [...flights].sort((a, b) => {
    const left = measure(a);
    const right = measure(b);
    if (left == null && right == null) return byDate(a, b);
    // Nothing measured goes last whichever way the numbers fall.
    if (left == null) return 1;
    if (right == null) return -1;
    return right - left || byDate(a, b);
  });
}
