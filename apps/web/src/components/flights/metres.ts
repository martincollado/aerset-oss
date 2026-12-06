// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Metres with a thousands DOT, by hand.
 *
 * It is deliberately NOT `formatNumber(m, locale)` and the reason is measured:
 * `packages/numbers` does not group thousands at all, so swapping it in would
 * change what the Spanish screen serves — `2.500 m` would become `2500 m` — and
 * the migration that moved this here copies rather than improves. The grouping
 * character therefore stays Spanish in every language, which is the one
 * remainder of the logbook and is written down rather than left to be
 * discovered. Widening `@numbers` with a locale-aware grouper is its own change,
 * with its own measurement, and it touches a file three waves share.
 *
 * ## Why it is a module and not two copies
 *
 * Wave 62, issue #257. The logbook's table moved into `Logbook.astro` so that
 * the page and the partial that re-reads it after an import cannot paint two
 * different tables — and this function is read on BOTH sides of that cut: the
 * table prints the height and the distance of every row, and
 * `vuelos/index.astro` prints the same three figures in the summary of a record
 * it has just read. Left as two copies, the day somebody makes the grouping
 * locale-aware one of the two would keep the dot and the same number would be
 * written two ways on one screen.
 */
export function metres(m: number): string {
  return `${String(m).replace(/\B(?=(\d{3})+(?!\d))/g, '.')} m`;
}
