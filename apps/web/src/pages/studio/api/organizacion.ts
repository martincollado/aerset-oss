// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { devAuthBypassActive } from '@/lib/config';

/**
 * Switching studio (issue #185).
 *
 * ## POST, never GET
 *
 * Same rule as leaving the session and as accepting an invitation: an
 * `<a href="/studio/api/organizacion?id=…">` is followed on its own by any link
 * scanner, and here the damage is that someone's studio changes under their feet
 * while they work — with everything that means in a product where the next
 * screen decides what paperwork it takes to fly. With a form, on top of that,
 * Astro checks the `Origin`.
 *
 * ## And it lands on `/studio`, not on the page one came from
 *
 * This is the decision that does not show in the code: almost every studio
 * address carries inside it the identifier of something in the OTHER studio
 * (`/studio/rodajes/<id>`, `/studio/proyectos/<slug>`), so going back to the
 * same URL with the organisation changed is a 404 —or worse, a 404 that reads
 * as «se ha borrado mi rodaje»— the instant somebody has just moved somewhere
 * else. The Panel is the only address that means the same in both.
 *
 * ## A refusal is not a 500
 *
 * `switchOrganization` answers `null` when that account is no longer in that
 * studio, a real state and not an attack: the menu was painted a while ago and
 * meanwhile somebody pressed «Sacar». It goes back to the Panel with the notice
 * that explains it, instead of half-moving the session or showing a raw error.
 */
export const POST: APIRoute = async (context) => {
  // With the development shortcut there is no Better Auth session to move: the
  // session is synthesised on every request and always points at the seeded
  // `dev-tenant`. The selector is not painted either (see `layouts/Studio.astro`),
  // so this is only reached by hand.
  if (devAuthBypassActive) return context.redirect('/studio', 303);

  const fd = await context.request.formData();
  const orgId = String(fd.get('organizacion') ?? '').trim();
  if (!orgId) return context.redirect('/studio', 303);

  // Imported here and not at the top, as in `session.ts` and `salir.ts`: the
  // authentication module opens a Postgres pool when it loads.
  const { auth } = await import('@/lib/auth');
  const { switchOrganization } = await import('@/lib/organizaciones');

  const session = await auth.api.getSession({ headers: context.request.headers });
  if (!session?.user?.id) return context.redirect('/login', 303);

  const headers = await switchOrganization(context.request.headers, session.user.id, orgId).catch(
    (e) => {
      console.error('could not switch studio', e);
      return null;
    },
  );
  if (!headers) return context.redirect('/studio?estudio=fuera', 303);

  // 303 and not 302: it forces the browser to turn the POST into a GET. And the
  // headers are forwarded because `setActiveOrganization` refreshes the session
  // cookie — without copying them, the browser keeps a cookie that talks about a
  // state that no longer is. It is the same thing `salir.ts` does.
  const response = context.redirect('/studio', 303);
  for (const cookie of headers.getSetCookie()) {
    response.headers.append('set-cookie', cookie);
  }
  return response;
};
