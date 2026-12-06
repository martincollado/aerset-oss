// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';

/**
 * The photo of a spot.
 *
 * The bucket is not public: the API is what decides. This only forwards it as a
 * stream, without loading it into memory — these are files of megabytes and the
 * Astro server serves everybody at once.
 *
 * It is cached for a year because the key carries a uuid and its content NEVER
 * changes: replacing a photo creates another key. Without this, every opening of
 * the panel downloads the whole photos from the bucket again, and the platform
 * pays for that on every visit.
 */
export async function GET(context: APIContext): Promise<Response> {
  const res = await fetch(`${API_URL}/v1/public/spots/photos/${context.params.id}`);
  if (!res.ok) return new Response('No disponible', { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'application/octet-stream',
      'Cache-Control': 'public, max-age=31536000, immutable',
    },
  });
}
