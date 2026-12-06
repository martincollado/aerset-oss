// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The PUBLIC rule catalogue, as the web reads it.
 *
 * Wave 83. The twin of `lib/stats.ts`: that one reads `/v1/public/stats` and this
 * one reads `/v1/public/rules`, and both answer `null` rather than throwing,
 * because a marketing page that returns 500 because a counter was unavailable is
 * worse than a page without the counter.
 *
 * ## SPANISH ONLY, and it is not a phase
 *
 * The i18n frontier of #226, decision 3 of the owner, verbatim: «el i18n NO
 * traduce el catálogo normativo … la normativa alemana es OTRA normativa». So
 * these pages exist under no `/en/` prefix, they are not in
 * `TRANSLATED_PATHS`, and their chrome copy is written INLINE in Spanish rather
 * than going through `lib/i18n/{es,en}.ts`.
 *
 * That last part is the decision worth writing down, because «copy lives in the
 * catalogue» is otherwise the rule of this repository. Putting an English half in
 * the catalogue for a page that must never be served in English would be
 * translating the one surface the frontier exists to protect — and it would leave
 * a complete English translation sitting there, compiling, inviting somebody to
 * create `pages/en/normativa/`. `test_i18n_skeleton.py::MIGRATED` is an explicit
 * list and this page is deliberately not on it, exactly like `/blog` and
 * `/legal/*`, which are Spanish-only for their own reasons.
 *
 * ## Nothing here composes a sentence about the regulation
 *
 * Everything the page prints of a rule — the title, the detail, the deadline
 * note, the conditions in words, the source and its date — arrives from the API
 * and is printed as it arrives. This module holds the fetch, the slug arithmetic
 * and the freshness arithmetic, and no vocabulary at all. The condition
 * sentences are composed once, server-side, in
 * `apps/api/routes/public_rules.py::conditions_in_words`, for the reason written
 * there: `test_condition_labels_web.py::test_the_labels_live_in_ONE_screen`
 * requires that the web tree names conditions in exactly one file, and that file
 * is `/studio/normativa`.
 */

import { api } from '@/lib/api';
import { ruleCodeFromSlug, ruleSlug } from '@/lib/seo';

export { ruleCodeFromSlug, ruleSlug };

/** One rule, exactly as `/v1/public/rules` publishes it. */
export interface PublicRule {
  code: string;
  title: string;
  authority: string;
  description_md: string | null;
  /** An impediment rather than a procedure: nothing to file. */
  blocking: boolean;
  lead_time_days: number | null;
  lead_time_verified: boolean;
  lead_time_note: string | null;
  source_url: string | null;
  reviewed_at: string | null;
  conditions: Record<string, unknown>;
  conditions_text: string;
  country: string;
}

export interface PublicRules {
  reviewed_through: string | null;
  licence: string;
  licence_url: string;
  attribution: string;
  notice: string;
  rules: PublicRule[];
}

/**
 * The catalogue, or `null` if right now it cannot be known.
 *
 * `null` is not an error to be handled upstairs, it is «hoy no puedo decir qué
 * trámites constan» — the sentence `lib/stats.ts` already writes about its own
 * counters. The pages handle it by saying exactly that, which is the only honest
 * thing an empty catalogue can say: printing an empty table would be the
 * COMPLETENESS claim #223 forbids, the product closing a set it does not own.
 */
export async function getPublicRules(): Promise<PublicRules | null> {
  return api.get<PublicRules>('/v1/public/rules').catch(() => null);
}

/** One rule by its URL slug, or `null`. `null` covers «no catalogue» and «no such rule». */
export async function getPublicRule(
  slug: string,
): Promise<{ rule: PublicRule; catalogue: PublicRules } | null> {
  const catalogue = await getPublicRules();
  if (!catalogue) return null;
  const code = ruleCodeFromSlug(slug);
  const rule = catalogue.rules.find((r) => r.code === code);
  return rule ? { rule, catalogue } : null;
}

/**
 * `2026-08-12` → `12 de agosto de 2026`.
 *
 * By hand and not with `Intl`, for the reason `stats.ts::miles` writes down after
 * the 2026-08-20 amendment: the format must not depend on the runtime version
 * that happens to be running. And a date is the single most load-bearing string
 * on these pages — «sin fecha, una regla no dice nada» — so it is the last place
 * to accept a format that can change underneath us.
 *
 * The input is the API's ISO date, i.e. a value and not text a person typed. An
 * unparseable one comes back unchanged rather than as `NaN de NaN`: what somebody
 * transcribes when they come to ask about it should be the raw value.
 */
const MONTHS = [
  'enero',
  'febrero',
  'marzo',
  'abril',
  'mayo',
  'junio',
  'julio',
  'agosto',
  'septiembre',
  'octubre',
  'noviembre',
  'diciembre',
];

export function spanishDate(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return iso;
  const [, year, month, day] = match;
  const name = MONTHS[Number(month) - 1];
  if (!name) return iso;
  return `${Number(day)} de ${name} de ${year}`;
}

/**
 * How the page describes the deadline, in the vocabulary of #223.
 *
 * The three states are NOT a spectrum and they must not look like one — the
 * lesson `checklists.py` already carries about `lead_time_verified`: «a claim
 * that was verified must not look identical to one that was not».
 *
 *   - **no deadline recorded** — «el catálogo no recoge ningún plazo». Never «no
 *     hay plazo»: our base is not the world, and closing a set we do not own is
 *     the COMPLETENESS shape #223 forbids.
 *   - **verified** — the number, and the note that quotes the article saying so.
 *   - **unverified** — the number, said as ours: a planning cushion, with the
 *     note that says what was looked for and what turned up instead.
 */
export type LeadTimeState = 'absent' | 'verified' | 'unverified';

export function leadTimeState(rule: PublicRule): LeadTimeState {
  if (rule.lead_time_days === null) return 'absent';
  return rule.lead_time_verified ? 'verified' : 'unverified';
}
