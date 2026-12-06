// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { getSession } from '@/lib/session';

/** Reordering: the whole list, in the order it has to end up in. */
export async function PUT(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  try {
    await api.put(
      `/v1/projects/${context.params.projectId}/storyboard/order`,
      await context.request.json(),
      t,
    );
    return new Response(null, { status: 204 });
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, 'es', 'Error inesperado');
    return new Response(JSON.stringify({ detail }), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }
}
