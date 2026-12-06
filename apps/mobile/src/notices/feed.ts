// SPDX-License-Identifier: AGPL-3.0-or-later
import type { NoticeKindLabels, NoticesMessages } from '@/i18n/messages';

/**
 * The bell's list, as arithmetic: which section a notice is about, how long ago
 * it was written, and whether this app has a screen for it.
 *
 * Pure on purpose, and it is the same split `@/field/today` makes: what has to be
 * RIGHT here — that a tap never leads nowhere, that an unknown class prints
 * itself rather than vanishing — is not a property one can assert about a
 * component. The screen wires these to the API and paints.
 */

/**
 * `notifications.kind` → the field of the catalogue that names it.
 *
 * **The keys are the twelve the product writes and the values are the WEB's own
 * field names**, so the two surfaces cannot come to call the same class two
 * things. `test_notice_kinds_are_named.py` reads this map by name, together with
 * the studio inbox's, and fails on the same commit as a job that invents a
 * twelfth kind — which is the failure the web found in front of a customer: an
 * unnamed class does not raise, it PRINTS ITSELF in raw uppercase English.
 */
export const KINDS: Record<string, keyof NoticeKindLabels> = {
  ANNOUNCEMENT: 'platform',
  DOCUMENT_EXPIRY: 'documentation',
  TRIAL_ENDING: 'subscription',
  PAYMENT_FAILED: 'subscription',
  JOB_ALERT: 'jobAlert',
  FLIGHT_IMPORT: 'logbook',
  HISTORY_EXPORT: 'export',
  TRAINING_CURRENCY: 'training',
  FLEET_ALERT: 'equipment',
  BATTERY_HEALTH: 'batteries',
  SPOT_SUGGESTION: 'community',
  OCCURRENCE: 'occurrence',
};

/**
 * Whether a notice is about PAYING — a trial that ends, a charge that failed.
 *
 * Those are not shown on the phone at all (build 5, 2026-10-01). Their body
 * carries the price and their address is the billing page of the studio, which
 * is exactly what App Store guideline 3.1.1 and Google Play's payments policy
 * keep out of an app for a subscription bought outside the store. The studio,
 * on the web, and the mail still say them.
 */
export function isBillingNotice(kind: string): boolean {
  return KINDS[kind] === 'subscription';
}

/**
 * The kicker over a card: the section's name, or the raw code in the monospace.
 *
 * `code` is what the screen reads to decide the family, exactly as
 * `settings/role.ts` does for a role the phone does not know: a wire value is
 * ugly and true, and a bell that swallowed the warning would be neither.
 */
export function kindKicker(kind: string, copy: NoticesMessages): { text: string; code: boolean } {
  const field = KINDS[kind];
  return field ? { text: copy.kinds[field], code: false } : { text: kind, code: true };
}

/** A minute and an hour, in milliseconds. Named so the arithmetic below reads. */
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/**
 * «hace 5 min», «hace 2 h», «hace 3 d» — and the date once it stops being
 * relative.
 *
 * **Four buckets and no library.** `Intl.RelativeTimeFormat` exists on this
 * runtime and was not used: it would put the product's two languages in the
 * hands of the device's ICU data, which is exactly the trap
 * `project_aerset_cifras_vivas` measured on a container without it — a figure
 * that comes out as rubbish with no error. The catalogue already holds both
 * languages and this composes them.
 *
 * Past SEVEN DAYS it stops being relative and becomes the date, because «hace 34
 * d» is a number nobody converts into a day. The date is ISO and not localised:
 * it is a stamp an operator transcribes, which is what `DESIGN.md` reserves the
 * monospace for, and `2026-09-10` reads the same in both languages.
 *
 * A future timestamp — a clock out of step between a phone and a server — reads
 * as «ahora mismo» rather than as a negative number.
 */
export function relativeTime(iso: string, copy: NoticesMessages, now: number = Date.now()): string {
  const written = Date.parse(iso);
  if (Number.isNaN(written)) return '—';
  const ago = now - written;
  if (ago < MINUTE) return copy.justNow;
  if (ago < HOUR) return copy.minutesAgo.replace('{n}', String(Math.floor(ago / MINUTE)));
  if (ago < DAY) return copy.hoursAgo.replace('{n}', String(Math.floor(ago / HOUR)));
  if (ago < 7 * DAY) return copy.daysAgo.replace('{n}', String(Math.floor(ago / DAY)));
  return iso.slice(0, 10);
}

/**
 * The route THIS app has for a notice's `href`, or `null`.
 *
 * The `href` on a row is written for the studio (`/studio/vuelos`,
 * `/studio/documentos/…`), because the jobs that write bells have one reader in
 * mind and a phone was not it. So this translates the ones the app can answer and
 * refuses the rest — and refusing is the point: a tap that navigates nowhere is
 * worse than one that says «esto vive en el estudio» and offers the address.
 *
 * **Only the routes that EXIST today are mapped.** The logbook, one flight of it,
 * and the field checklist. Not `/studio/rodajes/<id>`: the field screen shows
 * TODAY's shoot and a notice can be about another day's, so it would be a link
 * that lands on the wrong list — which is the same failure as a link to nowhere
 * with an extra step. The list grows when a screen grows, in this function, and
 * `feed.test.ts` is what says so.
 */
export function phoneRoute(href: string | null | undefined): string | null {
  if (!href) return null;
  // Query strings and fragments are the studio's business; the path is ours.
  const path = href.split('?')[0]?.split('#')[0]?.replace(/\/+$/, '') ?? '';
  if (path === '/studio/vuelos') return '/(app)/flights';
  const flight = /^\/studio\/vuelos\/([A-Za-z0-9-]{8,})$/.exec(path);
  if (flight) return `/(app)/flights/${flight[1]}`;
  if (path === '/studio/rodajes') return '/(app)/field';
  return null;
}

/**
 * The studio's public address, for the notices this app cannot open. `''` when
 * nobody said.
 *
 * **There is no default on purpose**, the rule `apiBaseUrl()` already lives by
 * and the one `document_expiry.STUDIO_URL` writes down on the other side: an
 * invented host is a button that leads nowhere, and on this screen the
 * alternative is honest — the sentence names the path and offers no link.
 * `docs/MOBILE.md` says what has to exist before a store build can point
 * anywhere.
 */
export function studioBaseUrl(): string {
  const declared = process.env.EXPO_PUBLIC_STUDIO_URL;
  return declared?.trim() ? declared.trim().replace(/\/+$/, '') : '';
}

/** The absolute address of a notice in the studio, or `''` if there is no base. */
export function studioUrl(href: string | null | undefined): string {
  const base = studioBaseUrl();
  if (!base || !href) return '';
  return `${base}${href.startsWith('/') ? href : `/${href}`}`;
}
