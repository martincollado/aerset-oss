// SPDX-License-Identifier: AGPL-3.0-or-later
import { answersIn, type Locale } from '@/lib/i18n';

/**
 * The small print of the two public forms, asked of the API **in the language
 * of the route**. Issue #226.
 *
 * ## Why this is a module and not four lines in each page
 *
 * Because what it holds is not a `fetch`: it is the one rule that let
 * `/en/lista-de-espera` and `/en/contacto` exist at all, and that rule has to be
 * written once and obeyed by both.
 *
 * **A consent sentence is not ours to translate.** Both pages paint
 * `policy.consentimiento` verbatim and the row FREEZES it (`consent_text`,
 * migrations 0067 and 0085), because what has to be provable years later is
 * what that person said yes to that day. A copy in the template would make the
 * database record consent to a text nobody was shown, and nothing anywhere
 * would go red — the frontier appendix E2 found. So the sentence is served, and
 * it is served in the language the page is being read in.
 *
 * ## Where the language comes from, and why not from `Accept-Language`
 *
 * From the ROUTE. There is no session here — whoever fills in these forms has
 * no account — so the only two sources are the header the browser sends and the
 * page telling the API explicitly. Appendix F5 chose the second and forbade the
 * first, and the reason is not taste: `Accept-Language` says what the BROWSER
 * prefers, and an English reader on `/en/…` with a Spanish browser would be
 * shown one sentence and have another one stored. The prefix in the address is
 * the only thing that agrees with what is on the screen.
 *
 * ## THE ANSWER SAYS WHICH LANGUAGE IT IS IN, and that is the load-bearing part
 *
 * A locale that goes out and is not honoured is invisible: the endpoint answers
 * 200 with the Spanish sentence and the English page paints it. So the contract
 * is that the reply carries its own `locale`, and `policyFor` returns `null`
 * when it is not the one that was asked for.
 *
 * `null` is already the shape both pages handle, and they handle it correctly:
 * **the form is not painted at all** and the page says so, offering the mail
 * address instead. That is the honest failure — nobody can be asked to consent
 * to a text we cannot show them in their language — and it is the same
 * direction as everything else in this product: closed rather than quiet.
 *
 * An older API that does not send `locale` back therefore serves the DEFAULT
 * locale's pages exactly as before, byte for byte, and leaves the English ones
 * showing their «write to us» branch rather than a Spanish paragraph beside an
 * English tick box.
 */

/** What every public policy answers, whatever else it carries. */
export interface ServedPolicy {
  /** The sentence the row will freeze. Painted verbatim, never edited. */
  consentimiento: string;
  /** The bounded purpose, which is a fragment of the sentence above. */
  proposito: string;
  /**
   * The language this answer is written in.
   *
   * Optional in the TYPE and required by the CHECK below, which is the only
   * combination that lets an API that predates the cable keep serving the
   * Spanish pages untouched while the English ones fail closed.
   */
  locale?: string;
}

/**
 * The policy for one form in one language, or `null` if it cannot be vouched for.
 *
 * `null` covers three different failures on purpose, because the page's answer
 * to all three is the same and is right for all three: the API did not answer,
 * it answered something unreadable, or it answered in another language.
 */
export async function policyFor<T extends ServedPolicy>(
  fetchPolicy: (query: string) => Promise<T>,
  locale: Locale,
): Promise<T | null> {
  let policy: T;
  try {
    // A query parameter and not a header: it is the page speaking, not the
    // browser, and a value that is part of the address is a value that shows up
    // in a log line next to the request it belongs to.
    policy = await fetchPolicy(`?locale=${locale}`);
  } catch {
    return null;
  }
  // `answersIn` lives in `lib/i18n/index.ts`, which imports nothing and is
  // therefore executable by `pnpm test`. The rule it holds is the one thing in
  // this file worth pinning, so it is kept where it can be.
  return answersIn(policy.locale, locale) ? policy : null;
}
