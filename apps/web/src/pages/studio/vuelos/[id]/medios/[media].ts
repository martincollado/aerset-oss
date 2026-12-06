// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { copyFor } from '@/lib/i18n/messages';
import { forwardImage, forwardWrite, UUID_SHAPE } from '@/lib/replay/picture-door';

/** One matched file of the card: its thumbnail (GET) and «Quitar» (DELETE). */
export async function GET(context: APIContext): Promise<Response> {
  const { id, media } = context.params;
  if (!UUID_SHAPE.test(id ?? '') || !UUID_SHAPE.test(media ?? '')) {
    return new Response(null, { status: 404 });
  }
  return forwardImage(`/v1/flights/${id}/media/${media}/thumb`, context.locals.session.token);
}

export async function DELETE(context: APIContext): Promise<Response> {
  const { id, media } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightMedia');
  if (!UUID_SHAPE.test(id ?? '') || !UUID_SHAPE.test(media ?? '')) {
    return Response.json({ error: copy.removeFailed }, { status: 404 });
  }
  return forwardWrite(
    `/v1/flights/${id}/media/${media}`,
    { method: 'DELETE' },
    context.locals.session.token,
    copy.removeFailed,
  );
}
