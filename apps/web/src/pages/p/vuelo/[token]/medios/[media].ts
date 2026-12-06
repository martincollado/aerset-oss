// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { forwardImage, UUID_SHAPE } from '@/lib/replay/picture-door';

/** A card's thumbnail of a SHARED flight, only when the link carries the photos. */
export async function GET(context: APIContext): Promise<Response> {
  const { token, media } = context.params;
  if (!token || !UUID_SHAPE.test(media ?? '')) return new Response(null, { status: 404 });
  return forwardImage(`/v1/public/replay/${encodeURIComponent(token)}/media/${media}/thumb`, null);
}
