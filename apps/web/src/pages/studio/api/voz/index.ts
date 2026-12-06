// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward } from './_forward';

/** `GET` → what this person hears (`GET /v1/live/voice`); `PUT` → their preference. */
export const GET: APIRoute = ({ locals }) =>
  forward('/v1/live/voice', locals.session.token, { method: 'GET' });

export const PUT: APIRoute = async ({ locals, request }) =>
  forward('/v1/live/voice/preferences', locals.session.token, {
    method: 'PUT',
    body: await request.text(),
    json: true,
  });
