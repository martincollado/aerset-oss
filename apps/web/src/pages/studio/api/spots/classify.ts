// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * What we make of a point, before anything is saved.
 *
 * Behind the studio session because it costs a call to ENAIRE and one to
 * geocoding: open to the world this would be a free proxy to somebody else's
 * ArcGIS. The alta form calls it every time the pin moves.
 */
export async function GET(context: APIContext): Promise<Response> {
  const lat = context.url.searchParams.get('lat');
  const lon = context.url.searchParams.get('lon');
  if (!lat || !lon) {
    return Response.json(
      { error: studioApiFor(context.locals.session.locale).missingCoordinates },
      { status: 400 },
    );
  }
  try {
    const verdict = await api.get<unknown>(
      `/v1/spots/classify?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`,
      context.locals.session.token,
    );
    return Response.json(verdict);
  } catch {
    // The form must stay usable: a spot whose verdict could not be fetched is
    // still worth publishing, and the API classifies it again on save anyway.
    return Response.json({ unavailable: true }, { status: 200 });
  }
}
