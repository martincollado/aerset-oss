// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { pool } from '@/lib/auth';
import { callerIp } from '@/lib/client-ip';
import { GOOGLE_GEOCODING_API_KEY } from '@/lib/config';
import { askedLocale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Looking up a place, on the server side.
 *
 * The map's search box used `google.maps.Geocoder` in the browser, and it did
 * not work. Two reasons, and the second is the one that matters:
 *
 *  1. The browser geocoder goes with the Maps JS key, which requires having the
 *     Geocoding API enabled on THAT project. We already have a key with that
 *     permission — the server's one — so depending on the other was depending
 *     on a configuration nobody had checked.
 *  2. It failed **silently**. `geocode()` returns a `status` and the code just
 *     bailed out when it was not `OK`, so typing a city and having nothing
 *     happen was indistinguishable from typing it wrong. Here a failure has a
 *     body and the map can say so.
 *
 * With no country restriction ON PURPOSE. The community uploads spots from all
 * over the world; the previous version carried `componentRestrictions:
 * { country: 'ES' }`, which turned «Lisboa» into a box that finds nothing.
 */

/**
 * The handbrake of the only public route that costs money.
 *
 * This one canNOT be closed behind a session: it is used by the search box of
 * the `/spots` map, which is the shop window and has to work with no account.
 * So what protects it is a cap, not a door.
 *
 * ## The global cap DEGRADES, it does not cut off
 *
 * The first version answered 429 to everybody on reaching the daily quota, and
 * that was wrong: it handed the attacker the product's off-switch. It cost them
 * nothing to leave every visitor without a search box for a whole day.
 *
 * Now, past the quota, the public search stops being anonymous and starts asking
 * for an account. Whoever pays does not notice —they have a session—, the
 * legitimate visitor loses only the search box and the map with its pins keeps
 * working because those come out of our own database and cost nothing. And the
 * attacker gets neither the bill fired nor the platform down: they lose both.
 *
 * The per-IP cap does cut off dead, and there it is right: whoever asks thirty
 * times in an hour from the same IP is not somebody looking for where to fly.
 *
 * ## In Postgres, not in memory
 *
 * The first version counted in a `Map` of the process. It worked with one
 * replica and stopped working with two: each pod kept its own count, so the real
 * cap was multiplied by the number of pods without anything saying so. And it
 * reset itself on every deploy.
 *
 * `app_rate_hit` counts and decides in ONE statement, so two simultaneous
 * requests do not slip through the gap between reading and writing — there is no
 * gap. It is an UPDATE of one row: microseconds, and in exchange the cap is
 * real, shared and survives a restart. With no Redis, not needed here.
 *
 * If the database does not answer it LETS THROUGH: this traffic light protects
 * the bill, not the data, and bringing down the public search box because the
 * counter fails would be swapping a money problem for a product one.
 */
const PER_IP_HOUR = 30;
const GLOBAL_PER_DAY = 1000;
const HOUR_S = 3600;
const DAY_S = 86400;

type Verdict = 'adelante' | 'demasiadas' | 'pide-cuenta';

async function check(ip: string, conSesion: boolean): Promise<Verdict> {
  try {
    const [global, deLaIp] = await Promise.all([
      pool.query<{ app_rate_hit: number }>('SELECT app_rate_hit($1, $2)', [
        'geocode:global',
        DAY_S,
      ]),
      pool.query<{ app_rate_hit: number }>('SELECT app_rate_hit($1, $2)', [
        `geocode:ip:${ip}`,
        HOUR_S,
      ]),
    ]);
    if (deLaIp.rows[0].app_rate_hit > PER_IP_HOUR) return 'demasiadas';
    // Past the day's quota, the public search stops being anonymous and starts
    // asking for an account. It is NOT cut off for everybody: that handed the
    // attacker the product's off-switch.
    if (global.rows[0].app_rate_hit > GLOBAL_PER_DAY && !conSesion) return 'pide-cuenta';
    return 'adelante';
  } catch {
    // If the database does not answer it lets through: this traffic light
    // protects the bill, not the data, and bringing down the search box because
    // the counter fails would swap a money problem for a product one.
    return 'adelante';
  }
}

/**
 * ## Its refusals are painted by the island, in the language the island asked for
 *
 * `LocationPicker`, `SpotsMap` and `SpotPicker` show `payload.error` as it
 * comes, so the sentence has to arrive already in the reader's language. They
 * send `&locale=`, the way `VolarMap` does for `/api/zonas`, and it is narrowed
 * here: this route lives outside `/studio`, where `locals.session` is empty, so
 * there is no session language to read and a cookie or a header would be a
 * second authority on what the island already knows.
 */
export async function GET(context: APIContext): Promise<Response> {
  const t = copyFor(askedLocale(context.url.searchParams.get('locale')), 'placeSearch');
  // Which header may be believed, and why, is decided ONCE in `lib/client-ip.ts`
  // — this route used to carry its own copy of the reading, and a copy is how
  // two per-IP caps end up trusting different things.
  const ip = callerIp(context);
  const verdict = await check(ip, Boolean(context.locals.session?.token));
  if (verdict === 'demasiadas') {
    return Response.json({ error: t.tooMany }, { status: 429 });
  }
  if (verdict === 'pide-cuenta') {
    return Response.json({ error: t.dailyLimit }, { status: 401 });
  }
  const query = (context.url.searchParams.get('q') ?? '').trim();
  if (!query) {
    return Response.json({ error: t.writeAPlace }, { status: 400 });
  }
  if (!GOOGLE_GEOCODING_API_KEY) {
    return Response.json({ error: t.unavailable }, { status: 503 });
  }

  const params = new URLSearchParams({
    address: query,
    key: GOOGLE_GEOCODING_API_KEY,
    // A bias, NOT a restriction. Without it «santander» returned zero results
    // —the geocoder saw it as ambiguous— and to whoever types the name of their
    // own city that looks like a broken search box. With `region` the Spanish
    // reading wins where there is one, and «Lisboa», «Marrakech» or «New
    // York» still resolve where they should: checked with all five.
    region: 'es',
  });
  try {
    const upstream = await fetch(`https://maps.googleapis.com/maps/api/geocode/json?${params}`);
    const payload = await upstream.json();
    const hit = payload?.results?.[0];
    if (payload?.status !== 'OK' || !hit) {
      // `ZERO_RESULTS` is a legitimate and frequent answer: «Santander» on its
      // own does not resolve, «Santander, España» does. Saying it in those
      // words is more useful than a generic error.
      return Response.json({ error: t.notFound }, { status: 404 });
    }
    return Response.json({
      lat: hit.geometry.location.lat,
      lon: hit.geometry.location.lng,
      label: hit.formatted_address,
    });
  } catch {
    return Response.json({ error: t.failedNow }, { status: 502 });
  }
}
