// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { bad, forward, UUID } from '../_forward';

/** Cancel an upload: the reservation and the half-uploaded object go. */
export const DELETE: APIRoute = ({ locals, params }) => {
  if (!UUID.test(params.id ?? '')) return bad();
  return forward(`/v1/media/uploads/${params.id}`, locals.session.token, { method: 'DELETE' });
};
