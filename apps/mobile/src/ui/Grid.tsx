// SPDX-License-Identifier: AGPL-3.0-or-later
import { Children, type ReactNode } from 'react';
import { View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { CONTENT_MAX_WIDTH, type Layout, RAIL_WIDTH, useLayout } from './layout';

/**
 * DIVIDING THE WIDTH A SCREEN HAS, and it is decided here and nowhere else.
 *
 * `layout.ts` answers HOW WIDE the window is; this file answers WHAT TO DO with
 * that width — how many cards fit side by side, and whether two panes fit at
 * all. The two questions live together because they share the one number the
 * hook does not publish: **how much of the window a screen actually gets**.
 *
 * ## `useWindowDimensions` is the WINDOW, and a regular screen is 232 pt narrower
 *
 * This is the trap of the whole file. On a regular window the navigator draws
 * `NavRail` on the LEFT edge (`tabBarPosition: 'left'`, wave 69m lane a), so the
 * screen's own box is `width - RAIL_WIDTH`. `useLayout()` reports the window,
 * because that is what decides the width CLASS — and a screen that composed two
 * panes out of it would be laying out 232 pt of column that is not there.
 *
 * On the narrowest iPad in portrait that is the difference between 820 and 588,
 * which is the difference between «two panes fit» and «two panes are 294 pt
 * each». So the arithmetic below subtracts the rail, and says so.
 *
 * Measuring the box with `onLayout` would be exact and was not chosen: it
 * arrives one frame late, so every regular screen would paint its phone layout
 * and then jump, and a pure function is what lets the decision be asserted
 * without rendering anything.
 */

/** Compact is one column; the rest is the window minus the rail and the gutters. */
export function availableWidth(layout: Layout, gutter: number): number {
  const rail = layout.isRegular ? RAIL_WIDTH : 0;
  return Math.max(0, layout.width - rail - gutter * 2);
}

/**
 * HOW MANY CARDS FIT ACROSS, and the answer is 1, 2 or 3.
 *
 * One on a phone, because that is the app every screen was designed for. Two on
 * a regular window in portrait and three in landscape — the class alone would
 * not do, because the same iPad is 820 pt one way and 1180 the other, and three
 * columns of 250 pt on the narrow side is a card per word.
 *
 * `max` is what a caller uses to say «my cards do not survive being that
 * narrow». It can only make the grid NARROWER: a screen that asked for four
 * would be overruling the measure above with a preference.
 */
export function columnsFor(layout: Layout, max?: number): number {
  const natural = !layout.isRegular ? 1 : layout.orientation === 'landscape' ? 3 : 2;
  return Math.max(1, Math.min(natural, max ?? natural));
}

/**
 * WHETHER TWO PANES FIT, and how wide the first one is.
 *
 * The reading pane is `CONTENT_MAX_WIDTH · 0.55` — a little over a phone's
 * column, which is the width every list and every checklist in this app was
 * drawn for. What decides is what is LEFT: the second pane never goes below
 * `MIN_SECOND_PANE`, because two panes that are both too narrow is worse than
 * one pane that is right.
 *
 * The consequence is written down rather than discovered: **an iPad in PORTRAIT
 * does not split**. 820 pt minus the rail and the gutters is 556, and the split
 * needs 396 + 24 + 360 = 780. The 12.9" (1024 → 760) does not either, and every
 * iPad in landscape does. A phone on its side is regular and comes out single
 * too, which is right — it is the device with the least height to spare.
 */
export const FIRST_PANE_WIDTH = Math.round(CONTENT_MAX_WIDTH * 0.55);

/**
 * The floor for the pane that is left over.
 *
 * 360 pt is the narrowest phone this app supports (an iPhone SE is 375, and 360
 * is the Android figure under it), so a second pane is never asked to hold less
 * than a phone already holds. Below that the honest layout is one column.
 */
export const MIN_SECOND_PANE = 360;

export type PaneSplit = {
  /** Whether the screen should draw two panes at all. */
  split: boolean;
  /** The first pane's width in points; `0` when there is only one column. */
  first: number;
  /** The gap between the two panes, from the theme's rhythm. */
  gap: number;
};

export function paneSplit(
  layout: Layout,
  gutter: number,
  gap: number,
  /**
   * The first pane's width, for a screen whose list has its own measure —
   * `SplitPane`'s `MASTER_WIDTH` is 360 and «Hoy»'s reading pane is 396.
   */
  first: number = FIRST_PANE_WIDTH,
): PaneSplit {
  const available = availableWidth(layout, gutter);
  const split = layout.isRegular && available >= first + gap + MIN_SECOND_PANE;
  return { split, first: split ? first : 0, gap };
}

export type GridProps = {
  children: ReactNode;
  /** A cap on the columns, for cards that stop being readable when narrow. */
  max?: number;
  /** Defaults to `space.lg`, which is the rhythm every card already sits on. */
  gap?: number;
};

/**
 * A ROW OF CARDS THAT WRAPS, and on a phone it is not there at all.
 *
 * `columns === 1` returns the children BARE — no wrapper, no style, not one
 * point of padding — which is the same decision `Screen` makes about its width
 * cap: a component that is always in the tree and only sometimes does something
 * is a component that changed the layout of every phone screen to serve a
 * tablet. The compact suites are what prove it, by still passing untouched.
 *
 * The rows are built EXPLICITLY rather than with `flexWrap`, and that is what
 * makes the columns exact: each cell is `flex: 1` inside a row of `columns`
 * cells, so three cards share whatever is left after two gaps, with no
 * percentage that has to guess what a gap costs. A short last row is padded with
 * empty cells, because a lone card stretched across the full width in a grid
 * reads as a different kind of thing.
 *
 * `alignItems: 'stretch'` is the other half: cards in a row are as tall as the
 * tallest, so the grid keeps its lines instead of stepping.
 */
export function Grid({ children, max, gap }: GridProps) {
  const layout = useLayout();
  const { space } = useTheme();
  const columns = columnsFor(layout, max);
  const gutter = gap ?? space.lg;

  if (columns === 1) return <>{children}</>;

  const cells = Children.toArray(children);
  const rows: ReturnType<typeof Children.toArray>[] = [];
  for (let index = 0; index < cells.length; index += columns) {
    rows.push(cells.slice(index, index + columns));
  }

  return (
    <View style={{ gap: gutter }}>
      {rows.map((row, rowIndex) => (
        <View
          // The row's rank IS its identity: rows are re-derived whole from one
          // list on every render and hold no state of their own, so there is
          // nothing for a stable key to preserve.
          // biome-ignore lint/suspicious/noArrayIndexKey: a row's rank is its identity
          key={`row-${rowIndex}`}
          style={{ flexDirection: 'row', alignItems: 'stretch', gap: gutter }}
        >
          {row.map((cell, cellIndex) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: a cell's rank is its identity
            <View key={`cell-${cellIndex}`} style={{ flex: 1 }}>
              {cell}
            </View>
          ))}
          {Array.from({ length: columns - row.length }).map((_empty, fillerIndex) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: a filler has no identity but its rank
            <View key={`filler-${fillerIndex}`} style={{ flex: 1 }} />
          ))}
        </View>
      ))}
    </View>
  );
}
