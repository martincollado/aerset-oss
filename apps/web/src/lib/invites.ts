// SPDX-License-Identifier: AGPL-3.0-or-later
import { STUDIO_ALLOWED_EMAILS } from '@/lib/config';
import { PENDING_SQL } from '@/lib/invitaciones';

/**
 * The door a STUDIO opens, not us (issue #60).
 *
 * Someone a customer invites to their team comes in through here and not
 * through `studio_invite`, which is OUR beta list. The distinction is the
 * issue's own: the back office's `/invitados` decides who may create an account
 * on the platform, and this decides who a studio works with.
 *
 * **Without this the closed beta turns the member cap into an ornament**: the
 * plan sells 2, 5 and 15 seats, `membership.ts` polices them, and whoever
 * received the invitation would hit `auth.ts`'s signup hook —which rejects
 * anyone not invited— and end up at `/acceso-limitado`. That is, the seat is
 * charged for and nobody can occupy it.
 *
 * Two conditions, and the second is what makes it REVOCABLE:
 *
 *  - a **live** invitation for that address: it is what lets them create the
 *    account and accept;
 *  - or **still being a member** of the studio that invited them: that is what
 *    lets them keep signing in afterwards, once the row is `accepted`.
 *
 * The second is not a formality. With only the first, access would fall away on
 * accepting the invitation —the status stops being `pending` in the same
 * transaction— and with only an `EXISTS` over `member` the door would stay open
 * for ever to anyone with an account, because **every account gets its own
 * organization** (`auth.ts`) and that would make the beta list a signup filter
 * and nothing else. Anchored to the invitation, removing someone from the
 * studio closes the door again the day it happens.
 */
const INVITED_BY_A_STUDIO_SQL = `
  SELECT 1
    FROM invitation i
   WHERE lower(i.email) = $1
     AND ( i.${PENDING_SQL}
           OR EXISTS (SELECT 1
                        FROM "member" m
                        JOIN "user" u ON u.id = m."userId"
                       WHERE m."organizationId" = i."organizationId"
                         AND lower(u.email) = $1) )
   LIMIT 1`;

/**
 * The two sources of access that are OURS, that is, the ones that do not depend
 * on staying in anybody's studio: the breakglass and the beta list.
 *
 * **It is not a copy of anything**: `isInvited` calls it, so this condition is
 * still written exactly once. It was extracted with issue #185 because the
 * «salirme de este estudio» screen needs to answer precisely this before anyone
 * clicks — if access came from the invitation of the studio being left, leaving
 * closes the beta door on them, and that has to be said BEFOREHAND rather than
 * discovered at `/acceso-limitado`.
 *
 * With the beta off it answers `true` without touching the database, same as
 * the gate. It throws if the table cannot be read: the caller decides, and
 * `isInvited` translates that into its usual fail-closed.
 */
export async function invitedByUs(email: string | null | undefined): Promise<boolean> {
  if (STUDIO_ALLOWED_EMAILS.size === 0) return true;
  const normalised = (email ?? '').trim().toLowerCase();
  if (!normalised) return false;
  if (STUDIO_ALLOWED_EMAILS.has(normalised)) return true;
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(
    'SELECT 1 FROM studio_invite WHERE email = $1 AND revoked_at IS NULL',
    [normalised],
  );
  return rows.length > 0;
}

/**
 * The closed-beta gate: may this address reach the studio?
 *
 * Three sources, and they are not interchangeable.
 *
 *  - `STUDIO_ALLOWED_EMAILS`, in configuration, is the BREAKGLASS. It holds one
 *    address and exists so that emptying the table — by a bad migration, a
 *    mistaken bulk delete — cannot lock you out of the very panel that manages
 *    the table.
 *  - `studio_invite`, in the database, is the working list. The back office is
 *    its only writer; this side only ever reads.
 *  - `invitation`, Better Auth's table, is a CUSTOMER's decision about its own
 *    team (issue #60). See `INVITED_BY_A_STUDIO_SQL` above.
 *
 * **The config list is also the on/off switch, and the table is not.** The beta
 * is on while that variable has anything in it; with it empty nothing here
 * touches the database at all and signup is open, which is the product's
 * documented default. Deriving "on" from the table having rows would mean the
 * first invitation silently locked out everyone else — a surprise outage caused
 * by an action that reads like the opposite.
 */
export async function isInvited(email: string | null | undefined): Promise<boolean> {
  // Beta off: no gate, and no query.
  if (STUDIO_ALLOWED_EMAILS.size === 0) return true;

  const normalised = (email ?? '').trim().toLowerCase();
  if (!normalised) return false;

  const { pool } = await import('@/lib/auth');
  try {
    if (await invitedByUs(normalised)) return true;
    const invitada = await pool.query(INVITED_BY_A_STUDIO_SQL, [normalised]);
    return invitada.rows.length > 0;
  } catch (err) {
    // Falls back to the breakglass rather than opening the door. The likeliest
    // cause is the table not existing yet — the web deployed ahead of its
    // migration — and answering "everyone is invited" to that would silently
    // turn the gate off at exactly the moment nobody is watching. This way the
    // one address in configuration can still sign in and fix it.
    console.error('studio_invite unreadable, falling back to the configured list', err);
    return false;
  }
}

/**
 * Whether the gate is on at all. Used by the copy so a page never claims we are
 * in closed beta when we are not.
 */
export const BETA_ON = STUDIO_ALLOWED_EMAILS.size > 0;
