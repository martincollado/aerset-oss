// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward, UUID } from '../../_forward';

/**
 * Finish an upload. The body is the client-drawn POSTER only (≤256 KiB, multipart):
 * the original is already in the bucket and the API reads its real size there.
 */
const MAX_BODY_BYTES = 300 * 1024;

export const POST: APIRoute = async ({ locals, params, request }) => {
  if (!UUID.test(params.id ?? '')) return bad();
  if (Number(request.headers.get('content-length') ?? '0') > MAX_BODY_BYTES) return bad(413);
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    form = new FormData();
  }
  return forward(`/v1/media/uploads/${params.id}/complete`, locals.session.token, {
    method: 'POST',
    body: form,
  });
};
