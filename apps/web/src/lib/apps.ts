// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locale } from '@/lib/i18n';

/**
 * Where the mobile app can be got, and what the web is allowed to say about it.
 *
 * ## The three addresses are `null` TODAY, and that is the whole mechanism
 *
 * Aerset for iPhone, iPad and Android exists — it is the Expo application in
 * `apps/mobile`, and `docs/MOBILE.md` is the record of what it does — but it is
 * **not published**: today it runs on a development client, TestFlight is next
 * and the two stores come after that. So there is no App Store address and no
 * Google Play address to write here, and **an address may never be invented**:
 * a store badge pointing at a listing that does not exist is a CTA to a closed
 * door, which `DESIGN.md` ranks as worse than saying the door is closed.
 *
 * **The day the three constants are filled the marketing section changes state
 * on its own**: the two official badges appear and the closed-beta line
 * disappears, everywhere the section is painted, with no copy edited. That is
 * why the state is derived here from the addresses rather than written down as
 * a flag somebody has to remember to flip — a flag and an address are two
 * things that can disagree.
 *
 * ## What must ship IN THE SAME COMMIT as the URLs
 *
 * The badge ARTWORK. Apple's «Download on the App Store» and Google's «Get it
 * on Google Play» lockups are trademarks, they are supplied as artwork by their
 * owners, and neither may be drawn by us:
 *
 *   - Apple: <https://developer.apple.com/app-store/marketing/guidelines/>
 *     («Download on the App Store» badge, one SVG per language). Do not
 *     recolour it, do not redraw it, do not put anything on top of it; its own
 *     clear space must be kept, and its minimum size is 40 px tall on screen.
 *   - Google: <https://play.google.com/intl/en_us/badges/> («Get it on Google
 *     Play»). Same rules — the artwork is used as delivered, never recoloured
 *     or altered, and it may not be smaller than 60 px wide on screen.
 *
 * The files go to `public/app/` under the names `BADGES` writes below, one per
 * locale, and the `alt` text of each one is the badge's OWN wording in that
 * language — which is why those strings live here and not in the message
 * catalogue: they are a trademark lockup and not our copy, exactly like the
 * provider names in `lib/providers.ts`. Whoever downloads the artwork checks
 * that the wording below matches it verbatim and fixes it here if it does not.
 *
 * ## Why this module imports nothing at run time
 *
 * `pnpm test` in `apps/web` is plain `node --test`, where the `@/` alias does
 * not resolve, so a module with a real import cannot be executed by it. The one
 * import here is `import type`, which is erased — the same discipline that
 * keeps `lib/i18n/index.ts` and `lib/hosts.ts` testable.
 */

/**
 * The App Store listing. `null` until the app is published there.
 *
 * Filling it is what makes the Apple badge appear. See the header for the
 * artwork that has to arrive with it.
 */
export const APP_STORE_URL: string | null = null;

/** The Google Play listing. `null` until the app is published there. */
export const PLAY_STORE_URL: string | null = null;

/**
 * The public TestFlight invitation, when there is one.
 *
 * `null` today: the build has not gone to TestFlight yet, so there is no link
 * to hand anybody. It is NOT painted as a button while it is `null`, and the
 * closed-beta line says what to do instead.
 */
export const TESTFLIGHT_URL: string | null = null;

/**
 * `'stores'` when the app can be downloaded, `'beta'` while it cannot.
 *
 * Two states and not three: from the reader's side «no lo hemos subido todavía»
 * and «está en TestFlight» are the same answer — you cannot get it from a
 * store — and the TestFlight link, if there is one, is an extra inside the beta
 * state rather than a state of its own.
 */
export type MobileAppState = 'stores' | 'beta';

/** One store badge, ready to paint. Never composed: the `href` is a constant. */
export interface StoreBadge {
  /** Stable key, for the `map` and for the test. */
  key: 'appStore' | 'play';
  href: string;
  /** The artwork in `public/app/`, per locale. See the header. */
  src: string;
  /** The badge's own wording in this locale. A trademark, not our copy. */
  alt: string;
  /** The artwork's own dimensions, so the row does not jump while it loads. */
  width: number;
  height: number;
}

export interface MobileApp {
  state: MobileAppState;
  /** Empty in the `beta` state — that is what «no badge» means mechanically. */
  badges: readonly StoreBadge[];
  /** Only ever non-`null` in the `beta` state, and usually `null` there too. */
  testFlight: string | null;
}

/** The badge wording, per locale. Verbatim from the artwork; see the header. */
const BADGE_ALT: Record<'appStore' | 'play', Record<Locale, string>> = {
  appStore: {
    es: 'Descárgalo en el App Store',
    en: 'Download on the App Store',
  },
  play: {
    es: 'Disponible en Google Play',
    en: 'Get it on Google Play',
  },
};

/**
 * The artwork's intrinsic size, at the smallest the guidelines allow.
 *
 * Apple's badge is 40 px tall and Google's 60 px wide at their floor; both
 * ratios are the delivered artwork's own, so the two lockups sit at the same
 * optical weight without either being scaled off its grid.
 */
const BADGE_BOX = {
  appStore: { width: 120, height: 40 },
  play: { width: 155, height: 60 },
} as const;

/**
 * What the web may say about the app right now, in one call.
 *
 * The locale is taken because the BADGES are localised — Apple and Google
 * publish one artwork per language and the wording is part of the lockup — and
 * for nothing else. Every sentence around them comes from the catalogue.
 */
export function mobileAppState(locale: Locale): MobileApp {
  const badges: StoreBadge[] = [];
  if (APP_STORE_URL !== null) {
    badges.push({
      key: 'appStore',
      href: APP_STORE_URL,
      src: `/app/app-store-badge-${locale}.svg`,
      alt: BADGE_ALT.appStore[locale],
      ...BADGE_BOX.appStore,
    });
  }
  if (PLAY_STORE_URL !== null) {
    badges.push({
      key: 'play',
      href: PLAY_STORE_URL,
      src: `/app/google-play-badge-${locale}.svg`,
      alt: BADGE_ALT.play[locale],
      ...BADGE_BOX.play,
    });
  }
  // One store is enough to be «published»: the day iOS goes out and Android has
  // not, the page shows the badge it has and stops saying the door is closed,
  // which is true of the door that opened.
  return {
    state: badges.length > 0 ? 'stores' : 'beta',
    badges,
    testFlight: badges.length > 0 ? null : TESTFLIGHT_URL,
  };
}
