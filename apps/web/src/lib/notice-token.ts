// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The arithmetic of the notice mail's unsubscribe token. Issue **#262**.
 *
 * **It imports nothing but `node:crypto`**, and that is the whole reason it is a
 * file of its own rather than three functions inside `account-notices.ts`: that
 * module reaches `@/lib/config`, which opens `astro:env/server`, so `node --test`
 * cannot load it. The rule is `packages/numbers`' — a module with no imports can
 * be executed directly — applied to the one piece of this feature where being
 * wrong is a security bug and not a cosmetic one.
 *
 * ## It is the SECOND copy of an algorithm written in Python
 *
 * The worker signs (`aerset_domain/notices.py`) and this verifies, because the
 * column the link flips is Better Auth's and Node is its only writer. A `.ts`
 * cannot import a `.py`, so the copy is the price —
 * `packages/shared-domain/tests/test_notice_mail.py` and `notice-token.test.ts`
 * cross the two by pinning the same vectors on both sides.
 *
 * ## Three refusals with one answer
 *
 * A forgery, a token signed with another secret and an expired one all read as
 * `null`, because the page says «this link is no longer valid» and telling them
 * apart would tell whoever is trying strings which of the three they got.
 *
 * **`timingSafeEqual` and never `===`.** It is the only comparison in this app
 * made against a value the caller controls, and the buffers are length-checked
 * first because that function THROWS on a length mismatch rather than returning
 * false — which would turn a short token into a 500.
 */

import { createHmac, timingSafeEqual } from 'node:crypto';

/** The token's first field, so a future mechanism is told apart from a forgery. */
const VERSION = 'v1';

function sign(payload: string, secret: string): string {
  return createHmac('sha256', secret).update(payload).digest('base64url');
}

/**
 * The account a valid token names, or `null` for every way of not being one.
 *
 * The clock is a parameter for the same reason the secret is: an expiry that can
 * only be exercised by waiting thirty days is an expiry nobody exercises.
 *
 * **An empty secret refuses everything.** That is the branch that matters: a
 * verifier which trusted a key that has not reached a cluster yet would switch
 * the preference off for whoever opened the address.
 */
export function readNoticeToken(
  token: string | null | undefined,
  secret: string,
  now: number = Date.now(),
): string | null {
  if (!secret || !token) return null;
  const parts = token.split('.');
  if (parts.length !== 4) return null;
  const [version, encodedUser, expiresRaw, signature] = parts;
  if (version !== VERSION) return null;
  const got = Buffer.from(signature);
  const want = Buffer.from(sign(`${version}.${encodedUser}.${expiresRaw}`, secret));
  if (got.length !== want.length || !timingSafeEqual(got, want)) return null;
  const expires = Number.parseInt(expiresRaw, 10);
  if (!Number.isFinite(expires) || now >= expires * 1000) return null;
  try {
    const userId = Buffer.from(encodedUser, 'base64url').toString('utf8');
    return userId || null;
  } catch {
    return null;
  }
}
