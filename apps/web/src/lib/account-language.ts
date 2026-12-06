// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * In which language a PERSON is written to — the one writer, and its readers.
 *
 * Issue **#226**, appendix A6 of `docs/decisiones/i18n-dossier.md`. The column
 * is `user."preferredLanguage"` (migration **0096**).
 *
 * ## Why this lives in Node and not in the Python API
 *
 * The same reason as `invitaciones.ts`, `miembros.ts`, `slug.ts` and
 * `organizaciones.ts`: `user`, `session`, `member` and `organization` are
 * written by Better Auth and by the Node process only. Alembic owns the schema
 * — a migration is the only path to it in this repository, Better Auth's tables
 * included — but creating a column is not writing it.
 *
 * **And the frontier here is one notch weaker than #185's, which is the thing to
 * read rather than to copy.** `lastActiveOrganizationId` may be neither written
 * NOR read from Python, because it decides which tenant a request acts as and a
 * second reader is the first half of a second writer of the RLS context. This
 * one IS read from Python: `recipients.py` has to know the language of the
 * person a mail is going to, and the mail is built there. What may not exist is
 * a second WRITER — that would be a second place deciding how somebody is
 * spoken to, and the two would drift with no error anywhere, because the only
 * symptom of the wrong answer is a mail in the wrong language.
 *
 * It is enforced by `packages/shared-domain/tests/test_account_language_web.py`,
 * with an exception list that may only shrink.
 *
 * ## `Accept-Language` is a SUGGESTION and never a redirect
 *
 * It seeds the preference at sign-up and it is used **only if it matches a
 * locale we actually serve**. Redirecting by that header is what stops a German
 * speaker in Spain from reading the Spanish page even when they want to, and it
 * is a recognised SEO mistake besides — the dossier says so in §2.5. So: offer,
 * store, and let the person change it in `/studio/cuenta`.
 *
 * The parser itself lives in `lib/i18n/index.ts` and not here, and the reason is
 * testability rather than tidiness: that module imports NOTHING, so `node --test`
 * can execute it directly, while everything in this file needs a database
 * connection to mean anything. It is also the same question that module already
 * answers twice — «which locale is this?» — asked of a header instead of a path.
 *
 * ## It fails CLOSED, and that is not the same as the `CHECK`
 *
 * A value that is not a locale we serve resolves to Spanish and shouts. The
 * constraint of 0096 stops a bad value being WRITTEN; it can do nothing about a
 * value that was legitimate when it was written and stopped being one the day a
 * locale was retired. That is what `resolveLocale` is for, and it is the mirror
 * of `aerset_domain.language.resolve` on the server side.
 */

import { DEFAULT_LOCALE, isLocale, type Locale } from '@/lib/i18n';

/**
 * A stored value turned into a locale we can actually paint.
 *
 * `null` is the normal state of an account nobody has asked yet, so it says
 * nothing. A value that is THERE and is not one of ours is an error and gets a
 * line: it can only be a retired locale or a write that did not come through
 * the one door below, and both need a person to look.
 *
 * NOT exported: the only thing outside this module should ever get is a
 * `Locale` that has already been resolved. Publishing it would invite a screen
 * to read the raw column and resolve it itself, which is the first half of a
 * second reader disagreeing with this one.
 */
function resolveLocale(value: string | null | undefined, where: string): Locale {
  if (!value) return DEFAULT_LOCALE;
  if (isLocale(value)) return value;
  console.error('unknown_account_language', { value: value.slice(0, 16), where });
  return DEFAULT_LOCALE;
}

/**
 * The language of an account, and **whether anybody ever chose it** (wave 81).
 *
 * Two facts out of one column, because `NULL` in migration 0096 answers two
 * questions: «what do we write to this person in» (the default) and «has this
 * person ever been asked» (no). The first was all anything needed until the studio
 * grew an offer band, which exists precisely for the second — and resolving before
 * answering would have made it unanswerable, so the band would have been shown to
 * everybody or to nobody.
 *
 * `chosen` is deliberately NOT «the value is not the default»: somebody who chose
 * Castellano has chosen, and asking them again on every screen would be the
 * product forgetting an answer it was given.
 */
export type AccountLanguage = { locale: Locale; chosen: boolean };

/**
 * The locale this account chose, or the default.
 *
 * One indexed lookup by primary key. It is deliberately NOT folded into the
 * membership query of `session.ts`: that one is written to answer «is this
 * person still in this studio», it returns early when there is no active
 * organization, and a session with no organization still has a language — the
 * invitation screen is painted for exactly that state.
 *
 * **A read that fails is not an error anybody can act on**, so it answers the
 * default rather than throwing: the cost is one screen in Spanish, and the
 * alternative is a database hiccup taking down every page of the studio.
 */
export async function accountLanguage(userId: string): Promise<AccountLanguage> {
  try {
    const { pool } = await import('@/lib/auth');
    const { rows } = await pool.query('SELECT "preferredLanguage" FROM "user" WHERE id = $1', [
      userId,
    ]);
    const stored = rows[0]?.preferredLanguage as string | null | undefined;
    return {
      locale: resolveLocale(stored, 'accountLocale'),
      // A stored value that is not one we serve is NOT a choice: `resolveLocale`
      // has already shouted about it, and treating it as chosen would silence the
      // one band that could get the person to pick something we can actually
      // write. The honest reading of a retired locale is «has not chosen».
      chosen: stored !== null && stored !== undefined && isLocale(stored),
    };
  } catch (err) {
    console.error('no se ha podido leer el idioma de la cuenta', err);
    // A read that failed says nothing about whether anybody chose, and «nobody
    // chose» is what raises a band. So it answers `true`: the cost of a database
    // hiccup is one screen in Spanish, and it must not also be an offer band
    // appearing for somebody who settled this months ago.
    return { locale: DEFAULT_LOCALE, chosen: true };
  }
}

/**
 * The locale alone, for the callers that have nothing to ask about the choice.
 *
 * One query either way — this is `accountLanguage` with one field dropped, and NOT
 * a second statement: two reads of one column is the first half of two answers to
 * one question.
 */
export async function accountLocale(userId: string): Promise<Locale> {
  return (await accountLanguage(userId)).locale;
}

/**
 * Write the choice. **The only writer of that column in the whole product.**
 *
 * Returns whether it landed instead of throwing, because its two callers want
 * opposite things from a failure: the sign-up hook must not break an account
 * being created over a preference that has a perfectly good default, and the
 * settings screen must not say «guardado» over a write that did not happen.
 *
 * The value is checked here even though 0096's `CHECK` would reject it: the
 * constraint is the backstop, and letting it be the front door means the person
 * who picked a language gets a database error where they should have got a
 * screen that says which languages exist.
 */
export async function rememberLocale(userId: string, locale: Locale): Promise<boolean> {
  if (!isLocale(locale)) {
    console.error('unknown_account_language', {
      value: String(locale).slice(0, 16),
      where: 'write',
    });
    return false;
  }
  try {
    const { pool } = await import('@/lib/auth');
    await pool.query(
      'UPDATE "user" SET "preferredLanguage" = $2, "updatedAt" = now() WHERE id = $1',
      [userId, locale],
    );
    return true;
  } catch (err) {
    console.error('no se ha podido guardar el idioma de la cuenta', err);
    return false;
  }
}
