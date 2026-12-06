// SPDX-License-Identifier: AGPL-3.0-or-later
import { AUTH_DATABASE_URL, BETTER_AUTH_SECRET, BETTER_AUTH_URL } from 'astro:env/server';
import { betterAuth } from 'better-auth';
import { APIError, createAuthMiddleware, getSessionFromCtx, isAPIError } from 'better-auth/api';
import { oneTap, organization } from 'better-auth/plugins';
import { Pool } from 'pg';
import { accountLocale, rememberLocale } from '@/lib/account-language';
import { STUDIO_ALLOWED_EMAILS } from '@/lib/config';
import { DEFAULT_LOCALE, type Locale, suggestedLocale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { isInvited } from '@/lib/invites';
import { checkRoomForOneMore, checkRoomToJoin } from '@/lib/membership';
import {
  moveSessionsOutOf,
  OLDEST_ORGANIZATION_SQL,
  requireRemainingAdministration,
  requireYouCanLeave,
} from '@/lib/miembros';
import { lastActiveOrganizationOf, rememberActiveOrganization } from '@/lib/organizaciones';
import { credentialsFor, isConfigured } from '@/lib/providers';
import { check, isReserved, MAX_SLUG } from '@/lib/reserved-slugs';

/**
 * Better Auth over the same PostgreSQL database the API uses. The schema is
 * owned by Alembic (migration 0001); Better Auth only reads and writes.
 *
 * Tenancy: a tenant IS an organization. Every new account gets its own
 * organization immediately, so there is never a signed-in user without a
 * tenant, and the session always carries which organization it acts as.
 */

/**
 * Exported so `invites.ts` can read `studio_invite` without opening a second
 * pool: this one is already the owner connection Better Auth needs for `user`,
 * `session` and `organization`.
 */
export const pool = new Pool({ connectionString: AUTH_DATABASE_URL });

/** The neutral name `slugify` already fell back to with an empty name. */
const SLUG_DE_RESERVA = 'estudio';

function slugify(value: string): string {
  return (
    value
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, MAX_SLUG) || SLUG_DE_RESERVA
  );
}

/**
 * Whether that name can be taken by somebody RIGHT NOW.
 *
 * Two halves and both are needed: `organization` holds the live slugs, and
 * `tenant_slug_release` (migration 0071) the ones somebody released on changing
 * address and that **stay reserved for ever**, so whoever registers today does
 * not inherit somebody else's published links. It is asked through the
 * `SECURITY DEFINER` function and not with a `SELECT`: that table carries
 * `FORCE`, which binds this pool's owner role too, so the direct query would
 * return zero rows and no error.
 *
 * **The race is written down and left open on purpose**: between this question
 * and the organization's `INSERT`, another studio could release exactly this
 * name. Closing it would force undoing a half-finished signup on the critical
 * path of registration, and the window is microseconds wide and nobody can
 * provoke it — whoever registers does not choose the name, it comes out of
 * their account's. On the rename path, where it IS typed, the race IS closed,
 * inside `app_rename_tenant_slug`.
 */
async function slugDisponible(candidate: string): Promise<boolean> {
  const { rows } = await pool.query(
    `SELECT EXISTS (SELECT 1 FROM "organization" WHERE slug = $1)
         OR app_tenant_by_released_slug($1) IS NOT NULL AS tomado`,
    [candidate],
  );
  return !rows[0]?.tomado;
}

async function uniqueSlug(base: string): Promise<string> {
  // **A reserved root is not fixed by numbering it.** What is left over is
  // usually a word —`aesa-oficial`, `soporte-drones`—, so the fifty variants
  // are just as reserved, and the previous version of this exhausted the loop
  // and returned `${root}-${timestamp}` WITHOUT checking it: it handed over the
  // reserved name through the one exit that did not look. With a neutral root,
  // the loop only has to resolve collisions.
  const stem = slugify(base);
  const root = isReserved(stem) ? SLUG_DE_RESERVA : stem;
  for (let i = 0; i < 50; i++) {
    const suffix = `-${i + 1}`;
    const candidate =
      i === 0 ? root : root.slice(0, MAX_SLUG - suffix.length).replace(/-+$/, '') + suffix;
    if (isReserved(candidate)) continue;
    if (await slugDisponible(candidate)) return candidate;
  }
  const last = `${SLUG_DE_RESERVA}-${Date.now().toString(36)}`;
  return isReserved(last) ? `${SLUG_DE_RESERVA}-${crypto.randomUUID().slice(0, 8)}` : last;
}

