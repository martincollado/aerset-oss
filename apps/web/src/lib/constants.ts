// SPDX-License-Identifier: AGPL-3.0-or-later
import type { FooterGroupKey, FooterLinkKey, NavKey } from '@/lib/i18n/messages';

/**
 * Marketing chrome constants — adapted from the Meridian template for Aerset.
 *
 * The auth entry point is `/login`, not a contact form. SOCIAL is deliberately
 * empty: Aerset has no social accounts yet, and a footer full of links to
 * nowhere reads as a template, which is the exact impression the redesign
 * exists to kill.
 *
 * ## The ADDRESSES are here; the LABELS are in the catalogue (issue #226)
 *
 * An `href` is the same in every language and a label is not, so they are
 * written in the two places that own them and joined by a KEY. Keeping the
 * label here would mean one copy of the navigation per locale — and a value
 * duplicated per locale is a value that drifts per locale.
 *
 * The key types come from `lib/i18n/messages.ts` and the dependency runs that
 * way round on purpose: the catalogue may not import anything outside itself
 * (`test_i18n_frontier.py`), so it declares the vocabulary and this file spends
 * it. An entry whose key is not in the catalogue does not compile.
 *
 * **The addresses are NOT localised in this phase**, and it is a limitation and
 * not an oversight: `/extension` is the only page that exists in a second
 * language, so `/en/producto` would be a 404 and pointing an English visitor at
 * the Spanish page is what already happens today. See `messages.ts`.
 */
export const NAV: readonly { key: NavKey; href: string }[] = [
  { key: 'home', href: '/' },
  { key: 'product', href: '/producto' },
  { key: 'pricing', href: '/precios' },
  { key: 'blog', href: '/blog' },
  { key: 'extension', href: '/extension' },
];

/**
 * The three footer columns, in the order they are painted.
 *
 * The order is this object's, because the component walks it with
 * `Object.entries` — as it always did, back when these keys were the printed
 * Spanish headings themselves.
 */
export const FOOTER_NAV: Record<FooterGroupKey, readonly { key: FooterLinkKey; href: string }[]> = {
  product: [
    { key: 'product', href: '/producto' },
    { key: 'pricing', href: '/precios' },
    // An ANCHOR into the home page and not a page of its own: the mobile app's
    // section says everything there is to say about it, and a second address
    // saying the same thing is one more URL to keep alive for nothing. The
    // FRAGMENT is what makes this entry different from every other one here —
    // `footer.tsx` localises the path and carries the `#app` across untouched.
    { key: 'app', href: '/#app' },
    { key: 'extension', href: '/extension' },
    { key: 'blog', href: '/blog' },
  ],
  account: [
    { key: 'signIn', href: '/login' },
    { key: 'signUp', href: '/signup' },
  ],
  legal: [
    { key: 'legalNotice', href: '/legal/aviso' },
    { key: 'privacy', href: '/legal/privacidad' },
    { key: 'cookies', href: '/legal/cookies' },
    { key: 'terms', href: '/legal/condiciones' },
    { key: 'extensionPrivacy', href: '/extension/privacidad' },
  ],
};

export const SOCIAL: readonly { label: string; href: string; external: boolean }[] = [];

export const CONTACT_EMAIL = 'info@aerset.com';

export const INTRO_ANIMATION = {
  /** Off: the intro replays cost first-paint time and the brand is not yet known enough to earn it. */
  enabled: false,
  cookieName: 'aerset-intro-seen',
} as const;
