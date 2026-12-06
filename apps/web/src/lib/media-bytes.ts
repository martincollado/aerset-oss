// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Byte counts as the studio prints them: `38,2 GB`, `500 MB` (ADR-060, #383).
 *
 * Decimal units —1 GB is 10⁹ bytes, like consumer cloud-storage services and like
 * `aerset_domain.media.human_bytes`, which words the 402s— so the counter and
 * the refusal print the same figure: both round the TENTHS half up from
 * integers, never a float.
 *
 * NO imports, so an island and `node --test` can both take it (the rule of
 * `packages/numbers`). It does not go through `@numbers` because there is no
 * float to format — the figure is whole tenths — and the decimal separator is
 * one character per language.
 */

type Locale = 'es' | 'en';

const UNITS: readonly (readonly [string, number])[] = [
  ['TB', 1e12],
  ['GB', 1e9],
  ['MB', 1e6],
  ['KB', 1e3],
];

/** `1500000000` → `1,5 GB` (es) / `1.5 GB` (en). One decimal at most. */
export function formatBytes(bytes: number, locale: Locale = 'es'): string {
  for (const [unit, size] of UNITS) {
    if (bytes >= size) {
      const tenths = Math.floor((bytes * 10 + size / 2) / size);
      const whole = Math.floor(tenths / 10);
      const frac = tenths % 10;
      const sep = locale === 'es' ? ',' : '.';
      return frac ? `${whole}${sep}${frac} ${unit}` : `${whole} ${unit}`;
    }
  }
  return `${bytes} B`;
}

/** A usage counter whose unit is the byte: `media_storage_bytes` and kin. */
export function isByteCounter(key: string): boolean {
  return key.endsWith('_bytes') || key.endsWith('_bytes_per_month');
}
