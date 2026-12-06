// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, knownFlightImports } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * **Have we seen these files before?** Asked with the digests and never the bytes.
 *
 * The importer hashes each chosen file in the browser (`crypto.subtle`, SHA-256,
 * the same digest `flight_import_jobs.log_sha256` holds) and asks this before a
 * single byte goes up. What comes back is what this studio's own jobs already
 * know: the record became a flight, its proposal is still waiting, its read is
 * running right now, or it was refused for what it contains.
 *
 * ## Why it is worth a round trip of its own
 *
 * Because the round trip it saves is thirty-five uploads. A card is copied before
 * it is wiped and dropped in twice; today every one of those files travels again
 * — twenty megabytes, parked in a bucket, a row written, the worker woken, DJI
 * asked for a keychain — for an answer the digest already had.
 *
 * ## The verdict is the API's, and this handler adds nothing to it
 *
 * `blocked` — «refused for what it CONTAINS, and it will be refused again» — is
 * derived in `logbook.py` from the codes that are nobody's fault
 * (`RETRYABLE_IMPORT_FAILURES`). Deriving it here as well would be the same rule
 * in two places, and the first thing two copies disagree about is whether DJI
 * being down is the file's problem.
 *
 * A `POST` and not a `GET`, although it writes nothing: sixty digests is 3,9 kB
 * of hexadecimal, and a query string is not where that belongs — nor is a
 * fingerprint of somebody's flight records a thing to leave in a URL.
 */
export async function POST(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'flightImport');
  let body: unknown;
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ detail: copy.api.statusFailed }, { status: 400 });
  }
  const asked = (body as { hashes?: unknown } | null)?.hashes;
  if (!Array.isArray(asked)) {
    return Response.json({ detail: copy.api.statusFailed }, { status: 400 });
  }
  // The shape is checked HERE too, and not only by the API: a value that is
  // going to be refused should not cost two round trips. The API's pattern is
  // the authority and this is the same one, written once on each side of a
  // frontier — which is the rule `[id]/index.ts` already follows for a colour.
  const hashes = asked.filter(
    (h): h is string => typeof h === 'string' && /^[0-9a-f]{64}$/.test(h),
  );
  if (hashes.length === 0) return Response.json({ known: [] });
  try {
    return Response.json(await knownFlightImports(hashes, token));
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(e, locale, copy.api.statusFailed);
    return Response.json({ detail }, { status });
  }
}
