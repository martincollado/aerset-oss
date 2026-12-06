// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * THE WHOLE LOGBOOK as CSV (issue #241, phase 2).
 *
 * Same server-side proxy as the flight sheet next door, with one difference
 * that is the whole point: **`upstream.body` is passed straight through as a
 * stream and is never read into a string.** The API writes the file with a
 * server-side cursor precisely so a studio with ten years of flights is not
 * held in memory anywhere; buffering it here — `await upstream.text()`, which is
 * the obvious thing to write — would undo that in the one process that sits
 * between the customer and their data.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);

  const upstream = await api.raw('/v1/flights/export.csv', token);

  if (!upstream.ok) {
    return new Response(t.logbookExportFailed, {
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
        `attachment; filename="${t.logbookExportFilename}"`,
      'Cache-Control': 'no-store',
      // Kept from the upstream response for the same reason it is set there: an
      // intermediate proxy that buffers turns the stream into one delivery at
      // the end, which is what this whole path exists to avoid.
      'X-Accel-Buffering': 'no',
    },
  });
}
