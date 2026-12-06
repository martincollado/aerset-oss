// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEV_BYPASS_TOKEN } from '@/lib/api';
import { API_URL, devAuthBypassActive } from '@/lib/config';

/**
 * The media library's doors on the web's own origin (ADR-060, epic #383).
 *
 * They decide nothing: the API's status and body travel back as they came — a 402
 * of the storage quota carries its `code`, its sentence and `upgradable`, and the
 * island prints them. A dead API is 502 with no body. **No byte of a photo or a
 * video passes through here in stg or pro**: the browser uploads to and downloads
 * from GCS directly. The only exception is the LOCAL door (`local/*`), which the API
 * refuses outside `ENVIRONMENT=local`.
 */
export const NO_STORE = { 'Cache-Control': 'no-store' };
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function bad(status = 400): Response {
  return new Response(null, { status, headers: NO_STORE });
}

export async function forward(
  path: string,
  token: string | null | undefined,
  init: {
    method: string;
    body?: BodyInit;
    json?: boolean;
    headers?: Record<string, string>;
  },
): Promise<Response> {
  const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const headers: Record<string, string> = { ...(init.headers ?? {}) };
  if (bearer) headers.Authorization = `Bearer ${bearer}`;
  if (init.json) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method: init.method,
      headers,
      body: init.body,
      redirect: 'manual',
    });
  } catch {
    return new Response(null, { status: 502, headers: NO_STORE });
  }
  const out = new Headers(NO_STORE);
  for (const name of ['content-type', 'retry-after', 'range', 'content-disposition']) {
    const value = res.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(res.body, { status: res.status, headers: out });
}
