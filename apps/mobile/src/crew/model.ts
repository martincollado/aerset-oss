// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { type Validity, validityOf } from '@/papers/model';

export type CrewMember = components['schemas']['CrewMemberOut'];
export type FlightOperator = components['schemas']['FlightOperatorOut'];
export type Warning = components['schemas']['WarningOut'];

/**
 * THE REGISTER OF PEOPLE, arranged the way the studio's own register arranges it.
 *
 * ## Why there is no ROLE on a card, and the phone does not invent one
 *
 * The brief asked for «name, role chip, licences». `CrewMemberOut` has no role and
 * that is not an omission of the API: a role lives in the ASSIGNMENT
 * (`shoot_crew.role`), because the same person pilots on Tuesday and observes on
 * Thursday — the header of `routes/crew.py` writes that down. A chip saying
 * «Piloto» on the roster would be this app asserting something about every future
 * shoot out of a row that says nothing about any of them. What the card wears
 * instead is what the ficha really holds: the competency certificate, which is the
 * one field that decides whether somebody CAN be declared as a pilot on a filing.
 *
 * ## The validity chip is the INSURANCE's, and it reuses `src/papers/model.ts`
 *
 * `insurance_valid_until` is the only date on a ficha, so it is the only field a
 * validity chip can honestly describe. It goes through `validityOf`, so the
 * NINETY-day horizon is the studio's — a policy that is `warn` on the paperwork
 * screen cannot come out `ok` here. `competency_cert` and `training_accreditation`
 * are FREE TEXT with no expiry column anywhere in the contract, so they are shown
 * as what they are and never wear a chip.
 *
 * ## The PAPERWORK of a ficha, and it is three figures and never a verdict
 *
 * Contract **1.9.0** adds `documents_expired`, `documents_unverified` and
 * `next_document_expiry_on` to `CrewMemberOut`. They are painted as what they
 * are — two counts and a date — and the card never composes a sentence about the
 * person out of them (#223). «Dos papeles caducados» is a fact about paper;
 * «no puede volar» would be this app deciding something about somebody, out of a
 * row that does not carry the decision.
 *
 * **`next_document_expiry_on` in `null` means two different things**, and the two
 * counts are what separate them: nothing archived at all, or what is archived
 * carries no date (or has already expired). So a `null` date beside a non-zero
 * `documents_expired` is not «nothing to worry about», and the chips are drawn
 * from the counts first for exactly that reason.
 *
 * ## What the API still does NOT publish, and the screen says so instead of
 * guessing
 *
 * CURRENCY. There is no `training_currency` on the wire and no route that answers
 * «is this person current»: the worker job of that name writes NOTIFICATIONS, and
 * the figures behind it live in `GET /v1/flights/stats` (`by_pilot`), which is
 * what «Formación» reads. So the phone does not print «al día» beside a name — it
 * prints the hours where the studio prints them, on the training screen, with the
 * sentence that says they are counted and not judged.
 */

/** Whose document this is, spelled the way the Ministry's form spells it. */
export function documentOf(person: CrewMember): string | null {
  if (!person.doc_number) return null;
  return `${person.doc_type ?? ''} ${person.doc_number}`.trim();
}

/**
 * The insurance's validity, in the paperwork screen's own chips.
 *
 * `null` — not merely `unknown` — when the ficha has no date at all, so the card
 * can leave the chip out entirely rather than wearing «sin fecha» on the twelve
 * fichas out of thirteen that never fill it in.
 */
export function insuranceValidity(person: CrewMember, today: Date): Validity | null {
  if (!person.insurance_valid_until) return null;
  return validityOf(person.insurance_valid_until, today);
}

/**
 * How many people cannot be declared as a pilot on a filing.
 *
 * The competency certificate is one of the starred fields of the MIR form, and the
 * form does not ask for it for an observer — which is why this is a COUNT with a
 * sentence and never a `destructive` chip on a row: an observer with no
 * certificate is not a gap, it is an observer.
 */
export function withoutCompetency(people: CrewMember[]): number {
  return people.filter((person) => !person.competency_cert).length;
}

/** What hangs off a ficha, as the studio's own column writes it. */
export type Attachments = { shoots: number; documents: number; repairs: number };

export function attachmentsOf(person: CrewMember): Attachments {
  return {
    shoots: person.shoot_count,
    documents: person.document_count,
    repairs: person.repair_count,
  };
}

/**
 * The advisory under a name, composed by the API and painted as it arrives.
 *
 * `aerset_domain/identity.py` writes it and it travels INSIDE the 200 of the
 * save that stored that very document — a check digit says something does not add
 * up, never WHAT does not add up, so this is never a refusal. A second sentence in
 * this app's catalogue would be the phone disagreeing with the API about the same
 * document number.
 */
export function firstWarning(warnings: Warning[]): string | null {
  return warnings[0]?.mensaje ?? null;
}

/**
 * WHAT THE PAPERWORK OF ONE FICHA SAYS, as chips and never as a verdict.
 *
 * Three facts, in the order somebody reads them: what has expired, what is on
 * file without having been checked, and the next date one of them stops
 * covering. Each is dropped when it has nothing to say — a ficha with clean
 * paperwork wears no chip at all rather than three saying «0».
 *
 * The tones are the ones `DESIGN.md` already fixed and no new meaning is
 * invented: `bad` for an expired paper, because that IS wrong; `neutral` for
 * unverified, because a document nobody has checked yet is not a fault of the
 * person holding it; and the date wears no tone, because a date is not a state —
 * `src/papers/model.ts` is what decides whether one is «soon», and it decides it
 * for the paperwork screen, on the phone's own calendar.
 */
export type PaperChip = { key: 'expired' | 'unverified' | 'next'; count: number | null };

export function paperChips(person: CrewMember): PaperChip[] {
  const chips: PaperChip[] = [];
  if (person.documents_expired > 0) {
    chips.push({ key: 'expired', count: person.documents_expired });
  }
  if (person.documents_unverified > 0) {
    chips.push({ key: 'unverified', count: person.documents_unverified });
  }
  if (person.next_document_expiry_on) chips.push({ key: 'next', count: null });
  return chips;
}

/**
 * How many fichas have at least one expired paper.
 *
 * A COUNT under the list, in the shape `withoutCompetency` already established:
 * the register says how many, and whoever reads it decides what that means for
 * the shoot they are about to fly. A chip per row saying «caducado» would be the
 * same information; a sentence saying who may not fly would not be information at
 * all, it would be this app taking somebody's decision (#223).
 */
export function withExpiredPapers(people: CrewMember[]): number {
  return people.filter((person) => person.documents_expired > 0).length;
}
