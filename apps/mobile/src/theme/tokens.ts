// SPDX-License-Identifier: AGPL-3.0-or-later
import { StyleSheet } from 'react-native';

/**
 * The web's design tokens, in the two forms a React Native app can use.
 *
 * ## The colours are COMPUTED from `global.css`, not chosen here
 *
 * `apps/web/src/styles/global.css` writes every colour as `oklch()`, which no
 * React Native style understands. So the same thing `packages/shared-domain/
 * aerset_domain/brand.py` does for a mail and a PDF is done here: the sRGB is
 * derived with Björn Ottosson's conversion — pure arithmetic, no dependency —
 * and what is written down is the RESULT.
 *
 * A hexadecimal copied by hand does not warn you when it has stopped being true:
 * that is the whole story of #127 and of the branded mail that shipped wearing
 * the dead mc-theme. So `tokens.test.ts` reads `global.css`, converts it again
 * and compares value by value. Change a token in the web and this suite goes red
 * instead of the phone quietly wearing the previous identity.
 *
 * ## And since wave 68 the TYPEFACES are the web's too
 *
 * The three families of `packages/brand-fonts` used to be `.woff2` only — the
 * web's format, and the one thing `expo-font` cannot load — so this app asked
 * for the platform's face and said so here. Since 2026-09-10 the package also
 * ships the four static `.ttf` cuts the phone needs and `src/theme/fonts.ts`
 * loads them, with the measurement that decided «static and not variable»
 * written down in that file. What is left below is the NAME of each family; the
 * files, the conversion and the reason live next door.
 */
export type Scheme = 'light' | 'dark';

export type Palette = {
  background: string;
  foreground: string;
  card: string;
  cardForeground: string;
  primary: string;
  primaryForeground: string;
  muted: string;
  mutedForeground: string;
  accent: string;
  accentForeground: string;
  destructive: string;
  ok: string;
  warn: string;
  info: string;
  border: string;
  input: string;
  ring: string;
  /**
   * The resting FILL of a framed action, and its frame. Wave 75's two new
   * tokens, born on the web (`global.css`) and mirrored here the same day.
   *
   * They exist because the owner opened build 10 on his own iPhone and said the
   * screens looked like «texto plano sin acciones». The measurement behind that
   * sentence: an `outline` button was transparent over `--background` with a
   * frame of `--input` at **1,26:1**, i.e. the same paper as the paragraph
   * beside it and a border under the 3:1 WCAG 1.4.11 asks of a control. Neither
   * `--border` nor `--input` could be raised to fix it — they are the frame of
   * every field in the product, and in the LIGHT theme they are the same value
   * (`oklch(0.922)`), so «promote the frame from border to input» would not have
   * moved one pixel. Hence a token of their own.
   */
  control: string;
  controlBorder: string;
};

/**
 * Which CSS variable each field comes from. The test walks THIS map, so a field
 * added here without a variable behind it cannot pass unnoticed.
 *
 * ## Seventeen and not nineteen (wave 68, second pass)
 *
 * `--secondary` and `--secondary-foreground` used to be here and are gone. They
 * were carried over because shadcn's base theme declares them, and the review of
 * this wave asked the only question that settles it: where does the WEB use
 * them? Nowhere — `apps/web/src` contains not one `bg-secondary` nor one
 * `text-secondary-foreground`; the two variables are declared in `global.css`
 * and never read. A token nobody paints is not parity, it is a swatch on a bench
 * that teaches the next person there is a secondary surface to reach for; in
 * this system the second surface is `--muted` and the second action is
 * `outline`. The day the studio paints something secondary, two lines come back
 * here and `tokens.test.ts` starts checking them again.
 *
 * The other two the review named are the opposite case and stayed, because the
 * web does use them and now so does the phone: `--card-foreground` is what
 * `apps/web/src/components/ui/alert.tsx` sets its text in, so `Notice` — which
 * mirrors that component — writes its headline in it; `--ring` is the focus of
 * `input`/`select`/`textarea` in `global.css`, so `Field` wears it when the
 * keyboard is on it.
 */
