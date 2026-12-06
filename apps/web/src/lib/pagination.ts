// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Pagination by ADDRESS for the studio's server-rendered lists (issue #298).
 *
 * A page is a query parameter, `?pagina=N`, and the pager is a row of LINKS: a
 * page can be shared, the back button walks it, and it works before any script
 * runs — the same reasons the catalogue's filters already live in the URL. So
 * everything here is arithmetic over numbers and query strings; no island, no
 * state, and no import at all (the rule `packages/numbers` follows), so the
 * tests run with `node --test` and an island could take it for free.
 *
 * ## The four rules a pager has to keep, and where each one lives
 *
 * - **Page 1 has no parameter.** `/studio/catalogo` and `…?pagina=1` would be
 *   two addresses for one page; `hrefForPage` drops it, so the first page of
 *   every filter is the address the filter already had.
 * - **The other filters survive a page change, and a page does not survive a
 *   filter change.** `hrefForPage` keeps every parameter and only sets
 *   `pagina`; the filter forms and chips of a screen build their addresses
 *   WITHOUT it, so pressing a shelf on page 3 lands on page 1 of that shelf
 *   instead of on an empty page 3.
 * - **An address the pager could not have written reads as page 1**
 *   (`pagina=0`, `-2`, `abc`, `2.5`): an old or hand-typed link is not an error
 *   worth a 400. A page PAST the end is different — the screen knows the total
 *   and sends the person to the last page that exists.
 * - **The window of numbers is short and always shows both ends**: first, last,
 *   the current page and its neighbours, with a gap marker between runs. Seven
 *   pages of a phone-width row, never a hundred links.
 */

/** The query parameter. Spanish, like every other address a person reads here. */
export const PAGE_PARAM = 'pagina';

/**
 * Cards per page of the studio CATALOGUE. Measured, not picked: the grid is 1, 2,
 * 3 and 4 columns wide (`sm`, `lg`, `2xl`), so a page has to be a multiple of 12
 * to end on a FULL row at every width — a half-empty last row reads as «the list
 * ran out». 12 is two rows at the widest, which turns browsing 71 models into
 * six pages; 24 is six rows at the widest and eight at three columns, and puts
 * the 71 of 2026-09-23 on three pages. 36 would make the first page carry half
 * the catalogue again.
 */
export const CATALOGUE_PAGE_SIZE = 24;

/** The page a `?pagina=` value names: a positive integer, else 1. */
export function parsePage(raw: string | null | undefined): number {
  if (raw == null || !/^\d+$/.test(raw.trim())) return 1;
  const n = Number(raw.trim());
  return Number.isSafeInteger(n) && n >= 1 ? n : 1;
}

/** How many pages `total` rows fill. Never 0: an empty list is still one page. */
export function pageCount(total: number, size: number): number {
  if (!(size > 0)) throw new RangeError('page size must be positive');
  return Math.max(1, Math.ceil(Math.max(0, total) / size));
}

/** The API offset of a page. */
export function offsetOf(page: number, size: number): number {
  return (Math.max(1, page) - 1) * size;
}

/** A page number, or a gap between two runs of them. */
export type PageLink = number | 'gap';

/**
 * The numbers the pager shows: both ends, the current page and `around` pages
 * on each side of it, with `'gap'` where numbers are skipped. A gap that would
 * hide exactly ONE number shows that number instead — «1 … 3» saves no room over
 * «1 2 3» and hides a page for nothing.
 */
export function pageWindow(current: number, pages: number, around = 1): PageLink[] {
  if (pages <= 1) return [1];
  const page = Math.min(Math.max(1, current), pages);
  const shown = new Set<number>([1, pages]);
  for (let p = page - around; p <= page + around; p++) {
    if (p >= 1 && p <= pages) shown.add(p);
  }
  const sorted = [...shown].sort((a, b) => a - b);
  const out: PageLink[] = [];
  let previous = 0;
  for (const p of sorted) {
    if (p - previous === 2) out.push(previous + 1);
    else if (p - previous > 2) out.push('gap');
    out.push(p);
    previous = p;
  }
  return out;
}

/**
 * The address of `page` on a screen at `path` whose current query is `search`:
 * every other parameter kept, `pagina` set — or DROPPED on page 1, so the first
 * page has one address. `ok` (the PRG confirmation, `Flash.astro`) is dropped
 * too: a confirmation belongs to the render it followed, not to the next page.
 */
export function hrefForPage(path: string, search: string | URLSearchParams, page: number): string {
  const query = new URLSearchParams(search);
  query.delete('ok');
  if (page <= 1) query.delete(PAGE_PARAM);
  else query.set(PAGE_PARAM, String(page));
  const rest = query.toString();
  return rest ? `${path}?${rest}` : path;
}
