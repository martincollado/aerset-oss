// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import {
  label,
  MANUAL_TAG_LIMIT,
  MANUAL_TAG_MAX_LENGTH,
  parseManualTags,
  splitTags,
} from '@/components/flights/tags';
import { ApiError, saveFlightTags } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The MANUAL labels of one flight, written without reloading the logbook.
 *
 * Issue **#245**, wave 58. Same shape and same reason as
 * `vuelos/[id]/index.ts`: every studio screen reads the API from its frontmatter
 * with the caller's session and **the browser never holds the bearer**, so an edit
 * that has to land in place (`feedback_responsive_ux`) needs an address behind
 * that same session. This is it.
 *
 * ## The logbook's own POST still works, and that is not a duplicate
 *
 * `/studio/vuelos` handles `intent=tags` as a plain form post with a redirect, so
 * the editor works with the JavaScript off — the state this screen is in on a
 * phone at the end of a shoot. This route is the ENHANCEMENT of that same form and
 * not a second way to write: both end at `saveFlightTags`, both send the whole
 * list, and there is one validation because both call `parseManualTags`.
 *
 * ## The whole list travels, and the automatic labels are NOT in it
 *
 * `PUT /v1/flights/{id}/tags` replaces the manual labels wholesale, so removing
 * one is sending the list without it. The readings — `high_speed`, `night`,
 * `rth_battery`, `region:<code>` — are what the record measured; the API keeps them
 * whatever arrives here, and nothing in this file can name one. A route that
 * accepted them would be a route through which a measurement gets edited, which is
 * the distinction `components/flights/tags.ts` exists to hold.
 *
 * ## What comes back is what the SERVER holds
 *
 * The answer carries both halves of the flight's labels as the API returned them,
 * so the row repaints the truth and not the request — the discipline every other
 * write in the studio follows. A studio that repaints its own optimism is a studio
 * showing a label the server refused.
 *
 * The readings travel as WORDS and not as keys, and the reason is at the `return`:
 * the caller is a `<script>`, and a script cannot read the catalogue.
 */
export async function PUT(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'flightTags');
  const id = context.url.searchParams.get('id');
  if (!id) return Response.json({ error: copy.failed }, { status: 400 });

  let body: unknown;
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: copy.failed }, { status: 400 });
  }
  const sent = (body ?? {}) as Record<string, unknown>;
  const raw = sent.tags;
  if (!Array.isArray(raw) || raw.some((one) => typeof one !== 'string')) {
    return Response.json({ error: copy.failed }, { status: 400 });
  }

  // Through the same door the no-JavaScript form goes through: one comma-joined
  // string, one parser, one pair of limits. Two validations of one field is how
  // the two paths end up disagreeing about what a legal label is.
  const tags = parseManualTags((raw as string[]).join(','));
  if (tags === null) {
    const tooLong = (raw as string[]).some((one) => one.trim().length > MANUAL_TAG_MAX_LENGTH);
    // Which limit was hit, because «no vale» does not tell anybody what to change.
    return Response.json({ error: tooLong ? copy.tooLong : copy.tooMany }, { status: 400 });
  }
  if (tags.length > MANUAL_TAG_LIMIT) {
    return Response.json({ error: copy.tooMany }, { status: 400 });
  }

  try {
    const flight = await saveFlightTags(id, tags, token);
    const split = splitTags(flight.tags);
    /**
     * The readings come back as WORDS and not as keys, and that is the whole
     * reason this answer is composed rather than forwarded.
     *
     * The caller is a `<script>` in the logbook, and a script cannot read the
     * catalogue: importing `i18n/messages` in the browser drags both languages'
     * copy into the bundle. So the translation happens here, where the reader's
     * locale already is — measured, because the first version sent the keys and
     * the row repainted itself as `RTH_BATTERY` and `REGION:PT` next to chips the
     * server had written as «vuelta a casa por batería» and «zona PT». Same
     * markup, two vocabularies, and only after a save.
     *
     * The manual ones are sent as they are: a person's own label IS its word, and
     * putting it through the dictionary would rename somebody's «night» to
     * «noche».
     */
    return Response.json({
      automatic: split.automatic.map((tag) => label(copy.auto, copy.region, tag)),
      manual: split.manual,
    });
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 502;
    // The API's own sentence when it sent one: it is more specific than ours and
    // already comes in this reader's language.
    const detail = error instanceof ApiError ? errorMessage(error, locale) : '';
    console.error('[logbook] the labels could not be saved', error);
    return Response.json({ error: detail || copy.failed }, { status });
  }
}
