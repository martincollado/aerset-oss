// SPDX-License-Identifier: AGPL-3.0-or-later
import { APIError } from 'better-auth/api';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Removing somebody from YOUR studio (issue #184). The other half of #60.
 *
 * ## Why this lives here and not in the Python API
 *
 * For the same reason as the invitation (`invitaciones.ts`), the member cap
 * (`membership.ts`) and the slug (`slug.ts`): **the `member` table is written
 * by Better Auth and by Better Auth only**. The FastAPI API READS it
 * —`/v1/tenant/members` paints the list, `_resolve_from_db` takes each
 * request's role from it— and never writes it. A `DELETE` there would be a
 * second writer of the table the plan's cap polices from the plugin's hooks,
 * and that cap would stop being in the path: a seat could be emptied on one
 * side and filled on the other without `beforeCreateInvitation` noticing.
 *
 * So this wraps `auth.api.removeMember` and carries no business rule of its
 * own. The ones there are live where they really rule, which is the hooks of
 * `lib/auth.ts` — just like the plan's cap.
 *
 * ## What was decided, which is more than what gets programmed
 *
 * ### 1. Removing somebody DELETES NOTHING of what they did
 *
 * Their shoots, their flights, their documents and their permits **are the
 * tenant's**, not theirs: all those tables hang off `tenant_id` and none has a
 * foreign key towards `member` or towards `user`. Removing the `member` row
 * touches not one of them. That is not a lucky side effect, it is the decision:
 * a studio that loses its flight log the day a pilot leaves is not a compliance
 * product, and the person leaving cannot carry off the work their studio
 * answered for in front of a customer either.
 *
 * **And the history still says who it was.** A flight record signed by
 * somebody cannot be unsigned: a flight's pilot is a row of `crew_members` —a
 * card of the studio's, which is not touched— and the traces that do carry an
 * account (`documents.uploaded_by`, `feedback_user_id`, `studio_invite.by`)
 * stay as they were. Anonymising them would be rewriting the past so it squares
 * with the present, which is exactly what a history exists in order not to do.
 * The only thing lost is ACCESS, which is what was asked for.
 *
 * The real deletion exists and is another act, with another owner: the person
 * themselves asks for it (`DELETE /v1/account`) and not even then does it carry
 * off organizations where people remain.
 *
 * ### 1 bis. LEAVING is the same removal applied to ONESELF (issue #185)
 *
 * Until #185 a `member`'s only way out was deleting their whole account, which
 * for them is exactly that: to stop working in somebody else's studio you had
 * to give up your own identity on the platform. It is a dead end of the same
 * family as #114's brake with no screen to correct things with.
 *
 * **It does not go through `removeMember`, and that was measured before
 * choosing** (better-auth 1.6.25,
 * `dist/plugins/organization/routes/crud-members.mjs`): that route demands the
 * `member: ["delete"]` permission, which `memberAc` **does not have** — that
 * is, precisely the role that most needs to leave is the only one that cannot.
 * The route that does exist is `POST /organization/leave`, and it brings its
 * own trap: **it calls no `organizationHook` at all**, it goes straight to
 * `adapter.deleteMember`. So the two rules of removal are applied from
 * `hooks.before` / `hooks.after` of `lib/auth.ts`, which is the ONLY place both
 * our call and a bare `POST` against that route go through — the lesson of #101
 * with `/organization/update`, which was open and nobody was looking at it.
 *
 * ### 1 ter. A studio's ONLY member cannot leave
 *
 * It would leave a studio with nobody inside: with its plan, its live
 * subscription, its public portfolio being served and **with no door to get
 * back in through** — nobody is left to invite. A studio like that can only be
 * fixed out of band, which is exactly what this product refuses to need. It is
 * said on the screen along with the way out that does exist: deleting the
 * account, which is the act that DOES carry off the organization when nobody
 * else remains (`app_delete_account`, migration 0039).
 *
 * The brake goes BEFORE the last administrator's even though the second would
 * fire too —whoever is alone is necessarily the holder—, because its message
 * would be false: «da antes ese papel a otra persona» cannot be complied with
 * when there is no other person.
 *
 * ### 2. The last one who can administer cannot be removed
 *
 * A studio with nobody administering cannot charge (`/billing/checkout` and
 * `/billing/portal` are `RequireAdmin`), cannot invite, cannot change its
 * public page and cannot remove anybody — that is, it cannot even repair
 * itself. Better Auth already protects the `owner`, but only the `owner` and
 * only by its name: without this, a studio with two `admin` and no `owner`
 * (reachable the day ownership transfer exists) would be left with no door. See
 * `CAN_ADMINISTER`.
 *
 * ### 3. Whoever leaves is left WITH NO ORGANIZATION, and that state existed
 *
 * It is exactly the state of somebody with a pending invitation who has not
 * accepted it yet (issue #60), and the middleware already sends them to
 * `/invitacion`, where there is a button that opens a studio of their own. No
 * new path is invented: that one is reused, and it is already exercised.
 *
 * For that diversion to fire the SESSION HAS TO BE MOVED, and that is why
 * `moveSessionsOutOf` exists: the `session` row stores `activeOrganizationId`,
 * and `removeMember` only clears it when the remover and the removed are the
 * same person. Without this, the session of whoever has just left keeps
 * pointing at the studio they are no longer a member of, `session.orgId` still
 * has a value, the middleware diverts nothing and **every studio screen answers
 * the 409 «The account has no organization yet»** — the dead end
 * `ensureOrganizationOf` exists to avoid, reintroduced through the back door.
 *
 * ### 4. And they lose access to the closed beta, which is right
 *
 * `invites.ts`'s door is anchored to «una invitación viva **o** seguir siendo
 * miembro del estudio que invitó». When the `member` row disappears, an already
 * accepted invitation stops opening anything, so whoever came in through a
 * customer's invitation can no longer get in. It is the same SQL that decides
 * whether somebody can sign up, so it is not touched here and it is checked
 * there:
 * `apps/api/tests/test_team_invitations.py::test_removing_them_from_the_studio_closes_it_again`.
 */

/**
 * The roles that count as «puede administrar este estudio».
 *
 * It is the same ladder as `ROLE_RANK` in `apps/api/src/aerset_api/auth.py`
 * (`owner` > `admin` > `member`) seen from `RequireAdmin`'s rung, which is the
 * door of money and of identity. It is written here because what has to be
 * prevented is that rung being left EMPTY, and that count can only be done
 * where the row is deleted.
 */
export const CAN_ADMINISTER = ['owner', 'admin'] as const;

/**
 * Is anybody left who can administer if this `member` goes?
 *
 * It is counted with the owner role (Better Auth's pool) and over `member`,
 * which carries no RLS — the frontier is the `WHERE`, as in everything that
 * touches the plugin's tables. It excludes by the **row's id** and not by the
 * user: one same account can be in two organizations, and what is being removed
 * is one specific membership.
 *
 * `role` is compared with `= ANY`, not with `IN` over an interpolated list: the
 * role travels as a parameter and the list above is the only thing deciding.
 */
export async function someoneCanStillAdminister(orgId: string, memberId: string): Promise<boolean> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(
    `SELECT count(*)::int AS remaining
       FROM "member"
      WHERE "organizationId" = $1 AND id <> $2 AND role = ANY($3::text[])`,
    [orgId, memberId, [...CAN_ADMINISTER]],
  );
  return Number(rows[0]?.remaining ?? 0) > 0;
}

/**
 * The last administrator's rule, in the place where it really rules.
 *
 * `beforeRemoveMember` (`lib/auth.ts`) calls it and not the screen, for the
 * same reason the member cap is not checked by `/studio/ajustes`: the plugin's
 * `POST /api/auth/organization/remove-member` route exists and is open to
 * anybody with a session and role permission, so a check living only in the
 * form is in nobody's path.
 *
 * **It refuses rather than letting through when the count cannot be made.** It
 * is the same choice as `noRoom` in `membership.ts`: on a read failure there
 * are two ways out and only one is reversible — not removing somebody is fixed
 * by retrying; leaving a studio with no administration cannot be fixed by
 * anybody from inside.
 *
 * **`locale` is the reader's when the caller knows it and the default when it
 * does not**, and the hook of removing somebody does not: `beforeRemoveMember` is
 * handed the person BEING removed, not the administrator doing it. That is why the
 * error carries its code (and `reasonFor` says it again in the screen's language):
 * the message here is for whoever reads the raw response.
 */
export async function requireRemainingAdministration(
  orgId: string,
  memberId: string,
  role: string,
  locale: Locale = DEFAULT_LOCALE,
  during: 'removing' | 'leaving' = 'removing',
): Promise<void> {
  const t = copyFor(locale, 'studioRefusals').team;
  // A bare `member` is never the last administrator, so no query is spent on
  // the product's most frequent removal.
  if (!(CAN_ADMINISTER as readonly string[]).includes(role)) return;

  let remaining: boolean;
  try {
    remaining = await someoneCanStillAdminister(orgId, memberId);
  } catch (err) {
    console.error('could_not_count_who_administers_the_studio', err);
    throw new APIError('SERVICE_UNAVAILABLE', {
      message:
        during === 'leaving'
          ? t.administrationUnavailableLeaving
          : t.administrationUnavailableRemoving,
      code: 'ADMINISTRACION_NO_DISPONIBLE',
      facts: { during },
    });
  }
  if (remaining) return;

  throw new APIError('BAD_REQUEST', {
    message: t.lastAdministration,
    code: 'ULTIMA_ADMINISTRACION',
  });
}

/**
 * «La organización más antigua de esta cuenta», written ONCE.
 *
 * It is used by `firstOrganizationOf` —the session landing's BACKSTOP since
 * #185: the last chosen organization rules and this answers when there is
 * none— and by the `UPDATE` just below. With two copies, whoever leaves a
 * studio could end up looking at an organization different from the one their
 * next sign-in will take them to, and that gives no error at all: it looks like
 * a studio that «cambia solo» on coming back in.
 *
 * **And it is also the order in which the selector paints the list**
 * (`ORGANIZATIONS_SQL`), so that the top one is always where you land with no
 * preference: with two criteria, the selector would tell one story and coming
 * back in another.
 *
 * The parameter is the account's id.
 */
export const OLDEST_ORGANIZATION_SQL = `SELECT m."organizationId" FROM "member" m
     WHERE m."userId" = $1 ORDER BY m."createdAt" LIMIT 1`;

/**
 * The sessions of whoever has just left stop pointing at that studio.
 *
 * `afterRemoveMember` calls it and, since #185, so does the `after` hook of
 * `/organization/leave` — that is, AFTER the `member` row no longer exists,
 * which is what makes the destination right: they are moved to the oldest
 * organization that account has left —the same backstop `firstOrganizationOf`
 * picks on signing in, so the answer does not depend on how you got there— and
 * to `NULL` when none is left.
 *
 * On leaving by one's own decision this also CORRECTS the plugin, which leaves
 * the session at `NULL` without looking at whether any other studio remains:
 * whoever leaves one of their two would end up at `/invitacion` while having
 * somewhere to work.
 *
 * `NULL` is not a broken state: it is the one the middleware turns into
 * `/invitacion`, with its button to open a studio of their own. See point 3 of
 * the header.
 *
 * **It does not throw.** The `member` row has already been deleted when this
 * runs, so access is already closed —`_resolve_from_db` (which demands the row)
 * and the beta's door close it—; what is lost if this fails is the convenience
 * of the diversion, not the security. Failing the whole removal over that would
 * leave inside whoever was meant to be removed, which is exactly what cannot
 * happen.
 */
export async function moveSessionsOutOf(userId: string, orgId: string): Promise<void> {
  try {
    const { pool } = await import('@/lib/auth');
    // One single statement: the subquery picks the destination with the same
    // criterion and at the same instant it is written, so there is no window
    // between «cuál le queda» and «apúntale ahí».
    await pool.query(
      `UPDATE "session"
          SET "activeOrganizationId" = (${OLDEST_ORGANIZATION_SQL}),
              "updatedAt" = now()
        WHERE "userId" = $1 AND "activeOrganizationId" = $2`,
      [userId, orgId],
    );
  } catch (err) {
    // In plain sight and breaking nothing: whoever reads it knows there are live
    // sessions pointing at a studio no longer theirs, and the symptom is a 409.
    console.error('could_not_move_the_sessions_of_whoever_leaves_the_studio', err);
  }
}

/**
 * What is needed to decide whether somebody can leave: their row and how many
 * people are left. One single query, because both questions are answered over
 * the same table and at the same instant.
 *
 * `null` when that account is not in that organization — not a failure of ours:
 * the plugin's route answers `MEMBER_NOT_FOUND` on its own and with its own
 * code, which is already translated.
 */
export const PERTENENCIA_Y_AFORO_SQL = `
  SELECT m.id, m.role,
         (SELECT count(*)::int FROM "member" WHERE "organizationId" = $1) AS total
    FROM "member" m
   WHERE m."organizationId" = $1 AND m."userId" = $2`;

async function pertenencia(
  orgId: string,
  userId: string,
): Promise<{ memberId: string; role: string; total: number } | null> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(PERTENENCIA_Y_AFORO_SQL, [orgId, userId]);
  if (rows.length === 0) return null;
  return {
    memberId: rows[0].id as string,
    role: (rows[0].role as string) ?? 'member',
    total: Number(rows[0].total ?? 0),
  };
}

