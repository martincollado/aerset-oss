// SPDX-License-Identifier: AGPL-3.0-or-later
import { APIError } from 'better-auth/api';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { PENDING_SQL } from '@/lib/invitaciones';
import { PLANES, type Plan as PlanDelCatalogo, UNLIMITED } from '@/lib/planes';

/**
 * The member cap per plan, checked WHERE THE FRONTIER IS CROSSED (issue #142).
 *
 * ## What was broken
 *
 * `entitlements.py` declares a member cap per plan —FREE 1, BASIC 2, PRO 5,
 * EXPERT 15—, it is charged for, it appears on `/precios` and it appears in the
 * studio's settings. It was checked nowhere: a FREE tenant could seat fifteen
 * people. It was not a technical limit being walked past, it was a price
 * difference —15 € against 99 €— that did not exist.
 *
 * ## Why here and not in the Python API
 *
 * Because the `member` table **is written by Better Auth and by nothing else**.
 * The FastAPI API reads it (`/v1/tenant/members`) and never writes it, so an
 * `enforce_quota` there would sit in nobody's path. The place where the
 * frontier is crossed is the Node process.
 *
 * ## Why through HOOKS and not through `membershipLimit`
 *
 * Better Auth brings its own cap, `membershipLimit`, and the obvious thing
 * seemed to be giving it the plan's number. It was tried and dropped, for two
 * reasons measured on 1.6.25:
 *
 *  1. **It does not look on inviting.** `crud-invites.mjs` only checks it on
 *     ACCEPTING; on creating the invitation it does not look. So the door is
 *     not slammed on whoever invites, it is slammed on the invitee, days later.
 *  2. **Its message is `Organization membership limit reached`, in English and
 *     with no way out.** And it runs BEFORE the `beforeAcceptInvitation` hook,
 *     so there is no way to replace it: if `membershipLimit` fires, our text
 *     never gets to run. Measured: it returned that literal with a 403.
 *
 * So the PLAN's cap is checked in the three hooks, which are —having walked the
 * plugin's tree— the only three places where a `member` row can be created for
 * an organization that already exists:
 *
 *  - `beforeCreateInvitation` — the door whoever invites sees.
 *  - `beforeAcceptInvitation` — the race, and the invitation left pending from
 *    before a downgrade. Its own message, for the INVITEE.
 *  - `beforeAddMember` — the server API, which nobody uses today.
 *
 * (The plugin's fourth, `createMember`, is organization creation, which always
 * leaves one member and always fits.)
 *
 * `membershipLimit` is left at its default, 100, **written out in the open** in
 * `auth.ts`: it is well above the highest plan —15—, so it never gets ahead of
 * our messages, and it stays a hard ceiling in case a path we do not know about
 * ever turns up.
 *
 * ## And the number comes from where the advertised one comes from
 *
 * From `planes.ts`, which is the table the home page and `/precios` paint. A
 * third place with the same numbers would be a third place to drift, and this
 * house's rule is already written for the thumbnail cap: a copied number comes
 * apart from the one that really rejects, and then the screen lies.
 * `packages/shared-domain/tests/test_plan_limits_web.py` compares that table
 * with `entitlements.py` row by row, which is the authority.
 */

export type PlanKey = PlanDelCatalogo['key'];

/** What takes up a seat of the plan. See `plazasOcupadas`. */
export interface Ocupacion {
  miembros: number;
  invitacionesPendientes: number;
}

/**
 * The plan's member cap. `null` = no cap.
 *
 * It blows up if the table carries something it cannot read, and that is on
 * purpose: the caller has only two ways out —let through or close— and both
 * would be a lie. An unreadable cap is a programming failure to be seen on the
 * first startup, not a condition that degrades.
 */
export function memberCap(plan: PlanKey): number | null {
  const row = PLANES.find((p) => p.key === plan);
  if (!row) throw new Error(`Unknown plan in planes.ts: ${plan}`);
  if (row.limits.members === UNLIMITED) return null;
  const cap = Number.parseInt(row.limits.members, 10);
  if (!Number.isFinite(cap)) {
    throw new Error(`Unreadable member cap for ${plan}: ${row.limits.members}`);
  }
  return cap;
}

