// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward, UUID } from './_forward';

/** Delete an original and its poster (rows, COMMIT, bucket — the API's order). */
export const DELETE: APIRoute = ({ locals, params }) => {
  if (!UUID.test(params.id ?? '')) return bad();
  return forward(`/v1/media/${params.id}`, locals.session.token, { method: 'DELETE' });
};
