// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Belonging to TWO studios (issue #185). The third half of #60 and #184.
 *
 * ## What was broken, and why it went unnoticed
 *
 * Since a customer can invite their team (#60) there are accounts with more
 * than one organization: their own, created at signup, and the one somebody
 * invited them to. On accepting the invitation the plugin moves the session to
 * the new studio — and **on signing in again** `firstOrganizationOf` returned
 * the OLDEST, which is always their own. That is, the studio changed by itself,
 * in silence, with no error and with no screen to fix it with.
 *
 * The two halves of the fix live here:
 *
 *  1. **It can be chosen** (`switchOrganization`), from the selector in the
 *     studio's header.
 *  2. **The choice is remembered** (`rememberActiveOrganization` /
 *     `lastActiveOrganizationOf`), because a selector whose choice is lost on
 *     signing out is a patch, not a screen.
 *
 * ## Why this lives here and not in the Python API
 *
 * For the same reason as the invitation (`invitaciones.ts`), the removal
 * (`miembros.ts`) and the slug (`slug.ts`): `user`, `session`, `member` and
 * `organization` are written by Better Auth and only by the Node process. And
 * here the argument is harder than in the other three, because what is at stake
 * is **which tenant a request acts as**: a second writer of
 * `session."activeOrganizationId"` or of the preference would be a second place
 * deciding the RLS context of the whole product.
 *
 * ## Where the preference lives, and why not in `session`
 *
 * In `user."lastActiveOrganizationId"` (migration 0082). The `session` row
 * already stores the active organization and is what the selector moves; what
 * it cannot do is REMEMBER it, because `signOut` deletes that row — the issue's
 * criterion is literally «la elección sobrevive al cierre de sesión». Reading
 * the previous session would have worked until the first «Salir».
 *
 * ## A preference is not a membership, and it is always checked
 *
 * `lastActiveOrganizationOf` crosses the column with `member` in the SAME
 * query. Between two sign-ins somebody may have been removed from the studio
 * (#184), and returning an organization they are no longer a member of would
 * leave the session pointing somewhere the API answers 409 on every screen —
 * the dead end `ensureOrganizationOf` exists to avoid. It fails towards `null`,
 * which is what hands over to the usual fallback.
 *
 * **And it is NOT cleared on leaving a studio, on purpose.** A memory pointing
 * where you can no longer get in does no harm —its only reader discards it— and
 * deleting it would have a real cost: whoever is invited to that same studio
 * again would land in the other one, which is not where they left off. One
 * rule, in the only place that reads.
 */

/** An organization of this account, exactly as the selector paints it. */
export interface Organization {
  id: string;
  name: string;
  slug: string;
  /** The role in THAT organization. You own one and are team in another. */
  role: string;
  /** `tenant` (a studio) or `partner` (an academy, a conference). */
  kind: 'tenant' | 'partner';
}

/**
 * This account's organizations, in the order they were joined.
 *
 * The order is `member."createdAt"`'s, that is, the same criterion by which
 * `OLDEST_ORGANIZATION_SQL` picks the fallback: so the first of the list is
 * always where you land when there is no preference, and the selector does not
 * tell a different story from the landing's. `m.id` breaks the tie because
 * `createdAt` is `now()`, the TRANSACTION's timestamp, and two rows written
 * together tie to the microsecond — the trap that already cost the assistant's
 * history.
 */
export const ORGANIZATIONS_SQL = `
  SELECT o.id, o.name, o.slug, o.kind, m.role
    FROM "member" m
    JOIN "organization" o ON o.id = m."organizationId"
   WHERE m."userId" = $1
   ORDER BY m."createdAt", m.id`;

export async function organizationsOf(userId: string): Promise<Organization[]> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(ORGANIZATIONS_SQL, [userId]);
  return rows.map((r) => ({
    id: r.id as string,
    name: (r.name as string) ?? r.slug,
    slug: r.slug as string,
    role: (r.role as string) ?? 'member',
    kind: r.kind === 'partner' ? 'partner' : 'tenant',
  }));
}

/**
 * Is this account still in that organization? Returns the role, or `null`.
 *
 * The organization switch and the leaving screen use it. It asks `member`,
 * which is the table whose absence has to be detected: one that only looked at
 * `organization` would answer yes to somebody no longer inside.
 */
export async function roleIn(userId: string, orgId: string): Promise<string | null> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(
    'SELECT role FROM "member" WHERE "userId" = $1 AND "organizationId" = $2',
    [userId, orgId],
  );
  return rows.length === 0 ? null : ((rows[0].role as string) ?? 'member');
}

/**
 * The last organization this account chose, **if it is still theirs**.
 *
 * Both questions in one query, entering through `member`. See the header: a
 * preference is not a membership.
 */
export const LAST_ACTIVE_ORGANIZATION_SQL = `
  SELECT m."organizationId"
    FROM "user" u
    JOIN "member" m
      ON m."userId" = u.id AND m."organizationId" = u."lastActiveOrganizationId"
   WHERE u.id = $1`;

export async function lastActiveOrganizationOf(userId: string): Promise<string | null> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(LAST_ACTIVE_ORGANIZATION_SQL, [userId]);
  return (rows[0]?.organizationId as string) ?? null;
}

/**
 * Writes down which studio is being worked in.
 *
 * **It does not throw.** What is lost if it fails is that the next sign-in
 * lands in the previous studio; what would break by throwing is the
 * organization switch, or accepting an invitation, which are what the person
 * asked for. It is the same side `moveSessionsOutOf` fails towards.
 *
 * It writes WITHOUT checking the membership on purpose: what checks it is the
 * read, and a check here would be the second copy of a rule that would have to
 * be made again anyway —the row can disappear between this write and the next
 * sign-in—.
 */
export async function rememberActiveOrganization(userId: string, orgId: string): Promise<void> {
  try {
    const { pool } = await import('@/lib/auth');
    await pool.query(
      'UPDATE "user" SET "lastActiveOrganizationId" = $2, "updatedAt" = now() WHERE id = $1',
      [userId, orgId],
    );
  } catch (err) {
    console.error('no se ha podido recordar el estudio activo', err);
  }
}

/**
 * Switching studio: it moves the session and writes the choice down.
 *
 * It returns the headers that have to be forwarded, for the same reason as
 * `acceptInvitation`: `setActiveOrganization` refreshes the session cookie and
 * that cookie only reaches the browser if it is copied into the response.
 *
 * **The membership is checked BEFOREHAND**, and it is not ceremony: the plugin's
 * `setActiveOrganization` accepts any `organizationId` reaching it in the body.
 * The bounded damage would be a session pointing at somebody else's studio —the
 * API answers 409 because `_resolve_from_db` demands the `member` row, so
 * nothing of anybody's is seen—, but the treatment would be a broken screen
 * with no explanation. It answers `false` and the screen says so.
 */
export async function switchOrganization(
  headers: Headers,
  userId: string,
  orgId: string,
): Promise<Headers | null> {
  if (!(await roleIn(userId, orgId))) return null;
  const { auth } = await import('@/lib/auth');
  const { headers: salida } = await auth.api.setActiveOrganization({
    body: { organizationId: orgId },
    headers,
    returnHeaders: true,
  });
  await rememberActiveOrganization(userId, orgId);
  return salida;
}