/**
 * The two rules of leaving a studio, in the place everybody goes through
 * (issue #185).
 *
 * `hooks.before` of `lib/auth.ts` calls it on `POST /organization/leave`, and
 * not the screen, for the same reason `beforeRemoveMember` calls
 * `requireRemainingAdministration`: that plugin route is open to anybody with a
 * session and **fires no `organizationHook` at all**, so a check living only in
 * `/studio/ajustes` would be in nobody's path.
 *
 * **It refuses on a read failure**, just like its sister: not being able to
 * leave is fixed by retrying; leaving a studio orphaned or with no
 * administration is not.
 */
export async function requireYouCanLeave(
  orgId: string,
  userId: string,
  locale: Locale = DEFAULT_LOCALE,
): Promise<void> {
  const t = copyFor(locale, 'studioRefusals').team;
  let who: Awaited<ReturnType<typeof pertenencia>>;
  try {
    who = await pertenencia(orgId, userId);
  } catch (err) {
    console.error('could_not_check_who_is_left_in_the_studio', err);
    throw new APIError('SERVICE_UNAVAILABLE', {
      message: t.administrationUnavailableLeaving,
      code: 'ADMINISTRACION_NO_DISPONIBLE',
      facts: { during: 'leaving' },
    });
  }
  // The plugin's route answers `MEMBER_NOT_FOUND` with its own code.
  if (!who) return;

  // The orphaned studio first: whoever is alone is necessarily the holder, so
  // the brake below would fire too — with a message impossible to comply with.
  if (who.total <= 1) {
    throw new APIError('BAD_REQUEST', {
      message: t.lastMember,
      code: 'ULTIMO_MIEMBRO',
    });
  }

  await requireRemainingAdministration(orgId, who.memberId, who.role, locale, 'leaving');
}

