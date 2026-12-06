// SPDX-License-Identifier: AGPL-3.0-or-later
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { useDevOrientation } from '@/dev/orientation';
import { INITIAL_ROUTE, screenOptions } from '@/nav/stack';
import { NoticeCountProvider } from '@/notices/NoticeCountProvider';
import { PushGate } from '@/notices/PushGate';
import { SessionProvider } from '@/session/SessionProvider';
import { useBrandFonts } from '@/theme/fonts';
import { useLayout } from '@/ui/layout';

/**
 * The anchor of this stack — what expo-router 58 calls the route that is mounted
 * UNDER a deep link so «back» has somewhere to go. It used to be the
 * `initialRouteName` prop of `<Stack>`; that prop is gone in expo-router 58 and
 * the file-level setting is the one place it is read from.
 */
export const unstable_settings = { anchor: INITIAL_ROUTE };

/**
 * The splash is held until the brand's typefaces are in memory.
 *
 * Not for polish: `expo-font` registers a family asynchronously, so a tree that
 * paints before it is done asks for a family that does not exist yet. iOS
 * answers that with its OWN face and does not re-render when the real one
 * arrives — the first screen of every cold start would wear San Francisco, which
 * is exactly the defect this wave exists to remove.
 *
 * A FAILED load does not hold the app hostage either: `useBrandFonts` reports
 * «done» on an error too, so a corrupt asset costs the brand's typography and
 * not the app.
 */
void SplashScreen.preventAutoHideAsync();

export default function RootLayout() {
  const fontsReady = useBrandFonts();
  const { widthClass } = useLayout();
  useDevOrientation();

  useEffect(() => {
    if (fontsReady) void SplashScreen.hideAsync();
  }, [fontsReady]);

  if (!fontsReady) return null;

  return (
    <SafeAreaProvider>
      <SessionProvider>
        {/* The bell's number and the push channel, both above the navigator on
            purpose (issue #263). The count is read ONCE for the whole app rather
            than by each screen that draws the header, and the push listeners have
            to survive navigation — a banner that only worked on one screen would
            be a banner that appears where it is least needed. Neither renders
            anything of its own until there is something to say. */}
        <NoticeCountProvider>
          <StatusBar style="auto" />
          {/* `expo-router`'s NATIVE `Stack`, which is a `UINavigationController`:
              the only one of the two stacks the package ships that can present a
              UIKit SHEET, which is what every pushed screen of this app is since
              wave 80a. (Wave 75d had all three layouts on
              `expo-router/js-stack` for the twelve-point lateral peek; the owner
              retired that on 2026-09-12 in favour of the sheet and its grabber.)

              The options are `src/nav/stack.ts`, shared with the two stacks
              inside the group, and they are asked per ROUTE — which is why there
              are no `<Stack.Screen>` children here any more. This stack's own
              screens are the fork, the tab group and `/link`, all three of them
              the app ARRIVING rather than a screen on top of a screen, plus
              `notices` and `dev/tokens`, which are pushed onto a tab and are
              therefore sheets like everything else. */}
          <Stack screenOptions={screenOptions('root', widthClass)} />
          <PushGate />
        </NoticeCountProvider>
      </SessionProvider>
    </SafeAreaProvider>
  );
}