/** The plan's human name («Basic»), which is what the invoice calls it. */
export function planName(plan: PlanKey): string {
  return PLANES.find((p) => p.key === plan)?.name ?? plan;
}

/**
 * The first plan on the ladder giving MORE members than this one, if any.
 *
 * It is exported because the settings screen tells the same thing and **has to
 * name the same rung**: the first version of that screen said «sube de plan» to
 * an EXPERT, who is already at the very top, while the API was telling them to
 * write to Support. What is shared is the FACT —which plan comes next and with
 * how many members—, not the sentence: the sentence changes with where it is
 * read («aquí arriba» on the plans screen itself, «desde Ajustes» in a message
 * from the API), and sharing it would force one of the two to sound wrong.
 */
export function nextMemberRung(
  plan: PlanKey,
): { plan: PlanKey; nombre: string; cap: number | null } | null {
  const from = PLANES.findIndex((p) => p.key === plan);
  if (from < 0) return null;
  const actual = memberCap(plan);
  for (const candidato of PLANES.slice(from + 1)) {
    const suyo = memberCap(candidato.key);
    if (suyo === null || (actual !== null && suyo > actual)) {
      return { plan: candidato.key, nombre: candidato.name, cap: suyo };
    }
  }
  return null;
}

/**
 * «5 miembros», «sin tope» — «5 members», «no cap». The message and the screen use
 * it.
 *
 * ## The locale is the READER's, and it has been since #520
 *
 * It used to default to Spanish with a long note: the rejection message was
 * composed inside a Better Auth hook with no session language to hand, it reached
 * the invitee as well as the inviter, and it is the same sentence the API's 402
 * writes, so translating one half of it would have put two languages in one error
 * box. Each of those is answered now (see `StudioRefusalMessages`): the hooks
 * resolve the language of the person who triggered them, the screens re-compose
 * from the error's code and facts in their own, and the API's half already speaks
 * the principal's language (`QuotaMessages`, since #226). So the locale is a
 * parameter of the whole family
 * and the default is only for callers that have none.
 */
export function howManyMembers(cap: number | null, locale: Locale = DEFAULT_LOCALE): string {
  const t = copyFor(locale, 'studioRefusals').team;
  if (cap === null) return t.noCap;
  return (cap === 1 ? t.memberOne : t.memberMany).replace('{n}', String(cap));
}

/**
 * The studio's plan, read from `tenant_settings`.
 *
 * **The `set_config` is not optional.** `tenant_settings` carries FORCE ROW
 * LEVEL SECURITY and `FORCE` binds the owner role too, which is the one this
 * pool connects as: without setting `app.tenant_id` the query returns ZERO ROWS
 * and no error. Locally it goes unnoticed because there the owner is the
 * superuser the Postgres image creates; in production CNPG creates it ordinary.
 * Same trap that forced this line into `createPersonalOrganization` (migration
 * 0021) and that left the business panel seeing zero tenants (migration 0052).
 *
 * The third argument `true` scopes the setting LOCAL to the transaction: it is
 * reverted on COMMIT. It matters because `pool` hands out connections and a
 * surviving `app.tenant_id` would leave the next request reading as another one.
 *
 * It returns `null` when there is no row. **And `null` is not translated into
 * FREE**: the difference between «no hay fila» and «la política la escondió» is
 * exactly the one this repository has paid for four times, and assuming FREE
 * would turn a read failure into an EXPERT being told to upgrade. The caller
 * closes the door saying it could not check.
 */
export async function studioPlan(orgId: string): Promise<PlanKey | null> {
  const { pool } = await import('@/lib/auth');
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    await client.query("SELECT set_config('app.tenant_id', $1, true)", [orgId]);
    const { rows } = await client.query('SELECT plan FROM tenant_settings WHERE tenant_id = $1', [
      orgId,
    ]);
    await client.query('COMMIT');
    const plan = rows[0]?.plan as PlanKey | undefined;
    return plan && PLANES.some((p) => p.key === plan) ? plan : null;
  } catch (err) {
    await client.query('ROLLBACK').catch(() => {});
    throw err;
  } finally {
    client.release();
  }
}

