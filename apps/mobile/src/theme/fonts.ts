// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFonts } from 'expo-font';

/**
 * The brand's three typefaces, on the phone.
 *
 * ## Where the files come from, and why there are five of them
 *
 * `packages/brand-fonts/` is the repository's font store (issue #146: the build
 * stopped asking `fonts.gstatic.com` for them after five failed deployments).
 * It shipped only `.woff2`, which is the web's format and the ONE thing
 * `expo-font` cannot load — it takes `.ttf` and `.otf`. So the same three files
 * were converted with fontTools and, for the weights, INSTANCED.
 *
 * **Measured on the iPhone 16 Pro simulator, 2026-09-10 — a variable TTF does
 * not honour `fontWeight` in React Native 0.86 on iOS.** The three variable
 * fonts were converted (`f.flavor = None`), registered as one family each and
 * the same string was painted at 400, 600 and 700: the three lines came out
 * pixel for pixel identical, in all three families. And the default instance is
 * not neutral — Space Grotesk's `latin` subset defaults to **Light 300** (its
 * name table literally says «Space Grotesk Light»), so the brand's display face
 * would have shipped three weights below the 600 `global.css` asks for, with
 * nothing failing anywhere.
 *
 * Hence five static cuts, one file per weight actually used, named with the
 * `familia-peso-estilo` pattern the package's README already documents:
 *
 * | file | role | why |
 * |---|---|---|
 * | `space-grotesk-600-normal.ttf` | display | `--display-weight: 600` |
 * | `dm-sans-400-normal.ttf` | text | `--text-weight: 400` |
 * | `jetbrains-mono-400-normal.ttf` | mono, `.text-meta` | the studio's register |
 * | `jetbrains-mono-600-normal.ttf` | mono, emphasised | the ACTIVE tab, which is marked by ink and weight and never by colour (`DESIGN.md`) |
 * | `dm-sans-600-normal.ttf` | text, emphasised | a `**bold**` run inside running text |
 *
 * ## The fifth cut, and why the fourth's rule had to be revisited (wave 68, 2nd pass)
 *
 * This file used to say there was no emphasised cut of DM Sans on purpose —
 * «emphasis inside running text is carried by the display face or by the ink,
 * not by a second weight of the text face» — and the app was already paying for
 * it in one visible place: `app/(app)/studio/normativa.tsx` renders the
 * `description_md` of an article with its `**bold**` runs as NODES, and with no
 * emphasised text family it paints them by shifting the INK from grey to
 * `--foreground`. That works while the surrounding text is grey and disappears
 * the moment a bold run lands in a paragraph that is already `--foreground`,
 * which is a rule of law losing its emphasis with nothing failing anywhere.
 *
 * The web has never had that problem: `global.css` asks `fonts.gstatic.com` for
 * DM Sans 400·500·600·700 and `<strong>` renders at 600 on every one of the 33
 * screens. So the cut is not a new decision about the brand — it is the phone
 * catching up with what the brand already ships. It is instanced from the same
 * `dm-sans-variable.woff2` with the command written down in
 * `packages/brand-fonts/README.md`.
 *
 * ## The path leaves the app, and that is the repository's own precedent
 *
 * `apps/web/astro.config.ts` reaches the same directory the same way
 * (`src: ['../../packages/brand-fonts/…']`). Metro is told about it in
 * `metro.config.js`; without that the bundle FAILS on this `require`, which is
 * the failure mode to prefer over a silent fallback to the platform's face.
 */
export const BRAND_FONTS = {
  'SpaceGrotesk-SemiBold': require('../../../../packages/brand-fonts/space-grotesk-600-normal.ttf'),
  'DMSans-Regular': require('../../../../packages/brand-fonts/dm-sans-400-normal.ttf'),
  'JetBrainsMono-Regular': require('../../../../packages/brand-fonts/jetbrains-mono-400-normal.ttf'),
  'JetBrainsMono-SemiBold': require('../../../../packages/brand-fonts/jetbrains-mono-600-normal.ttf'),
  'DMSans-SemiBold': require('../../../../packages/brand-fonts/dm-sans-600-normal.ttf'),
} as const;

/**
 * `true` once the app may paint.
 *
 * A load that FAILS also answers `true`, and that is deliberate: a corrupt asset
 * should cost the brand's typography and not the whole app. It is said out loud
 * in development, where somebody can act on it.
 */
export function useBrandFonts(): boolean {
  const [loaded, error] = useFonts(BRAND_FONTS);
  if (error && __DEV__) console.warn('brand fonts did not load', String(error));
  return loaded || error !== null;
}
