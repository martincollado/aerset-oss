// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * What the product knows of a point before a location is saved (#309).
 *
 * Behind the studio session for the reason `spots/classify.ts` gives: it costs a
 * call to ENAIRE and one to CartoCiudad, and open to the world it would be a free
 * proxy to both. A failure is `{ unavailable: true }` with a 200: the form keeps
 * working and the save measures the point again anyway.
 */
export async function GET(context: APIContext): Promise<Response> {
  const lat = Number(context.url.searchParams.get('lat'));
  const lon = Number(context.url.searchParams.get('lon'));
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
    return Response.json(
      { error: studioApiFor(context.locals.session.locale).missingCoordinates },
      { status: 400 },
    );
  }
  try {
    const probe = await api.get<unknown>(
      `/v1/locations/probe?lat=${lat}&lon=${lon}`,
      context.locals.session.token,
    );
    return Response.json(probe);
  } catch {
    return Response.json({ unavailable: true }, { status: 200 });
  }
}
