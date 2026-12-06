// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEV_BYPASS_TOKEN } from '@/lib/api';
import { API_URL, devAuthBypassActive } from '@/lib/config';

/**
 * «Rodando»'s premium voice (#341, wave D): the three doors of the island on the
 * web's own origin (`connect-src 'self'`), forwarding to `/v1/live/voice*` with the
 * session's token. They decide nothing: the API's status and body travel back as
 * they came — a 402/429/503 is what tells the island to use the system voice, and
 * the island needs the problem's `code`, so the body is not rewritten. A dead API is
 * 502 with no body, the same signal as `rodando.ts`.
 */
export const NO_STORE = { 'Cache-Control': 'no-store' };

export async function forward(
  path: string,
  token: string | null | undefined,
  init: { method: string; body?: BodyInit; json?: boolean },
): Promise<Response> {
  const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const headers: Record<string, string> = {};
  if (bearer) headers.Authorization = `Bearer ${bearer}`;
  if (init.json) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { method: init.method, headers, body: init.body });
  } catch {
    return new Response(null, { status: 502, headers: NO_STORE });
  }
  const out = new Headers(NO_STORE);
  for (const name of [
    'content-type',
    'retry-after',
    'x-voice-model',
    'x-voice-cached',
    'x-voice-audio-ms',
    'x-voice-remaining-s',
  ]) {
    const value = res.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(res.body, { status: res.status, headers: out });
}
