// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { DEV_BYPASS_TOKEN } from '@/lib/api';
import { API_URL, devAuthBypassActive } from '@/lib/config';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * The approach GPX, served through the session.
 *
 * Same treatment as a tenant document even though the data is communal: the
 * object lives in a bucket that is not public and is served through here, once
 * the API has checked the session. Signing a URL would make it outlive the
 * check that authorised it, and then the link IS the permission.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const res = await fetch(`${API_URL}/v1/spots/tracks/${context.params.id}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok)
    return new Response(studioApiFor(context.locals.session.locale).fileUnavailable, {
      status: res.status,
    });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'application/gpx+xml',
      'Content-Disposition': res.headers.get('content-disposition') ?? 'attachment',
      'Cache-Control': 'private, no-store',
    },
  });
}
