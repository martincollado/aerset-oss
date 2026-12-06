// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHICH warnings the panel shows, and in what order (wave 66, review #161).
 *
 * The panel used to paint every unread warning the API returned, in the order
 * the API returned them — newest first, severity ignored. Measured on the
 * development studio on 2026-09-09: twenty-four cards, sixteen of them the same
 * informational «tu exportación está lista», and the two red ones —an expired
 * EARO and a lapsed insurance policy— at the BOTTOM of the pile, seven thousand
 * pixels above the first thing anyone could act on. The first screen of the day
 * had stopped answering the one question it exists for.
 *
 * That is not an exotic state. `GET /v1/notifications` caps at a hundred, one
 * bulk flight import writes one notice per job, and the panel had no cap of its
 * own — the more the product works, the less the panel says.
 *
 * Two rules, and neither invents anything the screen did not already do:
 *
 *  - **By severity first.** The panel already paints `CRITICAL` with a red rule
 *    and `WARN` in red; ordering by the same scale is what makes that colour
 *    mean something. Within one severity the newest still comes first.
 *  - **Capped, with the way out already on screen.** The deadline list is cut at
 *    ten and the project grid at six; this is the same house rule applied to the
 *    loudest cards on the page. «Ver todos los avisos →» is painted whenever
 *    there is anything at all, so nothing is hidden without a door beside it.
 *
 * It lives here and not in the `.astro` so it can be run by `node --test`
 * without a bundler, exactly like `internal-path.ts`: what is being fixed is an
 * ORDER, and an order is only really pinned by a test that can compare two.
 */

/** The three the API writes, most urgent first. Anything else sorts last. */
const SEVERITY_ORDER = ['CRITICAL', 'WARN', 'INFO'] as const;

/** How many the panel paints. The rest are one click away, said on the screen. */
export const PANEL_NOTICE_CAP = 5;

export interface RankableNotice {
  severity: string;
  created_at: string;
}

const rank = (severity: string): number => {
  const i = (SEVERITY_ORDER as readonly string[]).indexOf(severity);
  // An unknown severity goes AFTER the three we know rather than before them: a
  // kind the panel cannot colour must not be able to push a red one off the cut.
  return i === -1 ? SEVERITY_ORDER.length : i;
};

/**
 * The warnings the panel paints: most severe first, newest first within that,
 * cut at `cap`.
 *
 * It does not mutate its argument — the caller also counts the full list to
 * decide whether to paint the «ver todos» link.
 */
export function panelNotices<T extends RankableNotice>(
  notices: readonly T[],
  cap: number = PANEL_NOTICE_CAP,
): T[] {
  return [...notices]
    .sort((a, b) => {
      const bySeverity = rank(a.severity) - rank(b.severity);
      if (bySeverity !== 0) return bySeverity;
      // Newest first. Compared as ISO strings, which sort chronologically, so no
      // `Date` is built for a comparison that runs once per card.
      return a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0;
    })
    .slice(0, cap);
}
