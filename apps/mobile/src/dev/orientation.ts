// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect } from 'react';

/**
 * DEVELOPMENT ONLY — turn the simulator to landscape (or portrait) from the
 * environment, for the design captures of «Rodando» (#341): this Xcode installs no
 * Simulator.app and `simctl` cannot rotate a device, so the dev client rotates
 * ITSELF when Metro is started with `EXPO_PUBLIC_DEV_ORIENTATION=landscape`.
 *
 * `__DEV__` is folded to `false` in a release build and Metro drops the `require`
 * with it, so a store binary never locks anything — the variable is not set in any
 * EAS profile either.
 */
export function useDevOrientation(): void {
  useEffect(() => {
    if (!__DEV__) return;
    const wanted = process.env.EXPO_PUBLIC_DEV_ORIENTATION;
    if (wanted !== 'landscape' && wanted !== 'portrait') return;
    const orientation =
      require('expo-screen-orientation') as typeof import('expo-screen-orientation');
    const lock =
      wanted === 'landscape'
        ? orientation.OrientationLock.LANDSCAPE
        : orientation.OrientationLock.PORTRAIT_UP;
    orientation.lockAsync(lock).catch((e: unknown) => console.warn('dev orientation', e));
  }, []);
}
