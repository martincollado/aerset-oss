// SPDX-License-Identifier: AGPL-3.0-or-later
import { DRAFTABLE_RULES, type Shoot } from '@/lib/api';
import type { StudioShootMessages } from '@/lib/i18n/messages';
import { shootScreenHref } from '@/lib/studio-nav';

/**
 * The ONE next thing to do on a shoot (#310), computed in ONE place (#338).
 *
 * Two readers: the summary's «Lo siguiente» and the header's primary action
 * while the shoot is being planned. Two copies of this rule would be a header
 * saying «Redactar el correo» over a summary saying «Ir a la checklist».
 *
 * The first filing still to present —with its letter written, when the product
 * can write it—, else the production checklist, else the flight manual. Advice
 * about the paperwork, never a verdict about the flight (#223).
 */

/** Rules that are impediments and not procedures; never a «next step». */
export const BLOCKING_CODES = new Set(['URBAN_CLASS_MARKING']);

export interface NextStep {
  title: string;
  body: string;
  href: string;
  cta: string;
  /** `→` inside the product, `↓` a download (DESIGN.md (b)). */
  glyph: '→' | '↓';
}

export function nextStepFor(shoot: Shoot, copy: StudioShootMessages['next']): NextStep {
  const permits = shoot.permit_requests.filter(
    (p) => p.status !== 'NOT_REQUIRED' && !BLOCKING_CODES.has(p.rule_code),
  );
  // Nearest deadline first: that is the one to present before the others.
  const pending = permits
    .filter((p) => p.status === 'PENDING')
    .sort((a, b) => (a.deadline ?? '9999').localeCompare(b.deadline ?? '9999'));
  if (pending.length > 0) {
    const draftable = pending.find((p) => DRAFTABLE_RULES.has(p.rule_code)) ?? null;
    return {
      title: pending.length === 1 ? copy.onePending : `${pending.length} ${copy.manyPending}`,
      body: (draftable ?? pending[0]).title,
      href: draftable
        ? `/studio/rodajes/${shoot.id}/correo?tramite=${draftable.id}`
        : `${shootScreenHref(shoot.id, 'tramites')}#permisos`,
      cta: draftable
        ? draftable.rule_code === 'CTR_COORDINATION'
          ? copy.preparePortal
          : copy.draftMail
        : copy.openFilings,
      glyph: '→',
    };
  }
  const production = shoot.checklist_items.filter((c) => c.section !== 'PERMITS');
  const done = production.filter((c) => c.state === 'DONE').length;
  if (production.length > 0 && done < production.length) {
    return {
      title: `${copy.checklistBefore}${done}/${production.length}`,
      body: copy.checklistBody,
      href: `${shootScreenHref(shoot.id, 'checklists')}#produccion`,
      cta: copy.checklistCta,
      glyph: '→',
    };
  }
  return {
    title: copy.manualTitle,
    body: copy.manualBody,
    href: `/studio/rodajes/${shoot.id}/dossier`,
    cta: copy.manualCta,
    glyph: '↓',
  };
}
