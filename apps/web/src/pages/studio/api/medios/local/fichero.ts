// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward } from '../_forward';

/**
 * LOCAL DEVELOPMENT ONLY: the "signed URL" of a laptop. The API checks the token,
 * the studio and `ENVIRONMENT=local`; anywhere else it is a 404.
 */
export const GET: APIRoute = ({ locals, url }) => {
  const q = new URLSearchParams({
    k: url.searchParams.get('k') ?? '',
    t: url.searchParams.get('t') ?? '',
    m: url.searchParams.get('m') ?? 'attachment',
  });
  return forward(`/v1/media/local/file?${q}`, locals.session.token, { method: 'GET' });
};
