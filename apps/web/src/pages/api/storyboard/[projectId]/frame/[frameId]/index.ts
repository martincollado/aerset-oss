// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { getSession } from '@/lib/session';

/** Editing and deleting a frame. The project rides in the web's path —even
 *  though the API does not need it— so the client builds URLs one single way. */
function problema(e: unknown): Response {
  const status = e instanceof ApiError ? e.status : 502;
  const detail = errorMessage(e, 'es', 'Error inesperado');
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

export async function PATCH(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    const d = await api.patch(
      `/v1/storyboard/${context.params.frameId}`,
      await context.request.json(),
      t,
    );
    return Response.json(d);
  } catch (e) {
    return problema(e);
  }
}

export async function DELETE(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    await api.del(`/v1/storyboard/${context.params.frameId}`, t);
    return new Response(null, { status: 204 });
  } catch (e) {
    return problema(e);
  }
}
