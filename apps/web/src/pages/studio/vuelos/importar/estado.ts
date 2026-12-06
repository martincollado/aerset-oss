// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, getImportJob, getImportJobs } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * How the read is going. Polled every second by the island while the keychain is
 * asked of DJI and the record is decrypted **on our machine**.
 *
 * It answers the job as it arrives, `error_code` included: which failure it was
 * is what decides the sentence the pilot reads, and that decision belongs to the
 * screen — the one that holds the catalogue — not to this handler.
 *
 * ## Two shapes, and the second is what makes a card of thirty-five bearable
 *
 * `?job=<id>` answers ONE job, as it always has. `?jobs=a,b,c` answers `{ jobs:
 * [...] }` for all of them through `GET /v1/flights/import`, which is what the
 * island uses now: a tick used to be one request per reading row, so thirty-five
 * records were thirty-five requests a second for the whole of a read.
 *
 * The comma is split HERE and the ids travel to the API as a repeated parameter,
 * which is the shape it validates. A URL with thirty-five uuids in it is 1,3 kB
 * — comfortable in a query string, and it never leaves this machine anyway: the
 * browser talks to this handler, and this handler talks to the API.
 *
 * **A job that names nothing is absent from the answer and is not an error.**
 * That is the API's decision and this handler does not soften it: one stale id
 * out of an address bar must not turn the other thirty-four into a red row.
 */
export async function GET(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'flightImport');
  const many = context.url.searchParams.get('jobs');
  const jobId = context.url.searchParams.get('job');
  // `many !== null` and not `!many`: `?jobs=` with nothing after it is a caller
  // that asked about no job, which is answered with no jobs. Read as «absent» it
  // came back a 400 — a refusal for a request that is merely empty.
  if (many === null && !jobId) {
    return Response.json({ detail: copy.api.missingJob }, { status: 400 });
  }
  try {
    if (many !== null) {
      const ids = many
        .split(',')
        .map((id) => id.trim())
        .filter((id) => id.length > 0);
      // An empty list is answered and not forwarded: the API would answer the
      // same empty list, one round trip later.
      if (ids.length === 0) return Response.json({ jobs: [] });
      return Response.json(await getImportJobs(ids, token));
    }
    return Response.json(await getImportJob(jobId as string, token));
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, locale, copy.api.statusFailed);
    return Response.json({ detail }, { status });
  }
}
