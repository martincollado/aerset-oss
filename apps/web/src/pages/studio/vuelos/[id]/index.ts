// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, type Flight } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { copyFor } from '@/lib/i18n/messages';
import { FLIGHT_COLOR_SHAPE } from '@/lib/replay/colors';
import { type DeletableSeries, readSeriesAsk } from '@/lib/replay/deletions';

/**
 * WHAT A PERSON WRITES ON A FLIGHT, and what a person can delete from it.
 *
 * Three writes and FOUR deletions, all of them for the replay's header
 * (`components/replay/FlightIdentity.tsx`, issue #243):
 *
 * - `PATCH` — the flight's name, its colour and its notes.
 * - `DELETE ?series=telemetry` — the whole black box of this flight.
 * - `DELETE ?series=pilot` — only where the PILOT was.
 * - `DELETE ?series=photos` — the frames the record carried, with the track kept
 *   (wave 64, #248), and `&photo=<id>` for ONE of them.
 *
 * **The query is not parsed here any more (wave 82b).** `lib/replay/deletions.ts`
 * both composes it and reads it, and its test crosses the two — because until
 * that wave `&photo=` was a branch this file implemented and no screen sent, i.e.
 * a capability nobody could press (§6.7 of the deletion dossier). Two literals in
 * two files agreeing today is how that happened.
 *
 * ## Why this exists at all: the browser holds no token
 *
 * Every studio screen reads the API from its frontmatter with the caller's
 * session, and the browser never talks to the API directly — that is the house
 * rule and it is what keeps the bearer out of the document. But an edit in the
 * header has to land WITHOUT a reload (`feedback_responsive_ux`), so there has to
 * be an address the island can call that is behind the same session. That is this
 * file, and it is the shape `studio/api/spots/classify.ts` and
 * `rodajes/[id]/briefing.ts` already have.
 *
 * ## THE PATCH RE-SENDS THE WHOLE FLIGHT, and that is the API's contract
 *
 * `PATCH /v1/flights/{id}` takes a whole `FlightIn` and replaces the human fields
 * wholesale — a decision written at that route, and a deliberate one: a narrower
 * route for the rename would be a second writer of the same row, and the day the
 * two disagreed about what «the whole flight» covers, one of them would silently
 * clear something. So the price is paid here, where the API says it is paid:
 * the row is read first and re-sent with three fields changed.
 *
 * The read is `GET /v1/flights` and not a single-flight route, because there is
 * not one — the logbook publishes the list, the CSV and the sheet. It is the same
 * call `reproducir.astro` and the index already make.
 *
 * **`duration_min` is re-sent explicitly and that is load-bearing.** Left out, the
 * API re-derives it from the clock, so renaming a flight whose airborne time was
 * read off the battery would quietly overwrite it with the difference between two
 * times. Sent, it wins.
 *
 * ## The three values are checked HERE and not only by the API
 *
 * Not because the API is not the authority — it is, and it refuses what it does
 * not like — but because a value that is going to be refused should not cost two
 * round trips. The colour is checked against the SHAPE the column's own `CHECK`
 * admits (`#rrggbb`) and not against the six the picker offers: the palette is
 * this screen's choice about legibility in both themes, not a rule about what the
 * column may hold.
 *
 * A name is trimmed and an empty one becomes `null`, which is «this flight has no
 * name» and not «this flight is called nothing». Same for the notes.
 *
 * ## The deletions are addresses and not one flag
 *
 * `?series=` is read against a closed list, so `?series=everything` is a 400 and
 * never a wider deletion than the caller asked for. The pilot's series has been
 * deletable on its own since wave 55 — that is the condition #243 kept it under —
 * and the API answers 404 rather than 403 to whoever may not see it, because a
 * refusal would confirm the series exists.
 *
 * ## What is NOT here
 *
 * No `GET`. The screen that reads a flight is `reproducir.astro` and it reads it
 * server-side; an endpoint that also served the row would be a second reader of
 * the same fact, free to drift. And no `POST`: creating a flight is the logbook's
 * form.
 */

/** The longest a name and a note may be. Refused rather than truncated: silently
 *  cutting somebody's text is the failure mode issue #178 was about, one field
 *  along. */
const NAME_LIMIT = 120;
const NOTES_LIMIT = 2000;

/**
 * A trimmed string, `null` when there is nothing left of it, `undefined` when it
 * is a value this route refuses.
 *
 * **An ABSENT field is `null` and not an error**, and that is the same rule the
 * API applies one floor up: this body is the WHOLE identity of the flight, so a
 * field that is not in it is a field the caller is clearing. Reading it as «leave
 * this one alone» would make two bodies mean two different things depending on
 * what the caller happened to include, which is the ambiguity `update_flight`'s
 * own contract exists to avoid.
 *
 * An empty string and a string of spaces are `null` too: a name nobody can see is
 * not a name, which is the line `flightLabel` draws on the way out.
 */