/**
 * The seats taken: those inside plus those with the door held open for them.
 *
 * **A pending invitation takes a seat.** Otherwise the cap defeats itself: with
 * two seats and one member you can create five invitations —each passes the
 * check on its own— and the four spare ones crash on being accepted, that is,
 * in the faces of four people who have done nothing wrong. Expiry counts
 * because a lapsed invitation can no longer turn into a member, so it reserves
 * nothing.
 */
export async function plazasOcupadas(orgId: string): Promise<Ocupacion> {
  const { pool } = await import('@/lib/auth');
  // `PENDING_SQL` and not a copy of the condition: the list Settings paints
  // comes from the same one (issue #60). With two copies, an invitation one of
  // them considers live and the other does not leaves either a seat the cap
  // will not let you use, or a row on screen that takes up nothing. It is the
  // usual rule here: the number shown has to be the one that rejects.
  const { rows } = await pool.query(
    `SELECT
       (SELECT count(*) FROM "member" WHERE "organizationId" = $1) AS miembros,
       (SELECT count(*) FROM invitation
         WHERE "organizationId" = $1 AND ${PENDING_SQL})
         AS pendientes`,
    [orgId],
  );
  return {
    miembros: Number(rows[0]?.miembros ?? 0),
    invitacionesPendientes: Number(rows[0]?.pendientes ?? 0),
  };
}

/** The facts of a refused cap, which travel in the error so a screen can say them again. */
export interface CapFacts {
  plan: PlanKey;
  cap: number;
  members: number;
  pending: number;
}

/**
 * What takes up room, said in words: «2 miembros», «1 miembro y 1 invitación
 * sin aceptar». It is broken down because whoever reads this has to be able to
 * square the count with what they see on screen, and on screen the unaccepted
 * invitations are not anybody yet.
 */
function desgloseDe({ miembros, invitacionesPendientes }: Ocupacion, locale: Locale): string {
  const t = copyFor(locale, 'studioRefusals').team;
  const people = (miembros === 1 ? t.memberOne : t.memberMany).replace('{n}', String(miembros));
  if (invitacionesPendientes === 0) return people;
  const waiting = (invitacionesPendientes === 1 ? t.pendingOne : t.pendingMany).replace(
    '{n}',
    String(invitacionesPendientes),
  );
  return `${people}${t.and}${waiting}`;
}

/**
 * The text whoever invites sees.
 *
 * **It says what to do, not just that it cannot be done.** The lesson has come
 * up three times in this product: a plan limit communicated as a failure reads
 * as a broken product, and whoever reads it leaves. So the sentence names the
 * plan they have, the number it includes, what there is right now and the next
 * rung with ITS number — never a bare «límite alcanzado».
 *
 * And it has a case of its own for whoever is already over the cap after a
 * downgrade, because there the reader's first question is «¿a quién van a
 * echar?». The answer —nobody— goes in the message, not in a release
 * note.
 *
 * The plan NAMES are not translated (`planName`): the 402, the invoice and the
 * trial-end mail print the same word.
 */
export function capMessage(
  plan: PlanKey,
  cap: number,
  ocupacion: Ocupacion,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const t = copyFor(locale, 'studioRefusals').team;
  const ocupadas = ocupacion.miembros + ocupacion.invitacionesPendientes;
  const situacion = t.capSituation
    .replace('{plan}', planName(plan))
    .replace('{cap}', howManyMembers(cap, locale))
    .replace('{taken}', desgloseDe(ocupacion, locale))
    .replace('{because}', ocupadas > cap ? t.capBecause : '');

  const siguiente = nextMemberRung(plan);
  if (!siguiente) return `${situacion}${t.capTopOfLadder}`;
  return `${situacion}${t.capNextRung
    .replace('{next}', siguiente.nombre)
    .replace('{nextCap}', howManyMembers(siguiente.cap, locale))}`;
}

/**
 * What the INVITEE sees when the studio is full.
 *
 * Another sentence because the reader is another: not their plan, they cannot
 * change it and they have no settings to open. Telling them «sube a Pro» would
 * send them to pay somebody else's bill. And the studio's plan is not named, no
 * business of somebody not yet inside.
 */
