// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api, occurrenceQuery } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * THE STUDIO'S OCCURRENCE REPORTS as CSV (issue #239, F3).
 *
 * Same server-side proxy as the logbook's next door, streamed and never read
 * into a string, and with **the four filters carried through untouched** — the
 * same query string the listing was rendered with. That is the whole reason
 * this address takes a query at all: the file and the table have to describe
 * the same rows, and the only way to be sure is that the narrowing is written
 * once and travels.
 *
 * ## The file is composed FOR WHOEVER ASKS
 *
 * Each line is projected for the caller by `routes/occurrences.py`: a colleague
 * who is neither the author nor the handler gets the same twenty-one first
 * columns and empty ones after them, with `identified` saying which. So this
 * proxy adds nothing and must not: the session token it forwards is what
 * decides what the file says.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);

  const params = context.url.searchParams;
  const query = occurrenceQuery({
    since: params.get('since'),
    until: params.get('until'),
    status: params.get('status'),
    section: params.get('section'),
  });

  const upstream = await api.raw(`/v1/occurrences/export.csv${query}`, token);

  if (!upstream.ok) {
    // The API refuses an empty history and a filter that caught nothing with a
    // sentence of its own, and it is a better sentence than ours — it says
    // which of the two happened and what to do. Ours is the fallback for a
    // failure that carries no body.
    const detail = await upstream
      .clone()
      .json()
      .then((body: unknown) =>
        // Only a SENTENCE is passed on: FastAPI's 422 carries a list of
        // Pydantic's English there, and `String()` of it is «[object Object]».
        typeof body === 'object' &&
        body !== null &&
        typeof (body as { detail?: unknown }).detail === 'string'
          ? (body as { detail: string }).detail
          : null,
      )
      .catch(() => null);
    return new Response(detail ?? t.occurrenceHistoryFailed, {
      status: upstream.status,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      'Content-Type': 'text/csv; charset=utf-8',
      'Content-Disposition':
        upstream.headers.get('content-disposition') ??
        `attachment; filename="${t.occurrenceHistoryFilename}"`,
      'Cache-Control': 'no-store',
      // Kept from the upstream response for the same reason it is set there: an
      // intermediate proxy that buffers turns the stream into one delivery at
      // the end, which is what this whole path exists to avoid.
      'X-Accel-Buffering': 'no',
    },
  });
}
