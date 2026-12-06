// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * MANUAL DE VUELO download for the shoot (issue #107, renamed in #235).
 *
 * This route's file is still called `dossier.ts` and the address is still
 * `/dossier`: they are identifiers, and an address somebody has saved does not
 * break over a change of label. What changes is the name of the document —the
 * one read on the cover, in the footer and in the name of the downloaded file—
 * and that is the surface the issue talks about.
 *
 * Server-side proxy, like the rest: the browser holds no token and never talks
 * to the API. `api.raw` returns the response unparsed —this is not JSON— and
 * here only the body is forwarded on with its headers.
 *
 * It is a GET and a plain link on purpose, not a form nor a React island: that
 * way the browser treats it as a download of the old school, the file lands on
 * the device and can be opened out in the field with no coverage, which is where
 * it is going to be used. A client-side `fetch` with a Blob would have done the
 * same with more pieces and with no progress bar.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);
  const { id } = context.params;

  const upstream = await api.raw(`/v1/shoots/${id}/dossier`, token);

  if (!upstream.ok) {
    // A failure here cannot end up as a zero-byte PDF the operator only
    // discovers on opening it: better a page that says what has happened.
    return new Response(t.manualFailed, {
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
        upstream.headers.get('content-disposition') ?? `attachment; filename="${t.manualFilename}"`,
      'Cache-Control': 'no-store',
    },
  });
}
