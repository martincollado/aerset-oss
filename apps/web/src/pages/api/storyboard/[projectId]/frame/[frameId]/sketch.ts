// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { getSession } from '@/lib/session';

/**
 * The sketch: asking for it (POST) and seeing it (GET).
 *
 * The GET forwards the bytes as a stream, like a spot's photo. What it does NOT
 * inherit from it is the one-year cache: that key carries a fresh uuid on every
 * upload, and this one is REUSED on regenerating — a year of immutability would
 * show the old sketch for ever.
 */
export async function POST(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    const d = await api.post(`/v1/storyboard/${context.params.frameId}/sketch`, {}, t);
    return Response.json(d);
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, 'es', 'No se pudo generar el boceto');
    // `upgradable` travels all the way to the browser: it is what decides
    // whether the board offers «ver planes» or sends to Soporte. Keeping only
    // the `detail` —as it did before— leaves the client with a cap message and
    // no way out, which is half the failure issue #65 goes after.
    const upgradable = e instanceof ApiError ? e.upgradable : undefined;
    return new Response(JSON.stringify({ detail, upgradable }), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }
}

export async function GET(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  const res = await api.raw(`/v1/storyboard/${context.params.frameId}/sketch`, t);
  if (!res.ok) return new Response('No disponible', { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'image/jpeg',
      'Cache-Control': 'private, max-age=60',
    },
  });
}
