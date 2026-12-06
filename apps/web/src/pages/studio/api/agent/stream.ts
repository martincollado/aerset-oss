// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { API_URL } from '@/lib/config';
import type { Locale } from '@/lib/i18n';
import { formErrorsFor, studioApiFor } from '@/lib/i18n/messages';
import { validationIssues, validationSentence } from '@/lib/validation-issues';

/**
 * The refusal body passed on as it came — except FastAPI's own 422, whose
 * `detail` is a list of Pydantic's English: that one is replaced by the
 * sentence `errorMessage` would say (2026-10-02 sweep), so the panel never
 * prints «Input should be…» or «[object Object]».
 */
function humanProblem(raw: string, locale: Locale): string {
  try {
    const problem = JSON.parse(raw) as { detail?: unknown };
    const issues = validationIssues(problem?.detail);
    if (!issues) return raw;
    return JSON.stringify({
      ...problem,
      detail: validationSentence(issues, formErrorsFor(locale)),
    });
  } catch {
    return raw;
  }
}

/**
 * The streamed chat turn, piped through.
 *
 * Same boundary as every other studio route — the browser talks to us, the
 * session token never leaves the server — but this one cannot use `api.post`:
 * that helper buffers the whole body, and the entire point here is that the
 * bytes reach the browser as the model produces them. So the upstream
 * `Response.body` (a ReadableStream) is handed straight to the client.
 *
 * Errors before the stream opens (the 402 plan gate above all) come back from
 * the API as plain JSON with their status — passed through untouched so the
 * panel can tell "you hit your monthly cap" apart from "something broke".
 *
 * ## And `x-request-id` travels with them (issue #168, H12)
 *
 * The API puts that header on every reply it writes (`RequestLogMiddleware`),
 * and it is the whole point of it: one string somebody can paste into a ticket
 * and land on their own log line. This proxy used to build a brand new
 * `Response` carrying only `Content-Type`, so the identifier died here — and it
 * died precisely on the replies that need it, the 402 of the monthly cap and
 * whatever 500 sits behind "el asistente no está disponible".
 *
 * It is COPIED, never invented: this process does not mint request ids, so an
 * absent header means the reply came from somewhere that never had one and the
 * honest thing is to send nothing rather than a number that matches no line.
 */
const REQUEST_ID = 'x-request-id';

/** The upstream identifier, as a headers object, or nothing at all. */
function requestIdDe(upstream: Response): Record<string, string> {
  const id = upstream.headers.get(REQUEST_ID);
  return id ? { [REQUEST_ID]: id } : {};
}

export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);

  let body: { message?: string; session_id?: string };
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: t.badRequest }, { status: 400 });
  }

  const upstream = await fetch(`${API_URL}/v1/agent/chat/stream`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      message: (body.message ?? '').trim(),
      session_id: body.session_id ?? null,
    }),
  });

  if (!upstream.ok || !upstream.body) {
    const detail = humanProblem(
      await upstream.text().catch(() => ''),
      context.locals.session.locale,
    );
    return new Response(detail || JSON.stringify({ error: t.streamUnavailable }), {
      status: upstream.status || 502,
      headers: { 'Content-Type': 'application/json', ...requestIdDe(upstream) },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      // And so that no intermediate proxy turns it into a single delivery.
      'X-Accel-Buffering': 'no',
      // On the good path too: a turn that cuts off mid-stream is investigated
      // with the same identifier as one that never even opened.
      ...requestIdDe(upstream),
    },
  });
}
