// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';

/**
 * How a date is written, in one place (issue #226).
 *
 * ## The hole this fills
 *
 * `'es-ES'` was written by hand at **twenty** call sites of this tree and
 * thirteen of the panel's, each one carrying its own option bag. Nothing was
 * wrong with any of them while the product spoke one language; the moment it
 * speaks two, every one of them is a screen that answers in Spanish inside an
 * English page — and it answers with no error anywhere, which is the failure
 * this whole migration exists to make loud.
 *
 * ## The locale is a PARAMETER here, and the studio has started passing it
 *
 * A marketing page's language comes from its ADDRESS, so a public page passes
 * the locale it is being served in. The studio's language belongs to the PERSON
 * — `user."preferredLanguage"`, migration 0096 — and this file was written when
 * that preference reached the mails and the `<html lang>` and nothing else, so
 * every studio call site omitted the argument and got Spanish. That was written
 * down as a decision with an end date rather than a default hiding one.
 *
 * **The date is now stated exactly: the first studio caller to pass it is the
 * assistant's history** (`components/agent/AgentPanel.tsx`, 2026-08-21), which
 * takes the locale `Studio.astro` already resolved out of the session. It went
 * first because it is where the default hurt most: a list of conversations whose
 * only distinguishing mark IS the date, inside a panel whose every other word
 * had already been translated in phase 1.
 *
 * The rest of `/studio` still omits the argument and still gets Spanish, and
 * what changes when a screen is ported is that its call site passes the locale
 * the layout already holds — never this module.
 *
 * ## Why `Intl` and not a table of month names by hand
 *
 * Because that is what the twenty call sites already did, and this is a move,
 * not a rewrite. There IS a rule in this repository that forbids
 * `toLocaleString('es-ES')`, and it is about NUMBERS: `stats.ts` and `planes.ts`
 * still write theirs by hand and are not touched here.
 *
 * **The owner amended that rule on 2026-08-20 (issue #226), and what the
 * amendment changed is its REASON.** It used to cite a container with no full
 * ICU; that premise was measured and is false (`node:26-alpine` carries ICU
 * 78.3, so `Intl` serves dates and numbers alike — i18n dossier §2.1). What
 * keeps the rule alive is the half that is true: a format a library decides is a
 * format that changes with the runtime, and `formatDecimals` exists to FIX the
 * decimals of a column. `@numbers` is still the one door for painting an amount;
 * dates keep the mechanism they already had, and the only thing that moved is
 * that the language is an argument instead of a literal.
 *
 * ## The BCP-47 tag is not the locale code
 *
 * `Locale` is `es` / `en`; `Intl` wants a tag, and the region inside it decides
 * the order of the parts. `en-GB` and not `en-US` for the same reason the
 * product is priced in euros: day-month is what its readers write, and
 * «August 6, 2026» in a European operator's flight log reads as a foreign
 * document. It is a `Record<Locale, …>`, so a language with no tag does not
 * compile.
 */
const INTL_TAG: Record<Locale, string> = {
  es: 'es-ES',
  en: 'en-GB',
};

/**
 * The shapes this product writes a date in, named by what they SAY.
 *
 * Named and not free-form: an option bag at a call site is how twenty of them
 * ended up with nineteen different answers to «is the month a word or a
 * number?». Each one here is a shape that was already in the tree, so this
 * table is an inventory and not a proposal — adding a twentieth shape is a
 * decision somebody makes on purpose.
 */
export const DATE_SHAPES = {
  /** «6 ago» — inside a list where the year is obvious from context. */
  dayMonth: { day: 'numeric', month: 'short' },
  /** «6 ago 2026» — the workhorse. */
  dayMonthYear: { day: 'numeric', month: 'short', year: 'numeric' },
  /** «06 ago 2026» — the same, padded, for a column that has to line up. */
  dayMonthYearPadded: { day: '2-digit', month: 'short', year: 'numeric' },
  /** «6 de agosto de 2026» — prose, where the date is part of a sentence. */
  dayMonthYearLong: { day: 'numeric', month: 'long', year: 'numeric' },
  /** «agosto de 2026» — «member since», where the day means nothing. */
  monthYear: { month: 'long', year: 'numeric' },
  /** «6 ago, 14:30» — a conversation, where the hour is the point. */
  dayMonthTime: { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' },
  /** «06 ago, 14:30» — the same, padded. */
  dayMonthTimePadded: { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' },
  /** «06/08/2026, 14:30» — a stamp, where what matters is ordering it. */
  stamp: {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  },
  /** «mié, 06 ago» — a weather column, where the weekday is what is being read. */
  weekdayDayMonth: { weekday: 'short', day: '2-digit', month: 'short' },
  /** «sáb, 3 oct 2026» — a shoot's day in its header (#338): the weekday plans it. */
  weekdayDayMonthYear: { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' },
} as const satisfies Record<string, Intl.DateTimeFormatOptions>;

export type DateShape = keyof typeof DATE_SHAPES;

/**
 * A formatter, when the same shape is applied to a whole list.
 *
 * Building one `Intl.DateTimeFormat` per row is the expensive way round —
 * that is why the call sites that format a table already hoisted theirs — so
 * the hoisting stays possible instead of being hidden inside a helper.
 */
export function dateFormatter(
  shape: DateShape,
  locale: Locale = DEFAULT_LOCALE,
  timeZone?: string,
) {
  return new Intl.DateTimeFormat(INTL_TAG[locale], { ...DATE_SHAPES[shape], timeZone });
}

/**
 * One date, in one shape, in one language.
 *
 * Takes what the API sends — an ISO string — or a `Date` a call site already
 * holds. What it does NOT do is guess: the two ways this gets got wrong both
 * live in the parsing (a `YYYY-MM-DD` read as UTC and printed local slips a day;
 * an unparseable string prints «Invalid Date» in the middle of a page), and
 * neither is this module's to fix silently. It parses exactly as the call sites
 * it replaced did, and the one that needs local midnight still says so where it
 * builds its own `Date`.
 */
export function formatDate(
  value: string | Date,
  shape: DateShape,
  locale: Locale = DEFAULT_LOCALE,
  /**
   * The zone to print an INSTANT in (#278). Absent, the process's own — which in
   * a container is UTC, two hours off a pilot in Madrid for a stamp that carries
   * the hour. Only an instant needs it: a calendar date never moves.
   */
  timeZone?: string,
): string {
  return dateFormatter(shape, locale, timeZone).format(
    value instanceof Date ? value : new Date(value),
  );
}
