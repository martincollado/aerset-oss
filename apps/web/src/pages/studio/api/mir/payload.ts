// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, type Location, type Shoot, type Tenant } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { studioApiFor } from '@/lib/i18n/messages';
import { buildMirPayload } from '@/lib/mir';

/**
 * The MIR communication payload for one shoot, for the Aerset extension.
 *
 * Authorised by the middleware: either the studio session cookie or the
 * extension's own `aex_` credential. `locals.session.token` carries whichever
 * one it was and the API resolves both.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const shootId = context.url.searchParams.get('shoot');
  if (!shootId) return Response.json({ error: 'missing shoot' }, { status: 400 });

  try {
    const shoot = await api.get<Shoot>(`/v1/shoots/${shootId}`, token);
    const [location, tenant] = await Promise.all([
      api.get<Location>(`/v1/locations/${shoot.location_id}`, token).catch(() => null),
      api.get<Tenant>('/v1/tenant', token).catch(() => null),
    ]);
    const payload = buildMirPayload({
      shoot,
      location,
      tenant,
      sessionEmail: context.locals.session.email,
    });
    return Response.json(payload);
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(
      e,
      context.locals.session.locale,
      studioApiFor(context.locals.session.locale).payloadFailed,
    );
    return Response.json({ error: detail }, { status });
  }
}
