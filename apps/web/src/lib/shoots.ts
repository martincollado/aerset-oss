// SPDX-License-Identifier: AGPL-3.0-or-later
import { ApiError } from '@/lib/api';
import type { Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Where to go back to when a shoot cannot be opened, and what to say (review #164, B2).
 *
 * ## What was there, and why it was serious
 *
 * The three screens of a shoot —the record, Operaciones and Meteo— loaded the
 * shoot inside a `try` whose `catch` was **empty** and redirected to
 * `/studio/rodajes?ok=deleted`. So **any** failure to open a shoot —an id that
 * does not exist, the API down, a 500— was reported as «Eliminado»: the product
 * said a shoot had been deleted while it was still there. Verified by opening a
 * made-up id.
 *
 * And the second half covered up the first: `/studio/rodajes` **did not read
 * `ok` on any line**, so nothing was painted. Neither the confirmation when a
 * shoot really is deleted, nor the explanation when the load fails. Both fixes
 * go together: the list mounts `<Flash />` (which already knows how to say
 * «Eliminado») and this message travels in `?error=`, the way Soporte and the
 * catalog proposal already do it.
 *
 * ## Why it lives here instead of being copied three times
 *
 * Because copied three times is exactly how it arrived: the same empty `catch`,
 * word for word, in three files. A message that is spread around drifts apart,
 * and the copy left behind is the one nobody looks at again.
 *
 * ## Two messages and not one
 *
 * A 404 and an outage ask different things of whoever reads them: one is final
 * —there is nothing to retry— and the other is fixed by coming back. **And
 * neither of them claims anything was deleted**: from this screen there is no
 * way to know whether the shoot was deleted, never existed, or belongs to
 * another studio (the API answers 404 to all three, and rightly so: telling them
 * apart would be an oracle for enumerating somebody else's shoots).
 *
 * ## And why it takes a locale (review #166)
 *
 * The two sentences were written INSIDE this file, so a studio read in English
 * got them in Spanish — the one hole the copy catalogue exists to close. They
 * live in `studioShoots` now, beside the rest of that screen's words.
 */
export function backToShootList(e: unknown, locale: Locale): string {
  const copy = copyFor(locale, 'studioShoots');
  const message =
    e instanceof ApiError && e.status === 404 ? copy.openFailedNotFound : copy.openFailedOther;
  return `/studio/rodajes?error=${encodeURIComponent(message)}`;
}

/**
 * A shoot's NAME (#338). There is no name column: what names a shoot is its
 * project and its place — the pair its header titles it with, the rail heads
 * its screens with and the tab carries. Never its date, which is a fact of it.
 */
export function shootName(shoot: { project_title: string; location_name: string }): string {
  return `${shoot.project_title} · ${shoot.location_name}`;
}
