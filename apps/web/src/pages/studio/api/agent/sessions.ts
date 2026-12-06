// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import type { Locale } from '@/lib/i18n';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * The conversations this person can open: their own and the ones a colleague
 * shared with the studio (issue #197). They used to be the TENANT's, which
 * meant everybody's.
 */
export async function GET(context: APIContext): Promise<Response> {
  try {
    const sessions = await api.get<unknown>('/v1/agent/sessions', context.locals.session.token);
    return Response.json(sessions);
  } catch {
    // History is a convenience: failing it must not break the chat itself.
    return Response.json([]);
  }
}

/**
 * The conversation identifier travels in the URL (`?session_id=`) just as in
 * `messages.ts`, and not in the body: the `DELETE` carries no body, so two
 * different places for the same thing depending on the method would be a
 * difference with no reason behind it.
 */
function sessionId(context: APIContext): string | null {
  return context.url.searchParams.get('session_id');
}

function failure(e: unknown, fallback: string, locale: Locale): Response {
  if (e instanceof ApiError) {
    return Response.json({ error: errorMessage(e, locale) }, { status: e.status });
  }
  return Response.json({ error: fallback }, { status: 502 });
}

/** The handler's own strings, in the account's language (see `messages.ts`). */
function copy(context: APIContext) {
  return studioApiFor(context.locals.session.locale);
}

/**
 * Rename. An empty title is NOT an error — the API reads it as «devuélvele el
 * nombre por defecto», which is the first question, trimmed.
 *
 * This is a stateful island, not a PRG form: the assistant panel cannot reload
 * after every action without losing the conversation and the scroll. That is
 * why it answers JSON and the component asks for the list again, live.
 */
export async function PATCH(context: APIContext): Promise<Response> {
  const t = copy(context);
  const id = sessionId(context);
  if (!id) return Response.json({ error: t.missingSessionId }, { status: 400 });

  let body: { title?: string };
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: t.badRequest }, { status: 400 });
  }

  try {
    const row = await api.patch<unknown>(
      `/v1/agent/sessions/${id}`,
      { title: body.title ?? '' },
      context.locals.session.token,
    );
    return Response.json(row);
  } catch (e) {
    return failure(e, t.renameFailed, context.locals.session.locale);
  }
}

/**
 * Share a conversation with the studio, or withdraw it (issue #197).
 *
 * **It gets its own verb and does not live inside the title's `PATCH`** on
 * purpose: naming a thread and showing it to the team are not the same
 * decision, and merging them would let a slip in one carry out the other. The
 * state travels as a boolean and the API answers the whole row, so the screen
 * repaints with what the database says and not with what it believed.
 */
export async function PUT(context: APIContext): Promise<Response> {
  const t = copy(context);
  const id = sessionId(context);
  if (!id) return Response.json({ error: t.missingSessionId }, { status: 400 });

  let body: { shared?: boolean };
  try {
    body = await context.request.json();
  } catch {
    return Response.json({ error: t.badRequest }, { status: 400 });
  }

  try {
    const row = await api.put<unknown>(
      `/v1/agent/sessions/${id}/shared`,
      { shared: body.shared === true },
      context.locals.session.token,
    );
    return Response.json(row);
  } catch (e) {
    return failure(e, t.shareFailed, context.locals.session.locale);
  }
}

/** Delete, which takes its messages with it. No trash: see the API route. */
export async function DELETE(context: APIContext): Promise<Response> {
  const t = copy(context);
  const id = sessionId(context);
  if (!id) return Response.json({ error: t.missingSessionId }, { status: 400 });

  try {
    await api.del(`/v1/agent/sessions/${id}`, context.locals.session.token);
    return new Response(null, { status: 204 });
  } catch (e) {
    return failure(e, t.deleteConversationFailed, context.locals.session.locale);
  }
}
