// SPDX-License-Identifier: AGPL-3.0-or-later
import { type ReactElement, type ReactNode, useRef, useState } from 'react';
import {
  ActivityIndicator,
  type LayoutChangeEvent,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  type RefreshControlProps,
  ScrollView,
  Text,
  View,
} from 'react-native';
import { type Edge, SafeAreaView } from 'react-native-safe-area-context';
import { useTheme } from '@/theme/useTheme';
import { CONTENT_MAX_WIDTH, useLayout } from './layout';

/**
 * The frame every screen shares.
 *
 * ## Mirrors `apps/web/src/layouts/Studio.astro`, minus the two containers
 *
 * The studio's shell is a header, a row of section groups and a `max-w-[1400px]`
 * body. On a phone the row of groups is the tab bar and the width cap is the
 * device, so what is left of that layout here is: the ground colour, the rhythm,
 * the pinned chrome and — the reason this component is not optional — the SAFE
 * AREA.
 *
 * ## Why the safe area is a property of the FRAME and not of each screen
 *
 * Before this wave `app/_layout.tsx` mounted `SafeAreaProvider` and nothing
 * consumed it, so every title was drawn under the status bar and under the
 * notch. It is not a rounding error on a phone with a dynamic island: the first
 * line of every screen was behind hardware. Putting the inset here rather than
 * in each screen is what makes it impossible to forget, and `ui.test.tsx`
 * enforces the rest — every file under `app/` has to import this component.
 *
 * `edges` defaults to the top only, and that is measured rather than assumed:
 * `@react-navigation/bottom-tabs` already lifts its screens above the tab bar,
 * which itself sits above the home indicator, so asking for the bottom inset
 * inside a tab leaves a second gap. A screen OUTSIDE the tabs (`/link`) passes
 * `['top', 'bottom']`.
 *
 * **`left` and `right` are legitimate values and always were** — `edges` is
 * `readonly Edge[]`, which is the library's own four-value union — and the
 * review's ask is really about the DEFAULT. It stays vertical, because the
 * horizontal insets are zero in portrait on every device this app supports and
 * adding them would indent every screen by nothing in the ordinary case; a
 * screen that is drawn edge to edge in landscape asks for
 * `['top', 'left', 'right']`. The one piece that always takes them is
 * `StudioHeader`, which draws to the very edge and says so in its own header.
 *
 * ## `useSafeAreaInsets` inside a kit piece: the limit is LIFTED
 *
 * `StudioHeader` wrote down that the hook THROWS without a provider above it, so
 * the kit's suite — which renders each piece bare — could not render a component
 * that used it. That is a property of the SUITE and not of the kit, and the two
 * ways out were measured: teach every piece to avoid the hook (a rule to
 * remember, forever, that only bites in a test), or give the suite the provider
 * (four lines, once). `ui.test.tsx` now mounts everything inside a
 * `SafeAreaProvider` with explicit `initialMetrics` — the library's documented
 * way to have insets with no layout pass — so a kit piece MAY use the hook. What
 * it may not do is assume a provider in the app: `app/_layout.tsx` mounts one,
 * and that is what the rule always really depended on.
 *
 * ## The width cap is BACK, on a regular window (wave 69m, lane a)
 *
 * «Sin contenedor de ancho, que aquí lo pone el aparato», says the kit's table
 * in `docs/MOBILE.md`, and that was true of the only device the app had ever
 * been looked at on. On an iPad it stopped being true in the worst way: the
 * container of `Studio.astro` was gone, so a paragraph ran the whole 1024 pt of
 * the display at about 130 characters a line, and the eye loses the start of the
 * next one somewhere around ninety.
 *
 * So on a regular window (`useLayout`) the scrolling column is capped at
 * `CONTENT_MAX_WIDTH` and centred, and the gutters step up from `space.lg` to
 * `space.xl`. **On a compact window nothing changed** — not a wrapper, not a
 * style, not one point of padding — which is deliberate: the kit's existing
 * suite asserts it by still passing with no edit.
 *
 * `wide` is the way out, for a screen that manages its own columns: a two-pane
 * screen wants the whole window and caps its own reading pane. It is opt-IN
 * rather than opt-out because the cap is right for the twenty-odd screens that
 * are one column, so a screen that forgets to ask gets the better default.
 */
