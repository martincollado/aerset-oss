// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The cookie decision, as the three pieces that touch it read it.
 *
 * `ConsentBanner.astro` writes it, `Analytics.astro` reapplies it before gtag.js
 * starts and `access/OneTap.astro` gates Google Identity Services on it. The
 * stored value is a plain string, there are NO categories: `granted` or
 * `denied`, one answer for everything optional. Only `granted` is consent;
 * anything else (absent, `denied`, a value somebody typed by hand, a storage
 * that throws) is no consent. That is the strictest reading, and the only one
 * any reader should have.
 *
 * NO imports on purpose: `node --test` runs this without a bundler.
 */

/** Where the banner's answer lives, in `localStorage` (not a cookie). */
export const CONSENT_KEY = 'ae-consent';

/** Dispatched on `document` by the banner right after it stores an answer. */
export const CONSENT_EVENT = 'ae-consent-change';

/** The one stored value that means «yes». */
export const CONSENT_GRANTED = 'granted';

/** Is this stored value consent? Exactly `granted`, nothing looser. */
export const isConsentGranted = (value: string | null | undefined): boolean =>
  value === CONSENT_GRANTED;

/**
 * Has the visitor accepted? Never throws: Safari in private mode throws when
 * `localStorage` is touched, and a decision that cannot be read is a refusal.
 */
export const readConsent = (storage: Pick<Storage, 'getItem'> | undefined): boolean => {
  try {
    return isConsentGranted(storage?.getItem(CONSENT_KEY));
  } catch {
    return false;
  }
};
