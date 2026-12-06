// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { ChipTone } from '@/ui';

/**
 * THE COMMUNITY BOARD, read from a phone.
 *
 * Mirrors `apps/web/src/pages/studio/bolsa/index.astro` (what is published) and
 * `bolsa/anuncios/index.astro` (this studio's own), with the policy staying where
 * it lives: `aerset_domain/job_board.py` and migration 0093.
 *
 * ## What a card may say, and the sentence it may never write
 *
 * A posting says what the OFFERER asks for (`required_slots`), never what the
 * norm demands, and a candidate's projection describes an ARCHIVE — «tiene
 * archivado un documento en la ranura X que declara caducar el …» — and never
 * judges it. The permit engine's verdict does not come out through this door:
 * writing «cumple» or «está en regla» here is asserting the legality of a third
 * party's flight, which is rule #223 in its most expensive form. Every sentence
 * this screen prints about a person is composed by the API and painted verbatim.
 *
 * ## The plan's door is measured, never predicted
 *
 * `DESIGN.md`: the board carries NO plan mark, because what is closed is
 * PUBLISHING and applying is free on all four plans — a marked board would tell
 * a Gratis they are off it, which is false. The web says it before the fact by
 * reading `capacidades.ts`; this app has no such table and will not grow one
 * (see `src/account/plan.ts` for the whole argument), and **no route publishes
 * the plan's booleans**. So the door is learnt where it is: `POST …/publicacion`
 * answers **402**, `isPlanRefusal` below recognises it and the screen paints
 * ITS OWN grey sentence (`jobs.planGated`). Not the API's: that one names the
 * plans that open the door, and since build 5 (App Store 3.1.1, Google Play's
 * payments policy) the app never names another plan.
 *
 * Measured against the dev studio on 2026-09-10 (plan `FREE`): the board and the
 * studio's own postings both answer 200, and the publish answers 402 with «Publicar
 * en la bolsa entra en los planes Estudio y Productora. Postularte a cualquier
 * anuncio es gratis en los cuatro planes, incluido Gratis.» So the screen is NOT
 * hidden for a gated plan: what a plan can close is one button on one row.
 */
export type Posting = components['schemas']['PostingOut'];
export type Projection = components['schemas']['Projection'];
export type Application = components['schemas']['ApplicationOut'];

/**
 * How a posting's state is painted.
 *
 * The five states and their tones are `apps/web/src/lib/job-board.ts`'s, folded
 * onto the kit's chips. `filled` is NOT `closed` and the two stay apart: one is
 * an advert somebody withdrew and the other is an advert that found a pilot, and
 * that distinction is the only thing that makes «cuántos anuncios encuentran
 * piloto» answerable.
 *
 * Nothing here is `warn`. The web writes the reason and it holds on a phone: a
 * closed advert is not an error, and the system's only warm colour means «esto te
 * impide volar».
 */
export function postingTone(state: string): ChipTone {
  switch (state) {
    case 'published':
      return 'info';
    case 'filled':
      return 'ok';
    default:
      // `draft`, `closed`, `expired`. Grey is a state that is merely a state.
      return 'neutral';
  }
}

/** The same for an application, derived from the append-only event log. */
export function applicationTone(state: string): ChipTone {
  switch (state) {
    case 'accepted':
      return 'ok';
    case 'seen':
      return 'info';
    default:
      return 'neutral';
  }
}

/**
 * The facts on a card, in the web's own order: where, when, day or night, what
 * kind of operation.
 *
 * `region` is the INE's own long form and is NOT translated — it is a VALUE, not
 * a label, and a translated «Balears, Illes» names no autonomous community. Same
 * rule as a plan's name and as the posting states above.
 */
export function cardTags(posting: Posting, words: { night: string; day: string }): string[] {
  const tags = [posting.region, posting.at_night ? words.night : words.day];
  // The operation type travels as its code (`VLOS`, `EVLOS`, `BVLOS`), which is
  // what an operator reads on a filing and what they transcribe. The web prints
  // the head of its bilingual label; the phone holds no such table and prints
  // the code, which is a value and never wrong.
  if (posting.operation_type) tags.push(posting.operation_type);
  return tags;
}

/**
 * Whose applications these are, keyed by the posting they went to.
 *
 * It is read so a card cannot offer «postularme» for something already sent. A
 * withdrawn one still counts as «ya te postulaste» here on purpose: the API
 * refuses a second application on the same posting whatever state the first one
 * reached, so a button offered again would be a button that collects a refusal.
 */
export function applicationByPosting(applications: Application[]): Map<string, Application> {
  const byPosting = new Map<string, Application>();
  for (const application of applications) byPosting.set(application.posting_id, application);
  return byPosting;
}

/**
 * Whether a refusal is the PLAN's door: **402 and nothing else.**
 *
 * A 409 («este anuncio lo publica tu propio estudio»), a 404 and a 422 are
 * refusals about THIS gesture and are painted as such; a 402 is a statement
 * about the plan and belongs in grey, with no fill and no `destructive` —
 * `DESIGN.md`: the one warm colour of the system means «esto te impide volar»,
 * and here there is nothing broken. Its sentence is the app's own
 * (`jobs.planGated`) and never the API's, which sells the plans above.
 */
export function isPlanRefusal(response: { status: number }): boolean {
  return response.status === 402;
}

/** A draft can be published; a draft or a published one can be closed. */
export function canPublish(posting: Posting): boolean {
  return posting.status === 'draft';
}

export function canClose(posting: Posting): boolean {
  return posting.status === 'draft' || posting.status === 'published';
}
