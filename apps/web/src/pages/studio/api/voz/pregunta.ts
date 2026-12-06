// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIRoute } from 'astro';
import { forward } from './_forward';

/**
 * `POST` multipart (`shoot_id`, `audio` | `question`, …) → the assistant's answer in
 * text and, when the plan allows, in voice. The form is forwarded as it came: the
 * browser set its own boundary and the API validates every field.
 */
export const POST: APIRoute = async ({ locals, request }) => {
  const form = await request.formData();
  return forward('/v1/live/voice/ask', locals.session.token, { method: 'POST', body: form });
};
