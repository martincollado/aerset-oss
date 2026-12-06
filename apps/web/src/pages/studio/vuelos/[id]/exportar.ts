// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { flightExport } from '@/lib/api';
import { copyFor } from '@/lib/i18n/messages';
import { isExportFormat } from '@/lib/replay/share';

/**
 * ONE FLIGHT AS A FILE — CSV, GPX, KML or GeoJSON (issue #248).
 *
 * Server-side proxy, exactly like `hoja.ts` beside it and for the same reasons:
 * the browser holds no token and never talks to the API, `api.raw` returns the
 * response unparsed —none of the four is JSON— and only the body is forwarded
 * on, as a stream, so a long flight never lands whole in this process's memory.
 *
 * It is a GET and a plain link, not a `fetch` into a Blob: the browser then
 * treats it as a download of the old school, the file lands on the device and it
 * can be opened later with no coverage.
 *
 * ## The format is checked HERE and not in a template string
 *
 * `export.${format}` interpolated straight from the address would let a query
 * parameter write the path of the upstream call. `isExportFormat` is the whole
 * of the guard and it is an allow-list of four: anything else is a 400 with a
 * sentence, never a request.
 */
export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const locale = context.locals.session.locale;
  const copy = copyFor(locale, 'flightExport');
  const { id } = context.params;
  const format = context.url.searchParams.get('formato') ?? '';

  if (!isExportFormat(format)) {
    return new Response(copy.failed, {
      status: 400,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  const upstream = await flightExport(String(id), format, token);

  if (!upstream.ok) {
    // A failure must not end up as a zero-byte file the operator only discovers
    // on opening it: better a page that says what happened. Same decision as
    // `hoja.ts`.
    return new Response(copy.failed, {
      status: upstream.status,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      // The API knows what it built; this never re-types it. A guess here would
      // be a `text/csv` label on a KML the day the API changes what it serves.
      'Content-Type': upstream.headers.get('content-type') ?? 'application/octet-stream',
      // The API sets the real, dated filename. The fallback names the format and
      // nothing else — a flight's own name is what the person wrote on it and it
      // does not belong in a header composed here.
      'Content-Disposition':
        upstream.headers.get('content-disposition') ?? `attachment; filename="flight.${format}"`,
      'Cache-Control': 'no-store',
    },
  });
}
