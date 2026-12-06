// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';

/**
 * One thumbnail the record carried embedded, while the proposal is still a
 * proposal.
 *
 * The bytes are streamed rather than loaded whole, like a spot's photo and the
 * storyboard sketch. **`private` cache and nothing else**: these are the frames
 * of somebody's flight, they belong to a job that has written nothing yet, and
 * they must not sit in a shared cache — the `id` is the only thing in the URL
 * and it names a photo inside a job that the session already owns.
 */
export async function GET(context: APIContext): Promise<Response> {
  const { token } = context.locals.session;
  const job = context.url.searchParams.get('job');
  const id = context.url.searchParams.get('id');
  if (!job || !id) return new Response(null, { status: 400 });
  const path = `/v1/flights/import/${encodeURIComponent(job)}/photo/${encodeURIComponent(id)}`;
  const res = await api.raw(path, token);
  if (!res.ok) return new Response(null, { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'image/jpeg',
      'Cache-Control': 'private, max-age=60',
    },
  });
}
