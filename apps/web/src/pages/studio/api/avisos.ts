// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { api, type NotificationSummary } from '@/lib/api';

/**
 * HOW MANY UNREAD NOTICES THERE ARE, and nothing else (issue **#257**).
 *
 * The header counts them on every render (`layouts/Studio.astro`) because a
 * number that lags «sends the operator looking for a warning that is no longer
 * there». That holds while the studio is navigated, and it is exactly what
 * stopped holding when the screens learned not to navigate: a flight imported
 * without a reload leaves the worker's bell ringing behind a counter frozen
 * until the next click. The header polls this instead.
 *
 * ## Why a route of our own and not `/v1/notifications/summary`
 *
 * Because the browser holds no bearer — that is the house rule, the session is
 * a cookie and the token never leaves the server. Every studio screen that
 * re-reads anything goes through a route like this one, which reads the session
 * and asks the API with the token it holds.
 *
 * ## What it answers, and what it does NOT
 *
 * `{ unread }`. Not the notices, not their titles, not `total`: this is read on
 * a timer, by every open tab, for a badge that paints one integer. The summary
 * the API serves is already the cheap end of that question and this is the
 * cheapest projection of it.
 *
 * A failure answers **502 and no number**. Deliberate, and the same decision
 * the layout writes down for the first paint: «an unknown backlog must not be
 * rendered as zero». The header leaves the badge exactly as it is.
 */
export const GET: APIRoute = async ({ locals }) => {
  try {
    const summary = await api.get<NotificationSummary>(
      '/v1/notifications/summary',
      locals.session.token,
    );
    return Response.json({ unread: summary.unread });
  } catch {
    return new Response(null, { status: 502 });
  }
};
