// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { accountLanguage, accountLocale } from '@/lib/account-language';
import { ApiError, api, DEV_BYPASS_TOKEN } from '@/lib/api';
import { devAuthBypassActive, ENVIRONMENT, OWNER_EMAIL } from '@/lib/config';
import { DEFAULT_LOCALE, isLocale, type Locale } from '@/lib/i18n';

/**
 * The prefix of the browser extension's credentials.
 *
 * The API mints it (`EXTENSION_TOKEN_PREFIX` in `auth.py`) and it is what tells
 * an extension token from a session token: the API looks at the prefix to
 * decide how to resolve it, and here it is looked at to decide whether this
 * request comes from the extension or from a browser with a cookie.
 *
 * `aex_` since 2026-10-02; the previous spelling stopped being recognised, here
 * and in the API, on 2026-11-02.
 */
const EXTENSION_TOKEN_PREFIX = 'aex_';

export interface StudioSession {
  token: string;
  email: string;
  name: string;
  /**
   * The organization this session acts as, or `null`.
   *
   * **`null` is not a failure and has a single origin**: an account just
   * created from a team invitation that has not been accepted yet (issue #60,
   * see `auth.ts::getsOwnStudio`). The middleware turns it into the
   * invitation's screen instead of letting the studio answer 409 on every one
   * of its pages, which is what it did before when an account was left with no
   * organization through a failure.
   */
  orgId: string | null;
  /**
   * Which class of organization it has active: `tenant` (a studio's customer)
   * or `partner` (an academy, a conference — somebody who collaborates and does
   * not use the product).
   *
   * It lives in the session and is not queried on every screen because it
   * decides the ROUTING: the middleware sends to `/colaboracion` or to
   * `/studio` with this, and one query per request for a decision that does not
   * change would be a trip to the database on everything's critical path.
   */
  kind: 'tenant' | 'partner';
  /**
   * Which language THIS PERSON is spoken to in (issue #226, migration 0096).
   *
   * The person's and not the organization's, and it is not a style preference:
   * a studio can have two people (#60) and whoever belongs to two studios
   * (#185) does not change language on changing studio.
   *
   * It lives in the session for the same reason as `kind`: the studio layout
   * reads it on every screen to be able to set the document's `lang`, and
   * resolving it page by page would be the same query spread over thirty-eight
   * places. It is a read by primary key, and **it fails to the default**: a bad
   * read costs one screen in Spanish, never one session fewer.
   */
  locale: Locale;
  /**
   * Whether anybody has ever CHOSEN that language (wave 81).
   *
   * `false` is «this account has never been asked» — `user."preferredLanguage"` is
   * `NULL`, which is the state of anybody who signed up with an `Accept-Language`
   * we do not serve, and of every account that predates migration 0096. It rides
   * on the session for the same reason `locale` does: what reads it is the studio
   * layout, on every screen, to decide whether to offer the other language.
   *
   * It is NOT «the value differs from the default»: somebody who chose Castellano
   * has chosen, and asking them again on every screen would be the product
   * forgetting an answer it was given.
   */
  localeChosen: boolean;
}

/**
 * The extension credential this request brings, if it brings one.
 *
 * Only the extension's prefix counts: an `Authorization` header with a session token
 * is NOT accepted here on purpose. Turning the cookie into a bearer credential
 * —which is what Better Auth's `bearer` plugin would do— would open across the
 * whole site a surface that does not exist today, and the `aex_` exists
 * precisely so that is not needed: it is revoked from the studio and expires on
 * its own through disuse.
 */
export function extensionTokenFrom(request: Request): string | null {
  const header = request.headers.get('authorization') ?? '';
  if (!header.startsWith('Bearer ')) return null;
  const token = header.slice('Bearer '.length).trim();
  return token.startsWith(EXTENSION_TOKEN_PREFIX) ? token : null;
}

/**
 * The result of resolving an extension credential.
 *
 * «La credencial no vale» is told apart from «no se ha podido preguntar»
 * because what the person is told changes completely: the first is fixed by
 * reconnecting and the second is NOT fixed by anything they can do. Both close
 * the door the same; only the reason changes.
 */
export type ExtensionAuth =
  | { ok: true; session: StudioSession }
  | { ok: false; reason: 'invalid' | 'unavailable' };

/**
 * Who is behind an extension credential, by asking the API.
 *
 * The API is the only thing that resolves an `aex_`: it knows the hash and the
 * expiry through disuse, and answers 401 to an invalid, revoked or expired
 * token. Here that 401 is translated to `invalid` — never to a session.
 *
 * `DEV_AUTH_BYPASS` does not step in: the token travels explicitly, so the
 * development shortcut cannot turn a bad credential into a good one. That makes
 * this path testable locally exactly as it is in production.
 */
export async function getExtensionSession(token: string): Promise<ExtensionAuth> {
  try {
    const me = await api.get<{ user_id: string; email: string; tenant_id: string }>(
      '/v1/me',
      token,
    );
    // With no email the closed beta cannot be applied, so nobody gets in: a
    // reply that does not bring what is needed is not a good reply.
    if (!me?.email) return { ok: false, reason: 'unavailable' };
    return {
      ok: true,
      session: {
        token,
        email: me.email,
        // The name does not travel: it is needed for nothing the extension
        // asks for, and this credential paints no screen at all.
        name: me.email,
        // The credential is granted by a studio and the API resolves it against
        // THAT tenant, so there is never a gap here: an extension cannot exist
        // without an organization. And since issue #184 it cannot outlive its
        // owner either — `_resolve_extension_token` demands the `member` row,
        // so an `aex_` belonging to somebody no longer in the studio never gets
        // here: the call above answers 401 and this leaves through `invalid`.
        orgId: me.tenant_id,
        kind: (await activeOrganization(me.user_id, me.tenant_id)).kind,
        // The extension paints no screen and sends no mail, so nobody reads its
        // language; it is resolved anyway so that the type has no gap somebody
        // else would fill in with a different assumption. And nothing offers it a
        // language either, which is what `true` says: an offer band needs a page.
        locale: await accountLocale(me.user_id),
        localeChosen: true,
      },
    };
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 0;
    return { ok: false, reason: status === 401 ? 'invalid' : 'unavailable' };
  }
}

