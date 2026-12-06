// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, type Shoot } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * Shoots for the Aerset extension's picker.
 *
 * The caller is authorised by the middleware, which accepts EITHER the studio
 * session cookie (someone with the page open) or the extension's own `aex_`
 * credential. Whichever it was, `locals.session.token` holds the token the API
 * expects and it is forwarded verbatim — the API resolves both kinds.
 *
 * The comment here used to claim the extension called this "with the user's
 * cookies and never handles a token". That was never true: the session cookie
 * is SameSite=Lax and cannot travel from drones.ses.mir.es, which is the whole
 * reason the `aex_` credential exists.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  try {
    const shoots = await api.get<Shoot[]>('/v1/shoots', token);
    const list = shoots.map((s) => ({
      id: s.id,
      label: `${s.scheduled_date} · ${s.project_title} · ${s.location_name}`,
    }));
    return Response.json(list);
  } catch (e) {
    // JSON, always. An unhandled throw here renders Astro's HTML error page,
    // and the extension reads "not JSON" as "not authenticated" — so a broken
    // API would tell the user to reconnect, which cannot possibly help.
    const status = e instanceof ApiError ? e.status : 502;
    const error = errorMessage(
      e,
      context.locals.session.locale,
      studioApiFor(context.locals.session.locale).shootsFailed,
    );
    return Response.json({ error }, { status });
  }
}
