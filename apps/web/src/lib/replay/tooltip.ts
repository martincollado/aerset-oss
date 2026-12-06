// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THE TOOLTIP OF A CHART DECIDES, before anything is painted (#256).
 *
 * The owner asked for the value at the pointer to be readable AT THE POINT and
 * not only in the line at the top right of the panel. That box is DOM moved by
 * hand inside `Chart.tsx` — no React state per mouse move, for the reason that
 * file's header measures — and DOM cannot be tested by `node --test`. So the
 * three decisions it makes before painting live here, on their own, where they
 * can be checked:
 *
 * 1. **Which side of the cursor the box goes on.** A box that stayed on the
 *    right at the right-hand edge of the plot is drawn outside the plot: the
 *    reading exists, is correct, and nobody can see it.
 * 2. **The text of one row.** `factor` and `unit` are two different things —
 *    3,6 turns the record's m/s into km/h, and « km/h» is the word printed next
 *    to it. A row that printed the record's number with the display's unit is a
 *    WRONG figure and not an ugly one, which is why it has a test rather than a
 *    review.
 * 3. **`mm:ss`.** The same stamp the x axis draws, from the same function: two
 *    ways of writing the same second, four pixels apart, is a screen that
 *    disagrees with itself about when something happened.
 *
 * ## It imports NOTHING, and that is the point
 *
 * `formatDecimals` is reached through the `@numbers` path alias, which is a
 * TypeScript alias and not a runtime one: `node --test` does not resolve it, so
 * a module that imported it could not be tested here at all. The formatter is a
 * parameter instead — `Chart.tsx` passes the real one with the reader's locale
 * and the reader's absent glyph, and the test passes two lines. Same reason
 * `lib/polilinea.ts` and `packages/numbers` import nothing.
 */

/** What a row needs to know about the series it prints. A structural subset of
 *  `SeriesDef` (`lib/replay/charts.ts`) on purpose: this module has no business
 *  knowing about column names, colour tokens or axes. */
export interface TooltipSeries {
  label: string;
  /** How many decimals to print. Zero when the panel does not say. */
  decimals?: number;
  unit?: string;
  /** Display factor, applied here and never written back into the data. */
  factor?: number;
}

/** How a number becomes text. `formatDecimals` with the reader's locale and the
 *  reader's absent glyph already bound — see the header. */
export type TooltipFormat = (value: number | null | undefined, decimals: number) => string;

export interface TooltipRow {
  label: string;
  /** The figure with its unit, or the absent glyph ALONE. */
  value: string;
}

export interface TooltipBox {
  width: number;
  height: number;
}

/** The plot area, in the coordinates the box is positioned in. */
export interface TooltipArea {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface TooltipPlacement {
  left: number;
  top: number;
  /** Which side of the cursor the box ended up on. Returned so the flip can be
   *  asserted, and so a caller could point an arrow the right way. */
  side: 'left' | 'right';
}

/**
 * A moment as `mm:ss` from take-off.
 *
 * `toLocaleString` is not used, for the reason `packages/numbers` writes down:
 * this is a stopwatch and not a clock, and its shape must not move with the
 * runtime's locale data. The minutes are NOT padded because the x axis under it
 * does not pad them either.
 */
export function tooltipStamp(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/**
 * ONE LINE of the box: the series' label and its value at the cursor.
 *
 * The unit is appended only when there IS a number, which is the same rule the
 * readout at the top right follows: «— m» would read as a measurement of zero
 * metres with a typo in it, rather than as a hole in the record.
 */
export function tooltipRow(
  series: TooltipSeries,
  raw: number | null | undefined,
  format: TooltipFormat,
): TooltipRow {
  const value = tooltipValue(series, raw);
  const shown = format(value, series.decimals ?? 0);
  return {
    label: series.label,
    value: value === null ? shown : `${shown}${series.unit ?? ''}`,
  };
}

/**
 * The recorded value as the chart DRAWS it, i.e. with the display factor.
 *
 * Exported because the coloured dot on the line needs the same number the row
 * prints: the dot is placed with `valToPos`, and a dot computed from the raw
 * value while the row printed the converted one would sit somewhere the curve
 * never went.
 */
export function tooltipValue(series: TooltipSeries, raw: number | null | undefined): number | null {
  if (typeof raw !== 'number' || !Number.isFinite(raw)) return null;
  return series.factor === undefined ? raw : raw * series.factor;
}

/**
 * WHERE THE BOX GOES, given the cursor, the box's measured size and the plot.
 *
 * Beside the cursor and never on top of it, so the curve stays readable; on the
 * other side when there is no room on the preferred one; and clamped into the
 * plot area in both axes, because the box that matters most is the one at the
 * end of the flight, which is exactly where the right-hand edge is.
 *
 * Everything is in the SAME coordinate space, whichever the caller chose — the
 * component works in CSS pixels relative to the box that holds the canvas.
 */
export function tooltipPlacement(
  cursor: { left: number; top: number },
  box: TooltipBox,
  area: TooltipArea,
  gap = 12,
): TooltipPlacement {
  const side: 'left' | 'right' =
    cursor.left + gap + box.width <= area.left + area.width ? 'right' : 'left';
  const wanted = side === 'right' ? cursor.left + gap : cursor.left - gap - box.width;

  // `max` LAST on purpose: when the box is wider (or taller) than the plot area
  // the two clamps disagree, and the one that wins has to be the left/top edge —
  // a box pinned to the left overflows where there is room, one pinned to the
  // right overflows over the axis and the panel's border.
  const left = Math.max(area.left, Math.min(wanted, area.left + area.width - box.width));
  const top = Math.max(
    area.top,
    Math.min(cursor.top - box.height / 2, area.top + area.height - box.height),
  );
  return { left, top, side };
}
