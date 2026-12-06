// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import {
  cubicBezier,
  type MotionValue,
  motion,
  useScroll,
  useTransform,
  type Variants,
} from 'motion/react';
import { useRef } from 'react';

import { LocaleSwitcher } from '@/components/layout/locale-switcher';
import { Button } from '@/components/ui/button';
import { FOOTER_NAV, SOCIAL } from '@/lib/constants';
import { DEFAULT_LOCALE, type Locale, pathIn } from '@/lib/i18n';
import type { FooterMessages, LanguageSwitchMessages } from '@/lib/i18n/messages';

const EASE = cubicBezier(0.16, 1, 0.3, 1);
const DURATION = { base: 0.6 } as const;

const container: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.05, delayChildren: 0.05 } },
};

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 20 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: DURATION.base, ease: EASE },
  },
};

// Seven characters, the first seven SCATTER positions.
const LOGO_TEXT = 'Aerset.';

// ONE fixed line, not wherever the browser decides.
//
// The letters are `inline-block`, so the text broke wherever it fitted (under
// the old name it came out «LOWLE / VEL.», which is no word at all). AERSET. is
// short enough to sit on one line at every width the clamp below allows, and one
// word is how the header's wordmark writes it. Kept as a list so a two-line
// lockup stays a one-line change.
const LOGO_LINES = ['AERSET.'] as const;

const SCATTER = [
  { x: '-180%', y: '-80%', r: -16 },
  { x: '200%', y: '120%', r: 12 },
  { x: '-100%', y: '150%', r: -8 },
  { x: '220%', y: '-60%', r: 18 },
  { x: '-240%', y: '50%', r: -14 },
  { x: '150%', y: '-160%', r: 10 },
  { x: '-160%', y: '-130%', r: -12 },
  { x: '260%', y: '90%', r: 16 },
  { x: '-50%', y: '180%', r: -5 },
] as const;

/**
 * A footer link's address, in the page's language, FRAGMENT included.
 *
 * `pathIn` answers about a path and knows nothing about `#`, so a raw
 * `pathIn(locale, '/#app')` finds no match in `TRANSLATED_PATHS` and hands an
 * English reader the SPANISH home page — silently, because the link works. The
 * anchor is split off, the path is localised on its own and the fragment is put
 * back: `/#app` becomes `/en#app` for a reader on `/en`.
 *
 * It lives here and not in `lib/i18n` because the fragment is a property of
 * these entries and of nothing else in the product; the day a second family of
 * links grows one, it moves next to `pathIn` and gets its own test.
 */
const linkHref = (locale: Locale, href: string): string => {
  const hash = href.indexOf('#');
  if (hash === -1) return pathIn(locale, href);
  const path = href.slice(0, hash) || '/';
  return `${pathIn(locale, path)}${href.slice(hash)}`;
};

const LETTER_STAGGER = 0.04;
const LETTER_SPAN = 0.7;

const Letter = ({
  char,
  i,
  progress,
}: {
  char: string;
  i: number;
  progress: MotionValue<number>;
}) => {
  const scatter = SCATTER[i];
  const start = i * LETTER_STAGGER;
  const end = Math.min(start + LETTER_SPAN, 1);
  const range = [start, end];

  const x = useTransform(progress, range, [scatter.x, '0%'], { ease: EASE });
  const y = useTransform(progress, range, [scatter.y, '0%'], { ease: EASE });
  const rotate = useTransform(progress, range, [scatter.r, 0], { ease: EASE });
  const scale = useTransform(progress, range, [0.4, 1], { ease: EASE });
  const opacity = useTransform(progress, range, [0, 1]);

  return (
    <motion.span
      style={{ x, y, rotate, scale, opacity }}
      aria-hidden
      className="inline-block will-change-transform"
    >
      {char}
    </motion.span>
  );
};

/**
 * The closing piece of the public web.
 *
 * The copy arrives as a PROPERTY (issue #226) and **the wordmark and `2026.08` do
 * NOT**: they are identity, like `DESIGN.md`'s `// NN` numeral, and a translator
 * who receives them as a string will end up editing one. See `banner.tsx` for why
 * this island does not import the catalogue.
 */