/**
 * The same frontier as signup, for Better Auth's plugin routes.
 *
 * An absent slug is not an error: `/organization/create` derives it from the
 * name when it does not travel, and whatever derives it goes through `check()`
 * all the same. What cannot happen is a hand-written one getting in unlooked at.
 */
async function exigirSlugDisponible(slug: unknown, locale: Locale = DEFAULT_LOCALE): Promise<void> {
  if (typeof slug !== 'string' || slug.length === 0) return;
  const t = copyFor(locale, 'studioRefusals').address;
  const verdict = check(slug, locale);
  if (!verdict.ok) {
    throw new APIError('BAD_REQUEST', {
      message: verdict.message ?? t.notAvailable,
      code: 'SLUG_RESERVADO',
    });
  }
  if (!(await slugDisponible(slug.trim().toLowerCase()))) {
    throw new APIError('BAD_REQUEST', {
      message: t.notAvailable,
      code: 'SLUG_OCUPADO',
    });
  }
}

/**
 * Exported since issue #60 for `/invitacion`, which is where the one
 * organization-less state this code can produce gets repaired: an account born
 * of an invitation that was then left without one (revoked, expired, rejected
 * from another tab). Without that way out, that spell is a loop between
 * `/studio` and the invitations screen until the person signs in again.
 */
export async function createPersonalOrganization(userId: string, name: string): Promise<string> {
  const orgId = crypto.randomUUID();
  const slug = await uniqueSlug(name);
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    await client.query('INSERT INTO "organization" (id, name, slug) VALUES ($1, $2, $3)', [
      orgId,
      name,
      slug,
    ]);
    await client.query(
      'INSERT INTO "member" (id, "organizationId", "userId", role) VALUES ($1, $2, $3, $4)',
      [crypto.randomUUID(), orgId, userId, 'owner'],
    );
    // `tenant_settings` carries FORCE ROW LEVEL SECURITY with the policy
    // `tenant_id = app_current_tenant()`, and `app_current_tenant()` reads
    // `current_setting('app.tenant_id', true)`. Without setting it, that
    // function returns NULL, the policy is not met and the INSERT is rejected
    // with «new row violates row-level security policy for table
    // "tenant_settings"», which Better Auth translates into
    // `unable_to_create_user`: nobody can register.
    //
    // It does not fire locally because there the owner role is the superuser
    // the Postgres image creates, and a superuser ignores RLS even under FORCE.
    // In production CNPG creates it NOSUPERUSER, so the policy DOES apply. It is
    // the same trap that forced app_apply_subscription() to set the context for
    // its own UPDATE (migration 0021).
    //
    // set_config's third argument `true` makes the setting LOCAL to the
    // transaction: it is reverted on COMMIT or on ROLLBACK. It matters because
    // `pool` hands out connections, and an `app.tenant_id` surviving the release
    // would leave the next request reading as another tenant.
    await client.query("SELECT set_config('app.tenant_id', $1, true)", [orgId]);
    await client.query(
      'INSERT INTO tenant_settings (tenant_id, plan) VALUES ($1, $2) ON CONFLICT DO NOTHING',
      [orgId, 'FREE'],
    );
    await client.query('COMMIT');
  } catch (err) {
    await client.query('ROLLBACK');
    throw err;
  } finally {
    client.release();
  }
  return orgId;
}

/**
 * The oldest organization of this account, or `null`.
 *
 * The SQL lives in `miembros.ts` because it is shared with the `UPDATE` that
 * moves the sessions of whoever leaves a studio (issue #184): the two answers
 * have to be the same or the studio «cambia solo» on coming back in.
 *
 * **Since #185 it is NO longer the first thing asked on signing in**, it is the
 * backstop: the last organization that account chose rules, and this answers
 * when it has chosen none or when the one it chose is no longer theirs. See
 * `organizationOnSignIn`. What it still decides entirely is where whoever has
 * NEVER chosen lands, which is nearly everybody.
 */
export async function firstOrganizationOf(userId: string): Promise<string | null> {
  const { rows } = await pool.query(OLDEST_ORGANIZATION_SQL, [userId]);
  return rows[0]?.organizationId ?? null;
}

