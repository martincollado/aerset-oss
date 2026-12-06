// SPDX-License-Identifier: AGPL-3.0-or-later
import type { APIContext } from 'astro';
import { devAuthBypassActive } from '@/lib/config';
import { isConfigured } from '@/lib/providers';
import { getSession } from '@/lib/session';

/**
 * Whether Google One Tap CAN be offered at all: Google has credentials (the same
 * `isConfigured` that makes `lib/auth.ts` register the plugin) and there is no
 * development shortcut (with it there is no Better Auth to call).
 *
 * No session lookup: this is the part that does not depend on who is asking, so
 * the marketing pages can use it to word the cookie banner truthfully.
 */
export const oneTapConfigured = (): boolean => isConfigured('google') && !devAuthBypassActive;

/**
 * Whether the prompt is offered on THIS request: configured AND no live session.
 *
 * Neither the login page nor the middleware moves someone who is already in away
 * from `/login`, and picking another Google account would REPLACE the session in
 * the middle of their work. Used by `LoginPanel.astro` to decide, once, both
 * whether `OneTap` paints and whether the cookie banner appears and what it says.
 * Whoever calls it also decides the condition that is not here: not after a
 * failure (`?error=`).
 */
export async function oneTapOffered(context: APIContext): Promise<boolean> {
  if (!oneTapConfigured()) return false;
  try {
    return (await getSession(context)) === null;
  } catch {
    // Only to decide whether to PAINT. The server decides the sign-in anyway.
    return true;
  }
}
