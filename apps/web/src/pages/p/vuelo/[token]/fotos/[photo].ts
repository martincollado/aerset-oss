// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { forwardImage, UUID_SHAPE } from '@/lib/replay/picture-door';

/** An embedded photo of a SHARED flight, under the link's token and nothing else. */
export async function GET(context: APIContext): Promise<Response> {
  const { token, photo } = context.params;
  if (!token || !UUID_SHAPE.test(photo ?? '')) return new Response(null, { status: 404 });
  return forwardImage(`/v1/public/replay/${encodeURIComponent(token)}/photos/${photo}`, null);
}