/**
 * Resolve the current studio session and the token the API expects.
 *
 * With DEV_AUTH_BYPASS the session is synthesized so local development never
 * needs Google; the API maps that token to its own dev tenant. In every other
 * environment this is a real Better Auth session, and its token carries the
 * active organization, which is what the API turns into the tenant context.
 */
export async function getSession(context: APIContext): Promise<StudioSession | null> {
  if (devAuthBypassActive) {
    return {
      token: DEV_BYPASS_TOKEN,
      email: OWNER_EMAIL,
      name: 'Cuenta de desarrollo',
      // The shortcut maps to the seeded `dev-tenant`, so there is an
      // organization — the API resolves the real identifier. What matters here
      // is that it is NOT null: the invitation diversion cannot fire on a laptop.
      orgId: 'dev-bypass',
      kind: 'tenant',
      // There is no `user` row to read with the shortcut, so the language is
      // the house's. The account screen SAYS so instead of leaving a dropdown
      // that saves nothing.
      //
      // LOCAL-ONLY language override (wave 51, point 0): with no account row to
      // read, a reviewer cannot see the freshly-created studio in both
      // languages. `?bypass_locale=en` supplies one, guarded by
      // `ENVIRONMENT === 'local'` — the same fail-closed argument as
      // `devAuthBypassActive`, and inert in stg/pro where the bypass itself is.
      locale:
        ENVIRONMENT === 'local' && isLocale(context.url.searchParams.get('bypass_locale') ?? '')
          ? (context.url.searchParams.get('bypass_locale') as Locale)
          : DEFAULT_LOCALE,
      // With the shortcut there is no row to choose in, and `/studio/cuenta` says
      // so and disables its own selector. So the offer band is not raised either:
      // it would offer an act that cannot be carried out, which is the «CTA a una
      // puerta cerrada» this system keeps refusing to draw.
      localeChosen: true,
    };
  }

  const { auth } = await import('@/lib/auth');
  const session = await auth.api.getSession({ headers: context.request.headers });
  if (!session) return null;

  const organization = await activeOrganization(
    session.user.id,
    session.session.activeOrganizationId,
  );
  const language = await accountLanguage(session.user.id);
  return {
    token: session.session.token,
    email: session.user.email,
    name: session.user.name,
    orgId: organization.orgId,
    kind: organization.kind,
    locale: language.locale,
    localeChosen: language.chosen,
  };
}

/**
 * The organization this session acts as, **if it is still theirs**.
 *
 * Two questions that until issue #184 were a single one, because nobody could
 * be stripped of their membership of a studio:
 *
 *  1. **Is this account still in that organization?** The `session` row stores
 *     `activeOrganizationId` and nobody revisits it afterwards: on removing
 *     somebody from the studio, that column is left pointing at a place they
 *     are no longer a member of. With it set, the middleware sees no gap and
 *     lets them through to `/studio`, where **every screen asks `/v1/tenant`
 *     and gets the 409 «The account has no organization yet»** —
 *     `_resolve_from_db` demands the `member` row, so access is already closed;
 *     what is missing is SAYING SO. With no row, `null` is answered here, which
 *     is the state the middleware turns into `/invitacion`, with its way out to
 *     open a studio of their own.
 *
 *     `afterRemoveMember` (`lib/miembros.ts`) already moves those sessions at
 *     the moment of the removal; this is the backstop, and it covers what that
 *     hook cannot see: a row deleted through any other path, or the hook itself
 *     failing —it does not throw on purpose, because access is already closed—.
 *
 *  2. **Which class is it?** `tenant` (a customer) or `partner` (an academy, a
 *     conference). It decides the middleware's routing.
 *
 * Both in one query, entering through `member`, which is precisely the table
 * whose absence has to be detected.
 *
 * **On a read failure NOBODY is thrown out**: the session's
 * `activeOrganizationId` is kept and `tenant` is answered. Erring towards
 * `tenant` sends somebody to the studio, where RLS will show them nothing that
 * is not theirs, and keeping the organization lets the API decide — which is
 * what has the last word and fails closed. The other way round, a bad second of
 * the database would send everybody to `/invitacion`, offering them a new
 * studio while they have their own.
 */
async function activeOrganization(
  userId: string,
  orgId: string | null | undefined,
): Promise<{ orgId: string | null; kind: 'tenant' | 'partner' }> {
  if (!orgId) return { orgId: null, kind: 'tenant' };
  try {
    const { pool } = await import('@/lib/auth');
    const { rows } = await pool.query(
      `SELECT o.kind
         FROM "member" m
         JOIN "organization" o ON o.id = m."organizationId"
        WHERE m."userId" = $1 AND m."organizationId" = $2`,
      [userId, orgId],
    );
    if (rows.length === 0) return { orgId: null, kind: 'tenant' };
    return { orgId, kind: rows[0].kind === 'partner' ? 'partner' : 'tenant' };
  } catch {
    return { orgId, kind: 'tenant' };
  }
}