export const TOKEN_SOURCE: Record<keyof Palette, string> = {
  background: '--background',
  foreground: '--foreground',
  card: '--card',
  cardForeground: '--card-foreground',
  primary: '--primary',
  primaryForeground: '--primary-foreground',
  muted: '--muted',
  mutedForeground: '--muted-foreground',
  accent: '--accent',
  accentForeground: '--accent-foreground',
  destructive: '--destructive',
  ok: '--ok',
  warn: '--warn',
  info: '--info',
  border: '--border',
  input: '--input',
  ring: '--ring',
  control: '--control',
  controlBorder: '--control-border',
};

export const PALETTES: Record<Scheme, Palette> = {
  light: {
    background: '#ffffff',
    foreground: '#0a0a0a',
    card: '#ffffff',
    cardForeground: '#0a0a0a',
    primary: '#171717',
    primaryForeground: '#fafafa',
    muted: '#f5f5f5',
    mutedForeground: '#6f6f6f',
    accent: '#f5f5f5',
    accentForeground: '#171717',
    destructive: '#dd0000',
    ok: '#008235',
    warn: '#874f00',
    info: '#186bc5',
    border: '#e5e5e5',
    input: '#e5e5e5',
    ring: '#a1a1a1',
    // `oklch(0.95 0 0)` and `oklch(0.62 0 0)`. The frame measures 3,64:1 over
    // `--background` and 3,14:1 over its OWN fill, which is the coupling that
    // chose the two lights: a darker tint shows more and would push the frame
    // under 3:1 against it.
    control: '#eeeeee',
    controlBorder: '#868686',
  },
  dark: {
    background: '#0a0a0a',
    foreground: '#fafafa',
    card: '#171717',
    cardForeground: '#fafafa',
    primary: '#e5e5e5',
    primaryForeground: '#171717',
    muted: '#262626',
    mutedForeground: '#a1a1a1',
    accent: '#262626',
    accentForeground: '#fafafa',
    destructive: '#ff6467',
    ok: '#56d980',
    warn: '#f5aa00',
    info: '#60b0ff',
    // `--border` and `--input` are `oklch(1 0 0 / 10%)` and `/ 15%` in the dark
    // theme: white with alpha, not a flat grey. React Native takes `#rrggbbaa`,
    // so the alpha travels rather than being flattened against a background the
    // component may not have.
    border: '#ffffff1a',
    input: '#ffffff26',
    ring: '#737373',
    // `oklch(0.27 0 0)` and `oklch(0.55 0 0)`. 4,06:1 over `--background`,
    // 3,10:1 over the fill. `control` lands exactly on `--muted`/`--accent` in
    // this theme and that is the web's finding too: in the dark the tint is a
    // companion, the frame is what delimits.
    control: '#262626',
    controlBorder: '#717171',
  },
};

/**
 * `--radius: 0.625rem` = 10 pt, and the derived steps of `global.css`
 * (`--radius-sm` 0.6× … `--radius-xl` 1.4×).
 *
 * `button` is not a step of that ramp: it is `calc(var(--radius) - 2px)`, which
 * is what every `.btn-*` and every `studioButtonVariants` uses. Writing it here
 * rather than subtracting two at each call site is the difference between one
 * number to change and eleven.
 */
export const RADIUS = { sm: 6, md: 8, lg: 10, xl: 14, button: 8, full: 9999 } as const;

/** The 4-point rhythm the studio's screens already use. */
export const SPACE = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32, xxxl: 48 } as const;

/**
 * Borders. `hairline` is the divider — one device pixel, so it is a filet and
 * not a rule — and `regular` is the 1 pt every bordered card and outlined button
 * of the web carries.
 */
export const BORDER = { hairline: StyleSheet.hairlineWidth, regular: 1 } as const;

/**
 * The family NAMES. The files and the measurement that chose static cuts over
 * the variable fonts are in `src/theme/fonts.ts`; the keys there and the values
 * here are the same four strings, and `ui.test.tsx` crosses them so a rename on
 * one side cannot leave the other asking for a family nobody registered.
 *
 * There is no `fontWeight` anywhere in this file, and that is the finding and
 * not a style: on iOS a registered family renders ONE weight, the one in the
 * file. Asking for a weight the family has not got is answered with the weight
 * it has, silently. So a weight is a FAMILY here.
 */
