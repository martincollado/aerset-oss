// SPDX-License-Identifier: AGPL-3.0-or-later
import { useWindowDimensions } from 'react-native';

/**
 * HOW WIDE THE APP IS, AND IT IS DECIDED HERE AND NOWHERE ELSE.
 *
 * The app installs on an iPad already (`ios.supportsTablet`) and until this wave
 * every screen was one phone column of 393 pt stretched across a 1024 pt
 * display, in portrait only. This module is the foundation for the other shape:
 * one hook, one threshold, three numbers written down with their reason, so a
 * screen that wants two panes asks a question instead of measuring the device
 * again — which is how two screens end up disagreeing about what «wide» is.
 *
 * ## The threshold is 768 pt, and iPhone LANDSCAPE counts as regular on purpose
 *
 * Every iPad this app can run on is at least 768 pt wide in PORTRAIT: 768 (iPad
 * mini and the 9.7"), 820 (iPad Air 10.9"), 834 (iPad 11") and 1024 (iPad Pro
 * 12.9"). So 768 is not a round number borrowed from a CSS framework, it is the
 * narrowest tablet, and it is the point below which a second pane would leave
 * two columns too narrow to read.
 *
 * A phone on its side is ALSO regular, and that is a decision and not a side
 * effect: an iPhone 16 Pro in landscape is 874 pt wide and an iPhone 16 Pro Max
 * is 932, which is wider than the narrowest iPad. Drawing a phone column down
 * the middle of that display — with the bottom tab bar eating the little height
 * a landscape phone has left — is worse on every count than the rail. So the
 * class is a property of the WIDTH and never of the device: there is one code
 * path, and the iPad is what makes it easy to look at.
 *
 * The one phone that stays compact in landscape is a small one (an iPhone SE is
 * 667 pt on its side), which is exactly the device with no room for a rail.
 */
export const REGULAR_MIN_WIDTH = 768;

/**
 * The reading column, in points.
 *
 * `apps/web` writes its measure as `max-w-[70ch]` in ninety-five places — by a
 * wide margin the most repeated width in the studio — and `ch` is the advance of
 * «0» in the running face, which for DM Sans is a little over half its em. At
 * the web's own 16 px that puts seventy characters at roughly 700 px, and 720 is
 * that rounded to the rhythm (45 × `space.lg`). It is a ROUNDED figure and not a
 * glyph measured in a rasteriser, which is said out loud because the alternative
 * — a number that looks measured and is not — is the class of thing this
 * repository has paid for before.
 *
 * Why the column is capped at all: on a 1024 pt iPad a paragraph that runs the
 * full width is about 130 characters per line, and the eye loses the start of
 * the next one. What is left over becomes margin, and on a two-pane screen it
 * becomes the second pane.
 */
export const CONTENT_MAX_WIDTH = 720;

/**
 * The navigation rail, in points.
 *
 * The number is chosen by what is LEFT and not by what it holds. On the
 * narrowest regular device (768 pt) the content keeps 536 pt, which is still
 * wider than the widest phone this app supports (440 pt, an iPhone 16 Pro Max in
 * portrait) — so a two-pane screen on the smallest iPad always has at least a
 * phone's worth of column after the rail, which is the width every screen in
 * this app was already designed for.
 *
 * What it holds fits comfortably inside that: two `space.lg` gutters, a 20 pt
 * glyph, `space.md` of gap and the longest of the five labels on ONE line, in
 * either language. That is what makes the rail a list of NAMES rather than a
 * strip of glyphs — a bare icon column would be smaller and would also be the
 * one piece of chrome that stops saying what it does.
 *
 * It is 232 and not the 320 of a UIKit sidebar because this rail is navigation
 * and nothing else: it holds no list, no search field and no second level.
 */
export const RAIL_WIDTH = 232;

/** Compact is a phone column; regular is wide enough for two panes. */
export type WidthClass = 'compact' | 'regular';

export type Orientation = 'portrait' | 'landscape';

export type Layout = {
  widthClass: WidthClass;
  orientation: Orientation;
  /** The window's width in points, as the platform reports it right now. */
  width: number;
  height: number;
  /** `widthClass === 'regular'`, which is what almost every caller wants. */
  isRegular: boolean;
};

/**
 * The width class of the window, recomputed on every rotation and on every
 * change of an iPad's split view.
 *
 * `useWindowDimensions` and not `Dimensions.get`: the second is read once and
 * never again, so a screen laid out with it keeps the shape the device had when
 * it mounted — which on a tablet is the shape it had when the app was launched,
 * possibly hours and several rotations ago. The hook subscribes; that is the
 * whole difference and it is the only reason this is a hook at all.
 *
 * On iPadOS the window is NOT the display: an app in Slide Over or in a narrow
 * split is 320–507 pt wide on a 1024 pt screen, and it correctly comes out
 * compact here. That is why nothing in this module asks what the DEVICE is.
 */
export function useLayout(): Layout {
  const { width, height } = useWindowDimensions();
  const widthClass: WidthClass = width >= REGULAR_MIN_WIDTH ? 'regular' : 'compact';
  return {
    widthClass,
    // A square window is portrait. It is not a state any iPad produces, and it
    // is written down rather than left to whichever comparison was typed first:
    // `>` here means the tie goes to the taller reading of the two.
    orientation: width > height ? 'landscape' : 'portrait',
    width,
    height,
    isRegular: widthClass === 'regular',
  };
}
