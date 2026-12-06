// SPDX-License-Identifier: AGPL-3.0-or-later
import { renderHook } from '@testing-library/react-native';
import { useWindowDimensions } from 'react-native';
import { CONTENT_MAX_WIDTH, type Layout, RAIL_WIDTH, REGULAR_MIN_WIDTH, useLayout } from './layout';

/**
 * THE WIDTH CLASS, over the devices this app runs on.
 *
 * The hook is mocked at its OWN module and read through `react-native`'s barrel,
 * which is not a contradiction: that barrel exposes it through a lazy getter
 * that `require`s the same path on every access, so the mock is what the app
 * really gets — and the barrel is the half that carries the types.
 *
 * The numbers below are devices and not round figures, which is the whole point
 * of the threshold: 768 is the narrowest iPad in portrait, 1024 the widest, 393
 * and 402 are phones, and 852 is one of those phones on its side.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

/**
 * `renderHook` is ASYNCHRONOUS in `@testing-library/react-native` 14 — it awaits
 * the render inside — so every caller here awaits it. Reading `.result.current`
 * off the returned promise gives `undefined` with no complaint from the types,
 * which is the kind of silence this suite exists to remove.
 */
async function at(width: number, height: number): Promise<Layout> {
  dimensions.mockReturnValue({ width, height, scale: 3, fontScale: 1 });
  const { result } = await renderHook(() => useLayout());
  return result.current as Layout;
}

describe('the width class', () => {
  it.each([
    ['iPad mini / 9.7", portrait', 768, 1024],
    ['iPad Air 10.9", portrait', 820, 1180],
    ['iPad 11", portrait', 834, 1194],
    ['iPad Pro 12.9", portrait', 1024, 1366],
  ])('reads %s as regular and portrait', async (_device, width, height) => {
    expect(await at(width, height)).toMatchObject({
      widthClass: 'regular',
      orientation: 'portrait',
    });
  });

  it.each([
    ['iPad mini / 9.7", landscape', 1024, 768],
    ['iPad 11", landscape', 1194, 834],
    ['iPad Pro 12.9", landscape', 1366, 1024],
  ])('reads %s as regular and landscape', async (_device, width, height) => {
    expect(await at(width, height)).toMatchObject({
      widthClass: 'regular',
      orientation: 'landscape',
    });
  });

  it.each([
    ['iPhone 15', 393, 852],
    ['iPhone 16 Pro', 402, 874],
    ['iPhone 16 Pro Max', 440, 956],
  ])('reads %s in portrait as compact', async (_device, width, height) => {
    expect(await at(width, height)).toMatchObject({
      widthClass: 'compact',
      orientation: 'portrait',
    });
  });

  it('reads a PHONE ON ITS SIDE as regular, which is the deliberate part', async () => {
    // An iPhone 15 in landscape is 852 pt wide — wider than the narrowest iPad.
    // Drawing a phone column down the middle of that, with the bottom bar eating
    // the little height it has left, is worse on every count than the rail.
    expect(await at(852, 393)).toEqual({
      widthClass: 'regular',
      orientation: 'landscape',
      width: 852,
      height: 393,
      isRegular: true,
    });
  });

  it('leaves a SMALL phone compact on its side: an iPhone SE has no room for a rail', async () => {
    expect(await at(667, 375)).toMatchObject({ widthClass: 'compact', orientation: 'landscape' });
  });

  it('puts the boundary AT 768 and not one point either side', async () => {
    expect((await at(REGULAR_MIN_WIDTH - 1, 1024)).widthClass).toBe('compact');
    expect((await at(REGULAR_MIN_WIDTH, 1024)).widthClass).toBe('regular');
  });

  it('calls a square window portrait, which is written down rather than left to a `>`', async () => {
    expect((await at(768, 768)).orientation).toBe('portrait');
  });

  it('publishes `isRegular`, which is what almost every caller wants', async () => {
    expect((await at(1024, 768)).isRegular).toBe(true);
    expect((await at(402, 874)).isRegular).toBe(false);
  });

  it('follows the window and not the device: an iPad in a narrow split is compact', async () => {
    // 507 pt is what iPadOS gives an app in a narrow split on a 1024 pt screen.
    // Nothing in this module asks what the hardware is, and this is why.
    expect((await at(507, 1024)).widthClass).toBe('compact');
  });
});

describe('the three numbers', () => {
  it('leaves the narrowest regular window a phone`s worth of column after the rail', () => {
    // The reason `RAIL_WIDTH` is 232: a two-pane screen on the smallest iPad
    // still has more than the widest phone (440 pt) left over. Written as
    // arithmetic so it follows the constants if either one moves.
    expect(REGULAR_MIN_WIDTH - RAIL_WIDTH).toBeGreaterThan(440);
  });

  it('caps the reading column below the narrowest regular window', () => {
    // A cap that no device can reach is not a cap.
    expect(CONTENT_MAX_WIDTH).toBeLessThan(REGULAR_MIN_WIDTH);
  });

  it('keeps them where a reader expects them: 768 / 720 / 232', () => {
    // Literal on purpose. These ARE the decision, and recomputing them from the
    // same constants would pass whatever the constants said.
    expect([REGULAR_MIN_WIDTH, CONTENT_MAX_WIDTH, RAIL_WIDTH]).toEqual([768, 720, 232]);
  });
});