export function joinMessage(locale: Locale = DEFAULT_LOCALE): string {
  return copyFor(locale, 'studioRefusals').team.joinFull;
}

/** The sentence for «the plan could not be read», in the reader's language. */
export function planUnavailableMessage(locale: Locale = DEFAULT_LOCALE): string {
  return copyFor(locale, 'studioRefusals').team.planUnavailable;
}

/**
 * What there is, resolved once: plan, cap and occupancy. `null` = there is room.
 *
 * When the plan cannot be read **nobody is let through and nobody is told «tu
 * plan no llega»**: which one it is is not known. The door is closed saying the
 * truth, which is also the only actionable thing. Assuming FREE would turn a
 * read failure into an EXPERT being asked to upgrade.
 */
async function noRoom(
  orgId: string,
  { contarPendientes }: { contarPendientes: boolean },
  locale: Locale,
): Promise<{ plan: PlanKey; cap: number; ocupacion: Ocupacion } | null> {
  const plan = await studioPlan(orgId);
  if (plan === null) {
    throw new APIError('SERVICE_UNAVAILABLE', {
      message: planUnavailableMessage(locale),
      code: 'PLAN_NO_DISPONIBLE',
    });
  }
  const cap = memberCap(plan);
  if (cap === null) return null;
  const ocupacion = await plazasOcupadas(orgId);
  const ocupadas = ocupacion.miembros + (contarPendientes ? ocupacion.invitacionesPendientes : 0);
  return ocupadas < cap ? null : { plan, cap, ocupacion };
}

/**
 * The main door: does one more fit in this studio?
 *
 * For `beforeCreateInvitation` and `beforeAddMember`, that is, for whoever
 * sends the invitation. It counts the pending ones.
 *
 * **`locale` is the language of whoever triggered the hook** (the inviter), which
 * the hook resolves with `accountLocale`. The facts travel in the error beside the
 * message so the screen can say the same sentence again in ITS session's language
 * (`reasonFor`): the message here is for whoever reads the raw response.
 *
 * **402 and not 403**, which is what Better Auth uses for its own cap: the rest
 * of the product answers 402 to «tu plan no da para esto» (`enforce_quota` in
 * `tenancy.py`), and one same fact answered with two codes depending on which
 * way it is asked is an API contradicting itself.
 */
export async function checkRoomForOneMore(
  orgId: string,
  locale: Locale = DEFAULT_LOCALE,
): Promise<void> {
  const lleno = await noRoom(orgId, { contarPendientes: true }, locale);
  if (!lleno) return;
  const facts: CapFacts = {
    plan: lleno.plan,
    cap: lleno.cap,
    members: lleno.ocupacion.miembros,
    pending: lleno.ocupacion.invitacionesPendientes,
  };
  throw new APIError('PAYMENT_REQUIRED', {
    message: capMessage(lleno.plan, lleno.cap, lleno.ocupacion, locale),
    code: 'TOPE_DE_MIEMBROS',
    facts: { reader: 'inviter', ...facts },
  });
}

/**
 * The same frontier seen from the other side: can THIS person come in?
 *
 * For `beforeAcceptInvitation`. Two differences from the one above, and both
 * matter:
 *
 * - **It does not count the pending invitations.** The one being accepted is
 *   one of them, and the others are not anybody yet. What decides is how many
 *   people are inside.
 * - **The text is another because the reader is another.** See `joinMessage`.
 *
 * The invitation is **not cancelled**: this throws before touching it, so it
 * stays `pending` and works as soon as there is room, unless it expires.
 *
 * The facts say only WHO is reading, and carry no plan: that is not the invitee's
 * to know.
 */
export async function checkRoomToJoin(
  orgId: string,
  locale: Locale = DEFAULT_LOCALE,
): Promise<void> {
  const lleno = await noRoom(orgId, { contarPendientes: false }, locale);
  if (!lleno) return;
  throw new APIError('PAYMENT_REQUIRED', {
    message: joinMessage(locale),
    code: 'TOPE_DE_MIEMBROS',
    facts: { reader: 'invitee' },
  });
}