const Footer = ({
  copyrightYear,
  copy,
  language,
  locale = DEFAULT_LOCALE,
  pathname = '/',
}: {
  copyrightYear: number;
  copy: FooterMessages;
  /** The language selector's words (wave 81). The NAMES are not in it. */
  language: LanguageSwitchMessages;
  /** The PAGE's language, only to choose each link's address. */
  locale?: Locale;
  /**
   * The address being served, for the selector's `href`s. From the layout, so the
   * options are right in the served HTML and need no hydration.
   */
  pathname?: string;
}) => {
  const logoRef = useRef<HTMLHeadingElement>(null);
  const { scrollYProgress } = useScroll({
    target: logoRef,
    offset: ['start end', 'end center'],
  });

  return (
    <motion.footer
      data-vt="footer"
      variants={container}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-50px' }}
      className="dark bg-background text-foreground relative overflow-hidden"
    >
      <div
        aria-hidden="true"
        className="from-foreground/12 pointer-events-none absolute inset-0 bg-radial-[ellipse_at_50%_55%] to-transparent to-65%"
        style={{
          maskImage: 'linear-gradient(to bottom, transparent 0%, black 35%, black 100%)',
          WebkitMaskImage: 'linear-gradient(to bottom, transparent 0%, black 35%, black 100%)',
        }}
      />
      <div className="section-padding relative container">
        <motion.div
          variants={fadeUp}
          className="text-meta text-muted-foreground flex flex-wrap items-baseline gap-4 border-b pb-4"
        >
          <span className="flex flex-1 items-center gap-2">
            <span className="bg-foreground size-1.5 animate-pulse rounded-full" />
            {copy.transmissionEnd}
          </span>
          <span className="hidden md:inline">{copy.motto}</span>
          <span className="flex-1 text-end">2026.08</span>
        </motion.div>

        {/* The SIZE, and only the size.

            The animation is not touched — not the stagger, not the SCATTER
            positions, not the stretch of scroll that governs it. Only the type
            size can come down because SCATTER is in PERCENTAGES of each letter's
            own body: shrinking the typography shrinks the flight with it and the
            closing piece looks exactly the same, only smaller.

            Why: this is a full stop, and it took up a whole screen. Measured at
            1280×720, the wordmark was 507 px tall (281,6 px of body) and with its
            air above it added up to 603 px — 84% of the window's height. A
            closing piece you have to scroll past closes nothing.

            The clamp's three values and the two margins are split exactly IN
            HALF (6/22/22 → 3/11/11, 16/24 → 8/12). That is on purpose: this way
            the composition does not change proportions at any width —at any
            window size the closing piece is exactly half as tall as before and a
            quarter of the area—, instead of shrinking one way on a phone and
            another way on a desktop. */}
        <h2
          ref={logoRef}
          aria-label={LOGO_TEXT}
          className="font-display mt-8 text-center leading-[0.9] tracking-tighter md:mt-12"
          style={{ fontSize: 'clamp(3rem, 11vw, 11rem)' }}
        >
          {LOGO_LINES.map((line, lineIndex) => (
            // Each letter's index keeps running across the lines so that the
            // animation's stagger does not restart on the second one.
            <span key={line} className="block">
              {line.split('').map((char, i) => {
                const index = lineIndex === 0 ? i : LOGO_LINES[0].length + i;
                return <Letter key={index} i={index} char={char} progress={scrollYProgress} />;
              })}
            </span>
          ))}
        </h2>

        <motion.p
          variants={fadeUp}
          className="text-muted-foreground mx-auto mt-12 max-w-xl text-center text-base leading-relaxed md:text-lg"
        >
          {copy.tagline}
        </motion.p>

        {/* The template shipped a fake newsletter form here — a setTimeout that
            pretended to subscribe. Replaced with real actions: nothing on this
            site simulates success. */}
        <motion.div
          variants={fadeUp}
          className="mx-auto mt-10 flex w-full max-w-lg flex-col items-center justify-center gap-3 sm:flex-row"
        >
          <Button size="lg" asChild>
            <a href={pathIn(locale, '/lista-de-espera')}>{copy.primaryCta}</a>
          </Button>
          <Button size="lg" variant="ghost" className="border-control-border" asChild>
            <a href={pathIn(locale, '/login')}>{copy.secondaryCta}</a>
          </Button>
        </motion.div>

        <motion.div
          variants={fadeUp}
          className="text-meta mx-auto mt-12 grid max-w-3xl grid-cols-2 gap-x-8 gap-y-6 border-y py-6 md:grid-cols-3"
        >
          {Object.entries(FOOTER_NAV).map(([group, items]) => (
            <div key={group} className="flex flex-col gap-1.5">
              <span className="text-muted-foreground">
                {copy.groups[group as keyof typeof FOOTER_NAV]}
              </span>
              {items.map((item) => (
                <a
                  key={item.key}
                  href={linkHref(locale, item.href)}
                  className="text-foreground hover:text-muted-foreground transition-colors"
                >
                  {copy.links[item.key]}
                </a>
              ))}
            </div>
          ))}
        </motion.div>

        <motion.div
          variants={fadeUp}
          className="text-meta text-muted-foreground mx-auto mt-10 flex max-w-3xl flex-wrap items-baseline gap-4"
        >
          <span className="flex-1">© {copyrightYear} Aerset</span>
          {/* Issue #216: it was `mailto:info@`. A `mailto:` beside a
              validated form is the door that skips the validation — anybody
              writes from any address and nobody checks anything —, and it also
              published the address for any harvester. `info@` still exists
              (Cloudflare Email Routing) and is still the way out when the form
              cannot be painted; what it stops doing is announcing itself as THE
              way. */}
          <a href={pathIn(locale, '/contacto')} className="hover:text-foreground">
            {copy.contact}
          </a>
          {/* THE FOOTER IS THE SELECTOR'S GUARANTEED HOME.
              The navbar carries one too, but the navbar hides on scroll and its
              phone version lives behind a menu; the foot of the page is on every
              marketing page, never moves and is where a reader already looks for
              the legal and the language of a site. */}
          <LocaleSwitcher
            locale={locale}
            pathname={pathname}
            copy={language}
            itemClassName="hover:text-foreground"
            activeItemClassName="text-foreground"
          />
          <div className="flex flex-1 items-center justify-end gap-4">
            {SOCIAL.map((item) => (
              <a
                key={item.label}
                href={pathIn(locale, item.href)}
                target={item.external ? '_blank' : undefined}
                rel={item.external ? 'noopener noreferrer' : undefined}
                className="hover:text-foreground"
              >
                {item.label}
              </a>
            ))}
          </div>
        </motion.div>
      </div>
    </motion.footer>
  );
};

export default Footer;
