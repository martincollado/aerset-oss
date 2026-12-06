// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { type CapFacts, capMessage, joinMessage } from '@/lib/membership';

/**
 * What a refusal of the team flows says, in the language of whoever reads it.
 *
 * Issue **#520**, owner decision of 2026-10-31, lifting what chapter 048 kept
 * Spanish. See `StudioRefusalMessages` in the catalogue for the whole argument;
 * this is the half that PAINTS it.
 *
 * ## Better Auth answers in English and that is its final message
 *
 * `APIError.from` literally puts «User is already a member of this organization»
 * into the body. So it is translated BY CODE, which is what is stable across
 * versions, and a code that is not in the catalogue is NOT painted as it is: the
 * generic comes out and the code goes to the log. Showing «Unauthorized» on a
 * screen is worse than saying «no ha salido» — and the code, which is what serves
 * to fix it, says nothing to whoever reads it.
 *
 * ## What the codes WE set carry, and why the screen says them again
 *
 * `membership.ts` and `miembros.ts` throw with a `message` already written in the
 * language of whoever triggered the hook, **and with the code and the facts**. A
 * screen does not trust that message to be in its reader's language: the one hook
 * that cannot know who the reader is (removing somebody gets the person BEING
 * removed, not the administrator doing it) writes it in the default, and this is
 * where it comes out in the session's. Composing from code and facts in the
 * session's language gives every reader exactly one language, which is the
 * property chapter 048 was protecting.
 *
 * It does not look at `instanceof APIError` but at the SHAPE of the error: the
 * plugin may resolve another copy of `better-call`, and an `instanceof` that fails
 * there gives no error at all — it swallows the reason and always paints the
 * generic.
 */
export function reasonFor(
  err: unknown,
  porDefecto: string,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const body =
    err && typeof err === 'object' && 'body' in err
      ? ((err as { body?: unknown }).body as
          | { message?: string; code?: string; facts?: Record<string, unknown> }
          | undefined)
      : undefined;
  if (!body) return porDefecto;
  const code = body.code ?? '';
  const t = copyFor(locale, 'studioRefusals');

  switch (code) {
    case 'TOPE_DE_MIEMBROS': {
      const facts = body.facts;
      if (facts?.reader === 'invitee') return joinMessage(locale);
      if (isCapFacts(facts)) {
        return capMessage(
          facts.plan,
          facts.cap,
          { miembros: facts.members, invitacionesPendientes: facts.pending },
          locale,
        );
      }
      return body.message || porDefecto;
    }
    case 'PLAN_NO_DISPONIBLE':
      return t.team.planUnavailable;
    case 'ULTIMA_ADMINISTRACION':
      return t.team.lastAdministration;
    case 'ADMINISTRACION_NO_DISPONIBLE':
      return body.facts?.during === 'leaving'
        ? t.team.administrationUnavailableLeaving
        : t.team.administrationUnavailableRemoving;
    case 'ULTIMO_MIEMBRO':
      return t.team.lastMember;
  }

  const translated = (t.auth as Record<string, string | undefined>)[code] as string | undefined;
  if (translated) return translated;
  console.error('team refusal: Better Auth code without a sentence', code, body.message);
  return porDefecto;
}

/** The facts of a refused cap, narrowed: they cross the wire inside the error. */
function isCapFacts(
  facts: Record<string, unknown> | undefined,
): facts is Record<string, unknown> & CapFacts {
  return (
    !!facts &&
    typeof facts.plan === 'string' &&
    typeof facts.cap === 'number' &&
    typeof facts.members === 'number' &&
    typeof facts.pending === 'number'
  );
}
