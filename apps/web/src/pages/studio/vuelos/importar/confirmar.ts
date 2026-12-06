// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, confirmImportJob, type Flight } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The flight is created, and **only here does anything get written**.
 *
 * One handler for the two paths on purpose. With a `job` it confirms the DJI
 * read, so the API can attach the telemetry it parked with the job; without one
 * it is a plain `POST /v1/flights` carrying the `log` block, which is what the
 * logbook form has always sent for a CSV. The island does not have to know which
 * of the two it is holding — it sends the same body either way, and the presence
 * of the job is the whole difference.
 */
export async function POST(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'flightImport');
  const jobId = context.url.searchParams.get('job');
  let body: unknown;
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ detail: copy.api.confirmFailed }, { status: 400 });
  }
  try {
    const flight = jobId
      ? await confirmImportJob(jobId, body, token)
      : await api.post<Flight>('/v1/flights', body, token);
    return Response.json(flight);
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, locale, copy.api.confirmFailed);
    return Response.json({ detail }, { status });
  }
}
