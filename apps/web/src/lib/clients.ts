// SPDX-License-Identifier: AGPL-3.0-or-later
import { ApiError } from '@/lib/api';
import type { Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Where to go back to when a client record cannot be opened, and what to say
 * (review #164, M5).
 *
 * The third copy of the same empty `catch`, after the shoot's (closed in wave
 * 34) and the project's. It was found the way these are found: measuring
 * something else, at 375 px, while the API was slow — the record redirected to
 * the list and the list looked perfectly normal, so the only evidence that
 * anything had gone wrong was that the ficha was not there.
 *
 * See `lib/projects.ts` for why there are two messages and why neither of them
 * claims the record was deleted.
 */
export function backToClientList(e: unknown, locale: Locale): string {
  const copy = copyFor(locale, 'studioClients');
  const message =
    e instanceof ApiError && e.status === 404 ? copy.openFailedNotFound : copy.openFailedOther;
  return `/studio/clientes?error=${encodeURIComponent(message)}`;
}
