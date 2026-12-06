// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward, NO_STORE } from './voz/_forward';

/**
 * «Rodando»'s pre-flight video (#370): the island's door to the API.
 *
 * The CSP is `connect-src 'self'` and the browser holds no bearer, so the island
 * asks HERE and this asks the API with the session's token — the same reason as
 * `rodando.ts` beside it. It adds nothing and decides nothing: the API's status and
 * body travel back as they came (a 402 of the assistant's quota, a 409 of an ended
 * session, a 422 with the server's sentence), and a dead API is 502 with no body.
 *
 * - `POST ?shoot=&session=` → the multipart upload (`video`, `duration_ms`,
 *   `frames`, `frame_t_ms`), forwarded as it came: the browser set its boundary and
 *   the API validates every field.
 * - `GET ?shoot=&session=` → the session's videos (polled while a reading runs).
 * - `GET ?shoot=&video=&frame=` → one keyframe, streamed with the API's type.
 * - `DELETE ?shoot=&video=` → the video and its reading go.
 *
 * Ids are checked for SHAPE before they go into a path — a value with a `/` would
 * be a request to another API route with this person's token.
 */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The largest body this door buffers: the server's 48 MiB clip, four 160 KiB
 * frames and the multipart framing. Past it the API would refuse anyway, so the
 * bytes are not read into memory first.
 */
const MAX_BODY_BYTES = 52 * 1024 * 1024;

function bad(status = 400): Response {
  return new Response(null, { status, headers: NO_STORE });
}

function ids(url: URL, ...names: string[]): string[] | null {
  const out: string[] = [];
  for (const name of names) {
    const value = url.searchParams.get(name) ?? '';
    if (!UUID.test(value)) return null;
    out.push(value);
  }
  return out;
}

export const GET: APIRoute = ({ locals, url }) => {
  const token = locals.session.token;
  if (url.searchParams.has('frame')) {
    const got = ids(url, 'shoot', 'video', 'frame');
    if (!got) return bad();
    const [shoot, video, frame] = got;
    return forward(`/v1/shoots/${shoot}/preflight-videos/${video}/frames/${frame}`, token, {
      method: 'GET',
    });
  }
  const got = ids(url, 'shoot', 'session');
  if (!got) return bad();
  const [shoot, session] = got;
  return forward(`/v1/shoots/${shoot}/sessions/${session}/preflight-videos`, token, {
    method: 'GET',
  });
};

export const POST: APIRoute = async ({ locals, request, url }) => {
  const got = ids(url, 'shoot', 'session');
  if (!got) return bad();
  const [shoot, session] = got;
  const length = Number(request.headers.get('content-length') ?? '0');
  if (length > MAX_BODY_BYTES) return bad(413);
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return bad();
  }
  return forward(`/v1/shoots/${shoot}/sessions/${session}/preflight-videos`, locals.session.token, {
    method: 'POST',
    body: form,
  });
};

export const DELETE: APIRoute = ({ locals, url }) => {
  const got = ids(url, 'shoot', 'video');
  if (!got) return bad();
  const [shoot, video] = got;
  return forward(`/v1/shoots/${shoot}/preflight-videos/${video}`, locals.session.token, {
    method: 'DELETE',
  });
};
