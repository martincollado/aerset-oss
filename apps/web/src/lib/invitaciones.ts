// SPDX-License-Identifier: AGPL-3.0-or-later
// Type-only, so this module still pulls nothing in at runtime: `membership.ts`
// imports `PENDING_SQL` from here and it must stay as cheap as it was.
import type { Locale } from '@/lib/i18n';

/**
 * Inviting somebody to YOUR studio (issue #60).
 *
 * ## Why this lives here and not in the Python API
 *
 * For the same reason as the member cap (`membership.ts`) and the slug rename
 * (`slug.ts`): **`invitation` and `member` are written by Better Auth and by
 * Better Auth only**. The FastAPI API reads `member` to paint the Settings list
 * and never writes it; an invitation endpoint there would be a second writer of
 * the table the plan's cap polices from the plugin's hooks, and that cap would
 * stop being in the path.
 *
 * So there is not one business rule of its own here: this wraps the plugin's
 * routes —which already check the role's permission, that a member who is
 * already in is not invited, and that there are not two live invitations for
 * the same address— and translates them into what the screen needs. **What
 * refuses by plan is `beforeCreateInvitation`**, in `auth.ts`.
 *
 * ## The one thing the plugin does NOT do: send the mail
 *
 * `sendInvitationEmail` exists and is not used, on purpose. Better Auth calls it
 * with `runInBackgroundOrAwait`, so its result cannot reach the screen — and
 * here that result is half the function: in stg **there are deliberately no SES
 * credentials**, so the mail does NOT go out and whoever invites has to find out
 * right then and hand the link over themselves. A send that is announced and
 * does not happen is worse than not offering it.
 *
 * The mail is built by the API (`routes/invitations.py`), which is where the
 * seven templates and their contract live. See that module's header.
 */

/**
 * What counts as a LIVE invitation, written only once.
 *
 * This screen's list uses it and so does `plazasOcupadas`, which is what
 * decides whether one more fits. With the condition written twice, the day one
 * of them learns something —a different expiry, a new status— the screen would
 * show an invitation that no longer takes up room, or the other way round: a
 * gap would be left that the cap will not let you use. Same discipline as the
 * waiting list's cooldown.
 */
export const PENDING_SQL = `status = 'pending' AND "expiresAt" > now()`;

/** The roles that can be handed out from the screen, and what they mean. */
export const ROLES_INVITABLES = [
  {
    value: 'member',
    label: 'Equipo',
    nota: 'Trabaja en los proyectos, rodajes, documentos y permisos del estudio.',
  },
  {
    value: 'admin',
    label: 'Administración',
    nota: 'Además puede invitar, revocar y cambiar los ajustes del estudio.',
  },
] as const;

export type InvitableRole = (typeof ROLES_INVITABLES)[number]['value'];

/**
 * The same two roles in the languages that are NOT the source one (#226).
 *
 * They live beside the list and not in the message catalogue because the VALUE
 * is what Better Auth stores and what the dropdown offers — label and value are
 * one decision, and splitting them across two files is how a screen ends up
 * offering an option the plugin rejects. Same shape and same reason as
 * `capacidades.ts`'s `LABELS_BY_LOCALE`.
 *
 * **«Titular» is not here**, and its absence is the finding: the owner cannot be
 * invited (see the note below), so this list has two entries and the studio
 * PICKER has three. The picker's three live in the message catalogue, because
 * there they are chrome and nothing writes them.
 */
const ROLE_LABELS_BY_LOCALE: Record<
  Exclude<Locale, 'es'>,
  Record<InvitableRole, { label: string; nota: string }>
> = {
  en: {
    member: {
      label: 'Team',
      nota: 'Works on the studio’s projects, shoots, documents and permits.',
    },
    admin: {
      label: 'Administration',
      nota: 'Can also invite, revoke and change the studio’s settings.',
    },
  },
};

/** The two roles, worded in one language. The only door to those two labels. */
export function invitableRoles(
  locale: Locale,
): readonly { value: InvitableRole; label: string; nota: string }[] {
  return ROLES_INVITABLES.map((r) =>
    locale === 'es'
      ? { value: r.value, label: r.label, nota: r.nota }
      : { value: r.value, ...ROLE_LABELS_BY_LOCALE[locale][r.value] },
  );
}

/**
 * `owner` is NOT on the list, and it is not an oversight.
 *
 * The holder is who answers for the account: they change the plan, change the
 * public address and can delete it entirely. Transferring that is an act with
 * different consequences from adding somebody to the team, and the plugin
 * itself blocks it unless whoever invites is already an `owner`. Until that
 * screen exists, the dropdown does not offer an option that would almost always
 * end in an error.
 */
export function isInvitableRole(valor: unknown): valor is InvitableRole {
  return ROLES_INVITABLES.some((r) => r.value === valor);
}

export interface PendingInvitation {
  id: string;
  email: string;
  role: string;
  caducaEl: Date;
  /** Who sent it. `null` if that account no longer exists. */
  invitadaPor: string | null;
}

/**
 * The invitations this studio has live.
 *
 * A direct query and not `auth.api.listInvitations`, for two reasons measured
 * against the plugin: that one returns EVERY status —cancelled and accepted
 * included— so it would have to be filtered here anyway, and it does not bring
 * the email of whoever invited, which is the column that makes the list useful
 * when the studio has two administrators. Reading it directly is what
 * `plazasOcupadas` already does over the same table.
 *
 * `invitation` carries no RLS —it is Better Auth's— so the frontier is the
 * `WHERE`, as in the rest of the repository.
 */
