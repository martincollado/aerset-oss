// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, router, useSegments } from 'expo-router';
import { TABS } from '@/ui/TabBar';

/**
 * THE WAY BACK, decided from the route and never from the screen.
 *
 * The owner's verdict of 2026-09-11: «me encanta la navegación, pero no se sabe
 * a primeras que se vuelve atrás deslizando con los dedos; de primeras busco
 * migas de pan». The gesture is right and stays exactly as it is — what was
 * missing is the thing on screen that ANNOUNCES it. This module is the half of
 * that answer that has no pixels: given where the app is, is there a way back,
 * and where does it land when there is no history to pop.
 *
 * ## Why there are no breadcrumbs, which is what was asked for
 *
 * A crumb trail is a list of ancestors, and on this phone the ancestor list is
 * almost always ONE entry long: every push in this app goes tab → screen, or
 * tab → list → sheet. A trail of one is a back button with extra separators,
 * and a trail of two spends a whole line of a 402 pt screen saying what the
 * previous screen already said. The studio on the web has no crumb trail either
 * — it has the row of section groups, which on a phone is the tab bar. So the
 * discoverability problem is answered where iOS answers it, in the leading slot
 * of the header, and the trail is not invented for a depth the product does not
 * have. `docs/MOBILE.md`, «Volver», carries the same paragraph for whoever
 * reads the docs instead of the code.
 *
 * ## The arithmetic is PURE, and that is the point
 *
 * `backTarget` takes the segments and answers; it asks nothing, renders nothing
 * and touches no router. That is what lets the rule — «hidden on a tab root,
 * shown on everything that was pushed» — be checked over the real route table
 * instead of over a screenshot.
 */

/** The five tab roots, by route name. Derived from `TABS`, so there is ONE list. */
const TAB_NAMES: ReadonlySet<string> = new Set(TABS.map((tab) => tab.name));

/**
 * Where a screen with NO history lands: the first tab, which is the operator's
 * «Hoy». Taken from `TABS[0]` rather than written out, for the same reason the
 * row of tabs is: two lists of the same five names drift and nothing fails.
 */
const FIRST_TAB = `/${TABS[0]?.name ?? 'field'}`;

export type BackTarget = {
  /**
   * The tab root to REPLACE to when there is nothing to pop — a deep link
   * opened from cold, a push notification, the QR of a spot. Popping is what
   * happens in the ordinary case; this is the floor under it.
   */
  fallback: string;
};

/**
 * Groups (`(app)`) and a trailing `index` are spelling and not structure.
 *
 * expo-router reports the route's own file path, so `/studio` arrives as
 * `['(app)', 'studio', 'index']` and `/studio/spots/[slug]` as
 * `['(app)', 'studio', 'spots', '[slug]']`. Both spellings of a folder's root
 * have to reduce to the same thing or the tab root would show a way back to
 * itself.
 */
function meaningful(segments: readonly string[]): string[] {
  const out = segments.filter((segment) => !segment.startsWith('('));
  if (out[out.length - 1] === 'index') out.pop();
  return out;
}

/**
 * `null` on a tab root and on the fork at the top of the app; a target on every
 * screen that was PUSHED onto one.
 *
 * The three cases, in the order they are decided:
 *
 * 1. **nothing left after the groups** — `app/index.tsx`, the fork. There is no
 *    behind. It is also what an empty `useSegments()` means, which is what the
 *    hook answers with no navigator above it (measured, not assumed).
 * 2. **one segment that names a tab** — a tab root. The rail or the tab bar is
 *    how you leave it, and a rail is not a way back.
 * 3. **everything else** — pushed. The fallback is its own tab when it has one
 *    (`/studio/spots/[slug]` → `/studio`) and the first tab when it does not
 *    (`/notices`, which the bell pushes from wherever you were).
 */
export function backTarget(segments: readonly string[]): BackTarget | null {
  const path = meaningful(segments);
  if (path.length === 0) return null;
  const head = path[0] as string;
  if (path.length === 1 && TAB_NAMES.has(head)) return null;
  return { fallback: TAB_NAMES.has(head) ? `/${head}` : FIRST_TAB };
}

/**
 * The way back for wherever the app is right now, or `null` when there is none.
 *
 * **`router.back()` first and `replace` only as the floor.** Popping is what
 * keeps the swipe and the chevron the same act — the owner likes the stack and
 * the stack is what stays. `replace` and not `push` for the cold case: a deep
 * link that arrives with no history should leave the tab root as the bottom of
 * the stack, not as the second copy of a screen somebody can swipe off.
 */
export function useBack(): { fallback: string; go: () => void } | null {
  const segments = useSegments();
  const target = backTarget(segments);
  if (!target) return null;
  return {
    fallback: target.fallback,
    go: () => {
      if (router.canGoBack()) router.back();
      // The fallback is computed from `TABS` at run time, so it cannot carry the
      // literal type typed routes want. The cast is over a string this module
      // BUILT, never over one that arrived from outside.
      else router.replace(target.fallback as Href);
    },
  };
}

/**
 * THE COACH LINE IS RETIRED, and this is what is left of it (wave 80a, 2026-09-12).
 *
 * `SwipeBackHint` said «Desliza desde el borde izquierdo para volver», once in
 * the life of an install, and wave 75d argued for keeping it: the peek answered
 * «there is a screen behind» and nothing answered «and the drag can start
 * anywhere». Both halves of that argument died on the same day.
 *
 * - **The sentence stopped being TRUE.** On a phone the way back is a drag DOWN
 *   on the sheet; the left edge does nothing.
 * - **What replaced it is drawn by the SYSTEM.** The grabber is the affordance
 *   waves 73 and 75d were both trying to invent, and it names its own gesture to
 *   everybody who has ever used an iPhone. A line of chrome that has to be READ
 *   is a weaker answer than a pill that does not.
 * - **And it could not be made true by rewriting it.** A regular window keeps
 *   the stock push and its left-edge swipe (`src/nav/stack.ts`), so the true
 *   sentence depends on the WIDTH — and a hint shown once per install would
 *   teach whichever gesture the person happened to be looking at, then never
 *   correct itself.
 *
 * What stays is the other half of wave 73, which was always the stronger one:
 * `BackControl`, the `← Atrás` in the leading slot of every pushed screen. It is
 * the accessible alternative the owner kept by name, it is true on both windows,
 * and it needs no memory.
 */
