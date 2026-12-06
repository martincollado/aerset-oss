// SPDX-License-Identifier: AGPL-3.0-or-later
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The ACCOUNT name — the one Google brings and the one that can be corrected.
 *
 * ## Why this validates instead of trusting Google
 *
 * It is not just a label in the studio: until somebody picks a community
 * signature, `COALESCE(display_name, user.name)` makes this name the one that
 * shows up in a spot's «lo subió». So it is a line of authorship, and the same
 * two rules that apply to the signature apply to it.
 *
 * ## And why it is duplicated in TypeScript
 *
 * The signature's rules live in `aerset_domain.spots` because the API writes
 * them. This name does not: the `user` table is Better Auth's, and what writes
 * to it is the web through `auth.api.updateUser`. With no endpoint of our own
 * in the API there is no way to reuse that code, so the rule is repeated
 * —knowingly— in the only place from which it can be enforced. If the API ever
 * manages users, this gets deleted and that one gets called.
 */

/** Enough for a name with two surnames; anything beyond that is a banner. */
export const MAX_ACCOUNT_NAME = 80;
export const MIN_ACCOUNT_NAME = 2;

/**
 * The same thing the domain does: normalise to NFC, strip what cannot be seen
 * and collapse whitespace. Line breaks are turned into a space BEFORE cleaning,
 * because they are control characters just like the invisible ones and deleting
 * them outright glues the words together.
 */
function normalizar(value: string): string {
  const noLineBreaks = value.normalize('NFC').replace(/\s/g, ' ');
  // Cc (control) and Cf (format). The second is the one that matters: a
  // zero-width or a bidi override cannot be seen, so they allow writing a name
  // that READS as somebody else's and compares as a different string.
  const noInvisibles = [...noLineBreaks].filter((c) => !/\p{Cc}|\p{Cf}/u.test(c)).join('');
  return noInvisibles.trim().replace(/\s+/g, ' ');
}

/** A link in a line of authorship is an advert riding on our credibility. */
const PARECE_ENLACE =
  /(:\/\/|\bwww\.|\b[\w-]+\.(com|net|org|es|io|me|gg|tv|link|bio|shop|store)\b)/i;

export class InvalidName extends Error {}

/** Returns the cleaned name or throws `InvalidName` with the reason, in the
 *  reader's language and ready to be shown as it is to whoever typed it. */
export function cleanAccountName(raw: string, locale: Locale = DEFAULT_LOCALE): string {
  const value = normalizar(raw);
  const t = copyFor(locale, 'studioRefusals').accountName;
  if (value.length < MIN_ACCOUNT_NAME) {
    throw new InvalidName(t.tooShort.replace('{n}', String(MIN_ACCOUNT_NAME)));
  }
  if (value.length > MAX_ACCOUNT_NAME) {
    throw new InvalidName(t.tooLong.replace('{n}', String(MAX_ACCOUNT_NAME)));
  }
  if (PARECE_ENLACE.test(value)) {
    throw new InvalidName(t.noLinks);
  }
  return value;
}

/** What each sign-in provider is called where a person reads it. */
export function providerLabel(provider: string, locale: Locale = DEFAULT_LOCALE): string {
  if (provider === 'google') return 'Google';
  if (provider === 'credential') return copyFor(locale, 'studioRefusals').providers.credential;
  return provider;
}
