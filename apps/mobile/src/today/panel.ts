// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Shoot } from '@/field/today';
import type { PapersMessages } from '@/i18n/messages';
import { type PapersSummary, validityOf } from '@/papers/model';

/**
 * THE PANEL'S ARITHMETIC. «Hoy» is the studio's home screen composed for a field,
 * and everything about it that can be wrong on its own lives here, with a test.
 *
 * The split is the one `@/field/today` and `@/fly/point` already make, and the
 * rule that shapes the file is theirs too: **nothing in here judges anything.**
 * The weather verdict is the API's, the tone of the paperwork is
 * `@/papers/model`'s, and the words are the catalogue's. What these functions do
 * is decide the ORDER a phone reads them in, which point to ask about, and how
 * many rows fit — three decisions a component cannot be made to assert.
 */

/**
 * THE COLUMN, and it is fixed.
 *
 * Five blocks in this order, and the order is the reason the screen exists: the
 * shoot of the day is read AGAINST the weather over its location, the warnings
 * against the paperwork that produced most of them, and «pendiente» last because
 * it is the only block about this phone rather than about the studio
 * (`DESIGN.md`, «una rejilla bento se compone por lo que se lee CONTRA qué»).
 *
 * **The numerals are FIXED and do not close up.** `PageHeader` is `01` — the rule
 * of #204, «lo lleva la cabecera cuando la cabecera tiene antetítulo» — and these
 * five are `02`…`06` whatever any reader answers. A gap reads as «esa sección no
 * tiene nada que decir hoy», which is exactly right on a panel; a numeral that
 * moved because the API returned one checklist block fewer would stop naming a
 * section and start naming a position, which is the failure #204 and #100 both
 * write down. It is also why the checklist's own blocks are UNNUMBERED here: how
 * many of them there are is the API's answer, so they cannot be allowed to spend
 * the panel's numerals.
 */
export const PANEL_SECTIONS = ['shoot', 'here', 'notices', 'papers', 'pending'] as const;

export type PanelSection = (typeof PANEL_SECTIONS)[number];

export function panelNumeral(section: PanelSection): string {
  return `${PANEL_SECTIONS.indexOf(section) + 2}`.padStart(2, '0');
}

/**
 * The next shoot in the diary, for the day there is none today.
 *
 * `todaysShoots` answers «what am I flying now» and this answers «when do I fly
 * next», which is the only useful thing an empty day can say. Strictly AFTER
 * today: a shoot of this morning that has already been flown is not «el próximo»,
 * and today's shoots have their own block above. Earliest date wins, and within a
 * date the earliest hour, with an hourless shoot last — the order
 * `todaysShoots` already established, so the two blocks cannot disagree about
 * which shoot is «the first one».
 */
export function nextShoot(shoots: readonly Shoot[], today: string): Shoot | null {
  return (
    shoots
      .filter((shoot) => shoot.scheduled_date > today)
      .sort(
        (left, right) =>
          left.scheduled_date.localeCompare(right.scheduled_date) ||
          (left.start_time ?? '99:99').localeCompare(right.start_time ?? '99:99'),
      )
      .at(0) ?? null
  );
}

/** A coordinate, or `null`. `lat`/`lon` are both nullable on `LocationOut`. */
export type Coordinate = { lat: number; lon: number };

/**
 * WHERE A SHOOT FALLS, off the shoot's own row.
 *
 * `ShootDetailOut` carries `location_lat` and `location_lon` since contract
 * 1.9.0, **in the LISTING as well as in the detail**, so «Hoy» no longer hops to
 * `GET /v1/locations/{id}` for two numbers — and a diary of twenty shoots is no
 * longer twenty round trips for a point most cards never paint.
 *
 * **`null` is the ORDINARY case and not a failure**: a location written down by
 * name and never marked on a map is a legitimate record, so a caller with `null`
 * skips the point instead of falling back to `0, 0` — which is a real place in
 * the Gulf of Guinea and the one wrong answer available here. A genuine zero is
 * kept, for the same reason: it is a reading and not an absence.
 */
