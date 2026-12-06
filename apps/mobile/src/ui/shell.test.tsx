// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { TABS } from '@/ui';
import AppLayout from '../../app/(app)/_layout';

/**
 * THE SHELL: which chrome the tab navigator renders, and on which EDGE.
 *
 * This lives in its own file and not beside the rest of the kit for a mechanical
 * reason: it has to replace `expo-router`'s `Tabs`, and a module mock is per
 * file — `ui.test.tsx` renders `NoticeBell`, which imports the real `router`.
 *
 * And it lives under `src/` because `jest.config.js` matches `src/**` only, so a
 * test placed next to the layout would be read as a screen by
 * `src/ui/safe-area.test.ts` and go red for not importing `Screen`. Same reason
 * the tab bar's own suite sits in `src/studio/`.
 *
 * What is asserted is the pair that has to move together: the component the
 * `tabBar` prop returns, and `tabBarPosition`. Either one alone is a rail drawn
 * at the bottom of the screen or a bottom bar drawn down the left, and neither
 * fails anywhere — it just looks broken.
 */
const captured: { screenOptions?: { tabBarPosition?: string; headerShown?: boolean } } = {};

jest.mock('expo-router', () => {
  const { View } = require('react-native');
  // The navigator, reduced to the two things this test is about: it records the
  // options it was given and renders whatever `tabBar` returns, over a state
  // built from the same table the real one is.
  function Tabs({
    tabBar,
    screenOptions,
    children,
  }: {
    tabBar: (props: unknown) => ReactNode;
    screenOptions: { tabBarPosition?: string };
    children: ReactNode;
  }) {
    captured.screenOptions = screenOptions;
    const { TABS: table } = require('@/ui');
    const { es: copy } = require('@/i18n/es');
    const routes = table.map((tab: { name: string }) => ({
      key: `${tab.name}-key`,
      name: tab.name,
      params: undefined,
    }));
    const descriptors = Object.fromEntries(
      table.map((tab: { name: string; copy: keyof typeof copy.tabs }) => [
        `${tab.name}-key`,
        { options: { title: copy.tabs[tab.copy] } },
      ]),
    );
    return (
      <View>
        {tabBar({
          state: { index: 0, routes },
          descriptors,
          emitter: { emit: () => ({ defaultPrevented: false }) },
          navigateToTab: jest.fn(),
        })}
        {children}
      </View>
    );
  }
  Tabs.Screen = () => null;
  return {
    useSegments: () => [],
    Tabs,
    Redirect: () => null,
    router: { push: jest.fn() },
    usePathname: () => '/',
  };
});

jest.mock('@/session/SessionProvider', () => ({
  useSession: () => ({ state: { status: 'linked' }, copy: require('@/i18n/es').es }),
}));

/**
 * The hook is mocked at its OWN module and read through `react-native`'s barrel,
 * which is not a contradiction: that barrel exposes it through a lazy getter
 * that `require`s the same path on every access, so the mock is what the app
 * really gets — and the barrel is the half that carries the types.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

const METRICS = {
  frame: { x: 0, y: 0, width: 402, height: 874 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function shell(width: number, height: number) {
  dimensions.mockReturnValue({ width, height, scale: 3, fontScale: 1 });
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <AppLayout />
    </SafeAreaProvider>,
  );
}

describe('the navigator picks its chrome by WIDTH', () => {
  it('draws the tab bar at the BOTTOM on a compact window', async () => {
    await shell(402, 874);
    expect(captured.screenOptions?.tabBarPosition).toBe('bottom');
    // The bar carries no wordmark; the rail does. That is what tells the two
    // apart in the tree, and it is also the difference a person would look for.
    expect(screen.queryByText('AERSET')).toBeNull();
    expect(screen.getAllByRole('tab')).toHaveLength(5);
  });

  it('draws the rail on the LEFT on a regular window', async () => {
    await shell(820, 1180);
    expect(captured.screenOptions?.tabBarPosition).toBe('left');
    expect(screen.getByText('AERSET')).toBeTruthy();
    expect(screen.getAllByRole('tab')).toHaveLength(5);
  });

  it('does it on a PHONE ON ITS SIDE too, and it is the same code path', async () => {
    // The whole point of keying on width: an iPhone 15 in landscape is 852 pt
    // wide, so it gets the rail, and nothing here knows it is a phone.
    await shell(852, 393);
    expect(captured.screenOptions?.tabBarPosition).toBe('left');
    expect(screen.getByText('AERSET')).toBeTruthy();
  });

  it.each([
    ['compact', 402, 874],
    ['regular', 820, 1180],
  ])('keeps the ROUTES and their words identical on %s', async (_class, width, height) => {
    await shell(width, height);
    for (const tab of TABS)
      expect(screen.getByRole('tab', { name: es.tabs[tab.copy] })).toBeTruthy();
    // The navigator paints no header of its own on either width: the crumb is
    // rendered by `Screen` inside each screen, which is what owns the top inset.
    expect(captured.screenOptions?.headerShown).toBe(false);
  });
});
