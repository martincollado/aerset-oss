// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { ChipTone } from '@/ui';

/**
 * CLIENTES — the address book, as a phone reads it.
 *
 * ## What this module owns, which is almost nothing, and that is the point
 *
 * `ClientOut` already carries everything the two screens paint: the contact, the
 * tax id, `project_count` resolved by ONE `GROUP BY` in `routes/clients.py`, and
 * `warnings`, which travels INSIDE the 200 and is not a validation error. So
 * there is no derivation here worth the name — what there is is the two places
 * where the phone would otherwise have to make a judgement, and both are written
 * as functions so the screens cannot make them twice and differently.
 *
 * The one thing that is NOT the API's is the sentence about naming a client on
 * `/p/<slug>`, and that half stays on the web: it needs the project's own switch
 * too, and this screen does not read projects. What the sheet says is the
 * client's half — `show_in_portfolio` — with the studio's own words.
 */
export type Client = components['schemas']['ClientOut'];
export type ClientWarning = components['schemas']['ClientWarningOut'];
/**
 * One piece of work done for a client, as `GET /v1/clients/{id}/projects`
 * answers it since contract 1.9.0.
 *
 * Six keys and `status` as the union of the six project states — NOT `ProjectOut`
 * and not a cast. The route used to answer `list[dict]`, which the generator
 * typed as `{ [key: string]: unknown }[]`, so the sheet read the whole register
 * (`GET /v1/projects`) and filtered it by `client_id` instead of casting every
 * field on the one screen that prints somebody's history. That filter is gone
 * and so is the extra payload.
 *
 * It carries no `logline`, and the card stopped printing one: what this projection
 * holds is what the client's own sheet needs, and inventing a line for a field the
 * route does not send would be the cast this type exists to remove.
 */
export type ClientProject = components['schemas']['ClientProjectOut'];

/**
 * Whether this client can be named on the portfolio, as a chip.
 *
 * `info` and `neutral`, against the web's `accent` and `mute`. `accent` has no
 * counterpart in the phone's kit — the same gap `@/shoots/model.permitSummary`
 * already wrote down — and `ok` is out for the reason `/studio/clientes` gives in
 * its own comment: green is an OPERATIONAL state (a permit approved, a checklist
 * done) and a client being nameable is not a flight function. `info` is the tone
 * that means «there is something to read», which is exactly what an opt-in that
 * publishes somebody's name is.
 */
export function portfolioTone(client: Client): ChipTone {
  return client.show_in_portfolio ? 'info' : 'neutral';
}

/**
 * The one line under a client's name on the list: who to call.
 *
 * The contact NAME and nothing else, which is what `/studio/clientes` prints
 * under the name in its first column. The email and the phone are on the sheet,
 * in mono, because they are transcribed rather than read — the rule the tax id
 * already carries there.
 *
 * `null` and not an empty string: the card leaves the line OUT rather than
 * drawing a dash, because a dash under a name reads as «this record is
 * incomplete» when very often there simply is no named contact.
 */
export function contactLine(client: Client): string | null {
  const name = client.contact_name?.trim();
  return name ? name : null;
}

/**
 * `2 proyectos`, `1 proyecto`, `sin proyectos` — the count that turns an address
 * book into a history, in the reader's own words.
 *
 * Zero is a WORD and not `0 proyectos`: this figure is what has to be looked at
 * before deleting a record, so «sin proyectos» is the sentence that answers the
 * question, and a numeral beside a plural is what reads as a broken template.
 */
export function projectCountLabel(
  count: number,
  words: { projectCount: string; projectCountOne: string; noProjects: string },
): string {
  if (count === 0) return words.noProjects;
  return `${count} ${count === 1 ? words.projectCountOne : words.projectCount}`;
}