function text(raw: unknown, limit: number): string | null | undefined {
  if (raw === null || raw === undefined) return null;
  if (typeof raw !== 'string') return undefined;
  const trimmed = raw.trim();
  if (trimmed.length === 0) return null;
  if (trimmed.length > limit) return undefined;
  return trimmed;
}

export async function PATCH(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'replay');
  const { id } = context.params;

  let body: unknown;
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: copy.identityFailed }, { status: 400 });
  }
  if (typeof body !== 'object' || body === null) {
    return Response.json({ error: copy.identityFailed }, { status: 400 });
  }
  const sent = body as Record<string, unknown>;

  const displayName = text(sent.display_name, NAME_LIMIT);
  const notes = text(sent.notes, NOTES_LIMIT);
  if (displayName === undefined || notes === undefined) {
    return Response.json({ error: copy.identityTooLong }, { status: 400 });
  }

  const color =
    sent.color === null || sent.color === undefined
      ? null
      : typeof sent.color === 'string' && FLIGHT_COLOR_SHAPE.test(sent.color)
        ? sent.color.toLowerCase()
        : undefined;
  if (color === undefined) {
    return Response.json({ error: copy.identityFailed }, { status: 400 });
  }

  let saved: Flight;
  try {
    const flights = await api.get<Flight[]>('/v1/flights', token);
    const row = flights.find((flight) => flight.id === id);
    if (!row) {
      // 404 and not a 400: an address that names no flight of this studio is not
      // a bad request, and answering anything else would tell the caller whether
      // that id exists somewhere else.
      return Response.json({ error: copy.identityFailed }, { status: 404 });
    }
    saved = await api.patch<Flight>(
      `/v1/flights/${id}`,
      {
        equipment_id: row.equipment_id,
        flown_on: row.flown_on,
        shoot_id: row.shoot_id,
        location_id: row.location_id,
        place: row.place,
        start_time: row.start_time,
        end_time: row.end_time,
        // Explicitly, always. See the header: omitted, it is re-derived.
        duration_min: row.duration_min,
        activity: row.activity,
        pilot_name: row.pilot_name,
        notes,
        display_name: displayName,
        color,
      },
      token,
    );
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 502;
    // The API's own sentence when it sent one: it comes out of the same refusal
    // catalogue in this reader's language, so it is more specific than ours.
    const detail = error instanceof ApiError ? errorMessage(error, locale) : '';
    console.error('[replay] the flight could not be renamed', error);
    return Response.json({ error: detail || copy.identityFailed }, { status });
  }

  // The values as the API answered them, so the island paints what the server
  // holds and not what the form said — a colour it folded to lower case included.
  // Same discipline as every other write in the studio: the screen believes the
  // answer, not the request.
  return Response.json({
    display_name: saved.display_name ?? null,
    color: saved.color ?? null,
    notes: saved.notes ?? null,
  });
}

/**
 * Where each series lives on the API, and this is the only half that may say so:
 * the browser holds no bearer, so an API path composed in a document would be a
 * token waiting for somebody to add one.
 *
 * `photos` is the third and it is a SIZE and not a variant (wave 64, #248): the
 * telemetry takes the frames with it, and somebody who wants the frames gone and
 * the track kept had no way to say so. One `photo` id narrows it to a single
 * frame — the shot with the neighbour in it — which is the cut people actually
 * ask for and the one that ends with them deleting nothing when it is missing.
 */
const SERIES: Record<DeletableSeries, (id: string) => string> = {
  telemetry: (id) => `/v1/flights/${id}/telemetry`,
  pilot: (id) => `/v1/flights/${id}/telemetry/pilot`,
  photos: (id) => `/v1/flights/${id}/photos`,
};

export async function DELETE(context: APIContext): Promise<Response> {
  const { token, locale } = context.locals.session;
  const copy = copyFor(locale, 'replay');
  const { id } = context.params;
  const ask = readSeriesAsk(context.url.searchParams);
  if (ask === null) {
    return Response.json({ error: copy.deleteFailed }, { status: 400 });
  }

  try {
    const path = SERIES[ask.series](String(id));
    await api.del(ask.photo ? `${path}/${ask.photo}` : path, token);
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 502;
    const detail = error instanceof ApiError ? errorMessage(error, locale) : '';
    console.error('[replay] the series could not be deleted', error);
    return Response.json({ error: detail || copy.deleteFailed }, { status });
  }

  // 200 with an empty object and not 204: the island reads the body on every
  // answer, and a 204 makes `res.json()` throw — which would turn a successful
  // deletion into an error message with the deletion already done.
  return Response.json({});
}