export async function pendingFor(orgId: string): Promise<PendingInvitation[]> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(
    `SELECT i.id, i.email, i.role, i."expiresAt", u.email AS invitada_por
       FROM invitation i
       LEFT JOIN "user" u ON u.id = i."inviterId"
      WHERE i."organizationId" = $1 AND i.${PENDING_SQL}
      ORDER BY i."createdAt" DESC`,
    [orgId],
  );
  return rows.map((r) => ({
    id: r.id as string,
    email: r.email as string,
    role: (r.role as string) ?? 'member',
    caducaEl: new Date(r.expiresAt),
    invitadaPor: (r.invitada_por as string | null) ?? null,
  }));
}

/**
 * Creates the invitation. Throws `APIError` with the reason if it does not fit
 * or does not apply.
 *
 * `headers` are those of the request the screen is serving: Better Auth
 * resolves the session and the active organization with them, and checks that
 * whoever invites has permission. **It is not passed an `organizationId`**: the
 * organization is the session's, and accepting one from the body here would be
 * letting one studio's screen write into another.
 */
export async function createInvitation(
  headers: Headers,
  { email, role }: { email: string; role: InvitableRole },
): Promise<{ id: string }> {
  const { auth } = await import('@/lib/auth');
  const invitation = await auth.api.createInvitation({
    body: { email, role },
    headers,
  });
  return { id: invitation.id };
}

/** Revokes a pending invitation. The plugin checks the role's permission. */
export async function revokeInvitation(headers: Headers, invitationId: string): Promise<void> {
  const { auth } = await import('@/lib/auth');
  await auth.api.cancelInvitation({ body: { invitationId }, headers });
}

/**
 * The invitation somebody is looking at, if it is THEIRS.
 *
 * The plugin checks it: it demands a session and that the invitation's address
 * be that of whoever is looking, and answers 400 to an expired or already used
 * one. Here it is translated into `null` so the screen tells one single story —
 * «este enlace ya no vale» — instead of leaking exactly why: whoever tries
 * identifiers at random must not learn which ones existed.
 */
export async function invitationFor(
  headers: Headers,
  invitationId: string,
): Promise<{ id: string; email: string; role: string; estudio: string } | null> {
  const { auth } = await import('@/lib/auth');
  try {
    const inv = await auth.api.getInvitation({ query: { id: invitationId }, headers });
    return {
      id: inv.id,
      email: inv.email,
      role: inv.role ?? 'member',
      estudio: inv.organizationName,
    };
  } catch {
    return null;
  }
}

/**
 * Accepting: creates the `member` row and leaves the session acting in that
 * studio.
 *
 * It returns the headers that have to be forwarded. **They are not optional
 * even though it works without them today**: the plugin changes the session's
 * active organization and refreshes the cookie doing so, and that cookie only
 * reaches the browser if it is copied into the response — just like the
 * `Set-Cookie` that deletes the session in `salir.ts`. It goes unnoticed today
 * because there is no cookie session cache and `getSession` rereads the row;
 * the day it is switched on, without this the invitee would land in the wrong
 * studio and nothing would say so.
 */
export async function acceptInvitation(headers: Headers, invitationId: string): Promise<Headers> {
  const { auth } = await import('@/lib/auth');
  const { headers: salida } = await auth.api.acceptInvitation({
    body: { invitationId },
    headers,
    returnHeaders: true,
  });
  return salida;
}

/** Rejecting. It frees the seat at once, which is the half that matters to
 *  whoever invited — the cap counts the pending ones. */
export async function rejectInvitation(headers: Headers, invitationId: string): Promise<void> {
  const { auth } = await import('@/lib/auth');
  await auth.api.rejectInvitation({ body: { invitationId }, headers });
}

/**
 * The live invitations this address has received, with the studio.
 *
 * It is read by SQL and not with `auth.api.listUserInvitations` because it is
 * needed before a session exists —`auth.ts` asks it to decide whether this
 * account gets a studio of its own— and that route demands one.
 */
export async function invitationsFor(
  email: string,
): Promise<{ id: string; estudio: string; role: string; caducaEl: Date }[]> {
  const normalizada = (email ?? '').trim().toLowerCase();
  if (!normalizada) return [];
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query(
    `SELECT i.id, i.role, i."expiresAt", o.name AS estudio
       FROM invitation i
       JOIN "organization" o ON o.id = i."organizationId"
      WHERE lower(i.email) = $1 AND i.${PENDING_SQL}
      ORDER BY i."createdAt" DESC`,
    [normalizada],
  );
  return rows.map((r) => ({
    id: r.id as string,
    estudio: r.estudio as string,
    role: (r.role as string) ?? 'member',
    caducaEl: new Date(r.expiresAt),
  }));
}

/**
 * Does this address have an invitation waiting for it?
 *
 * **What it decides is whether the account gets a studio of its own**, and that
 * is why it lives here and not on the screen. See `auth.ts::getsOwnStudio`.
 *
 * It fails CLOSED —it answers `false`— because the only effect of erring
 * towards `false` is that somebody additionally ends up with an empty studio in
 * their name, whereas erring towards `true` leaves an account with no
 * organization at all, which is the state nobody gets out of by themselves.
 */
export async function hasPendingInvitation(email: string | null | undefined): Promise<boolean> {
  try {
    return (await invitationsFor(email ?? '')).length > 0;
  } catch (err) {
    console.error('no se ha podido leer invitation; se sigue como si no hubiera', err);
    return false;
  }
}
