// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { DRAFT_LOCALES, LOCALE_NAMES, LOCALES, type Locale } from '@/lib/i18n';
import type { LanguageSwitchMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * THE LANGUAGE SELECTOR of the public web (wave 81).
 *
 * Painted by the navbar and by the footer. Until now there was none anywhere in
 * the chrome: the locale of a marketing page came from its address and the only
 * way to reach the English one was to type `/en/…`, which is a switcher for
 * whoever already knows the mechanism.
 *
 * ## Plain links, and every one of them goes to `/idioma/<locale>`
 *
 * Not to `/en/precios` directly, and that is the decision: the endpoint records
 * the choice in a cookie AND navigates, so choosing and being remembered are one
 * act. A direct link would work today and forget tomorrow, and the person would
 * press it again on every visit. The endpoint's own header argues why it is a GET.
 *
 * They are `<a>` and not a dropdown, so the selector needs no JavaScript: with two
 * languages a menu is a click in front of a link, and with a third it is still one
 * row per language. `rel="nofollow"` because this is not the canonical address of
 * a translated page — `<link rel="alternate" hreflang>` is, and it has not moved.
 *
 * ## The CURRENT language is a link too, and that is deliberate
 *
 * Pressing «ES» on a Spanish page is not a no-op: it is somebody saying «this
 * one», which is exactly what silences the offer band on the next visit. It is
 * marked `aria-current` so a reader is told which one is being served, and the
 * mark is an UNDERLINE and not a colour — the rule `DESIGN.md` writes for the
 * navbar: the two greys this bar has to work with are 3,94:1 apart, which is a
 * shade and not a mark.
 *
 * ## Two letters, not the endonym (owner, 2026-09-22)
 *
 * It used to print «[Castellano] English (draft)», which took more of the bar
 * than two of its sections together. What is painted now is the ISO code —
 * «ES · EN» — and the endonym moved to the accessible name, where it is still
 * what a screen reader announces. The code is the convention every bilingual
 * site in this market uses, so it is read at a glance by exactly the person the
 * switcher is for.
 *
 * ## No «draft» mark any more
 *
 * English left `DRAFT_LOCALES` on 2026-09-22 by the owner's decision, after the
 * whole catalogue was reviewed. The mechanism stays for a future third language,
 * and on this surface it is only the `title` hint: a suffix on a two-letter code
 * would be most of the label.
 *
 * ## Why the endonyms are not copy
 *
 * `LOCALE_NAMES` lives in `lib/i18n`, which imports nothing, so this island pays
 * for a two-entry object and not for `es.ts` and `en.ts` — the measurement the
 * chrome wave wrote down. And they are never translated: whoever is looking for
 * their language is by definition whoever cannot read the current page.
 */
export const LocaleSwitcher = ({
  locale,
  pathname,
  copy,
  className,
  itemClassName,
  activeItemClassName,
}: {
  /** The language THIS page is served in, so the current one can be marked. */
  locale: Locale;
  /**
   * The address being served, from the LAYOUT and never from `window`.
   *
   * The navbar reads `window.location.pathname` in an effect for its «you are
   * here» marks, and that is empty on the first paint — which is fine for a
   * highlight and is not fine for an `href`: the links would be server-rendered
   * pointing at the home page and would silently change under the cursor once the
   * island hydrated. Passed down, they are right in the HTML.
   */
  pathname: string;
  copy: LanguageSwitchMessages;
  className?: string;
  /** What a language that is NOT being served looks like on this surface. */
  itemClassName?: string;
  /** And what the one being served looks like. Ink, never a colour. */
  activeItemClassName?: string;
}) => (
  <nav aria-label={copy.label} className={cn('flex items-baseline gap-1.5', className)}>
    {LOCALES.map((code, i) => {
      const active = code === locale;
      const draft = DRAFT_LOCALES.includes(code);
      return (
        <span key={code} className="flex items-baseline gap-1.5">
          {i > 0 && (
            <span aria-hidden="true" className="opacity-60">
              ·
            </span>
          )}
          <a
            href={`/idioma/${code}?next=${encodeURIComponent(pathname)}`}
            rel="nofollow"
            hrefLang={code}
            lang={code}
            aria-current={active ? 'true' : undefined}
            aria-label={`${copy.switchTo}${LOCALE_NAMES[code]}`}
            title={draft ? copy.draftHint : LOCALE_NAMES[code]}
            className={cn(
              'uppercase tracking-wider underline-offset-4 transition-colors',
              itemClassName,
              active && 'underline decoration-[1.5px]',
              active && activeItemClassName,
            )}
          >
            {code}
          </a>
        </span>
      );
    })}
  </nav>
);

export default LocaleSwitcher;
