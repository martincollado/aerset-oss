// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locale } from '@/i18n';

/**
 * Dates and figures, in the reader's language.
 *
 * ## Every one of these is wrapped, and that is not superstition
 *
 * `toLocaleDateString('es-ES')` needs ICU, and this product has already been
 * bitten by its absence: a container without it turned the public figures into
 * rubbish, **with no error at all** (the `/v1/public/stats` lesson). Hermes
 * ships Intl on both platforms today, but «today» is the kind of statement that
 * expires, and the failure mode is silent. So each call has a fallback that is
 * the plain ISO value — worse-looking, never wrong.
 */
export function formatDate(iso: string, locale: Locale): string {
  try {
    const [year, month, day] = iso.split('-').map(Number);
    if (!year || !month || !day) return iso;
    return new Intl.DateTimeFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    }).format(new Date(Date.UTC(year, month - 1, day)));
  } catch {
    return iso;
  }
}

/** `95` → `1 h 35 min`. Minutes are what the logbook stores. */
export function formatDuration(minutes: number, minutesShort: string): string {
  if (minutes < 60) return `${minutes} ${minutesShort}`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} ${minutesShort}`;
}

/**
 * `12:30:00` → `12:30`. The logbook stores a clock, not an instant.
 *
 * The seconds are dropped and NOTHING else is touched: the hour is the one the
 * operator wrote down, so it is not re-read through `Intl` and not shifted by any
 * zone — the studio's replay prints `start_time` verbatim for the same reason.
 * A value that is not `HH:MM:SS` comes back as it arrived.
 */
export function formatClock(clock: string): string {
  return /^\d{2}:\d{2}:\d{2}/.test(clock) ? clock.slice(0, 5) : clock;
}

/**
 * A plain count, with the thousands separator of the language: `1200` → `1.200`
 * in Spanish and `1,200` in English.
 *
 * It exists apart from `formatMetres` because a number of samples carries no
 * unit, and appending one would be the phone claiming the track's points are
 * metres. Same wrapping and the same ISO-ish fallback for the same reason.
 */
export function formatCount(value: number, locale: Locale): string {
  try {
    return new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      maximumFractionDigits: 0,
    }).format(value);
  } catch {
    return String(Math.round(value));
  }
}

/** Metres, with the thousands separator of the language and no decimals. */
export function formatMetres(metres: number, locale: Locale, metresShort: string): string {
  try {
    return `${new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      maximumFractionDigits: 0,
    }).format(metres)} ${metresShort}`;
  } catch {
    return `${Math.round(metres)} ${metresShort}`;
  }
}
