// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { api, type ShootTraffic } from '@/lib/api';

/**
 * The visible air traffic around a shoot, for the map's toggle (#296).
 *
 * ## Why a route of our own and not adsb.lol, and not the API
 *
 * The CSP is `connect-src 'self'`, so the browser can reach neither a third
 * party nor the API; and the browser holds no bearer — the session is a cookie
 * and the token never leaves the server. So the map asks HERE, this reads the
 * session and asks `GET /v1/shoots/{id}/traffic`, and the API is the only one
 * that talks to adsb.lol, behind its cache and its brakes.
 *
 * ## What it answers
 *
 * The API's body as it comes, with `no-store`: it is ten seconds deep and a
 * cache in between would be drawing old positions. A failure is **502 and no
 * body**, which the map says as «no hemos podido consultar el tráfico» — never as
 * an empty list, which would read as an empty sky.
 *
 * The shoot id is checked for SHAPE before it is put in a path: it is a query
 * parameter a person can edit, and a value with a `/` in it would be a request
 * to another route of the API with this person's token.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const GET: APIRoute = async ({ locals, url }) => {
  const shoot = url.searchParams.get('shoot') ?? '';
  if (!UUID.test(shoot)) return new Response(null, { status: 400 });
  try {
    const body = await api.get<ShootTraffic>(`/v1/shoots/${shoot}/traffic`, locals.session.token);
    return Response.json(body, { headers: { 'Cache-Control': 'no-store' } });
  } catch {
    return new Response(null, { status: 502, headers: { 'Cache-Control': 'no-store' } });
  }
};
