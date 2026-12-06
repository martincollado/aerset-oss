// SPDX-License-Identifier: AGPL-3.0-or-later
import { JOB_BOARD_UI } from '@/lib/config';
import { labelIn } from '@/lib/forms';
import type { Locale } from '@/lib/i18n';

/**
 * The one door to «does the job board exist here?» (issue #231, F2).
 *
 * The flag itself is `config.ts::JOB_BOARD_UI`; what lives here is the PREFIX it
 * guards and the two questions asked about it, written once. Two callers and no
 * more: `src/middleware.ts`, which answers 404 for the whole prefix, and
 * `layouts/Studio.astro`, which does not name a section that does not exist.
 *
 * ## Why the gate is a PREFIX in the middleware and not a check per screen
 *
 * Because a check per screen is a check somebody forgets. The middleware runs on
 * every request, so a sixth `.astro` added under `/studio/bolsa/` tomorrow is
 * dark by construction rather than by memory — which is the property this
 * repository asks for every time it writes «esconder un botón no es cerrar una
 * puerta» (#157). The price is written down too: this prefix is a string, so a
 * screen of this feature placed OUTSIDE it would not be gated. Everything the
 * board has lives under it, and `test_job_board_ui_flag.py` fails if a `.astro`
 * of the studio starts calling the board's endpoints from outside.
 *
 * ## Why 404 and not a «no disponible» page
 *
 * Because with the flag off the screen genuinely does not exist in this
 * environment, and a page saying «esto llegará pronto» would be announcing a
 * feature whose legal footing has not been established — which is the exact
 * thing the flag exists to avoid (dossier §7.1, and #157's «una función que se
 * vende y no se puede entregar es peor que no ofrecerla»). A 404 is also what a
 * link scanner, a bookmark and a search engine can all read without being told
 * anything.
 *
 * ## And it is the same fact the WORKER reads
 *
 * `JOB_BOARD_UI` is one ConfigMap key that both pods mount, exactly like
 * `PRIVATE_PREVIEW` and `ENVIRONMENT`. The worker's half stops
 * `job_alert_sweep`; the reasoning for that being one decision and not two is in
 * `apps/worker/src/aerset_worker/jobs/job_alert_sweep.py`.
 */

/**
 * Where every screen of the board lives. **It is also the alert's `href`
 * prefix**: `aerset_domain.job_board.job_alert_href` writes
 * `/studio/bolsa/{id}`, which is what makes the two halves of this flag one
 * decision rather than two.
 */
export const JOB_BOARD_PATH = '/studio/bolsa';

/** Whether the board's screens exist in this environment at all. */
export const jobBoardIsOn = (): boolean => JOB_BOARD_UI;

/** Whether this path belongs to a board that is not being served here. */
export function jobBoardIsHidden(path: string): boolean {
  return !JOB_BOARD_UI && (path === JOB_BOARD_PATH || path.startsWith(`${JOB_BOARD_PATH}/`));
}

/* ─────────────────────────────────────────────────────────────────────────────
   THE VOCABULARY THE SCREENS READ, and why it lives here and not in the
   message catalogue.

   Because it is read by CODE and not only printed: a posting's state decides
   which actions a row offers and which tone its tag takes, and a candidate's
   band is what a `<select>` is built from. It is the same decision
   `capacidades.ts` and `planes.ts` took and wrote down — a label beside the
   table that uses it — and the same one `forms.ts` took for every mirror of an
   `enums.py` vocabulary: the source list keeps its shape and the other language
   is a map to the side, so no parser reads `en` as if it were a value.

   The VALUES are never translated. They are what the database stores and what
   the API answers with (`aerset_domain/job_board.py`), so a translated one
   would name no state at all — the rule a plan's name already lives by.
   ──────────────────────────────────────────────────────────────────────────── */

/** How a tag is painted. Mirrors `Tag.astro`'s tones, which is the whole set. */
export type StateTone = 'default' | 'accent' | 'warn' | 'ok' | 'mute';

/**
 * A posting's five states.
 *
 * **`filled` is not `closed` and the two are painted apart on purpose**: one is
 * an advert somebody withdrew and the other is an advert that found a pilot,
 * and the distinction is the only thing that makes «cuántos anuncios encuentran
 * piloto» answerable. `expired` is written by the WORKER and not derived when
 * serving, so it is a fact the screen prints rather than a comparison it makes.
 *
 * `ok` is the status green and `DESIGN.md` reserves it for OPERATIONAL state, so
 * only `published` —the advert is up and taking applications— and `filled` —it
 * did its job— carry it. Nothing here is `warn`: a closed advert is not an
 * error, and the system's only warm colour means «esto te impide volar».
 */
const POSTING_TONES: Record<string, StateTone> = {
  draft: 'mute',
  published: 'accent',
  closed: 'default',
  filled: 'ok',
  expired: 'default',
};

const POSTING_LABELS: Record<Locale, Record<string, string>> = {
  es: {
    draft: 'Borrador',
    published: 'Publicado',
    closed: 'Cerrado',
    filled: 'Cubierto',
    expired: 'Caducado',
  },
  en: {
    draft: 'Draft',
    published: 'Published',
    closed: 'Closed',
    filled: 'Filled',
    expired: 'Expired',
  },
};

