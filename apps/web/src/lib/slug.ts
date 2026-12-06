// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { check } from '@/lib/reserved-slugs';

/**
 * Changing a studio's public address (issue #101). See ADR-035.
 *
 * ## Why this lives here and not in the Python API
 *
 * For the same reason as `membership.ts`'s member cap: **`organization` is
 * written by Better Auth and by nothing else**. The FastAPI API reads the slug
 * to paint it (`/v1/tenant`) and to resolve a public portfolio, and never
 * writes it — a rename endpoint there would sit in nobody's path, and giving
 * the application role permission to rename organizations would be exactly the
 * exemption this repository forbids. The frontier is crossed in the Node process.
 *
 * ## The four decisions, each with what not taking it would cost
 *
 * 1. **The old address keeps working, redirecting, and does not expire.** A
 *    slug is what somebody pastes into a proposal, into a mail signature or
 *    prints on a card. A change that breaks that in silence is not a feature,
 *    it is an outage the product causes itself. The redirect resolves to the
 *    TENANT and not to the next name, so it always leads to today's address:
 *    there are no chains.
 * 2. **And nobody else can take it, ever.** It is the other half of the same
 *    decision: were it released, the next to register inherits somebody else's
 *    links with our domain lending them credibility. The reservation is imposed
 *    by the `tenant_slug_release` table (migration 0071), not by a check here.
 * 3. **There is a brake, and it counts BURNT NAMES rather than writes.**
 *    Without it this is a subdomain generator: take `dji`, move on, take
 *    `parrot`, move on — each round reserves a platform name for ever and
 *    whoever causes it does not pay for it. What is counted are the addresses
 *    this studio has released within the window, so **going back to one that is
 *    already yours is free**: the reservation is withdrawn on reclaiming it, the
 *    balance does not move and the namespace is left as it was. It is not a
 *    hand-written exception, it is what comes out of counting what is really
 *    meant to be bounded. Three a year leaves room for a rebranding and for
 *    having got it wrong; the fourth is a conversation with Support, which is a
 *    person looking at why.
 * 4. **The `owner` does it, not an `admin`.** It is not a setting of the public
 *    page: it is the organization's identity, it changes the address its
 *    customers know it by and it spends an annual budget the holder cannot top
 *    up. An `admin` administers the studio's work; being able to rename the
 *    business is another thing. Same criterion as billing.
 *
 * **And it carries no plan gate.** The subdomain is free on all four (ADR-011)
 * and since #157 it is the only address delivered: charging for being able to
 * write your own name would be selling the address just withdrawn all over
 * again. That is why this does not appear in `capacidades.ts`.
 */

/** How many changes fit in the window, and the window. See point 3. */
export const CHANGES_PER_WINDOW = 3;
export const WINDOW_DAYS = 365;

/** What `app_rename_tenant_slug` answers. */
export type SlugVerdict = 'ok' | 'sin_cambios' | 'ocupado' | 'limite' | 'desconocido';

export interface ReleasedAddress {
  slug: string;
  soltadaEl: Date;
}

/** The result, already in the shape the screen paints. */
export type RenameResult =
  | { ok: true; slug: string }
  | { ok: false; mensaje: string; motivo: string };

/**
 * The addresses this studio has released, the latest first.
 *
 * They go through a `SECURITY DEFINER` function and not through a query:
 * `FORCE` binds the owner role too —which is the one this pool connects as— so
 * a bare `SELECT` would return **zero rows and no error**. It is the trap this
 * repository has now written down six times.
 */
export async function releasedAddresses(orgId: string): Promise<ReleasedAddress[]> {
  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query('SELECT slug, released_at FROM app_tenant_slug_releases($1)', [
    orgId,
  ]);
  return rows.map((r) => ({ slug: r.slug as string, soltadaEl: new Date(r.released_at) }));
}

/**
 * How many changes are left in the window.
 *
 * It is counted over the same rows the screen shows, with the same constant
 * that is passed to the function that REJECTS. It is a second place applying
 * the condition, so the constant travels as a parameter all the way to the SQL
 * instead of being baked in there (same discipline as the waiting list's
 * cooldown): whoever changes the number here really changes who gets through,
 * and not just what the sentence says.
 */
export function cambiosRestantes(soltadas: ReleasedAddress[]): number {
  const since = Date.now() - WINDOW_DAYS * 24 * 60 * 60 * 1000;
  const gastados = soltadas.filter((d) => d.soltadaEl.getTime() > since).length;
  return Math.max(0, CHANGES_PER_WINDOW - gastados);
}

/**
 * What a person is told for each verdict.
 *
 * **`ocupado` does not say whose it is**, and it covers both ways of being
 * taken: a live studio holds it, or another released it and it is still
 * reserved. That `agl` belongs to somebody is a third party's information, and
 * answering it would turn this form into an oracle for enumerating who is
 * inside the platform. Same decision as the custom domain's 409 (issue #156),
 * and the way out is the same too: Support, where there is a person.
 */
function messageFor(verdict: Exclude<SlugVerdict, 'ok'>, locale: Locale): string {
  const t = copyFor(locale, 'studioRefusals').address;
  switch (verdict) {
    case 'sin_cambios':
      return t.unchanged;
    case 'ocupado':
      return t.taken;
    case 'limite':
      return t.limit.replace('{n}', String(CHANGES_PER_WINDOW));
    default:
      return t.unknown;
  }
}

/**
 * Changes the studio's slug, or says why not.
 *
 * The name is normalised the same way as at signup —lowercase and without
 * surrounding spaces— and **it is not «fixed» in any other way**: turning
 * `Agl Studio` into `agl-studio` on our own account would give somebody an
 * address they did not ask for, and the address is the one thing on this screen
 * that gets printed on a card. It is rejected saying which characters fit.
 *
 * What decides whether it is free is the database, in the same statement that
 * writes: a prior query is not atomic —two tabs walk through it and the index
 * decides anyway— so the clash has to be translated regardless, and bringing it
 * forward would only add the oracle.
 */
export async function renombrarSlug(
  orgId: string,
  pedido: string,
  locale: Locale = DEFAULT_LOCALE,
): Promise<RenameResult> {
  const slug = String(pedido ?? '')
    .trim()
    .toLowerCase();

  const veredicto = check(slug, locale);
  if (!veredicto.ok) {
    return {
      ok: false,
      mensaje: veredicto.message ?? copyFor(locale, 'studioRefusals').address.notValid,
      motivo: veredicto.reason ?? 'invalido',
    };
  }

  const { pool } = await import('@/lib/auth');
  const { rows } = await pool.query('SELECT app_rename_tenant_slug($1,$2,$3,$4) AS veredicto', [
    orgId,
    slug,
    CHANGES_PER_WINDOW,
    WINDOW_DAYS,
  ]);
  const result = (rows[0]?.veredicto ?? 'desconocido') as SlugVerdict;
  if (result === 'ok') return { ok: true, slug };
  return {
    ok: false,
    mensaje: messageFor(result, locale),
    motivo: result,
  };
}
