// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Whether a person wants the bell's mail — the one writer, and the link that
 * turns it off without a session. Issue **#262**, migration **0117**.
 *
 * ## Why this lives in Node and not in the Python API
 *
 * `"user".notices_by_email` is Better Auth's column, and the rule this file
 * follows is the one `account-language.ts` already writes out for
 * `"preferredLanguage"`: **Alembic owns the schema and Node owns the writes**.
 * Python may READ it — `aerset_domain/recipients.py::notice_recipients` has
 * to, because the mail is built there — and what may not exist is a second
 * WRITER, which would be a second place deciding what reaches somebody's
 * personal inbox. The two would drift with no error anywhere, because the only
 * symptom of the wrong answer is mail that does or does not arrive.
 *
 * So there are exactly two callers: the account screen (`/studio/cuenta`),
 * which reads and flips it with a session, and the unsubscribe page
 * (`/avisos/baja`), which flips it OFF with no session at all.
 *
 * ## The token is verified in `notice-token.ts`, which imports NOTHING
 *
 * That module is separate so `node --test` can execute it: this one reaches
 * `@/lib/config` for the secret, and that opens `astro:env/server`. The
 * arithmetic — and why it answers `null` three different ways — is documented
 * there.
 */

import { NOTICE_LINK_SECRET } from '@/lib/config';
import { readNoticeToken } from '@/lib/notice-token';

/**
 * The verdicts this page can reach. Deliberately the SAME three words the
 * waiting list's unsubscribe uses (migration 0067): they are the vocabulary a
 * reader of both pages meets, and inventing a fourth spelling for «it was
 * already off» would be two names for one state.
 */
export type NoticeUnsubscribeState = 'ok' | 'ya_estaba' | 'invalido';

/**
 * Whether this account has the notice mail switched on.
 *
 * `true` when it cannot be read, and that is the same call
 * `account-language.ts` makes for the language: the column is `NOT NULL DEFAULT
 * true` (0117), so the honest answer to «we could not ask» is the value the
 * database would have had. The cost of being wrong is one checkbox drawn ticked
 * on a screen that is about to be reloaded; the alternative is a database
 * hiccup telling somebody we had stopped writing to them.
 */
export async function noticesByEmail(userId: string): Promise<boolean> {
  try {
    const { pool } = await import('@/lib/auth');
    const { rows } = await pool.query('SELECT notices_by_email FROM "user" WHERE id = $1', [
      userId,
    ]);
    if (rows.length === 0) return true;
    return rows[0].notices_by_email !== false;
  } catch (err) {
    console.error('no se ha podido leer la preferencia de avisos por correo', err);
    return true;
  }
}

/**
 * Write the choice. **The only writer of that column in the whole product.**
 *
 * Returns whether it landed instead of throwing, because its two callers want
 * opposite things from a failure: the account screen must not say «guardado»
 * over a write that did not happen, and the unsubscribe page must not say «done»
 * over one either — that page is the one place where saying it worked when it
 * did not means going on writing to somebody who asked us to stop.
 *
 * `updatedAt` is stamped for the same reason `rememberLocale` stamps it: this
 * is a row Better Auth also writes, and leaving its timestamp behind the data
 * is how a sync somewhere else decides nothing changed.
 */
export async function setNoticesByEmail(userId: string, wanted: boolean): Promise<boolean> {
  try {
    const { pool } = await import('@/lib/auth');
    const { rowCount } = await pool.query(
      'UPDATE "user" SET notices_by_email = $2, "updatedAt" = now() WHERE id = $1',
      [userId, wanted],
    );
    // A token can name an account that has since been deleted (`app_delete_account`
    // is a hard delete). Zero rows is not an error and it is not success either:
    // there is nobody left to stop writing to, and saying «done» would claim a
    // write that did not happen.
    return (rowCount ?? 0) > 0;
  } catch (err) {
    console.error('no se ha podido guardar la preferencia de avisos por correo', err);
    return false;
  }
}

/**
 * Turn the notice mail off for whoever holds this token.
 *
 * Idempotent, and it says which of the two happened: a second click —a person
 * re-opening the mail, or a corporate mailbox scanner following every link—
 * reads «you were already out» rather than accusing a link that worked. That is
 * the waiting list's rule (issue #155) applied to an account: the cost of a
 * robot pressing this is that somebody stops getting a copy of what they can
 * still see in the product, and that is undone with one click in their account.
 */
export async function unsubscribeFromNotices(
  token: string | null | undefined,
  options: { secret?: string; now?: number } = {},
): Promise<NoticeUnsubscribeState | null> {
  const userId = readNoticeToken(
    token,
    options.secret ?? NOTICE_LINK_SECRET,
    options.now ?? Date.now(),
  );
  if (!userId) return 'invalido';
  const wasOn = await noticesByEmail(userId);
  if (!wasOn) return 'ya_estaba';
  return (await setNoticesByEmail(userId, false)) ? 'ok' : null;
}
