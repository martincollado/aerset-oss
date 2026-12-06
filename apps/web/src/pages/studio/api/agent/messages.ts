// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { api } from '@/lib/api';
import { studioApiFor } from '@/lib/i18n/messages';

/** One conversation's transcript, so reopening it restores what was said. */
export async function GET(context: APIContext): Promise<Response> {
  const t = studioApiFor(context.locals.session.locale);
  const id = context.url.searchParams.get('session_id');
  if (!id) return Response.json({ error: t.missingSessionId }, { status: 400 });
  try {
    const messages = await api.get<unknown>(
      `/v1/agent/sessions/${id}/messages`,
      context.locals.session.token,
    );
    return Response.json(messages);
  } catch {
    return Response.json({ error: t.openConversationFailed }, { status: 404 });
  }
}
