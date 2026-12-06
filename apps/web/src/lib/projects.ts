// SPDX-License-Identifier: AGPL-3.0-or-later
import { ApiError } from '@/lib/api';
import type { Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Where to go back to when a project cannot be opened, and what to say
 * (review #164, M5).
 *
 * ## What was there
 *
 * `proyectos/[id].astro` loaded the project inside a `try` whose `catch` was
 * **empty** and redirected to `/studio/proyectos`. So an id that does not exist,
 * an id belonging to another studio and the API being down all landed on a
 * perfectly ordinary list with nothing said: whoever followed a stale link was
 * left to work out on their own that anything had happened at all. It is the
 * sibling of the shoot's empty `catch`, which review #164 called B2 and which
 * `lib/shoots.ts` closed; this is the other half of the same pair.
 *
 * ## Two messages and not one
 *
 * Same reason as the shoot's: a 404 is final —there is nothing to retry— and an
 * outage is fixed by coming back. **And neither claims the project was deleted**:
 * from this screen there is no way to tell a deleted project from one that never
 * existed or one that belongs to another studio, and the API answers 404 to all
 * three on purpose — telling them apart would be an oracle for enumerating
 * somebody else's work.
 *
 * ## And the sentences live in the catalogue
 *
 * Unlike `lib/shoots.ts`, which was written with the two Spanish sentences
 * inside it: a studio read in English got them in Spanish. The copy for both is
 * in `studioProjects` / `studioShoots` now, which is also why this takes a
 * locale.
 */
export function backToProjectList(e: unknown, locale: Locale): string {
  const copy = copyFor(locale, 'studioProjects');
  const message =
    e instanceof ApiError && e.status === 404 ? copy.openFailedNotFound : copy.openFailedOther;
  return `/studio/proyectos?error=${encodeURIComponent(message)}`;
}
