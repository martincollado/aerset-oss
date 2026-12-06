// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward, UUID } from '../../_forward';

/**
 * LOCAL DEVELOPMENT ONLY: the "resumable session" of a laptop, where there is no
 * GCS. The chunk is forwarded with its `Content-Range` to the API's dev door, which
 * answers 404 outside `ENVIRONMENT=local` — so in stg and pro this path is dead and
 * no media byte crosses a pod (ADR-060).
 */
export const PUT: APIRoute = async ({ locals, params, request }) => {
  if (!UUID.test(params.id ?? '')) return bad();
  const range = request.headers.get('content-range');
  return forward(`/v1/media/uploads/${params.id}/local`, locals.session.token, {
    method: 'PUT',
    body: await request.arrayBuffer(),
    headers: range ? { 'Content-Range': range } : {},
  });
};
