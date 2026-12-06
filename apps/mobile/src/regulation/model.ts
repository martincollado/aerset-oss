// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { Messages } from '@/i18n/messages';

export type PermitRule = components['schemas']['PermitRuleOut'];
export type ChecklistTemplate = components['schemas']['ChecklistTemplateOut'];
export type ChecklistItem = components['schemas']['ChecklistTemplateItemOut'];

/**
 * NORMATIVA, and what a phone can honestly do with it.
 *
 * ## The catalogue is DATA, so this screen is not a port of static prose
 *
 * `/studio/normativa` reads `GET /v1/permit-rules` and
 * `GET /v1/checklist-templates`. The title of an entry, its authority, its detail,
 * its note about the deadline and its source all arrive on the wire — and part of
 * what arrives was typed by a TENANT into their own catalogue
 * (`custom_permit_rules`). None of it is in this app's message catalogue and none of
 * it may be: what this module holds is the interface around it.
 *
 * ## What the phone deliberately does NOT do
 *
 * That screen switches a house rule off for the studio, deletes one, creates its
 * own and switches a checklist point off. Every one of those changes what the
 * engine applies to EVERY future shoot of the studio, which is a decision taken
 * with a keyboard and the catalogue in front of you. The phone reads and opens the
 * sources.
 */

/** A run of text, and whether it was written between double asterisks. */
export type Segment = { text: string; bold: boolean };

/**
 * Split on `**` pairs — a port of `apps/web/src/lib/emphasis.ts`, kept because
 * `description_md` says in its own name what it is and its only reader used to
 * print it as plain text: sixty-eight raw asterisks across the ten global rules,
 * on the one screen that explains to a customer which paperwork applies to them.
 *
 * Bold is not a first slice of a Markdown renderer that will grow: measured over
 * the whole catalogue there are thirty-four bold pairs and ZERO lists, links,
 * headings and code spans, so it is the entire vocabulary that actually gets
 * written. It returns SEGMENTS and never markup, so the caller builds `<Text>`
 * nodes — an unclosed `**` is left exactly as it was typed, because half a
 * sentence turning bold because somebody forgot two characters is a worse answer
 * than the asterisks they can see and fix.
 */
export function boldSegments(input: string): Segment[] {
  const out: Segment[] = [];
  let rest = input;
  while (rest.length > 0) {
    const open = rest.indexOf('**');
    if (open === -1) break;
    const close = rest.indexOf('**', open + 2);
    if (close === -1) break;
    const inner = rest.slice(open + 2, close);
    if (open > 0) out.push({ text: rest.slice(0, open), bold: false });
    // `****` carries nothing, so no empty run is emitted.
    if (inner.length > 0) out.push({ text: inner, bold: true });
    rest = rest.slice(close + 2);
  }
  if (rest.length > 0) out.push({ text: rest, bold: false });
  return out;
}

/**
 * When a rule applies, in one line.
 *
 * The SEVEN keys are `permits/engine.py::KNOWN_CONDITION_KEYS`, and seven is the
 * number: `unmarked_drone_over_250g` was missing from the web's own table for a
 * while and the global class-marking rule printed its raw key on the one screen
 * that explains to a customer what applies to them. An unknown key comes out RAW
 * and never blank, which is louder: it is what somebody transcribes when they come
 * to ask about it.
 *
 * `environment`'s values are the stored enum (`URBAN`, `RURAL`…) — a value and not
 * a word — and they go through the same table the studio's own dropdown paints.
 */
export function describeConditions(
  conditions: Record<string, unknown>,
  words: Messages['regulation'],
): string {
  const entries = Object.entries(conditions);
  if (entries.length === 0) return words.conditionsAlways;

  const labels: Record<string, string> = {
    environment: words.conditionEnvironment,
    in_ctr: words.conditionInCtr,
    near_aerodrome: words.conditionNearAerodrome,
    in_protected_area: words.conditionInProtectedArea,
    is_night: words.conditionIsNight,
    min_weight_g: words.conditionMinWeight,
    unmarked_drone_over_250g: words.conditionUnmarkedOver250g,
  };

  return entries
    .map(([key, value]) => {
      const label = labels[key] ?? key;
      if (Array.isArray(value)) {
        const painted = value.map((one) => environmentLabel(String(one), words));
        return `${label}: ${painted.join(', ')}`;
      }
      if (typeof value === 'boolean') return label;
      return `${label} ≥ ${value}`;
    })
    .join(' · ');
}

/** The stored environment, in the studio's word for it, raw as the last resort. */
export function environmentLabel(value: string, words: Messages['regulation']): string {
  return words.environments[value as keyof Messages['regulation']['environments']] ?? value;
}

/**
 * The chips a house rule wears, and the third state is the one that had none.
 *
 * A lead time CHECKED against the norm and one we put in by eye cannot be painted
 * the same — that is the whole failure of issue #35 — so the accent is reserved for
 * the verified figure and the curated one goes neutral with its warning beside it.
 * And a deadline verified as NON-EXISTENT wears the same accent a verified figure
 * does, because verifying an absence is verifying (migration 0064): on the row it
 * used to look identical to the four rules nobody has checked.
 */
export type RuleTag = { label: string; tone: 'neutral' | 'ok' | 'warn' };

export function tagsOf(rule: PermitRule, words: Messages['regulation']): RuleTag[] {
  const tags: RuleTag[] = [];
  if (rule.disabled_by_tenant) tags.push({ label: words.disabledTag, tone: 'neutral' });
  if (rule.lead_time_days !== null && rule.lead_time_days !== undefined) {
    tags.push({
      label: `${rule.lead_time_days} ${words.daysBefore}`,
      tone: rule.lead_time_verified ? 'ok' : 'neutral',
    });
    if (!rule.lead_time_verified) tags.push({ label: words.unverifiedTag, tone: 'warn' });
  } else if (rule.lead_time_verified) {
    tags.push({ label: words.noDeadlineTag, tone: 'ok' });
  }
  return tags;
}

/** The house's rules and the studio's own, split the way the web splits them. */
export function splitByOrigin<T extends { is_global: boolean }>(
  rows: T[],
): {
  house: T[];
  own: T[];
} {
  return {
    house: rows.filter((row) => row.is_global),
    own: rows.filter((row) => !row.is_global),
  };
}

/** How many points of a house checklist this studio has switched off. */
export function disabledCount(template: ChecklistTemplate): number {
  return template.items.filter((item) => item.disabled_by_tenant).length;
}

/**
 * Whether a checklist point cites a published text.
 *
 * The accent is reserved for `SOURCED` **with** a source, which is the pair the web
 * demands too: the rest is operational criterion, and the paragraph above the block
 * says that once instead of thirty-eight tags saying it. A TEMPLATE only ever
 * carries the two backings — the third state, a row DERIVED from a rule whose
 * provenance lives one table away, exists in `checklist_items` and never here.
 */
export function isSourced(item: ChecklistItem): boolean {
  return item.backing === 'SOURCED' && Boolean(item.source_url);
}
