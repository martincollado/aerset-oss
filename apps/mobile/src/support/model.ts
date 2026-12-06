// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

/**
 * SUPPORT, from a phone: opening a thread and seeing where the old ones stand.
 *
 * Mirrors `apps/web/src/pages/studio/soporte/index.astro`. The three vocabularies
 * are the API's own values with a label beside them, exactly as that screen keeps
 * them and for the reason `forms.ts` writes down: the value is what the database
 * stores and what `POST /v1/support/tickets` accepts, so a translated `problema`
 * would name no kind at all — the server would refuse a form somebody just
 * filled in.
 *
 * ## What this app does NOT do, and it is deliberate
 *
 * It does not read a thread. `GET /v1/support/tickets/{id}` exists and answers
 * the whole conversation, and it stays in the studio for the same reason
 * `tripulacion` keeps its edits there: what one does inside a thread is WRITE a
 * reply, and a reply about what broke is typed with the screen that broke in
 * front of you. What a phone genuinely adds is the opposite gesture — telling us
 * something the moment it happens, in a field, where the studio is not.
 *
 * So the list is the studio's list, with the two facts that make it readable at a
 * glance (`status` and `answered`), and the sheet says where the rest is read.
 */
export type Ticket = components['schemas']['TicketOut'];
export type TicketDetail = components['schemas']['TicketDetail'];

/**
 * The three kinds, in the order the studio's dropdown offers them.
 *
 * `problema` first because it is the one somebody is in a hurry with, which is
 * also why the web makes it the default option of its combobox rather than
 * leaving the first value to a component's own idea of one.
 */
export const TICKET_KINDS = ['problema', 'mejora', 'pregunta'] as const;

export type TicketKind = (typeof TICKET_KINDS)[number];

/** The catalogue key for a kind's label. `kinds` in `SupportMessages`. */
export function kindCopyKey(kind: string): 'problem' | 'missing' | 'question' {
  switch (kind) {
    case 'mejora':
      return 'missing';
    case 'pregunta':
      return 'question';
    default:
      // `problema`, and anything the API grows later. The neutral reading of an
      // unknown kind is «algo que contar», which is what this one says.
      return 'problem';
  }
}

/** And for a status. `states` in `SupportMessages`. */
export function stateCopyKey(status: string): 'new' | 'inProgress' | 'resolved' {
  switch (status) {
    case 'in_progress':
      return 'inProgress';
    case 'resolved':
      return 'resolved';
    default:
      return 'new';
  }
}

/**
 * Whether a ticket can be sent at all: both fields written.
 *
 * The real validation is `aerset_domain/support.py::clean_ticket`, which
 * refuses with a sentence somebody can read («Hace falta un asunto»), and that
 * sentence is what the screen prints when it arrives. This is only what keeps the
 * button from posting an empty form — the cheap half, and it does not pretend to
 * be the other one.
 */
export function canSend(subject: string, body: string): boolean {
  return subject.trim().length > 0 && body.trim().length > 0;
}

/**
 * Where the form was opened from, which is the ONLY context this client
 * contributes.
 *
 * The plan and the environment are filled in by the server on purpose: a plan
 * that travels in a request body is a plan that can be written by hand, and the
 * inbox would stop serving what it serves the moment one row lied. What the
 * server cannot know is the screen somebody was looking at, and on a phone that
 * is a route of this app and not a URL of the studio — so it is spelled with the
 * app's own prefix, which is what makes an inbox row say «esto pasó en el móvil»
 * without a second column for it.
 */
export function pathFromPhone(route: string): string {
  return `app:${route}`;
}
