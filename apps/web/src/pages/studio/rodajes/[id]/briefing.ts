// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { ApiError, api, type Briefing } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { studioApiFor } from '@/lib/i18n/messages';

/**
 * Server-side proxy for the regulatory briefing.
 *
 * The browser never talks to the API directly (it holds no token). The shoot
 * page fetches this same-origin endpoint, which forwards the caller's Better
 * Auth session token to POST /v1/agent/shoot/{id}/briefing. Kept out of the
 * page's PRG form flow on purpose: a briefing is a generation, not a mutation,
 * so it renders live without reloading the whole page.
 *
 * Under /studio, so the middleware has already resolved the session.
 */
export async function POST(context: APIContext): Promise<Response> {
  const token = context.locals.session.token;
  const { id } = context.params;

  let question: string | null = null;
  try {
    const body = await context.request.json();
    if (typeof body?.question === 'string' && body.question.trim()) {
      question = body.question.trim();
    }
  } catch {
    /* empty body → the endpoint's default question */
  }

  try {
    const briefing = await api.post<Briefing>(
      `/v1/agent/shoot/${id}/briefing`,
      { question },
      token,
    );
    return Response.json(briefing);
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 502;
    const detail = errorMessage(
      e,
      context.locals.session.locale,
      studioApiFor(context.locals.session.locale).briefingFailed,
    );
    return Response.json({ error: detail }, { status });
  }
}
