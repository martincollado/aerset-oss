// SPDX-License-Identifier: AGPL-3.0-or-later
import { PRIVATE_PREVIEW } from '@/lib/config';
import type { SignupCtaKey } from '@/lib/i18n/messages';

/**
 * THE signup CTA, decided in ONE place (wave 23, from the sweep of the mailto
 * class).
 *
 * The sweep found SEVEN «Empezar gratis» → /signup living alongside the closed
 * beta: two contradictory doors in the same scroll (the banner sent people to
 * the waiting list and the hero to /signup), and /signup does not even mention
 * the beta — the Google account was handed over before finding out at
 * /acceso-limitado. The decision had already been taken once in `planes.ts`
 * (PRIVATE_PREVIEW → waiting list); this takes it out of there so that ALL the
 * signup CTAs share it, because seven copies of a condition is like three
 * buttons left behind in a mailto.
 *
 * `/signup` is still alive and linked from the footer and /login: it is the
 * path of whoever arrives INVITED. What changes is where marketing pushes
 * while the door is closed.
 *
 * SERVER ONLY: it reads `config.ts` (astro:env/server). The React islands
 * receive it as a prop from the page that mounts them, never importing it.
 */
/**
 * The DECISION and the address. The wording is named by key (issue #226).
 *
 * It used to carry the label too, and that stopped working the day a page
 * existed in two languages: an `href` is the same in every language and a label
 * is not. Same split as `lib/constants.ts` — the address is written once here,
 * the three wordings live in `chrome.signupCta` of the message catalogue, and
 * `SignupCtaKey` is what joins them, so a key with no wording does not compile.
 */
export type SignupCta = { key: SignupCtaKey; href: string };

export const SIGNUP_CTA: SignupCta = PRIVATE_PREVIEW
  ? { key: 'waitlist', href: '/lista-de-espera' }
  : { key: 'startFree', href: '/signup' };

/** The variant for community copy («únete»), same destination. */
export const CTA_UNETE: SignupCta = PRIVATE_PREVIEW
  ? { key: 'waitlist', href: '/lista-de-espera' }
  : { key: 'joinAndShare', href: '/signup' };
