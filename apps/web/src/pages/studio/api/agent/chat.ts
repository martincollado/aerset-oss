// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * One turn of conversation, proxied to the API.
 *
 * The browser posts here rather than to the API directly, which is the same
 * rule the rest of the studio follows: **the session token never leaves the
 * server**. It also means the tenant the agent is pinned to comes from the
 * cookie session, not from anything the page could be persuaded to send.
 *
 * A chat is the one place in the studio that cannot be a form POST with a
 * redirect. Reloading the page after every message would lose the thread and
 * the scroll position, so this returns JSON and the widget renders it in place.
 */
export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const t = studioApiFor(context.locals.session.locale);

  let body: { message?: string; session_id?: string };
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: t.badRequest }, { status: 400 });
  }

  const message = (body.message ?? '').trim();
  if (!message) return Response.json({ error: t.emptyMessage }, { status: 400 });

  try {
    const answer = await api.post<unknown>(
      '/v1/agent/chat',
      { message, session_id: body.session_id ?? null },
      token,
    );
    return Response.json(answer);
  } catch (e) {
    if (e instanceof ApiError) {
      // 402 is the plan gate and it is NOT an error to apologise for — it is a
      // real answer with a next step, so the status travels intact and the
      // widget turns it into a link to the pricing page.
      return Response.json(
        { error: errorMessage(e, context.locals.session.locale), status: e.status },
        { status: e.status },
      );
    }
    return Response.json({ error: t.chatFailed }, { status: 502 });
  }
}
