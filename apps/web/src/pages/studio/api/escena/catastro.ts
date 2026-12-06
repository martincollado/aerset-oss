// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { ApiError, api, type SceneCadastre } from '@/lib/api';

/**
 * The Catastro's building heights for a 3D view (#303), asked AFTER the view is
 * interactive: `?shoot=<uuid>` for the shoot's view, `?flight=<uuid>` for the
 * analysis screen's. The browser holds no bearer and the CSP is
 * `connect-src 'self'`, so the view asks here and this asks the API with the
 * session's token (the shape of `studio/api/trafico.ts`).
 *
 * The API's body as it comes, `no-store`; a 404 stays a 404 and anything else is
 * **502 with no body**, which the view says as «no hemos podido leer las alturas
 * del Catastro» and keeps drawing OpenStreetMap — never as a street with no
 * buildings. The id is checked for SHAPE before it goes into a path.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const GET: APIRoute = async ({ locals, url }) => {
  const headers = { 'Cache-Control': 'no-store' };
  const shoot = url.searchParams.get('shoot');
  const flight = url.searchParams.get('flight');
  const path =
    shoot && UUID.test(shoot)
      ? `/v1/shoots/${shoot}/scene/catastro`
      : flight && UUID.test(flight)
        ? `/v1/flights/${flight}/scene/catastro`
        : null;
  if (!path) return new Response(null, { status: 400, headers });
  try {
    return Response.json(await api.get<SceneCadastre>(path, locals.session.token), { headers });
  } catch (error) {
    const status = error instanceof ApiError && error.status === 404 ? 404 : 502;
    return new Response(null, { status, headers });
  }
};
