// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { createFlightShare, listFlightShares, revokeFlightShare } from '@/lib/api';
import { copyFor } from '@/lib/i18n/messages';
import { readShareCreated, readShares, SHARE_MAX_DAYS, SHARE_MIN_DAYS } from '@/lib/replay/share';

/**
 * The three calls the SHARE dialog makes (issue #248).
 *
 * A same-origin proxy and not a `fetch` from the island, for the reason every
 * studio proxy exists: the browser holds no API token and never has. The island
 * talks to this address with the session cookie it already carries, and this
 * forwards the call with the token the middleware resolved.
 *
 * It answers JSON and never a redirect: the dialog is an island, and a redirect
 * to the login page would arrive as «not JSON», which is indistinguishable from
 * anything else that can go wrong. Same rule the extension's gate writes down.
 *
 * ## The token comes back ONCE, on the POST, and nowhere else
 *
 * `GET` lists the live links with their expiry and what they carry, and the API
 * does not serve the token again. That is what makes revoking mean something: a
 * link somebody can re-read at will cannot be taken back. The dialog says so
 * before the person closes it.
 *
 * ## The two switches are FORWARDED, never defaulted here
 *
 * `includes_pilot` and `includes_photos` are the two things that leave the
 * studio only when somebody ticks them. This handler reads exactly what the
 * dialog sent — `=== true`, so a missing field is a `false` and never a
 * truthiness accident — and a body that carries neither shares the track alone.
 */

/** Between one day and thirty. Out of range is CLAMPED and not refused: the
 *  dialog offers a slider inside that range, so a value outside it is a request
 *  nobody typed, and refusing it would fail a share for a reason with no words. */
function daysFrom(value: unknown): number {
  const days = Math.round(Number(value));
  if (!Number.isFinite(days)) return SHARE_MIN_DAYS;
  return Math.min(SHARE_MAX_DAYS, Math.max(SHARE_MIN_DAYS, days));
}

export async function GET(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const { id } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightShare');
  try {
    return Response.json({ shares: readShares(await listFlightShares(String(id), token)) });
  } catch {
    return Response.json({ error: copy.failed }, { status: 502 });
  }
}

export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const { id } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightShare');
  const body = (await context.request.json().catch(() => null)) as Record<string, unknown> | null;
  try {
    const created = readShareCreated(
      await createFlightShare(
        String(id),
        {
          expires_in_days: daysFrom(body?.expires_in_days),
          includes_pilot: body?.includes_pilot === true,
          includes_photos: body?.includes_photos === true,
        },
        token,
      ),
    );
    // A 200 with no link is a share nobody can use: it is answered as the
    // failure it is rather than as an empty success the dialog would paint.
    if (!created) return Response.json({ error: copy.failed }, { status: 502 });
    return Response.json({ share: created });
  } catch {
    return Response.json({ error: copy.failed }, { status: 502 });
  }
}

export async function DELETE(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const { id } = context.params;
  const copy = copyFor(context.locals.session.locale, 'flightShare');
  const shareId = context.url.searchParams.get('enlace');
  if (!shareId) return Response.json({ error: copy.failed }, { status: 400 });
  try {
    await revokeFlightShare(String(id), shareId, token);
    return Response.json({ ok: true });
  } catch {
    return Response.json({ error: copy.failed }, { status: 502 });
  }
}