/**
 * Leaving a studio. Throws `APIError` with the reason if it does not apply.
 *
 * `POST /organization/leave` and not `removeMember`, and the reason is measured
 * in the header: `memberAc` does not have `member: ["delete"]`, so a `member`
 * —the role that most needs this— cannot remove itself through that route.
 *
 * `organizationId` travels explicitly and is not left to the session's active
 * organization: the screen already knows which studio is being left, and
 * depending on the session's state in an irreversible action is how somebody
 * ends up leaving the wrong studio after switching studio in another tab.
 *
 * It returns the headers so they can be forwarded: the plugin leaves the
 * session with no active organization and refreshes the cookie doing so.
 */
export async function leaveStudio(headers: Headers, orgId: string): Promise<Headers> {
  const { auth } = await import('@/lib/auth');
  const { headers: salida } = await auth.api.leaveOrganization({
    body: { organizationId: orgId },
    headers,
    returnHeaders: true,
  });
  return salida;
}

/**
 * Removes somebody from the studio. Throws `APIError` with the reason if it
 * does not apply.
 *
 * `headers` are those of the request the screen is serving: Better Auth
 * resolves the session and the active organization with them, and checks the
 * remover's permission. **It is not passed an `organizationId`**, as in
 * `createInvitation`: accepting one from the body would be letting one studio's
 * screen write into another.
 *
 * It identifies by the `member` row's id and not by the email, which the route
 * also accepts: the id already travels in the list being looked at, nothing has
 * to be normalised, and the plugin additionally checks that row belongs to this
 * organization before deleting it.
 */
export async function removeStudioMember(headers: Headers, memberId: string): Promise<void> {
  const { auth } = await import('@/lib/auth');
  await auth.api.removeMember({ body: { memberIdOrEmail: memberId }, headers });
}
