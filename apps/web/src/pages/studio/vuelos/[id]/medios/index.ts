// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { copyFor } from '@/lib/i18n/messages';
import { forwardWrite, UUID_SHAPE } from '@/lib/replay/picture-door';

/**
 * The card's files of a flight: match one (POST, multipart) and «Quitar todas»
 * (DELETE). The island sends a moment, maybe a place, and a thumbnail it drew —
 * never the original (`routes/flight_media.py`).
 *
 * The form is forwarded FIELD BY FIELD from a closed list and not as it came:
 * a field this door does not name never reaches the API.
 */
const FIELDS = [
  'kind',
  'filename',
  't_ms',
  'duration_ms',
  'lat',
  'lon',
  'position_source',
  'captured_local',
  'clock_offset_ms',
] as const;

/** The thumbnail's ceiling, checked again by the API. 64 KiB plus room for the part. */
const THUMB_LIMIT = 64 * 1024;

export async function POST(context: APIContext): Promise<Response> {
  const { id } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightMedia');
  if (!UUID_SHAPE.test(id ?? '')) return Response.json({ error: copy.addFailed }, { status: 404 });
  let form: FormData;
  try {
    form = await context.request.formData();
  } catch {
    return Response.json({ error: copy.addFailed }, { status: 400 });
  }
  const out = new FormData();
  for (const name of FIELDS) {
    const value = form.get(name);
    if (typeof value === 'string' && value !== '') out.set(name, value);
  }
  const thumb = form.get('thumb');
  if (thumb instanceof File) {
    if (thumb.size > THUMB_LIMIT) {
      return Response.json({ error: copy.addFailed }, { status: 422 });
    }
    out.set('thumb', thumb, thumb.name || 'thumb');
  }
  return forwardWrite(
    `/v1/flights/${id}/media`,
    { method: 'POST', body: out },
    context.locals.session.token,
    copy.addFailed,
  );
}

export async function DELETE(context: APIContext): Promise<Response> {
  const { id } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightMedia');
  if (!UUID_SHAPE.test(id ?? '')) {
    return Response.json({ error: copy.removeFailed }, { status: 404 });
  }
  return forwardWrite(
    `/v1/flights/${id}/media`,
    { method: 'DELETE' },
    context.locals.session.token,
    copy.removeFailed,
  );
}
