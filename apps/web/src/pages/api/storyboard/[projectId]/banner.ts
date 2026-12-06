// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { getSession } from '@/lib/session';

/**
 * A storyboard's banner, seen (#311). Drawing it is a form on the storyboards
 * screen (PRG), so this door only serves the bytes — through the API, which
 * stamps the watermark the plan asks for. The address carries `?v=` with the
 * drawing's date, so a short private cache never shows the previous one.
 */
export async function GET(context: APIContext): Promise<Response> {
  const t = (await getSession(context))?.token;
  if (!t) return new Response('No autorizado', { status: 401 });
  const res = await api.raw(`/v1/projects/${context.params.projectId}/storyboard/banner`, t);
  if (!res.ok) return new Response('No disponible', { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'image/jpeg',
      'Cache-Control': 'private, max-age=300',
    },
  });
}
