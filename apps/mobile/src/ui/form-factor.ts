// SPDX-License-Identifier: AGPL-3.0-or-later
import { useWindowDimensions } from 'react-native';

/**
 * WHICH EXPERIENCE THIS WINDOW GETS — a phone's single column or a tablet's command
 * post — and it is decided here and nowhere else (#341, the iPad).
 *
 * ## Why this is not `useLayout()`, which already exists next door
 *
 * `layout.ts` answers a different question, and both answers are right: how WIDE is
 * the window, so the CHROME knows whether a rail fits beside the content (≥ 768 pt).
 * A phone on its side is «regular» there on purpose — 956 pt of width is room for a
 * rail. But a phone on its side is still a PHONE: 440 pt of height cannot hold a map
 * and a status column one beside the other, and a pilot holding it is not reading a
 * command post. So the question «which experience» is asked of the SHORT side of the
 * window, which does not change when the device turns.
 *
 * ## The threshold is 600 dp/pt, and it is not ours
 *
 * It is Android's own line between a phone and a tablet: `sw600dp`, the resource
 * qualifier («smallest width») Android has used since 3.2 for the 7″ tablet layout,
 * and the «medium» window size class of Material 3 (600–839 dp). Measured against the
 * devices this app runs on, in points:
 *
 * | window                               | short side | experience |
 * |--------------------------------------|-----------:|------------|
 * | iPhone SE                            |        375 | phone      |
 * | iPhone 17 Pro Max (either way round) |        440 | phone      |
 * | iPad mini (A17 Pro)                  |        744 | tablet     |
 * | iPad Air / Pro 11″                   |    820/834 | tablet     |
 * | iPad Pro 13″                         |       1032 | tablet     |
 * | 7″ Android tablet                    |       ~600 | tablet     |
 * | Galaxy Z Fold, folded / unfolded     |   ~344/~673 | phone/tablet |
 * | iPad in Slide Over or a ⅓ split      |    320–507 | phone      |
 *
 * There is no device in between: the largest phone is 440 and the smallest iPad is
 * 744, so any number in (440, 744] separates Apple's two families identically, and
 * 600 is the one that ALSO gives a 7″ Android tablet its tablet layout. That is the
 * whole argument for taking Android's line instead of inventing one.
 *
 * ## It reads the WINDOW, never the device — the same rule as `layout.ts`
 *
 * `useWindowDimensions` and not `Dimensions.get` (read once and never again) and not
 * `expo-device`'s device type: an iPad in Slide Over is a 320 pt window and gets the
 * phone's column, correctly; a foldable that opens mid-session gets the command post
 * the moment it opens. One code path, decided by the space there is to draw in.
 */
export const TABLET_MIN_SHORT_SIDE = 600;

export type FormFactor = 'phone' | 'tablet';

export type FormFactorInfo = {
  formFactor: FormFactor;
  /** `formFactor === 'tablet'`, which is what almost every caller wants. */
  isTablet: boolean;
  /** The window's shorter side, in points (iOS) or dp (Android). */
  shortSide: number;
  /** A square window counts as portrait — the same tie-break `useLayout` writes down. */
  orientation: 'portrait' | 'landscape';
  width: number;
  height: number;
};

/** The pure decision, so it can be tested without rendering anything. */
export function formFactorOf(width: number, height: number): FormFactorInfo {
  const shortSide = Math.min(width, height);
  const formFactor: FormFactor = shortSide >= TABLET_MIN_SHORT_SIDE ? 'tablet' : 'phone';
  return {
    formFactor,
    isTablet: formFactor === 'tablet',
    shortSide,
    orientation: width > height ? 'landscape' : 'portrait',
    width,
    height,
  };
}

/**
 * The experience of THIS window, recomputed on every rotation, every change of an
 * iPad's split view and every fold.
 */
export function useFormFactor(): FormFactorInfo {
  const { width, height } = useWindowDimensions();
  return formFactorOf(width, height);
}
