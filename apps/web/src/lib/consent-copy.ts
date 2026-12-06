// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ConsentMessages } from '@/lib/i18n/messages';

/**
 * The cookie banner's sentence, composed so it is TRUE for the page it sits on.
 *
 * The banner asks about at most two things: Google Analytics (only when there is
 * an `ANALYTICS_ID`) and Google's one-tap sign-in prompt (only where it is
 * offered). A sentence that names something the page does not do is a false
 * consent text, so each piece is included only when it applies. The three
 * variants are `analytics + prompt`, `analytics` and `prompt`; with neither there
 * is no banner at all (`ConsentBanner.astro` does not render).
 *
 * Type-only import on purpose: `node --test` runs this without a bundler.
 */
export function consentSentence(
  copy: Pick<ConsentMessages, 'analytics' | 'oneTapAlso' | 'oneTapOnly' | 'promise' | 'details'>,
  what: { analytics: boolean; oneTap: boolean },
): string {
  const parts: string[] = [];
  if (what.analytics) parts.push(copy.analytics);
  if (what.oneTap) parts.push(what.analytics ? copy.oneTapAlso : copy.oneTapOnly);
  parts.push(copy.promise, copy.details);
  // `details` ends in a space on purpose: the link follows it.
  return parts.join(' ').replace(/ {2,}/g, ' ');
}