export function shootPoint(
  shoot: { location_lat?: number | null; location_lon?: number | null } | null,
): Coordinate | null {
  return pointOf(shoot ? { lat: shoot.location_lat, lon: shoot.location_lon } : null);
}

/**
 * The point «aquí y ahora» asks about.
 *
 * The shoot's location comes FIRST and the phone's own fix is the fallback, which
 * is the opposite of `/fly`: that screen answers «what applies where I am
 * standing», and this block answers «what applies where I am going to fly» — the
 * pilot reading it at seven in the morning is at home, and the weather over the
 * kitchen is not the weather over La Magdalena. A location with no coordinates
 * written down is not an error; it falls through to the phone.
 */
export function pointOf(
  location: { lat?: number | null; lon?: number | null } | null,
): Coordinate | null {
  const lat = location?.lat;
  const lon = location?.lon;
  if (lat === null || lat === undefined || lon === null || lon === undefined) return null;
  return { lat, lon };
}

/**
 * HOW MANY WARNINGS FIT ON A PANEL: three.
 *
 * The same figure the studio's own panel shows before «Ver todos los avisos», and
 * the reason is not symmetry: the block has to be readable without scrolling past
 * the two blocks under it, and a list that is nearly the whole inbox is the inbox.
 */
export const NOTICES_ON_PANEL = 3;

export function latestNotices<T>(rows: readonly T[], limit: number = NOTICES_ON_PANEL): T[] {
  return rows.slice(0, limit);
}

/**
 * The paperwork's two figures, from what `GET /v1/documents/expiring` returned.
 *
 * It goes through `validityOf` — `@/papers/model`, the same function the papers
 * screen paints its chips with — and NOT through `days_left`, which the API
 * measures against the SERVER's `date.today()`. A pilot in a field has the
 * phone's calendar and no other, and the two differ for one paper for one night
 * whenever the two clocks straddle midnight. One arithmetic for both screens is
 * also what stops «caduca pronto» meaning two things one tap apart.
 *
 * Nothing here re-derives the ninety-day horizon: the route was asked for it, so
 * a row that is present is inside it by construction, and `valid` cannot occur.
 */
export function expirySummary(rows: readonly { expires_on: string }[], today: Date): PapersSummary {
  let expired = 0;
  let soon = 0;
  for (const row of rows) {
    const { state } = validityOf(row.expires_on, today);
    if (state === 'expired') expired += 1;
    else if (state === 'soon') soon += 1;
  }
  return { expired, soon };
}

/**
 * «2 caducados · 1 caduca pronto», or «Todo en vigor».
 *
 * Word for word the line `/studio/papeles` prints (`ExpirySummary` there), from
 * the same fields of the catalogue, because a figure that is called two things on
 * two screens of one product is a figure nobody trusts. Composed here rather than
 * imported from that screen so the panel does not depend on another lane's file.
 */
export function papersLine(summary: PapersSummary, words: PapersMessages): string {
  const parts: string[] = [];
  if (summary.expired > 0) {
    parts.push(
      `${summary.expired} ${
        summary.expired === 1 ? words.summaryExpiredOne : words.summaryExpiredMany
      }`,
    );
  }
  if (summary.soon > 0) {
    parts.push(
      `${summary.soon} ${summary.soon === 1 ? words.summarySoonOne : words.summarySoonMany}`,
    );
  }
  return parts.length > 0 ? parts.join(' · ') : words.summaryAllValid;
}

/**
 * The earliest shoot a paper stops covering, out of the whole answer.
 *
 * `blocks_shoot_on` is **the one field only this route can fill in**: it crosses
 * the expiry with the shoot calendar, which the phone does not read. It earns a
 * line of its own on the panel — and the earliest one is the only one worth
 * printing, because it is the one that bites first.
 */
export function firstBlockedShoot(
  rows: readonly { blocks_shoot_on?: string | null }[],
): string | null {
  const dates = rows
    .map((row) => row.blocks_shoot_on)
    .filter((date): date is string => typeof date === 'string' && date.length > 0)
    .sort();
  return dates.at(0) ?? null;
}
