// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { forwardImage, UUID_SHAPE } from '@/lib/replay/picture-door';

/** One embedded photo of the record, behind the session. See `picture-door.ts`. */
export async function GET(context: APIContext): Promise<Response> {
  const { id, photo } = context.params;
  if (!UUID_SHAPE.test(id ?? '') || !UUID_SHAPE.test(photo ?? '')) {
    return new Response(null, { status: 404 });
  }
  return forwardImage(`/v1/flights/${id}/photos/${photo}`, context.locals.session.token);
}
