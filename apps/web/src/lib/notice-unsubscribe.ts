// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The work behind `/avisos/baja`, shared by its two locales. Issue **#262**.
 *
 * It lives here and not inside the pages for the reason `waitlist-form.ts`
 * already exists: two pages that do the same thing in two languages are two
 * copies of the same logic, and copies drift in the half nobody reads.
 *
 * **The `GET` ACTS, and that asymmetry is the decision.** The waiting list's
 * confirmation page deliberately does NOT act on a `GET` — a corporate mailbox
 * scanner opens every link of an incoming message, and a confirmation given by
 * a robot proves nothing. Here that same scanner can only cause somebody to
 * stop receiving a copy of what they can still see inside the product, and that
 * is undone with one click in their account. **The two failures do not cost the
 * same, so the two links do not behave the same**, and this one always fails
 * towards writing to fewer people.
 *
 * It also means the unsubscribe is ONE click, which is what the mail's own
 * footer promises.
 */

import type { AstroGlobal } from 'astro';

import { unsubscribeFromNotices } from '@/lib/account-notices';

export async function runNoticeUnsubscribe(
  astro: AstroGlobal,
): Promise<{ state: string | null; failure: boolean }> {
  const token = (astro.url.searchParams.get('t') ?? '').trim();
  // No token at all is not a failure and not a verdict: it is somebody who
  // reached this address without a link, and the page says so in its own words.
  if (!token) return { state: null, failure: false };
  const state = await unsubscribeFromNotices(token);
  // `null` is OUR side failing — the write did not land — and it must not be
  // painted as a verdict. Everything else, including «this link is no longer
  // valid», is an answer.
  return state === null ? { state: null, failure: true } : { state, failure: false };
}
