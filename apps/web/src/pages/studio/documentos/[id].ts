// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { DEV_BYPASS_TOKEN } from '@/lib/api';
import { API_URL, devAuthBypassActive } from '@/lib/config';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * Streams a document through the session rather than handing out a public URL.
 * A signed URL outlives the check that issued it, and these are somebody's
 * insurance policy and identity papers.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const res = await fetch(`${API_URL}/v1/documents/${context.params.id}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok)
    return new Response(studioApiFor(context.locals.session.locale).fileUnavailable, {
      status: res.status,
    });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'application/octet-stream',
      'Content-Disposition': res.headers.get('content-disposition') ?? 'inline',
      // Never let a shared cache hold another tenant's paperwork.
      'Cache-Control': 'private, no-store',
    },
  });
}
