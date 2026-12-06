// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { ApiError, api, type FlightScene } from '@/lib/api';

/**
 * The zones and the take-off terrain of a recorded flight's square, for the
 * analysis screen's 3D view (#303).
 *
 * ## Why a route of our own, and why it is asked LATE
 *
 * The CSP is `connect-src 'self'` and the browser holds no bearer — the session is
 * a cookie and the token never leaves the server — so the view asks HERE, and this
 * asks `GET /v1/flights/{id}/scene` with the session's token. It is the traffic
 * layer's shape (`studio/api/trafico.ts`).
 *
 * It is asked only when somebody OPENS the 3D view on a computer or a tablet,
 * never when the analysis page loads: behind it are ENAIRE and Open-Meteo, and a
 * phone —which by the owner's rule never draws 3D— must never spend either.
 *
 * ## What it answers
 *
 * The API's body as it comes, `no-store` (the take-off point of a movement record
 * is where somebody was). A 404 stays a 404 — «this flight has no telemetry» is a
 * state, not a failure —, and anything else is **502 with no body**, which the view
 * says as «no hemos podido leer las zonas» and never as an empty sky.
 *
 * The id is checked for SHAPE before it goes into a path: it is a query parameter
 * a person can edit, and a value with a `/` in it would be a request to another
 * route of the API with this person's token.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const GET: APIRoute = async ({ locals, url }) => {
  const flight = url.searchParams.get('flight') ?? '';
  const headers = { 'Cache-Control': 'no-store' };
  if (!UUID.test(flight)) return new Response(null, { status: 400, headers });
  try {
    const body = await api.get<FlightScene>(`/v1/flights/${flight}/scene`, locals.session.token);
    return Response.json(body, { headers });
  } catch (error) {
    // A 402 (issue #306: the flight's 3D view is not in this plan) stays a 402
    // too: it is a plan, not an outage, and a 502 would read as «the zones could
    // not be read». The analysis screen shows the plan's notice before ever
    // asking, so this is the second news and not the first.
    const status =
      error instanceof ApiError && (error.status === 404 || error.status === 402)
        ? error.status
        : 502;
    return new Response(null, { status, headers });
  }
};