export const FONT = {
  /** `--font-display`: Space Grotesk 600. Headlines, figures that lead. */
  display: 'SpaceGrotesk-SemiBold',
  /** `--font-sans`: DM Sans 400. Running text, the workhorse. */
  text: 'DMSans-Regular',
  /** `--font-mono`: JetBrains Mono 400. Data, labels, the `.text-meta` register. */
  mono: 'JetBrainsMono-Regular',
  /** The same mono, emphasised. The ACTIVE tab and nothing decorative. */
  monoStrong: 'JetBrainsMono-SemiBold',
  /**
   * `--font-sans` at 600: DM Sans SemiBold, for a `**bold**` RUN inside running
   * text and for nothing else.
   *
   * It arrived in the second pass of wave 68 and it closes a gap that was
   * visible: with no emphasised text family, `app/(app)/studio/normativa.tsx`
   * painted the bold runs of an article by shifting the INK from grey to
   * `--foreground` — which works while the paragraph around it is grey and
   * vanishes when it is not. The web renders those same runs at 600 on all 33
   * screens, so this is the phone catching up rather than a new decision about
   * the brand; the reasoning and the fontTools command are in
   * `packages/brand-fonts/README.md` and in `src/theme/fonts.ts`.
   *
   * It is a FAMILY and not a `fontWeight` for the reason above: on iOS a
   * registered family renders the one weight its file carries.
   */
  textStrong: 'DMSans-SemiBold',
} as const;

/**
 * The type scale, one entry per ROLE, with the web's value beside it.
 *
 * Two rules travel inside these objects instead of being remembered:
 *
 * - **`fontFamily` is always explicit.** A `<Text>` with no family gets San
 *   Francisco, which is the defect this wave removes; there is no "default"
 *   worth inheriting.
 * - **The caps are CSS, never the source string.** `textTransform` is what
 *   `uppercase` is on the web, and `DESIGN.md` spends a section on why: a screen
 *   reader spells «MIR» and pronounces «Mir», and a title written in capitals
 *   cannot be pasted into a Ministry form. Every role that is set in caps
 *   carries it here so no screen has to.
 */
export const TYPE = {
  /**
   * A screen's `<h1>`. The web is `text-3xl` (30 pt) at this width; on a 393 pt
   * phone 30 pt of uppercase display breaks «Enlazar con tu estudio» into three
   * lines, so the phone's headline is 28. The rest — family, caps, tight
   * tracking — is the web's to the letter.
   */
  display: {
    fontFamily: FONT.display,
    fontSize: 28,
    lineHeight: 32,
    letterSpacing: -0.4,
    textTransform: 'uppercase',
  },
  /** A card's or a block's headline. `font-display`, not set in caps. */
  heading: { fontFamily: FONT.display, fontSize: 17, lineHeight: 22, letterSpacing: -0.2 },
  /** Running text. */
  body: { fontFamily: FONT.text, fontSize: 15, lineHeight: 21 },
  /** The second line: a why, a date, the grey that carries most of the copy. */
  caption: { fontFamily: FONT.text, fontSize: 13, lineHeight: 18 },
  /**
   * `.text-meta` — the system's most recognisable habit. 0.6875rem mono,
   * uppercase, `tracking-widest` (0.1em, which at 11 pt is 1.1).
   */
  meta: {
    fontFamily: FONT.mono,
    fontSize: 11,
    lineHeight: 15,
    letterSpacing: 1.1,
    textTransform: 'uppercase',
  },
  /** `.text-meta-xs` — fine print, the tab bar's labels. */
  metaXs: {
    fontFamily: FONT.mono,
    fontSize: 9,
    lineHeight: 12,
    letterSpacing: 0.9,
    textTransform: 'uppercase',
  },
  /** Figures that have to line up in a column: durations, heights, distances. */
  mono: { fontFamily: FONT.mono, fontSize: 15, lineHeight: 20 },
  /** The same figure, small: a row's value, a chip's number. */
  monoSmall: { fontFamily: FONT.mono, fontSize: 13, lineHeight: 18 },
  /**
   * Every `.btn-*`: mono 0.75rem, `tracking` 0.08em (0.96 at 12 pt), caps.
   * `.btn-row` is the one that differs — 0.06em — and it says so in the button.
   */
  button: {
    fontFamily: FONT.mono,
    fontSize: 12,
    lineHeight: 16,
    letterSpacing: 0.96,
    textTransform: 'uppercase',
  },
} as const;

/**
 * The touch target. The web sets 44 px under `@media (pointer: coarse)`; a phone
 * IS a coarse pointer, so here it is not a media query, it is the floor.
 */
export const TOUCH = 44;
