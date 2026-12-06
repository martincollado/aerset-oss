// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { getSession } from '@/lib/session';

/**
 * A project's frames: listing and creating.
 *
 * A proxy and not a direct call, by the repo's rule: the browser never talks to
 * the API. `getSession` by hand because `locals.session` is only filled in by
 * the middleware under `/studio`.
 */
async function token(context: APIContext): Promise<string | null> {
  return (await getSession(context))?.token ?? null;
}

function problema(e: unknown): Response {
  const status = e instanceof ApiError ? e.status : 502;
  const detail = errorMessage(e, 'es', 'Error inesperado');
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

export async function GET(context: APIContext): Promise<Response> {
  const t = await token(context);
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    const d = await api.get(`/v1/projects/${context.params.projectId}/storyboard`, t);
    return Response.json(d);
  } catch (e) {
    return problema(e);
  }
}

export async function POST(context: APIContext): Promise<Response> {
  const t = await token(context);
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    const d = await api.post(
      `/v1/projects/${context.params.projectId}/storyboard`,
      await context.request.json(),
      t,
    );
    return Response.json(d, { status: 201 });
  } catch (e) {
    return problema(e);
  }
}
