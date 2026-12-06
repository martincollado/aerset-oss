// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { Menu, X } from 'lucide-react';
import { AnimatePresence, motion, useMotionValueEvent, useScroll } from 'motion/react';
import { useEffect, useRef, useState } from 'react';

import { ThemeToggle } from '@/components/elements/theme-toggle';
import { BrandLogo } from '@/components/layout/brand-logo';
import { LocaleSwitcher } from '@/components/layout/locale-switcher';
import { useBannerVisibility } from '@/hooks/use-banner-visibility';
import { useOverDarkSection } from '@/hooks/use-over-dark-section';
import { NAV } from '@/lib/constants';
import { DEFAULT_LOCALE, type Locale, pathIn } from '@/lib/i18n';
import type { LanguageSwitchMessages, NavMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

const EASE = [0.32, 0.72, 0, 1] as const;
const BRACKET_SPRING = {
  type: 'spring' as const,
  stiffness: 380,
  damping: 36,
  mass: 0.6,
};

/**
 * Whether a navigation entry is the page being looked at.
 *
 * It takes the LOCALISED address (`i18n::pathIn`) and not the one written in
 * `constants.ts`, and that is not a detail: under a prefix the two differ, so
 * comparing the unprefixed one meant nothing was ever marked active on an
 * English page — the navigation lost its «you are here» exactly where a reader
 * has least context. `/en` is the English home, so it gets the same exact-match
 * treatment `/` gets.
 */
const isItemActive = (href: string, raw: string | null) => {
  if (!raw) return false;
  // `/en/` and `/en` are the same page, and the browser serves the English home
  // WITH the slash: compared raw, «Home» was never marked on it.
  const pathname = raw.length > 1 ? raw.replace(/\/+$/, '') : raw;
  if (href === '/' || /^\/[a-z]{2}$/.test(href)) return pathname === href;
  return pathname === href || pathname.startsWith(`${href}/`);
};

const DesktopBrackets = () => (
  <>
    <motion.span
      aria-hidden
      layoutId="nav-active-desktop-l"
      transition={BRACKET_SPRING}
      className="text-background pointer-events-none absolute top-1/2 left-0.5 -translate-y-1/2 text-sm leading-none"
    >
      [
    </motion.span>
    <motion.span
      aria-hidden
      layoutId="nav-active-desktop-r"
      transition={BRACKET_SPRING}
      className="text-background pointer-events-none absolute top-1/2 right-0.5 -translate-y-1/2 text-sm leading-none"
    >
      ]
    </motion.span>
  </>
);

const MobileBracket = ({ side }: { side: 'l' | 'r' }) => (
  <motion.span
    aria-hidden
    layoutId={`nav-active-mobile-${side}`}
    transition={BRACKET_SPRING}
    className="text-background inline-block leading-none"
  >
    {side === 'l' ? '[' : ']'}
  </motion.span>
);

/**
 * The floating navigation bar.
 *
 * The copy arrives as a PROPERTY and the ADDRESSES still come from
 * `lib/constants.ts` (issue #226): an `href` is the same in every language and a
 * label is not, so they are joined by the key. See `banner.tsx`'s header for why
 * this island does not import the catalogue.
 */
const Navbar = ({
  initialBannerVisible = true,
  copy,
  language,
  locale = DEFAULT_LOCALE,
  pathname: servedPath = '/',
}: {
  initialBannerVisible?: boolean;
  copy: NavMessages;
  /**
   * The language selector's words (wave 81). A slice and not the catalogue, for
   * the reason below; the language NAMES are not in it at all — they are
   * `LOCALE_NAMES`, which lives in a module that imports nothing.
   */
  language: LanguageSwitchMessages;
  /**
   * The PAGE's language, only to choose each link's address (issue #226). Two
   * characters, not the catalogue: an island that imported `lib/i18n/messages`
   * would drag `es.ts` and `en.ts` into the browser.
   */
  locale?: Locale;
  /**
   * The address being served, for the selector's `href`s.
   *
   * It is NOT the `pathname` this island reads off `window` below: that one is
   * empty until the effect runs, which is fine for a highlight and wrong for a
   * link — the options would be rendered pointing at the home page and would
   * change under the cursor on hydration.
   */
  pathname?: string;
}) => {
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [scrolledPastBanner, setScrolledPastBanner] = useState(false);
  const { scrollY } = useScroll();
  const lastY = useRef(0);
  const [pathname, setPathname] = useState<string>('');
  useEffect(() => {
    setPathname(window.location.pathname);
  }, []);
  const { isBannerVisible } = useBannerVisibility(initialBannerVisible);
  // Docs pages render the brand inside the sticky sidebar, so suppress
  // the global absolute-positioned brand mark to avoid double-up at scroll-top.
  const inDocs = pathname?.startsWith('/docs') ?? false;
  const overDarkSection = useOverDarkSection();
  const bannerOffset = isBannerVisible && !scrolledPastBanner;

  useMotionValueEvent(scrollY, 'change', (y) => {
    const delta = y - lastY.current;
    lastY.current = y;
    if (y < 20) {
      setHidden(false);
      setScrolledPastBanner(false);
    } else if (delta > 3) {
      setHidden(true);
      setScrolledPastBanner(true);
    } else if (delta < -3) {
      setHidden(false);
    }
  });

  useEffect(() => {
    const onResize = () => {
      if (window.matchMedia('(min-width: 768px)').matches) setOpen(false);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const mobileHidden = hidden && !open;

  return (
    <>
      {inDocs ? null : (
        <header
          className={cn(
            'pointer-events-none absolute inset-x-0 top-0 z-50 hidden transition-[margin] duration-300 md:block',
            bannerOffset && 'mt-14',
            // The same signal the mobile bar already used, and for the same
            // reason: `surface="auto"` looks at the PAGE'S THEME, not at the
            // section the mark floats over. The home hero is dark in both
            // themes, so in light mode the wordmark came out black on black —
            // invisible, not «subtle».
            overDarkSection && 'dark',
          )}
        >
          <div className="container flex items-center py-3 md:py-4">
            {/* Meridian rendered this invisible as the intro-loader's landing
                target; the loader is gone (INTRO_ANIMATION off), so the brand
                is simply visible. `pointer-events-auto` because the header
                wrapper disables them. */}
            <div className="inline-flex h-12 items-center" data-vt="logo">
              <BrandLogo
                surface="auto"
                className="pointer-events-auto"
                href={pathIn(locale, '/')}
                label={copy.homeLabel}
              />
            </div>
          </div>
        </header>
      )}

      <motion.div
        data-vt="mobile-nav"
        className={cn(
          'pointer-events-none fixed inset-x-0 top-0 z-50 transition-[margin] duration-300 md:hidden',
          bannerOffset && 'mt-14',
          overDarkSection && 'dark',
        )}
        animate={{ y: mobileHidden ? -120 : 0, opacity: mobileHidden ? 0 : 1 }}
        transition={{ type: 'spring', stiffness: 200, damping: 30 }}
      >
        <div className="container py-3">
          <div className="bg-foreground text-background pointer-events-auto flex w-full flex-col overflow-hidden rounded-[3px] shadow-[0_10px_30px_-10px_oklch(0_0_0_/_0.35)] transition-colors duration-500">
            <div className="flex items-center justify-between gap-1 p-1.5">
              <BrandLogo className="pl-2" href={pathIn(locale, '/')} label={copy.homeLabel} />
              <div className="flex items-center gap-1">
                <ThemeToggle />
                <a
                  href={pathIn(locale, '/login')}
                  className="text-meta bg-background text-foreground inline-flex items-center rounded-[2px] px-4 py-2 transition-opacity hover:opacity-90"
                >
                  {copy.signIn}
                </a>
                <button
                  type="button"
                  aria-expanded={open}
                  aria-label={open ? copy.closeMenu : copy.openMenu}
                  onClick={() => setOpen((v) => !v)}
                  className="text-background/80 hover:text-background flex size-9 items-center justify-center transition-colors"
                >
                  {open ? <X className="size-5" /> : <Menu className="size-5" />}
                </button>
              </div>
            </div>

            <AnimatePresence initial={false}>
              {open && (
                <motion.nav
                  key="menu"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.32, ease: EASE }}
                  className="overflow-hidden"
                >
                  <ul className="divide-background/15 divide-y px-3.5 pt-2 pb-4">
                    {NAV.map((item) => {
                      const active = isItemActive(pathIn(locale, item.href), pathname);
                      return (
                        <li key={item.key}>
                          <a
                            href={pathIn(locale, item.href)}
                            onClick={() => setOpen(false)}
                            aria-current={active ? 'page' : undefined}
                            className={cn(
                              'block py-4 text-2xl leading-none font-medium tracking-tight transition-opacity',
                              active
                                ? 'text-background'
                                : 'text-background/70 hover:text-background',
                            )}
                          >
                            <span className="inline-flex items-baseline gap-2">
                              {active && <MobileBracket side="l" />}
                              <span>{copy.items[item.key]}</span>
                              {active && <MobileBracket side="r" />}
                            </span>
                          </a>
                        </li>
                      );
                    })}
                  </ul>
                  {/* In the SHEET and not in the top row of the phone bar: that
                      row holds the theme, «Entrar» and the toggle, and a fourth
                      control there is what turned the old header into a list.
                      Inside the menu it sits where the sections end. */}
                  <LocaleSwitcher
                    locale={locale}
                    pathname={servedPath}
                    copy={language}
                    className="text-meta border-background/15 mx-3.5 border-t pt-4 pb-4"
                    itemClassName="text-background hover:underline"
                  />
                </motion.nav>
              )}
            </AnimatePresence>
          </div>
        </div>
      </motion.div>

      <motion.div
        data-vt="nav"
        className={cn(
          'pointer-events-none fixed inset-x-0 top-0 z-50 hidden transition-[margin] duration-300 md:block',
          bannerOffset && 'mt-14',
          overDarkSection && 'dark',
        )}
        animate={{ y: hidden ? -120 : 0, opacity: hidden ? 0 : 1 }}
        transition={{ type: 'spring', stiffness: 200, damping: 30 }}
      >
        <div className="container flex justify-end py-3 md:py-4">
          <nav className="bg-foreground text-background pointer-events-auto flex items-center gap-1 rounded-[3px] p-1.5 shadow-[0_10px_30px_-10px_oklch(0_0_0_/_0.35)] transition-colors duration-500">
            {NAV.map((item) => {
              const active = isItemActive(pathIn(locale, item.href), pathname);
              return (
                <a
                  key={item.key}
                  href={pathIn(locale, item.href)}
                  aria-current={active ? 'page' : undefined}
                  className={cn(
                    'text-meta relative px-4 py-2 transition-colors',
                    active ? 'text-background' : 'text-background/80 hover:text-background',
                  )}
                >
                  {active && <DesktopBrackets />}
                  <span className="relative">{copy.items[item.key]}</span>
                </a>
              );
            })}
            {/* The selector goes between the sections and the two controls: it
                is not a section of the site and it is not the sign-in either.
                `text-meta` keeps it at the weight of the row rather than of the
                items, which is what stops a language reading as a sixth page. */}
            <LocaleSwitcher
              locale={locale}
              pathname={servedPath}
              copy={language}
              className="text-meta pl-2"
              // NO alpha over the text, and it costs nothing here: the mark of
              // «you are reading this one» is the brackets, which is ink and not
              // colour (`DESIGN.md`, and the reason the active section stopped
              // being a shade of grey in wave 60). A second, dimmer grey would be
              // 2,71:1 in light — the measurement #192 exists for — to say
              // something the brackets already say.
              itemClassName="text-background hover:underline"
            />
            <ThemeToggle />
            <a
              href={pathIn(locale, '/login')}
              className="text-meta bg-background text-foreground inline-flex items-center rounded-[2px] px-4 py-2 transition-opacity hover:opacity-90"
            >
              {copy.signIn}
            </a>
          </nav>
        </div>
      </motion.div>
    </>
  );
};

export default Navbar;
