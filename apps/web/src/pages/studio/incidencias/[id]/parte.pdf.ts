// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * ONE OCCURRENCE REPORT on paper (issue #239, F3).
 *
 * The server-side proxy the flight sheet next door already is, and the same
 * rule: the body is passed straight through and never read into a string.
 *
 * **The sheet is composed for whoever asks.** A colleague who is neither the
 * author nor the designated handler may download this and gets the
 * de-identified sheet WITH the line saying so — never a 404 and never a
 * silently shortened document. That decision is the API's (`report_on_paper`);
 * what this file does is forward the session that identifies the reader, so
 * there is nothing here to get wrong except reading the body, which it does not.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);
  const { id } = context.params;

  const upstream = await api.raw(`/v1/occurrences/${id}/parte.pdf`, token);

  if (!upstream.ok) {
    return new Response(t.occurrenceReportFailed, {
      status: upstream.status,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      'Content-Type': 'application/pdf',
      'Content-Disposition':
        upstream.headers.get('content-disposition') ??
        `attachment; filename="${t.occurrenceReportFilename}"`,
      'Cache-Control': 'no-store',
      'X-Accel-Buffering': 'no',
    },
  });
}