/**
 * Does this account get a studio of its own, or does it come to work in
 * somebody else's?
 *
 * **The only exception to the invariant below, and it is bounded to a state
 * that cures itself** (issue #60). Whoever arrives through a team invitation
 * does not need a studio of their own: they come to the one that invited them.
 * Creating it anyway would have a price only visible on the second day — the
 * own studio is created BEFORE accepting, so it would be the oldest, and the
 * landing's backstop returns the oldest: on coming back in they would land in
 * their empty studio instead of the one they were invited to, with nothing on
 * screen to explain it.
 *
 * **#185 fixed the second half of that sentence and does NOT undo this
 * decision**: there is a selector now, and accepting an invitation writes the
 * choice down (`afterAcceptInvitation`), so the landing would already be right.
 * What this still avoids is the spare empty studio — an organization in the
 * name of somebody who never asked for it, counting in their selector and in
 * the reports.
 *
 * With this, whoever comes in through an invitation has ONE organization and
 * always the same one. And if they never accept it, the invitation expires
 * (48 h) or they reject it, and on the next sign-in this function already
 * answers `false` and the account gets its studio like any other. **The
 * organization-less state is not a state nobody gets out of: it is exactly the
 * spell in which there is an invitation waiting**, and the middleware leads to
 * that screen.
 */
async function getsOwnStudio(email: string | null | undefined): Promise<boolean> {
  const { hasPendingInvitation } = await import('@/lib/invitaciones');
  return !(await hasPendingInvitation(email));
}

/**
 * The account's personal organization, creating it if it has none.
 *
 * `databaseHooks.user.create.after` creates it on registering, but it runs ONCE
 * and can fail — and when it fails it leaves an account with no organization
 * the user cannot get out of by themselves: they sign in fine, and the studio
 * answers `409 The account has no organization yet`. On every screen. For ever.
 *
 * It really happened: while the INSERT into `tenant_settings` clashed with RLS,
 * the user got created and the organization did not. Repairing those rows by
 * hand would have fixed the symptom and left the trap set.
 *
 * So the invariant «cada cuenta tiene su organización» is checked where it is
 * NEEDED —on signing in— and not only where it is established for the first
 * time. A hook that runs once cannot be the only guardian of something the
 * product does not work without.
 *
 * The ONLY exception is a team invitation waiting: see `getsOwnStudio`. It
 * returns `null` and the session is born with no active organization, which is
 * what the middleware turns into «tienes una invitación».
 */
async function ensureOrganizationOf(userId: string): Promise<string | null> {
  const existing = await firstOrganizationOf(userId);
  if (existing) return existing;

  const { rows } = await pool.query('SELECT name, email FROM "user" WHERE id = $1', [userId]);
  const user = rows[0];
  if (!user) return null;
  if (!(await getsOwnStudio(user.email))) return null;

  try {
    return await createPersonalOrganization(userId, user.name || user.email.split('@')[0]);
  } catch (err) {
    // Two simultaneous sign-ins can attempt it at once. The one that loses
    // rereads instead of propagating: being left with no organization through a
    // race is the same hole this comes to plug.
    const raced = await firstOrganizationOf(userId);
    if (raced) return raced;
    throw err;
  }
}

/**
 * Where a session lands when it opens (issue #185).
 *
 * **The last one chosen first**, and only if there is none —or if the previous
 * one is no longer theirs— the usual backstop. That order is the whole issue:
 * `ensureOrganizationOf` returns the OLDEST, which for whoever was invited to a
 * second studio is always their own, so until today the studio changed by
 * itself on coming back in, in silence and with no selector to fix it with.
 *
 * The backstop is untouched and is still the one that creates the personal
 * organization when it is missing: whoever has never chosen anything —that is,
 * everybody with only one studio— lands exactly where they landed before.
 *
 * **Reading the preference cannot take down a sign-in.** If it fails, the
 * backstop carries on: erring towards «tu estudio de siempre» is annoying; not
 * being able to get in is not.
 */
async function organizationOnSignIn(userId: string): Promise<string | null> {
  try {
    const recordada = await lastActiveOrganizationOf(userId);
    if (recordada) return recordada;
  } catch (err) {
    console.error('no se ha podido leer el último estudio activo; se usa el respaldo', err);
  }
  return ensureOrganizationOf(userId);
}

/**
 * The route by which somebody leaves a studio of their own accord.
 *
 * It is written here because the two hooks below compare against it and because
 * it is a PLUGIN route: no screen calls it except `leaveStudio`, and even so it
 * is open to anybody with a session.
 */
const LEAVE_ORGANIZATION = '/organization/leave';

