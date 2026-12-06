// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { EmptyState } from './EmptyState';
import { CONTENT_MAX_WIDTH } from './layout';

/**
 * The master column, in points.
 *
 * The number is chosen by what it has to HOLD and checked against what it
 * leaves. A compact card of the logbook is a date, an aircraft, a duration and a
 * place: at 360 pt the date and the duration share a line with room to spare and
 * a place name like «Santander (Cantabria)» fits on one, which is the width
 * every list in this app was already composed for — a phone is 393 and the kit's
 * own gutters take 32 of them.
 *
 * What it LEAVES is the half that could go wrong, and it was looked at rather
 * than reasoned about. On an iPad Air 11" in portrait (820 pt) the rail takes
 * 232 and this column 360, so the detail gets 228 — a third of what the reading
 * cap allows, and the shape the first draft of this file expected to be too
 * narrow. Photographed on the simulator on 2026-09-10 with a real flight open,
 * it reads: the sheet is short label-over-value rows, which `Row` stacks by
 * default, so the only running prose in it wraps to three comfortable lines.
 * **The measurement is what settled it, not the arithmetic.**
 *
 * The narrowest regular window this app can meet is 768 pt, where the detail
 * would be 176. That is accepted rather than hidden, and it is accepted because
 * of what it is: an iPad mini in portrait, one shape below the narrowest device
 * this was looked at on. A screen that ever finds that too tight decides for
 * itself — it passes its own `masterWidth`, or does not split at all. **This
 * component makes neither decision** — see below.
 */
export const MASTER_WIDTH = 360;

/**
 * TWO PANES: a fixed list on the left, what it points at on the right.
 *
 * The shape a desktop-class application has for a logbook, a mailbox or a list
 * of spots — and the shape an iPad has been missing since the first day this app
 * installed on one, where the whole product was a 393 pt phone column stretched
 * across 1024 pt of display.
 *
 * ## It is DUMB, and that is the whole contract
 *
 * There is no navigation inside, no selection state, no width class read and no
 * knowledge of what either pane holds. It is a row, a fixed column, a hairline,
 * a flexible column with a reading cap, and a placeholder for the case where
 * nothing has been chosen yet. Everything else belongs to the screen:
 *
 * - **Whether to split at all** is `useLayout()`'s answer read by the SCREEN.
 *   Putting the check in here would mean a component that renders one of two
 *   completely different trees depending on a hook — so a caller could not see,
 *   at its own call site, which one it was getting — and it would force every
 *   caller to hand over a compact tree it does not use on a tablet.
 * - **What is selected** is the screen's state, because the screen is also what
 *   pushes a route on a compact window and what reads a deep link.
 * - **Scrolling is the CALLER's**, and this is the one that looks like an
 *   omission and is not. A master-detail whose two columns scroll TOGETHER is
 *   not a master-detail: reading to the end of a long sheet would carry the list
 *   off the top of the window. So each pane is handed in already wrapped in its
 *   own `ScrollView` — which is also what lets the list carry a
 *   `RefreshControl` and the sheet not carry one, without this component
 *   growing a prop per scroll knob.
 *
 * The reason for all of that is that it is meant to be used more than once: the
 * logbook is the first, the community's spots and their sheet are the next.
 *
 * ## The hairline is a VIEW and not a border
 *
 * A `borderRightWidth` on the master would be part of that column's box, so a
 * caller that gave its list a background would paint over it, and a caller that
 * changed `masterWidth` would move the rule by a hairline. A one-pixel view
 * between the two is a piece of the SPLIT, which is what it is.
 *
 * ## The reading cap is on the DETAIL and never on the master
 *
 * `CONTENT_MAX_WIDTH` is a measure for prose, and the right pane is where the
 * prose is: on a 1366 pt landscape iPad, after the rail and this column, the
 * detail has 774 pt, and a paragraph that wide is past the point where the eye
 * finds the start of the next line. The master is a list of short rows and is
 * already capped by `masterWidth`.
 */
export function SplitPane({
  master,
  detail,
  masterWidth = MASTER_WIDTH,
  emptyTitle,
  emptyDescription,
}: {
  /** The list. Wrap it in its own `ScrollView`: this component does not scroll. */
  master: ReactNode;
  /**
   * What the list points at, likewise already scrollable. `null` is the ordinary
   * state — nothing chosen yet — and draws the placeholder.
   */
  detail?: ReactNode;
  /** How wide the list is, in points. Defaults to `MASTER_WIDTH`. */
  masterWidth?: number;
  /** «Elige un vuelo de la lista». Written by the caller, in plain language. */
  emptyTitle: string;
  /** What the right pane will hold once something is chosen, or why it is empty. */
  emptyDescription?: string;
}) {
  const { colors, space, border } = useTheme();

  return (
    <View style={{ flex: 1, flexDirection: 'row' }}>
      <View style={{ width: masterWidth }}>{master}</View>
      <View style={{ width: border.hairline, backgroundColor: colors.border }} />
      <View style={{ flex: 1 }}>
        {detail ? (
          <View
            style={{ flex: 1, width: '100%', maxWidth: CONTENT_MAX_WIDTH, alignSelf: 'center' }}
          >
            {detail}
          </View>
        ) : (
          // Centred in the pane and NOT pinned to the top: the placeholder is
          // not the beginning of a document, it is the whole of what this half
          // of the screen says right now.
          //
          // `EmptyState` and not a sentence of its own, because the kit already
          // owns this drawing — a dashed box, the honest tone of `DESIGN.md`,
          // and no exclamation marks — and a second one would be the same
          // decision made twice. It carries no action here on purpose: the way
          // out is the list two centimetres to the left, and a button repeating
          // «elige uno» would point at it.
          <View style={{ flex: 1, justifyContent: 'center', padding: space.xl }}>
            <EmptyState
              title={emptyTitle}
              {...(emptyDescription ? { description: emptyDescription } : {})}
            />
          </View>
        )}
      </View>
    </View>
  );
}
