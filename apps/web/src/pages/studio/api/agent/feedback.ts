// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * The thumb on an assistant reply (issue #103).
 *
 * Same boundary as the rest of the studio: the browser talks to us and the
 * session token never leaves the server, so the tenant the vote is recorded
 * against comes from the cookie and not from anything the page could send.
 *
 * **A failure here cannot break the chat**, which is literally what the issue
 * asks for. That is why the component paints the thumb the moment it is pressed
 * and only undoes it if this answers badly: what is lost in the worst case is a
 * vote, never the conversation.
 */
export async function POST(context: APIContext): Promise<Response> {
  const t = studioApiFor(context.locals.session.locale);
  const id = context.url.searchParams.get('message_id');
  if (!id) return Response.json({ error: t.missingMessageId }, { status: 400 });

  let body: { useful?: boolean; comment?: string };
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: t.badRequest }, { status: 400 });
  }
  if (typeof body.useful !== 'boolean') {
    return Response.json({ error: t.missingVote }, { status: 400 });
  }

  try {
    await api.post(
      `/v1/agent/messages/${id}/feedback`,
      { useful: body.useful, comment: body.comment ?? null },
      context.locals.session.token,
    );
    return new Response(null, { status: 204 });
  } catch (e) {
    if (e instanceof ApiError) {
      return Response.json(
        { error: errorMessage(e, context.locals.session.locale) },
        { status: e.status },
      );
    }
    return Response.json({ error: t.feedbackFailed }, { status: 502 });
  }
}
