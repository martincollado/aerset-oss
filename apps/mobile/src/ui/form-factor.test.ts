// SPDX-License-Identifier: AGPL-3.0-or-later
import { renderHook } from '@testing-library/react-native';
import { useWindowDimensions } from 'react-native';
import { formFactorOf, TABLET_MIN_SHORT_SIDE, useFormFactor } from './form-factor';
import { REGULAR_MIN_WIDTH, useLayout } from './layout';

/**
 * THE EXPERIENCE OF A WINDOW, over real windows and not round figures.
 *
 * Every pair below is a device's window in points (iOS) or dp (Android), in the
 * orientation written. The point of the table is the rows where the two hooks of
 * `src/ui` DISAGREE on purpose: a phone on its side is a «regular» width for the
 * chrome and still a phone for the experience.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

const WINDOWS: [string, number, number, 'phone' | 'tablet'][] = [
  ['iPhone SE, portrait', 375, 667, 'phone'],
  ['iPhone SE, landscape', 667, 375, 'phone'],
  ['iPhone 17 Pro, portrait', 402, 874, 'phone'],
  ['iPhone 17 Pro Max, landscape', 956, 440, 'phone'],
  ['iPad mini (A17 Pro), portrait', 744, 1133, 'tablet'],
  ['iPad mini (A17 Pro), landscape', 1133, 744, 'tablet'],
  ['iPad Pro 11″, landscape', 1194, 834, 'tablet'],
  ['iPad Pro 13″, portrait', 1032, 1376, 'tablet'],
  ['iPad in Slide Over', 320, 1133, 'phone'],
  ['iPad, a third of a split', 507, 834, 'phone'],
  ['iPad, half of a split', 694, 834, 'tablet'],
  ['7″ Android tablet, portrait', 600, 960, 'tablet'],
  ['Galaxy Z Fold, folded', 344, 882, 'phone'],
  ['Galaxy Z Fold, unfolded', 673, 841, 'tablet'],
];

describe('the form factor of a window', () => {
  it.each(WINDOWS)('%s (%i × %i) is a %s', (_name, width, height, expected) => {
    expect(formFactorOf(width, height).formFactor).toBe(expected);
  });

  it('reads the SHORT side, so turning the device never changes the experience', () => {
    for (const [, width, height] of WINDOWS) {
      expect(formFactorOf(width, height).formFactor).toBe(formFactorOf(height, width).formFactor);
    }
  });

  it("draws the line exactly where Android's sw600dp does", () => {
    expect(TABLET_MIN_SHORT_SIDE).toBe(600);
    expect(formFactorOf(599, 1000).isTablet).toBe(false);
    expect(formFactorOf(600, 1000).isTablet).toBe(true);
  });

  it('falls strictly between the largest phone and the smallest iPad', () => {
    const largestPhone = 440;
    const smallestIpad = 744;
    expect(TABLET_MIN_SHORT_SIDE).toBeGreaterThan(largestPhone);
    expect(TABLET_MIN_SHORT_SIDE).toBeLessThanOrEqual(smallestIpad);
  });

  it('calls a square window portrait, as useLayout does', () => {
    expect(formFactorOf(800, 800).orientation).toBe('portrait');
    expect(formFactorOf(1194, 834).orientation).toBe('landscape');
  });
});

describe('the hook', () => {
  it('follows the window, and disagrees with the width class on a phone on its side', async () => {
    dimensions.mockReturnValue({ width: 956, height: 440, scale: 3, fontScale: 1 });
    const form = (await renderHook(() => useFormFactor())).result.current;
    const layout = (await renderHook(() => useLayout())).result.current;
    expect(form.formFactor).toBe('phone');
    expect(form.shortSide).toBe(440);
    // The chrome gets the rail (956 ≥ 768); the experience stays a phone's.
    expect(layout.isRegular).toBe(956 >= REGULAR_MIN_WIDTH);
    expect(layout.isRegular).toBe(true);
  });

  it('gives an iPad in landscape the command post', async () => {
    dimensions.mockReturnValue({ width: 1194, height: 834, scale: 2, fontScale: 1 });
    const form = (await renderHook(() => useFormFactor())).result.current;
    expect(form).toEqual({
      formFactor: 'tablet',
      isTablet: true,
      shortSide: 834,
      orientation: 'landscape',
      width: 1194,
      height: 834,
    });
  });
});
