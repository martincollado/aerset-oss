// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { api } from '@/lib/api';
import { getSession } from '@/lib/session';

/**
 * Counts a click on a sponsored offer.
 *
 * It exists because **the browser does not talk to the API**: its address lives
 * on the server and the session travels from here to there. It is the same path
 * the map loads already take.
 *
 * It answers 204 whatever happens. `sendBeacon` calls it while the tab is on its
 * way out, so nobody is going to read an error — and a failure here is a lost
 * metric, not a lost click: the link already points at the real destination and
 * does not go through us.
 */
export const POST: APIRoute = async (context) => {
  const session = await getSession(context);
  if (!session) return new Response(null, { status: 204 });

  try {
    await api.post(`/v1/partners/placements/${context.params.id}/click`, {}, session.token);
  } catch {
    /* a lost metric is not the user's problem */
  }
  return new Response(null, { status: 204 });
};
