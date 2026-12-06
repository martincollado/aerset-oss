// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { toRow } from '@/components/flights/rows';
import { ApiError, api, type Flight } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The logbook, re-read.
 *
 * It exists so that saving a flight does not end in `window.location.reload()`:
 * the island asks for the list again and paints the new row where it belongs,
 * with its telemetry tag and its way into the replay. A reload would throw away
 * the proposal, the scroll position and the file the person just uploaded.
 *
 * The rows are shaped by `components/flights/rows.ts`, on the SERVER, so that
 * whether the API already publishes `has_telemetry` is answered in exactly one
 * place for both this handler and the page that renders the first list.
 */

export async function GET(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  try {
    const flights = await api.get<Flight[]>('/v1/flights', token);
    return Response.json(flights.map(toRow));
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, locale, copyFor(locale, 'flightImport').api.listFailed);
    return Response.json({ detail }, { status });
  }
}