export function Screen({
  children,
  header,
  footer,
  scroll = true,
  padded = true,
  refreshControl,
  edges = ['top'],
  wide = false,
}: {
  children: ReactNode;
  /** Pinned above the scroll area and below the status bar: `StudioHeader`. */
  header?: ReactNode;
  /** Pinned above the bottom edge: the action a screen exists for. */
  footer?: ReactNode;
  scroll?: boolean;
  padded?: boolean;
  refreshControl?: ReactElement<RefreshControlProps>;
  edges?: readonly Edge[];
  /**
   * «I manage my own columns»: no width cap and no wider gutters on a regular
   * window. For a two-pane screen, which owns the reading measure of each of its
   * panes. Ignored on a compact window, where there is only ever one column.
   */
  wide?: boolean;
}) {
  const { colors, space, border } = useTheme();
  const { isRegular } = useLayout();
  /** One column, capped and centred: every screen but a two-pane one, on iPad. */
  const column = isRegular && !wide;
  const padding = padded ? (column ? space.xl : space.lg) : 0;
  /**
   * Whether the body is currently running UNDER the pinned footer.
   *
   * Three numbers decide it and all three come from the scroll view: it only
   * overflows when the content is taller than the viewport, and it is only
   * running under the bar while the reader has not reached the end.
   *
   * They live in REFS and not in state, and that is not an optimisation. The
   * three arrive in three different callbacks and in an order the platform does
   * not promise: with the measurements in state, whichever fires first reads its
   * two siblings out of a render closure that still has them empty, gives up,
   * and — on a screen that overflows and is never scrolled — the line never
   * appears at all. A ref is read at the instant of the event, which is when the
   * number is true.
   */
  const [underFooter, setUnderFooter] = useState(false);
  const viewport = useRef<number | null>(null);
  const content = useRef<number | null>(null);
  const offset = useRef(0);

  function recompute() {
    const seen = viewport.current;
    const tall = content.current;
    if (seen === null || tall === null) return;
    // One point of slack: a content height and a viewport that differ by a
    // rounding error are not a scrollable screen, and a hairline that appears
    // and disappears as the list settles is worse than none.
    const scrollable = tall > seen + 1;
    const atEnd = offset.current + seen >= tall - 1;
    setUnderFooter(scrollable && !atEnd);
  }
  // A screen with pinned chrome already has air between the notch and its
  // title; one without — `/link` is the only one — would start its kicker on
  // the first pixel the inset allows, which reads as cramped rather than as
  // safe. This is the phone's version of the studio's `py-8` under the header.
  const paddingTop = header ? padding : padding + space.md;

  /**
   * The body, wrapped in its column ONLY when there is a column to draw.
   *
   * On a compact window this is `children` and nothing else — the same tree, the
   * same depth, the same styles as before this wave — because a wrapper that is
   * always there and only sometimes does something is a wrapper that changes the
   * layout of every screen on a phone to serve a tablet.
   *
   * `flexGrow: 1` and not `flex: 1`: the container above already grows, and what
   * this has to do is pass that growth THROUGH, so a screen whose empty state
   * centres itself in the viewport still can. `width: '100%'` is what makes
   * `maxWidth` a cap rather than a width — without it the column shrinks to its
   * widest child, which on a screen of short rows is a strip down the middle.
   */
  const body = column ? (
    <View style={{ flexGrow: 1, width: '100%', maxWidth: CONTENT_MAX_WIDTH, alignSelf: 'center' }}>
      {children}
    </View>
  ) : (
    children
  );

  /**
   * The pinned footer's CONTENT takes the same column, and its bar does not.
   *
   * The hairline and the ground are a pinned BAR and a bar spans the window —
   * that is what tells it apart from a card. What sits inside it is the action
   * the screen exists for, and an action that runs 948 pt wide under a 720 pt
   * column reads as belonging to something else. So the box stays full width and
   * the button lines up with the paragraph above it.
   *
   * No `flexGrow` here, unlike the body: this one is as tall as what it holds.
   */
  const pinned = column ? (
    <View style={{ width: '100%', maxWidth: CONTENT_MAX_WIDTH, alignSelf: 'center' }}>
      {footer}
    </View>
  ) : (
    footer
  );

  return (
    <SafeAreaView edges={edges} style={{ flex: 1, backgroundColor: colors.background }}>
      {header}
      {scroll ? (
        <ScrollView
          contentContainerStyle={{
            padding,
            paddingTop,
            paddingBottom: padding + space.xxl,
            flexGrow: 1,
          }}
          keyboardShouldPersistTaps="handled"
          // Measured only when there is a footer to draw a line under: a screen
          // without one pays for nothing. `scrollEventThrottle` is the iOS knob
          // and 16 is one event per frame, which is what a hairline that follows
          // the finger needs.
          {...(footer
            ? {
                scrollEventThrottle: 16,
                onLayout: (event: LayoutChangeEvent) => {
                  viewport.current = event.nativeEvent.layout.height;
                  recompute();
                },
                onContentSizeChange: (_width: number, height: number) => {
                  content.current = height;
                  recompute();
                },
                onScroll: (event: NativeSyntheticEvent<NativeScrollEvent>) => {
                  offset.current = event.nativeEvent.contentOffset.y;
                  recompute();
                },
              }
            : {})}
          {...(refreshControl ? { refreshControl } : {})}
        >
          {body}
        </ScrollView>
      ) : (
        <View style={{ flex: 1, padding, paddingTop }}>{body}</View>
      )}
      {footer ? (
        <View
          style={{
            paddingHorizontal: padding,
            paddingTop: space.md,
            paddingBottom: space.md,
            // The studio's pinned bars: a hairline appears when the body is
            // running UNDERNEATH, and nothing is drawn when the screen fits or
            // the reader has reached the end. A permanent rule under a short
            // screen draws a line between a paragraph and the button that
            // belongs to it; the line's whole job is to say «there is more up
            // there», which is only true while it is true. `borderTopWidth: 0`
            // used to sit here — a border declared and never painted, which read
            // as a decision and was a leftover.
            borderTopWidth: underFooter ? border.hairline : 0,
            borderTopColor: colors.border,
            backgroundColor: colors.background,
          }}
        >
          {pinned}
        </View>
      ) : null}
    </SafeAreaView>
  );
}

/**
 * «Cargando…», centred.
 *
 * It carries the label rather than a bare spinner because a spinner alone says
 * that something is happening and not WHAT — and on this app the two long waits
 * (reading the logbook, checking a credential) mean very different things to
 * whoever is holding the phone.
 */
export function Loading({ label }: { label: string }) {
  const { colors, space, type } = useTheme();
  return (
    <SafeAreaView
      edges={['top', 'bottom']}
      style={{
        flex: 1,
        alignItems: 'center',
        justifyContent: 'center',
        gap: space.md,
        backgroundColor: colors.background,
      }}
    >
      <ActivityIndicator color={colors.mutedForeground} />
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{label}</Text>
    </SafeAreaView>
  );
}
