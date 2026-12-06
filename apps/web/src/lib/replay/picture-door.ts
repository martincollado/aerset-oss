// SPDX-License-Identifier: AGPL-3.0-or-later
import { API_URL, devAuthBypassActive } from '@/lib/config';

/**
 * THE DOORS a flight's pictures are fetched and matched through (2026-10-01).
 *
 * `addresses.ts` says why they exist: the API's `/v1/…` paths are not reachable
 * from the studio's origin and the browser holds no bearer. These forward with
 * the caller's session (the studio) or with nothing but the link's token (a
 * shared flight), and they pass the API's answer through: the status, the image
 * and its `no-store`. A refusal comes back as `{ error }` with the API's own
 * sentence, already in the reader's language.
 *
 * The ids are checked for SHAPE only — whether one names a picture of this
 * studio is the API's question, and it answers 404 either way.
 */

export const UUID_SHAPE = /^[0-9a-f-]{36}$/i;

const DEV_BYPASS = 'dev-bypass-token';

function bearer(token: string | null | undefined): Record<string, string> {
  const value = token ?? (devAuthBypassActive ? DEV_BYPASS : null);
  return value ? { Authorization: `Bearer ${value}` } : {};
}

/** An image from the API, passed through with its type and never cached. */
export async function forwardImage(path: string, token?: string | null): Promise<Response> {
  const res = await fetch(`${API_URL}${path}`, { headers: bearer(token) });
  if (!res.ok) return new Response(null, { status: res.status === 404 ? 404 : 502 });
  return new Response(res.body, {
    status: 200,
    headers: {
      'Content-Type': res.headers.get('content-type') ?? 'application/octet-stream',
      'Cache-Control': 'no-store',
    },
  });
}

/** The sentence of an API refusal, or `fallback`. */
async function detailOf(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === 'string') return body.detail;
  } catch {
    /* not JSON */
  }
  return fallback;
}

/** A write, forwarded: JSON on success, `{ error }` with the API's sentence on a refusal. */
export async function forwardWrite(
  path: string,
  init: { method: 'POST' | 'DELETE'; body?: FormData },
  token: string | null | undefined,
  fallback: string,
): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers: bearer(token) });
  } catch {
    return Response.json({ error: fallback }, { status: 502 });
  }
  if (res.status === 204) return new Response(null, { status: 204 });
  if (res.ok) return Response.json(await res.json(), { status: res.status });
  const status = res.status >= 500 ? 502 : res.status;
  return Response.json({ error: await detailOf(res, fallback) }, { status });
}
