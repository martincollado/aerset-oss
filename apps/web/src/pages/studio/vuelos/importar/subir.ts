// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, importFlightLogs } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The records go up. **The browser never talks to the API**, so this is the
 * door: it takes the multipart from the island, forwards it with the caller's
 * session token and answers the verdict the API gave for each FILE — a job to
 * poll (DJI), the proposal itself (Litchi, Airdata) or that one file's refusal.
 *
 * ## One request for the whole batch, and it is 56a's route that decides that
 *
 * `POST /v1/flights/import/batch` exists because a card comes back from a shoot
 * with a dozen records on it and partial success is the NORMAL case. Sending one
 * request per file would work and would be worse in the way that matters: each
 * one waits on its own round trip, and a refusal of the eleventh tells you
 * nothing about the ten already parked. The API answers 200 with a list in the
 * ORDER of the request, and the island lines the verdicts up against the rows
 * somebody dropped.
 *
 * The single-file route is untouched and still serves the logbook's
 * no-JavaScript CSV form. Two routes, two shapes, and this handler only speaks
 * the batch one.
 *
 * **Nothing but the files travels.** Until 2026-09-09 a `consent` field rode
 * along and the API refused a `.txt` without it; ADR-026's amendment 3 retired
 * it, so this handler forwards the multipart and nothing else.
 */
export async function POST(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'flightImport');
  const form = await context.request.formData();
  // `getAll`, because a batch is several fields with ONE name. Reading `get`
  // here would silently upload the first record and drop eleven.
  const files = form.getAll('files').filter((f): f is File => f instanceof File && f.size > 0);
  if (files.length === 0) {
    return Response.json({ detail: copy.api.notAFile }, { status: 400 });
  }
  try {
    return Response.json(await importFlightLogs(files, token));
  } catch (e) {
    // JSON always: an unhandled throw renders Astro's HTML error page, and the
    // island would read «not JSON» as a session that expired.
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, locale, copy.api.uploadFailed);
    return Response.json({ detail }, { status });
  }
}
