// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

export type Document = components['schemas']['DocumentOut'];
export type ExpiringDocument = components['schemas']['ExpiringDocument'];
export type DocumentKind = components['schemas']['DocumentKind'];

/**
 * THE PAPERWORK, arranged the way the studio arranges it.
 *
 * ## Why the grouping is the WEB's grouping and not the four groups of the issue
 *
 * The brief asked for «registration/MIR, insurance, pilot licences, aircraft
 * papers». That is a reasonable reading of what an inspector asks for, and it is
 * not what this product files: `DocumentCategory` has exactly TWO folders —
 * `PILOT` and `FLIGHT_PERMIT` — and `dossier.DOCUMENTS_BY_RULE` crosses FOLDER
 * and KIND to decide which requirement of the flight manual a paper backs. A
 * phone that invented four groups would be a second way of arranging the same
 * papers, so «Seguro» would sit in one place on the computer and in another in
 * the field, and a paper filed outside the vocabulary would belong to neither.
 * The kinds and their labels are the web's, so the two screens name a paper with
 * the same word.
 *
 * ## The threshold is NINETY days and it is not ours
 *
 * `apps/web/src/pages/studio/documentos/index.astro` asks
 * `/v1/documents/expiring?within_days=90`, so ninety days is what «caduca
 * pronto» means in this product. The phone asks for the same window, and the
 * chip is computed HERE from `expires_on` rather than from that answer, for one
 * reason: a document beyond the horizon is absent from that list, so a chip
 * derived only from it could not tell «in force» from «we did not ask». What the
 * route contributes is the one thing a phone cannot compute — `blocks_shoot_on`,
 * which needs the shoot calendar.
 *
 * ## The date is the PHONE's and the screen says so
 *
 * The API's `days_left` is measured against the server's `date.today()`. This
 * module measures against the calendar day of the device, because that is the
 * clock a pilot in a field has, and because the chip has to be right for the
 * paper that is beyond the ninety days too. The summary notice prints that date
 * next to its figures instead of presenting them as a verdict.
 */
export const EXPIRY_HORIZON_DAYS = 90;

export type ValidityState = 'expired' | 'soon' | 'valid' | 'unknown';

export type Validity = {
  state: ValidityState;
  /** Whole days from today; negative once it has expired. `null` with no date. */
  days: number | null;
};

/**
 * Whole days between the device's calendar day and a `YYYY-MM-DD` date.
 *
 * Both ends are pinned to UTC midnight ON PURPOSE, which is what makes the
 * subtraction a count of calendar days rather than of elapsed hours: comparing
 * local instants gives 89,96 days across a daylight-saving change, and
 * `Math.round` on that would put a paper in the wrong chip for one night a year.
 */
export function daysUntil(date: string, today: Date): number | null {
  const [year, month, day] = date.split('-').map(Number);
  if (!year || !month || !day) return null;
  const target = Date.UTC(year, month - 1, day);
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((target - now) / 86_400_000);
}

/**
 * Which chip a paper wears. **`unknown` is not a hole and it is not «valid»**: a
 * paper filed with no expiry date is the ordinary state of an operations manual,
 * and saying «en vigor» about it would be this product asserting something
 * nobody recorded — the rule `DESIGN.md` writes down for the whole app.
 */
export function validityOf(expiresOn: string | null, today: Date): Validity {
  if (!expiresOn) return { state: 'unknown', days: null };
  const days = daysUntil(expiresOn, today);
  if (days === null) return { state: 'unknown', days: null };
  if (days < 0) return { state: 'expired', days };
  if (days <= EXPIRY_HORIZON_DAYS) return { state: 'soon', days };
  return { state: 'valid', days };
}

/** The two folders this product files into, in the web's order. */
export const KNOWN_CATEGORIES = ['PILOT', 'FLIGHT_PERMIT'] as const;

export type PaperGroup = {
  /** The stored value of `documents.category`, shown in mono when unfiled. */
  key: string;
  label: string;
  /**
   * The folder is not one of ours, so no requirement of the flight manual picks
   * these papers up. `documents.category` was a bare `varchar(30)` with no
   * `CHECK` until migration 0089, so rows written straight to the database can
   * still carry one — and a screen that filtered by folder would make them
   * invisible instead of merely unbacked.
   */
  unfiled: boolean;
  items: Document[];
};

export type FolderLabels = {
  PILOT: string;
  FLIGHT_PERMIT: string;
  unfiled: string;
};

/**
 * The papers, in folders. The two known ones ALWAYS come out, empty included:
 * an empty folder is a gap in a shoot's paperwork and not merely an empty list,
 * which is the sentence `/studio/documentos` puts in its own `EmptyState`.
 */
export function groupPapers(documents: Document[], labels: FolderLabels): PaperGroup[] {
  const known: readonly string[] = KNOWN_CATEGORIES;
  const unfiledCategories = [...new Set(documents.map((paper) => paper.category))]
    .filter((category) => !known.includes(category))
    .sort();

  return [
    ...KNOWN_CATEGORIES.map((key) => ({
      key,
      label: labels[key],
      unfiled: false,
      items: documents.filter((paper) => paper.category === key),
    })),
    ...unfiledCategories.map((key) => ({
      key,
      label: labels.unfiled,
      unfiled: true,
      items: documents.filter((paper) => paper.category === key),
    })),
  ];
}

export type PapersSummary = { expired: number; soon: number };

/** How many papers have stopped covering the studio, and how many are about to. */
export function papersSummary(documents: Document[], today: Date): PapersSummary {
  let expired = 0;
  let soon = 0;
  for (const paper of documents) {
    const { state } = validityOf(paper.expires_on, today);
    if (state === 'expired') expired += 1;
    else if (state === 'soon') soon += 1;
  }
  return { expired, soon };
}

/**
 * The tone of the summary notice: **the WORST one wins**, because a notice that
 * averaged an expired insurance with a licence expiring in eighty days would be
 * the product deciding that the first one is less urgent than it is.
 */
export function summaryTone(summary: PapersSummary): 'bad' | 'warn' | 'ok' {
  if (summary.expired > 0) return 'bad';
  if (summary.soon > 0) return 'warn';
  return 'ok';
}

/**
 * Whose paper this is: the aircraft or the person the studio wrote down.
 *
 * `holder` and `issuer` are the two columns `/studio/documentos` joins under the
 * title, in that order and separated by the same `·`. `crew_member_id` is
 * deliberately NOT resolved into a name here: the phone does not read
 * `/v1/crew`, and printing an id would be worse than printing nothing.
 */
export function paperHolder(paper: Document): string | null {
  return [paper.holder, paper.issuer].filter(Boolean).join(' · ') || null;
}
