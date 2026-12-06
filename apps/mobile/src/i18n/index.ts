// SPDX-License-Identifier: AGPL-3.0-or-later
import { en } from './en';
import { es } from './es';
import type { Messages } from './messages';

/**
 * Every locale the product serves. The authority is
 * `apps/web/src/lib/i18n/index.ts`, and `index.test.ts` crosses this list
 * against that file so the app cannot end up offering a language the product
 * does not have — or missing one it does.
 */
export const LOCALES = ['es', 'en'] as const;

export type Locale = (typeof LOCALES)[number];

/** Spanish is the source language, the same as on the web. */
export const DEFAULT_LOCALE: Locale = 'es';

/**
 * `Record<Locale, Messages>`: a locale short of a key does not compile, and
 * `pnpm --filter mobile check` names the key and the language. That is the one
 * property this shape buys over a runtime library, and it is the reason the web
 * chose it too.
 */
export const CATALOGUE: Record<Locale, Messages> = { es, en };

export function isLocale(value: string | null | undefined): value is Locale {
  return typeof value === 'string' && (LOCALES as readonly string[]).includes(value);
}

/**
 * The copy for whoever is reading.
 *
 * The locale of a phone screen comes from the PERSON and not from an address —
 * the same frontier the web draws for `/studio`. Today the person's preference
 * reaches the app through the device's language; when the account's own
 * preference travels on a response (`principal.locale` already decides the
 * language of every refusal the API sends back), this is where it is read from.
 */
export function copyFor(locale: string | null | undefined): Messages {
  return CATALOGUE[isLocale(locale) ? locale : DEFAULT_LOCALE];
}

/**
 * The language the plan's 402 is said in — the session's, set by
 * `SessionProvider` whenever it changes. A module value and not an argument
 * because `refusalText` (`src/api/client.ts`) has sixty-odd callers and none of
 * them should have to know that ONE status is worded by the app.
 */
let sessionLocale: Locale = DEFAULT_LOCALE;

export function setRefusalLocale(locale: Locale): void {
  sessionLocale = locale;
}

export function refusalLocale(): Locale {
  return sessionLocale;
}
