// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * HOJA DE VUELO for one flight (issue #241, phase 1).
 *
 * Server-side proxy, like `rodajes/[id]/dossier.ts` and for the same reasons:
 * the browser holds no token and never talks to the API, `api.raw` returns the
 * response unparsed —this is not JSON— and only the body is forwarded on.
 *
 * It is a GET and a plain link on purpose, not a form nor a React island: the
 * browser then treats it as a download of the old school, the file lands on the
 * device and can be opened later with no coverage. A client-side `fetch` with a
 * Blob would do the same with more pieces and no progress bar.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);
  const { id } = context.params;

  const upstream = await api.raw(`/v1/flights/${id}/sheet`, token);

  if (!upstream.ok) {
    // A failure here must not end up as a zero-byte PDF the operator only
    // discovers on opening it: better a page that says what happened.
    return new Response(t.flightSheetFailed, {
      status: upstream.status,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      'Content-Type': 'application/pdf',
      // The API sets the real, dated filename; this fallback is localized so a
      // download that reaches it is named in the reader's language.
      'Content-Disposition':
        upstream.headers.get('content-disposition') ??
        `attachment; filename="${t.flightSheetFilename}"`,
      'Cache-Control': 'no-store',
    },
  });
}