export const auth = betterAuth({
  database: pool,
  secret: BETTER_AUTH_SECRET,
  baseURL: BETTER_AUTH_URL,
  emailAndPassword: { enabled: false },
  // ── THE SAME EMAIL IS THE SAME ACCOUNT (issue #228) ───────────────────────
  //
  // It is switched on BEFORE adding Apple and Meta, and that order is the
  // owner's decision, not a deployment preference: **this is linking AT THE
  // LOGIN, not a retroactive merge**. Measured on better-auth 1.6.25
  // (`dist/oauth2/link-account.mjs::handleOAuthUserInfo`): the link is decided
  // inside the provider's callback, over the account `findOAuthUser` finds BY
  // EMAIL at that instant. Nothing walks back over what already exists, so two
  // accounts born before this go on being two.
  //
  // ## What really decides, line by line (1.6.25, measured)
  //
  //     if (!isTrustedProvider && !userInfo.emailVerified
  //         || requireLocalEmailVerified && !dbUser.user.emailVerified
  //         || accountLinking?.enabled === false
  //         || accountLinking?.disableImplicitLinking === true) {
  //       return { error: "account not linked", data: null };
  //     }
  //
  // Three things that are not in the documentation and have to be known:
  //
  //  - **When it does NOT link, NO new account is born: the sign-in FAILS.**
  //    `dbUser` was already found by email, so the signup branch
  //    (`createOAuthUser`) never runs. What comes out is an
  //    `account not linked` that the callback turns into a redirect to
  //    `onAPIError.errorURL` — with the beta on, `/acceso-limitado`.
  //  - **`requireLocalEmailVerified` exists and is `true` by default**, and it
  //    is not on the documentation page: if the LOCAL account has
  //    `emailVerified = false`, it does not link even if the provider is
  //    trusted. Measured against the local database on 2026-08-20: of 6
  //    accounts, **2 with `emailVerified = false`** (the two seeded by a test
  //    bench; the ones coming from Google bring `true`, which is what Google
  //    returns). It is left at its default value: lowering it would be linking
  //    against an email nobody verified on OUR side, which is the same hole
  //    from the other end.
  //  - **`disableImplicitLinking` is NOT set.** It exists in 1.6.25 and at
  //    `true` it would turn exactly this case into the `account_not_linked`
  //    above, that is, precisely the opposite of what the issue asks for.
  account: {
    accountLinking: {
      // It is the default value and it is written anyway: a capability that
      // decides whether two identities are the same person cannot depend on a
      // default a minor version can change.
      enabled: true,
      // **Only providers that VERIFY the email.** Linking by an unverified
      // email is the classic account takeover: I sign up with provider X using
      // your address, I get in, and I land in your studio.
      //
      // Google and Apple do. Checked in the provider's code, not assumed:
      // Apple derives `emailVerified` from the id_token's `email_verified`
      // claim (`@better-auth/core/dist/social-providers/apple.mjs`), and Google
      // brings it in its userinfo.
      //
      // **META IS LEFT OUT, and the evidence is from the provider's own code**
      // (`.../social-providers/facebook.mjs`, 1.6.25): on the OAuth path it
      // returns `emailVerified: profile.email_verified ?? false` over a profile
      // requested with `fields=id,name,email,picture` — `email_verified` is NOT
      // among those fields —, and on the id_token path (Limited Login) it
      // returns `emailVerified: false` written by hand. That is: **Meta ALWAYS
      // answers «no verificado»**, so putting it here would not be trusting a
      // weak verification, it would be declaring trusted somebody who asserts
      // nothing.
      //
      // The consequence has to be read whole and is pinned by a test: with Meta
      // out, whoever has an account with `pilot@example.com` through Google and
      // signs in with Meta using THAT SAME email **does not create a second
      // account: they do not get in**. They land on `/acceso-limitado`, which is
      // where they are told to come back through the provider they signed up
      // with.
      trustedProviders: ['google', 'apple'],
      // That the provider's email has to be the SAME one. It is the default
      // value and it is written because its absence reads as if it did not
      // matter.
      //
      // Careful where it bites, measured: it governs the EXPLICIT link
      // (`/link-social`, `dist/api/routes/callback.mjs` and
      // `dist/api/routes/account.mjs`), not the implicit one above — the
      // implicit one matches by email by construction, because the account is
      // looked up by email. At `true` it would allow tying an identity from
      // another provider with ANOTHER address to this account, which is exactly
      // what Apple's relay invites you to want and exactly what cannot be
      // granted.
      allowDifferentEmails: false,
    },
  },
  // ── WHAT YOU SIGN IN WITH ─────────────────────────────────────────────────
  //
  // What is CONFIGURED is registered and nothing else, and the list is decided
  // by `lib/providers.ts`, which is also what decides which buttons get
  // painted. Registering a provider with no credentials does not fail at
  // startup: it fails when somebody clicks, with a
  // `CLIENT_ID_AND_SECRET_REQUIRED` that ends up on the screen telling that
  // person their account may not be invited.
  socialProviders: {
    ...(isConfigured('google') ? { google: credentialsFor('google') } : {}),
    // ── THE SCOPE IS NOT WRITTEN, AND THAT IS THE RIGHT THING ────────────
    //
    // The REAL email is asked of Apple (the owner's decision 1) and of Meta,
    // and even so there is no `scope` here. **Measured on 1.6.25 and not
    // assumed**, because the documentation is not enough to answer it:
    //
    //   - `@better-auth/core/dist/social-providers/apple.mjs` composes
    //     `const _scope = options.disableDefaultScope ? [] : ["email", "name"]`
    //     and AFTERWARDS APPENDS `options.scope`. `facebook.mjs` does the same
    //     with `["email", "public_profile"]`.
    //   - That is, writing `scope: ['email', 'name']` chooses nothing: it sends
    //     `email name email name`. The only thing that really chooses is
    //     `disableDefaultScope`, which is precisely what we do NOT want.
    //
    // And along the way a correction to the documentation that cost a build:
    // Meta's page says `scopes` (plural) and this version's type only has
    // `scope`. `astro check` catches it, and the symptom is worse than it looks
    // — a type error INSIDE `betterAuth()`'s options degrades the type of the
    // whole of `auth` and turns red the eleven `auth.api.*` of the tree, which
    // have nothing to do with it.
    //
    // What does have to be known about Meta: **even with the permission granted
    // it may return no email** (phone-only accounts, revoked consent, addresses
    // Meta marked invalid). Then the callback answers `email_not_found` and
    // nothing is written, which is the correct failure.
    ...(isConfigured('apple') ? { apple: credentialsFor('apple') } : {}),
    // `facebook` and not `meta`: it is the `providerId` written into
    // `account."providerId"` and the one that composes the return URL. See
    // `lib/providers.ts`.
    ...(isConfigured('facebook') ? { facebook: credentialsFor('facebook') } : {}),
  },
  plugins: [
    organization({
      // THE PLAN'S MEMBER CAP (issue #142). Why it is three hooks and not the
      // plugin's `membershipLimit` is in `lib/membership.ts`, with the
      // measurement that decided it. In one line: `membershipLimit` does not
      // look on inviting and its message is «Organization membership limit
      // reached», which is exactly the way of telling a plan limit that makes a
      // product look broken.
      //
      // It is left at its default value and WRITTEN OUT, so it is visible that
      // it is not an oversight: 100 is well above the highest plan (15), so it
      // never gets ahead of the messages below, and it stays a hard ceiling in
      // case a path we do not know about ever turns up.
      membershipLimit: 100,
      // ONE STUDIO PER ACCOUNT, through the plugin's door (issue #543). Measured on
      // better-auth 1.7.27 (`routes/crud-org.mjs`): `allowUserToCreateOrganization` is
      // `undefined` here and the plugin reads that as TRUE, and `organizationLimit` is
      // unset, so `POST /api/auth/organization/create` let any session mint organizations
      // without end — and every organization is a studio with its own FREE quota of
      // assistant turns, storyboards and Places sessions, i.e. N accounts' worth of platform
      // money for one login.
      //
      // Nothing of ours uses that route: signup and the «crear mi estudio» button write the
      // organization with `createPersonalOrganization` (SQL, one transaction with
      // `tenant_settings`), which this option does not touch. So the door is closed outright,
      // and `organizationLimit: 1` is the belt: the plugin skips the first check for a
      // server-side call that names a `userId` but applies the second to it too.
      allowUserToCreateOrganization: false,
      organizationLimit: 1,
      // THE DECISION ABOUT WHOEVER IS ALREADY OVER IT, which is the part that
      // is not code: **downgrading throws nobody out**. A studio going from PRO
      // (5) to BASIC (2) with four people inside keeps them —they go on signing
      // in, go on working, nobody loses access— and the only thing it loses is
      // being able to add more; the count squares itself as soon as somebody
      // leaves. It was decided that way for two reasons:
      //
      //  - The alternative is that a plan change, or a bounced payment, leaves
      //    somebody outside the place where their work is. A compliance product
      //    that closes the door on a pilot the day a card fails pushes towards
      //    precisely the opposite of what it sells.
      //  - Expelling a member is an action with an owner. The studio's holder
      //    takes it, knowing whom; it is not taken by a numeric comparison in
      //    the middle of a webhook, which would choose by signup order.
      //
      // And that is why the message says it in those words —«al bajar de plan no
      // se echa a nadie»—: the first question of whoever reads an exceeded cap
      // is who is going to be thrown out, and that answer cannot live in a
      // release note.
      organizationHooks: {
        // THE SLUG THROUGH THE PLUGIN'S OWN ROUTES (issue #101), which were
        // open and nobody was looking at them.
        // `POST /api/auth/organization/create` and `/update` accept a `slug`
        // from the body and write it as it is: `isReserved()` —over `CURADOS`
        // and `SITE_ROUTES`— was only consulted from `uniqueSlug()`, that is,
        // from signup. With any session at all `admin` could be asked for,
        // which is the platform panel's hostname, and the Gateway would have
        // handed whoever asked for that name that portfolio. Nothing in the
        // studio calls those routes —there is no Better Auth client in the
        // browser—, so this changes no path: it closes the ones nobody owned.
        // The language of every refusal in these hooks is that of the account the
        // hook was triggered by (`accountLocale`, which fails to the default):
        // the throw has ONE reader, and it is the one the screen will say it to.
        beforeCreateOrganization: async ({ organization: organizacion, user }) => {
          await exigirSlugDisponible(organizacion.slug, await accountLocale(user.id));
        },
        // **And here it REFUSES instead of validating.** Changing address is
        // not writing a column: the previous one has to be released and left
        // reserved, the change counted against the year's cap, and the three
        // things done in the same transaction — which is what
        // `app_rename_tenant_slug` does from `lib/slug.ts`. A route that only
        // wrote the field would skip all three and leave the old address free
        // for the next comer, which is exactly what the issue exists to
        // prevent.
        beforeUpdateOrganization: async ({ organization: cambios, user }) => {
          if (cambios.slug === undefined) return;
          throw new APIError('BAD_REQUEST', {
            message: copyFor(await accountLocale(user.id), 'studioRefusals').team
              .addressOnlyFromSettings,
            code: 'SLUG_SOLO_DESDE_AJUSTES',
          });
        },
        beforeCreateInvitation: async ({ organization: organizacion, inviter }) => {
          await checkRoomForOneMore(organizacion.id, await accountLocale(inviter.id));
        },
        // The invitee reads this one, and the hook is handed the invitee.
        beforeAcceptInvitation: async ({ organization: organizacion, user }) => {
          await checkRoomToJoin(organizacion.id, await accountLocale(user.id));
        },
        // ACCEPTING AN INVITATION IS CHOOSING A STUDIO (issue #185). The
        // plugin moves the session to the new studio and there it ended: on
        // coming back in, `firstOrganizationOf` returned their own —always the
        // oldest— and that person landed in their empty studio with nothing
        // explaining it. It is literally the issue's failure, and its first
        // case.
        //
        // It goes in the HOOK and not in `acceptInvitation` for the usual
        // reason: `POST /organization/accept-invitation` is a plugin route, and
        // what lives only in our wrapper is in nobody's path.
        afterAcceptInvitation: async ({ member: nuevo }) => {
          await rememberActiveOrganization(nuevo.userId, nuevo.organizationId);
        },
        // `user` is the person being added, which is who reads this when the add
        // is somebody accepting an invitation; for the server API (nobody uses
        // it) it is the closest reader there is.
        beforeAddMember: async ({ organization: organizacion, user }) => {
          await checkRoomForOneMore(organizacion.id, await accountLocale(user.id));
        },
        // REMOVING SOMEBODY FROM THE STUDIO (issue #184), which is the other
        // half of #60: people could be put in and could not be taken out. Both
        // rules go here and not in `/studio/ajustes` for the same reason as the
        // member cap — `POST /api/auth/organization/remove-member` is a plugin
        // route, open to anybody with a session and role permission, so what
        // lives only in the form is in nobody's path.
        //
        // **The `owner` is already protected by Better Auth, and only them**:
        // `removeMember` demands being an `owner` to remove an `owner` and
        // refuses if none would be left
        // (`YOU_CANNOT_LEAVE_THE_ORGANIZATION_AS_THE_ONLY_OWNER`, checked on
        // 1.6.25). What it does not look at is the rung that really opens this
        // API's doors, which is `admin`.
        beforeRemoveMember: async ({ member: quien, organization: organizacion }) => {
          await requireRemainingAdministration(organizacion.id, quien.id, quien.role);
        },
        // And the session of whoever leaves stops pointing at a studio that is
        // no longer theirs. `removeMember` only does it when the remover and
        // the removed are the same person; in the normal case —an administrator
        // removing another— the `session` row keeps `activeOrganizationId`, the
        // middleware sees no gap and the studio answers 409 on all its screens.
        // See `moveSessionsOutOf`, which does not throw on purpose.
        afterRemoveMember: async ({ member: quien, organization: organizacion }) => {
          await moveSessionsOutOf(quien.userId, organizacion.id);
        },
      },
    }),
    // ORDER MATTERS FOR TYPES, not for behaviour: a conditional spread BEFORE
    // `organization()` degrades the inferred type of `auth` and turns
    // `session.session.activeOrganizationId` red across the tree (measured with
    // `astro check`). Keep it last.
    //
    // GOOGLE ONE TAP — only the SERVER half is the official plugin; the browser
    // half is our own script (`components/access/OneTap.astro`), see
    // docs/decisiones/google-one-tap-consola.md and CLAUDE.md «Google One Tap».
    //
    // Registered only when Google has credentials, the same rule as the button:
    // without them the plugin would answer 400 «Google client ID is required».
    //
    // NO `clientId`: left unset, the plugin takes the audience from
    // `socialProviders.google`, so there is ONE source for it. NO
    // `disableSignup`: the closed beta is enforced by
    // `databaseHooks.user.create.before` below, which One Tap reaches through the
    // very same `handleOAuthUserInfo` → `createOAuthUser` path as the OAuth
    // callback (measured in better-auth 1.6.25). Account linking, the three
    // gates and the personal studio therefore behave exactly as with the button.
    //
    // What differs from the callback is how a refusal LOOKS: a 401 JSON, not a
    // redirect to `onAPIError.errorURL`. The script turns it into one.
    ...(isConfigured('google') ? [oneTap()] : []),
  ],
  // ── LEAVING A STUDIO (issue #185) ──────────────────────────────────────────
  //
  // The two rules of removal applied to oneself, and **not in
  // `organizationHooks`**: `POST /organization/leave` fires none of them.
  // Measured on better-auth 1.6.25 (`routes/crud-members.mjs`): that route goes
  // straight to `adapter.deleteMember` without passing through
  // `beforeRemoveMember` or `afterRemoveMember`, unlike `removeMember`, which
  // does call them.
  //
  // And `removeMember` cannot be used on oneself to take advantage of them: it
  // demands the `member: ["delete"]` permission, which `memberAc` does not have
  // — that is, the role that most needs to leave is precisely the one that
  // cannot.
  //
  // So the rules live in the GENERAL hooks, which is the only place both ways
  // of getting there go through: `auth.api.leaveOrganization` from the screen
  // and a bare `POST` against the route. `auth.api.*` crosses this same pipeline
  // (`toAuthEndpoints` → `dispatchAuthEndpoint`), so there are not two paths to
  // maintain here. It is the lesson of #101 with `/organization/update`.
  hooks: {
    before: createAuthMiddleware(async (ctx) => {
      if (ctx.path !== LEAVE_ORGANIZATION) return;
      const session = await getSessionFromCtx(ctx);
      // With no session nothing is decided: the route answers 401 on its own,
      // and getting ahead here would invent a second message for the same
      // thing.
      if (!session?.user?.id) return;
      const orgId = (ctx.body as { organizationId?: string } | undefined)?.organizationId;
      if (!orgId) return;
      await requireYouCanLeave(orgId, session.user.id, await accountLocale(session.user.id));
    }),
    after: createAuthMiddleware(async (ctx) => {
      if (ctx.path !== LEAVE_ORGANIZATION) return;
      // The `after` hooks run ALSO when the endpoint has failed —the error
      // travels in `returned`—, so without this line a refused departure would
      // move the sessions of somebody who is still inside all the same.
      const out = ctx.context.returned;
      if (isAPIError(out)) return;
      // The route returns the `member` row it has just deleted, which is where
      // the two keys come from. It is read from there and not from the session
      // because it is literally what was deleted, with no second query that
      // could answer something else.
      const row = out as { userId?: string; organizationId?: string } | undefined;
      if (!row?.userId || !row.organizationId) return;
      // The same thing `afterRemoveMember` does, and for the same reason: the
      // plugin leaves the caller's session with no organization, but it does not
      // touch that account's other sessions —another browser, another machine—,
      // which would be left pointing at a studio they are no longer a member of
      // and answering 409 on every screen. And above all: `leave` leaves them at
      // NULL, whereas this sends them to whichever organization they have left,
      // which is where whoever leaves one of their two studios has to land.
      await moveSessionsOutOf(row.userId, row.organizationId);
    }),
  },
  // While the guest list is set, a rejected sign-in lands on the page that
  // explains why instead of Better Auth's generic error screen. Wired ONLY
  // when the beta is on: with an empty list this redirect would send every
  // unrelated auth failure to a page about invitations, which is a lie that
  // costs an afternoon to debug.
  ...(STUDIO_ALLOWED_EMAILS.size > 0 ? { onAPIError: { errorURL: '/acceso-limitado' } } : {}),
  databaseHooks: {
    user: {
      create: {
        // Nothing is written for an address that was not invited — no user, no
        // organization, no tenant row. Refusing here rather than after the fact
        // is what keeps the database free of accounts that exist but cannot be
        // used, which is the shape that later gets "repaired" by widening a
        // check somewhere else.
        before: async (user) => {
          if (await isInvited(user.email)) return;
          return false;
        },
        // Whoever arrives with a team invitation waiting does NOT get a studio
        // of their own: they come to the one that invited them, and creating
        // one would leave them with two —their empty one would additionally be
        // the oldest, that is, the one they would land in on coming back in.
        // See `getsOwnStudio` (issue #60).
        //
        // **AND A LINKED PROVIDER DOES NOT COME THROUGH HERE**, which is what
        // makes account linking (issue #228) not mint a spare studio. Checked in
        // 1.6.25's code and not quoted from anywhere: `handleOAuthUserInfo` only
        // calls `internalAdapter.createOAuthUser` on the branch where there was
        // NO account, and that is the only one writing with
        // `createWithHooks(..., "user", ...)`; the link goes through
        // `internalAdapter.linkAccount`, which writes with
        // `createWithHooks(..., "account", ...)`, that is, another model and
        // therefore another hook (`dist/db/internal-adapter.mjs`).
        //
        // The corollary to know when reading the beta: `before` does not run on
        // a link either, so the beta's door is not evaluated there. It opens
        // nothing — the middleware asks `isInvited` on EVERY request to
        // `/studio`, which is what makes it revocable— but it means the beta is
        // applied one request later down that path.
        after: async (user, context) => {
          // The account's language, seeded from `Accept-Language` (#226).
          //
          // **Only if it matches a locale we serve**, and if not, NOTHING is
          // written: the column stays NULL, which is «nadie ha elegido», which
          // is the truth. Filling it with Spanish would record a choice that
          // person did not make and would leave the question «¿se le ha
          // preguntado a esta cuenta?» unanswerable for ever.
          //
          // It goes here and NOT in `before` because of a trap measured on
          // 1.6.25: the adapter writes by walking the SCHEMA's fields
          // (`transformInput`, `for (const field in fields)`), so a field
          // `before` returned that is not declared in `additionalFields` is
          // discarded **without giving any error**. Declaring it there would
          // additionally open a second writer —the plugin's own routes—, which
          // is precisely what this column's frontier forbids. An `UPDATE` of our
          // own after signup is one more write and one single door.
          //
          // And it cannot take down a signup: `rememberLocale` does not throw,
          // and losing the suggestion costs that person seeing Spanish until
          // they change it in `/studio/cuenta`.
          const sugerido = suggestedLocale(context?.headers?.get('accept-language'));
          if (sugerido) await rememberLocale(user.id, sugerido);

          if (!(await getsOwnStudio(user.email))) return;
          await createPersonalOrganization(user.id, user.name || user.email.split('@')[0]);
        },
      },
    },
    session: {
      create: {
        before: async (session) => ({
          data: {
            ...session,
            // `ensure` and not `first`: an account with no organization cannot
            // use the studio, and here is where it can fix itself.
            //
            // And since #185, before that, THE LAST ONE CHOSEN: see
            // `organizationOnSignIn`. Without that line the selector would be a
            // patch undone on every sign-in.
            activeOrganizationId: await organizationOnSignIn(session.userId),
          },
        }),
      },
    },
  },
});