/**
 * An application's five states, DERIVED from the append-only event log.
 *
 * `withdrawn` beats `accepted` and that is the domain's decision, not this
 * file's: a pilot who can no longer go has to be able to say so. What it does
 * not undo is a reveal that already happened, which is said ON ACCEPTING.
 */
const APPLICATION_TONES: Record<string, StateTone> = {
  sent: 'default',
  seen: 'accent',
  accepted: 'ok',
  rejected: 'mute',
  withdrawn: 'mute',
};

const APPLICATION_LABELS: Record<Locale, Record<string, string>> = {
  es: {
    sent: 'Enviada',
    seen: 'Vista',
    accepted: 'Aceptada',
    rejected: 'Rechazada',
    withdrawn: 'Retirada',
  },
  en: {
    sent: 'Sent',
    seen: 'Seen',
    accepted: 'Accepted',
    rejected: 'Rejected',
    withdrawn: 'Withdrawn',
  },
};

/**
 * The declared flight-hour bands, and there is no free number by design.
 *
 * A band says by its SHAPE that it is a claim: «más de 500» reads as one and
 * «517» reads as a measurement, which it is not — there is no per-person flight
 * time in this product and there cannot be one today (`flights` points at no
 * person). The label the API serves already carries «declaradas por quien se
 * postula, no verificadas por Aerset» glued to the number, in the same
 * sentence and never in a footnote.
 */
export const DECLARED_HOURS_BANDS: Record<Locale, readonly (readonly [string, string])[]> = {
  es: [
    ['MENOS_50', 'menos de 50 horas'],
    ['DE_50_A_200', 'entre 50 y 200 horas'],
    ['DE_200_A_500', 'entre 200 y 500 horas'],
    ['MAS_500', 'más de 500 horas'],
  ],
  en: [
    ['MENOS_50', 'under 50 hours'],
    ['DE_50_A_200', 'between 50 and 200 hours'],
    ['DE_200_A_500', 'between 200 and 500 hours'],
    ['MAS_500', 'over 500 hours'],
  ],
};

const label = (table: Record<Locale, Record<string, string>>, value: string, locale: Locale) =>
  // The raw value as the last resort and never a blank, which is what
  // `forms.ts::labelIn` already does: a screen showing `filled` is something
  // somebody can transcribe when they come to ask about it; an empty tag is not.
  table[locale][value] ?? value;

export const postingStateLabel = (state: string, locale: Locale) =>
  label(POSTING_LABELS, state, locale);
export const postingStateTone = (state: string): StateTone => POSTING_TONES[state] ?? 'default';
export const applicationStateLabel = (state: string, locale: Locale) =>
  label(APPLICATION_LABELS, state, locale);
export const applicationStateTone = (state: string): StateTone =>
  APPLICATION_TONES[state] ?? 'default';

/**
 * A required slot's name, in the studio's OWN bilingual vocabulary.
 *
 * `PostingOut.required_labels` carries the API's Spanish names, and this prints
 * `forms.ts`'s instead — deliberately, and it is not duplication. That table is
 * what `/studio/documentos` already prints for the very same paper, so taking
 * the other one would leave the studio calling one document two things
 * depending on the screen, which is issue #65 in miniature. It is also the only
 * one that has an English side.
 */
export function slotLabel(slot: string, locale: Locale): string {
  const kind = slot.includes(':') ? slot.slice(slot.indexOf(':') + 1) : slot;
  return labelIn('documentKinds', kind, locale);
}

/**
 * What an advert may ask for, as the `CATEGORY:KIND` strings the wire uses.
 *
 * **A COPY of `aerset_domain.job_board.REQUESTABLE_SLOTS`, and the copy is
 * unavoidable in this direction**: that set is derived in Python from the
 * dossier's own vocabulary, this file is TypeScript, and `shared-domain` may not
 * import from `apps/*`. So the two lists are crossed by
 * `test_job_board_ui_flag.py`, value by value — the discipline of
 * `test_job_zone_vocabulary.py` with the nineteen communities, and for the same
 * reason: a vocabulary the screen and the server disagree about produces a
 * checkbox the API refuses, on a form somebody just filled in.
 *
 * The ORDER is ours and is the one a person reads down: what accredits a PERSON
 * first, then the insurance, then their own operator registration —which is what
 * makes `operated_by = PILOTO` possible at all— and last the operational
 * declarations. The set is unordered in Python, so ordering it here costs
 * nothing and sorting it alphabetically would put «Declaración STS-ES-01» above
 * «Formación A1/A3».
 *
 * **What is deliberately NOT askable**: the operations manual and the safety
 * study, which are the OPERATOR's paperwork rather than a hired pilot's, and
 * `OTHER`/`UNCLASSIFIED` — asking for «un documento sin clasificar» is not a
 * requirement.
 */
export const REQUESTABLE_SLOTS: readonly string[] = [
  'PILOT:PILOT_TRAINING_A1_A3',
  'PILOT:PILOT_COMPETENCE_A2',
  'PILOT:RADIO_OPERATOR',
  'PILOT:QUALIFICATION',
  'PILOT:INSURANCE',
  'PILOT:OPERATOR_REGISTRATION',
  'FLIGHT_PERMIT:STS_DECLARATION',
  'FLIGHT_PERMIT:STS_ES_01',
  'FLIGHT_PERMIT:STS_ES_02',
  'FLIGHT_PERMIT:STS_EU_01',
  'FLIGHT_PERMIT:STS_EU_02',
];
