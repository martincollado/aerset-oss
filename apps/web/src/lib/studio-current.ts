// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Where am I?» for the studio's sidebar: which ONE row carries the mark (#301).
 *
 * This file imports NOTHING, on purpose: it is read by the layout on the server,
 * by the sidebar island in the browser and by `node --test`
 * (`studio-current.test.ts`), and any import —the catalogue, `astro:env` through
 * `studio-nav.ts`— would drag that module into whichever of the three cannot
 * load it. Same rule as `packages/numbers`. The table comes in as a parameter.
 *
 * ## The answer is the SECTION the screen declares, and the path only as a spare
 *
 * Every studio screen passes `section=` to the layout, and
 * `test_studio_sections.py` demands it exists. That answer is exact where a path
 * is not: `/studio/spots/<slug>` is a spot of the MAP (section `mapa`) and not of
 * «Tus aportaciones» (`/studio/spots`), which is the longest prefix it lies under;
 * `/studio/proyectos/<id>/storyboard` is Storyboard, not Proyectos. So the
 * section wins, and the path is only asked when a screen said nothing — the
 * longest destination it lies under, EXACT or a child segment, never a bare
 * prefix (`/studio/vuelos-viejos` is not Vuelos), same rule as the back office's
 * `currentHref` (chapter 063).
 *
 * ## Exactly one, or none
 *
 * One answer for the whole rail, so exactly one row carries the ink fill and
 * `aria-current="page"`. The four screens of the PERSON (Avisos, Cuenta, Ajustes,
 * Soporte) answer with their own key: Avisos is a row of the footer and is marked
 * like any other; the other three live behind the face, which is marked instead.
 */

/** The shape of `studio-nav.ts::Grupo` this file needs, and nothing more. */
export interface NavShape {
  key: string;
  href: string;
  sections: readonly { key: string; href: string }[];
}

/** The screens of the person, by section key → their address. */
export type PersonSections = Readonly<Record<string, string>>;

/**
 * Whether `path` is `href` or lies under it. EXACT or a child segment, never a
 * bare prefix. `/studio` only matches itself: every screen lies under it.
 */
export function liesUnder(path: string, href: string): boolean {
  const clean = path.length > 1 ? path.replace(/\/+$/, '') : path;
  if (href === '/studio') return clean === '/studio';
  return clean === href || clean.startsWith(`${href}/`);
}

/**
 * The key of THE current entry — a section of the rail or a screen of the
 * person — or `undefined` when the page is in neither (a route in no menu).
 */
export function currentEntry(
  nav: readonly NavShape[],
  person: PersonSections,
  section: string | undefined,
  path: string,
): string | undefined {
  const all = nav.flatMap((g) => g.sections);
  if (section && (all.some((s) => s.key === section) || section in person)) return section;
  const destinations = [
    ...all.map((s) => ({ key: s.key, href: s.href })),
    ...Object.entries(person).map(([key, href]) => ({ key, href })),
  ];
  return destinations
    .filter((d) => liesUnder(path, d.href))
    .sort((a, b) => b.href.length - a.href.length)[0]?.key;
}

/** The group holding that entry — derived, never matched again, so the two agree. */
export function currentGroupKey(
  nav: readonly NavShape[],
  entry: string | undefined,
): string | undefined {
  if (entry === undefined) return undefined;
  return nav.find((g) => g.sections.some((s) => s.key === entry))?.key;
}

/**
 * THE SHOOT'S SCREENS (#338). While a shoot is open its screens hang under
 * «Rodajes», and the ink moves to the screen: «Meteo y luz», never «Rodajes»
 * and «Meteo y luz» at once. The rail's key for a shoot screen is namespaced so
 * it can never collide with a section's.
 */
export const SHOOT_ROW_PREFIX = 'shoot:';

/** The ONE current row: the shoot's screen when a shoot is open, else the entry. */
export function currentRow(entry: string | undefined, shootScreen?: string): string | undefined {
  return shootScreen ? `${SHOOT_ROW_PREFIX}${shootScreen}` : entry;
}

/**
 * Which screen of a shoot a path is, for a page that declared none: the row
 * whose path it is, or the row a STEP page belongs to. `rest` is what comes
 * after `/studio/rodajes/<id>` (`''` is the summary). A query or a trailing
 * slash does not change the answer; an unknown page answers `undefined`.
 */
export function shootScreenOf(
  screens: readonly { key: string; path: string }[],
  steps: Readonly<Record<string, string>>,
  rest: string,
): string | undefined {
  const clean = rest.split(/[?#]/)[0].replace(/\/+$/, '');
  return screens.find((s) => s.path === clean)?.key ?? steps[clean];
}
