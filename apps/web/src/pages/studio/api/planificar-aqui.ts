// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api, type Location } from '@/lib/api';
import { num } from '@/lib/forms';

/**
 * «Planificar un vuelo aquí» (#314): from a spot to a shoot being planned, in
 * one press. The spot's point becomes a location of the studio —measured on
 * saving, like any other (#309)— and the planning form opens with it chosen.
 *
 * A form POST and not a link: it WRITES a location, and a GET that writes is
 * something a link scanner fires on its own. It never follows an address from
 * the request: the only way out is the studio's own planning screen.
 */
export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session?.token;
  if (!token) return context.redirect('/login');
  const fd = await context.request.formData();
  const name = String(fd.get('name') ?? '')
    .trim()
    .slice(0, 200);
  // Coordinates are written with a dot by the card that posts them; `num()`
  // reads either separator and refuses what is out of range.
  let lat: number | null = null;
  let lon: number | null = null;
  try {
    lat = num(fd, 'lat', { label: 'lat', min: -90, max: 90 });
    lon = num(fd, 'lon', { label: 'lon', min: -180, max: 180 });
  } catch {
    return context.redirect('/studio/volar');
  }
  if (!name || lat == null || lon == null) return context.redirect('/studio/volar');
  try {
    const created = await api.post<Location>(
      '/v1/locations',
      { name, lat, lon, environment: 'RURAL' },
      token,
    );
    return context.redirect(`/studio/rodajes?nueva=1&localizacion=${created.id}#nueva`);
  } catch {
    // A plan cap (402) or anything else: the locations screen says why, with
    // the place already typed for whoever tries again.
    return context.redirect('/studio/localizaciones?nueva=1#nueva');
  }
}
