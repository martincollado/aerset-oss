// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { formatCount } from '@/format';
import type { Locale } from '@/i18n';
import type { LocationsMessages } from '@/i18n/messages';
import type { ChipTone } from '@/ui';

/**
 * LOCALIZACIONES, the reading half — everything these two screens decide that is
 * not a pixel.
 *
 * Mirrors `apps/web/src/pages/studio/localizaciones/index.astro` and its
 * `[id].astro` sibling, which since wave 65c are «a location is a ZONE with
 * areas»: `location_areas`, `GET /v1/locations/{id}/areas`, and the crossing of
 * each area with ENAIRE and MITECO in `GET /v1/locations/{id}/assessment`.
 *
 * **The phone READS and does not write, and that is not a shortcut.** The web's
 * two screens are, by line count, mostly a form: drawing a polygon on a map,
 * ticking three boxes, and contradicting the measurement with a written reason.
 * A vertex dragged with a thumb over a 345-point square is not the same gesture,
 * and the override is the one write in this area that has legal weight — it is
 * what the permit engine reads. So this app paints the record and says where it
 * is edited, which is the frontier the occurrence screens already draw.
 */
export type Location = components['schemas']['LocationOut'];
export type LocationArea = components['schemas']['AreaOut'];
export type LocationAssessment = components['schemas']['LocationAssessmentOut'];
export type AreaAssessment = components['schemas']['AreaAssessmentOut'];
export type ZoneOverlap = components['schemas']['ZoneOverlapOut'];
export type ProtectedOverlap = components['schemas']['ProtectedOverlapOut'];
export type Environment = components['schemas']['Environment'];
export type ConditionsSource = components['schemas']['ConditionsSource'];
export type AreaKind = components['schemas']['AreaKind'];

/** The three boxes, in the order the web prints them. */
export const CONDITION_BOXES = ['in_ctr', 'near_aerodrome', 'in_protected_area'] as const;

export type ConditionBox = (typeof CONDITION_BOXES)[number];

/**
 * The chips a row wears for its three boxes — CTR, Aeródromo, Protegido — and the
 * dash when it wears none.
 *
 * The web prints `—` in mono for «ninguna de las tres», and that dash is a fact:
 * an empty cell reads as «nobody has looked at this row», which is what the
 * `conditions_source` chip beside it exists to tell apart.
 */
export function conditionTags(location: Location, words: LocationsMessages): string[] {
  const tags: string[] = [];
  if (location.in_ctr) tags.push(words.ctrTag);
  if (location.near_aerodrome) tags.push(words.aerodromeTag);
  if (location.in_protected_area) tags.push(words.protectedTag);
  return tags;
}

/**
 * Where those three boxes came from, as a chip — or `null` for the ordinary case.
 *
 * The web's rule, verbatim (issue #260): «Ticked by hand is the ordinary state
 * and says nothing; MEASURED and OVERRIDE are facts about the ANSWER». So MANUAL
 * paints no chip at all, and the two that do are told apart by tone the way the
 * web tells them apart by `tone`: `ok` for a measurement, `warn` for a
 * measurement somebody has overridden — «aplica y no impide», never `destructive`,
 * because an override is a decision on record and not a fault.
 */
export function sourceChip(
  source: ConditionsSource,
  words: LocationsMessages,
): { label: string; tone: ChipTone } | null {
  if (source === 'MEASURED') return { label: words.measuredTag, tone: 'ok' };
  if (source === 'OVERRIDE') return { label: words.overrideTag, tone: 'warn' };
  return null;
}

/**
 * The tone of ONE area, decided exactly as `[id].astro` decides it and in the
 * same order: a zone that publishes a ceiling below the general one is the
 * hardest thing that can apply, any other published zone is a caveat, a protected
 * space is «ask its manager», and nothing on record is the ordinary case.
 *
 * An area the assessment does not carry is `ok` and not «unknown», because that
 * is what the web does with the same absence — and the caveat about a crossing
 * that could not be performed is said ONCE, by `reason_key`, over the whole
 * screen instead of on every ring.
 */
export function areaTone(area: AreaAssessment | null): ChipTone {
  if (!area) return 'ok';
  if (area.worst_case.limit_basis === 'ZONE') return 'bad';
  if (area.zones.length > 0) return 'warn';
  if (area.protected_areas.length > 0) return 'info';
  return 'ok';
}

/** The measured half of one stored area, or `null` when there is none. */
export function measuredArea(
  assessment: LocationAssessment | null,
  areaId: string,
): AreaAssessment | null {
  return assessment?.areas.find((candidate) => candidate.id === areaId) ?? null;
}

/**
 * Square metres as hectares, the web's own arithmetic: rounded to two decimals of
 * a hectare, i.e. to a hundred square metres, which is the precision a polygon
 * dragged over a photograph has any business claiming.
 */
export function hectares(m2: number, locale: Locale, suffix: string): string {
  const value = Math.round(m2 / 100) / 100;
  try {
    return `${new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      maximumFractionDigits: 2,
    }).format(value)} ${suffix}`;
  } catch {
    // The ICU lesson of `src/format.ts`: worse-looking, never wrong.
    return `${value} ${suffix}`;
  }
}

/** A coverage as a whole percentage, the way the assessment section prints it. */
export function percent(coverage: number, locale: Locale): string {
  return `${formatCount(Math.round(coverage * 100), locale)} %`;
}

/**
 * A label for a value that arrives as a string, with the RAW value as the floor.
 *
 * `termLabel`'s rule from `src/occurrences/model.ts`, and it matters most here:
 * `reason_key` and `band` are keys the API may grow, and a key with no label has
 * to paint as itself. A caveat about a crossing that could not be performed must
 * never come out as a blank line — the one thing this area's copy cannot do.
 */
export function labelOr(
  table: Record<string, string>,
  key: string | null | undefined,
): string | null {
  if (!key) return null;
  return table[key] ?? key;
}
