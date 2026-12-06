// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Where a shoot stands in time (#338): before its day, ON its day, or after.
 *
 * It used to hold the record's two MODES (#315) — «Planificación» and «Rodaje»,
 * a CSS filter over one long page switched from a right-hand column. That column
 * is gone: the shoot's screens live in the studio's rail, and what the «Rodaje»
 * mode showed is the screen «Rodando». What is left here is the clock those
 * decisions read: which is the shoot's moment (the header's one action depends
 * on it), how many days are left, and where an old `?modo=` address goes.
 *
 * No imports, so `node --test` runs it and any page can share it.
 */

/** `YYYY-MM-DD` in Madrid, the studio's clock for «today». */
export function todayInMadrid(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(now);
}

/** Whole CALENDAR days from `today` to `date` (both `YYYY-MM-DD`): 0 is today. */
export function daysFromToday(date: string, today: string): number {
  const at = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
  return Math.round((at(date) - at(today)) / 86_400_000);
}

export type ShootMoment = 'before' | 'today' | 'after';

export function shootMoment(date: string, today: string): ShootMoment {
  const d = daysFromToday(date, today);
  return d > 0 ? 'before' : d === 0 ? 'today' : 'after';
}

/** The address word the old modes used (`?modo=`), kept only to redirect it. */
export const MODE_PARAM = 'modo';

/**
 * Where an old `?modo=` link lands (#315's addresses were shared, and a link in
 * a mail must not break): «rodaje» is the day's screen now, «planificacion» the
 * summary. Anything else is not an old mode and changes nothing.
 */
export function screenForOldMode(word: string | null): 'rodando' | 'resumen' | null {
  if (word === 'rodaje') return 'rodando';
  if (word === 'planificacion') return 'resumen';
  return null;
}
