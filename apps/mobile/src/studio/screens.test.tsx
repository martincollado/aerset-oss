// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, waitFor } from '@testing-library/react-native';
import type { ComponentProps, ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { everyEntry, groupNumeral, STUDIO_GROUPS } from '@/studio/sections';
import { TABS, TabBar } from '@/ui';
import StudioIndexScreen from '../../app/(app)/studio/index';

/**
 * THE TAB BAR AND THE STUDIO'S INDEX.
 *
 * The two live in one file because they are one deliverable: the row of sections
 * of `apps/web/src/layouts/Studio.astro` split into the five things that earn a
 * tab and the thirteen that go on a screen. What is asserted about each of them is
 * the ORDER and the HONESTY, which are the two properties a reader cannot check by
 * looking at one file.
 *
 * Where this file lives and why it is not next to the screens: `jest.config.js`
 * matches `src/**` only, and `src/ui/safe-area.test.ts` walks every `.tsx` under
 * `app/` demanding it import `Screen` from the kit — so a test placed beside a
 * screen would be read as a screen and go red.
 */
const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
  };
});

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) =>
      path === '/v1/tenant'
        ? Promise.resolve({ data: STUDIO, response: { status: 200 } })
        : Promise.reject(new Error('no line')),
  }),
}));

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/**
 * HOW WIDE THE WINDOW IS, because the studio's index lays its groups out as a
 * GRID on an iPad. Mocked at the hook's own module and read back through
 * `react-native`'s barrel, the pairing `layout.test.ts` writes down.
 *
 * **Every test that does not say otherwise runs at 393 pt, i.e. COMPACT**, and
 * none of the ones that were here before this wave needed an edit — which is the
 * evidence that the phone did not change.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;
const PHONE = { width: 393, height: 852, scale: 3, fontScale: 1 };
const IPAD_LANDSCAPE = { width: 1180, height: 820, scale: 2, fontScale: 1 };
const IPAD_PORTRAIT = { width: 820, height: 1180, scale: 2, fontScale: 1 };

type Painted = {
  type: string;
  props: { style?: Record<string, unknown> };
  children: Painted[] | null;
};

/**
 * The grid's rows, by their style: a row that stretches its children is a row of
 * cards and not the row inside a card, which centres them.
 */
function gridRows(): Painted[] {
  const found: Painted[] = [];
  const walk = (node: unknown) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) {
      for (const child of node) walk(child);
      return;
    }
    const typed = node as Painted;
    const style = (typed.props?.style ?? {}) as { flexDirection?: string; alignItems?: string };
    if (style.flexDirection === 'row' && style.alignItems === 'stretch') found.push(typed);
    for (const child of typed.children ?? []) walk(child);
  };
  walk(screen.toJSON());
  return found;
}

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

/**
 * A navigator state with the shape `TabBar` receives, built from `TABS` so the
 * bar is exercised over exactly the row the layout renders. The titles come from
 * the catalogue, which is where `_layout.tsx` reads them.
 *
 * The cast is to `TabBar`'s OWN props and never to `any`: that type is derived
 * from `expo-router`'s `Tabs`, whose full descriptor carries an emitter
 * only a real navigator can build — and what this bar reads out of it is the four
 * fields below. `any` would have switched off the check that those four still
 * exist.
 */
function navigatorState(activeIndex = 0): ComponentProps<typeof TabBar> {
  const routes = TABS.map((tab) => ({ key: `${tab.name}-key`, name: tab.name, params: undefined }));
  const descriptors = Object.fromEntries(
    TABS.map((tab) => [`${tab.name}-key`, { options: { title: es.tabs[tab.copy] } }]),
  );
  return {
    state: { index: activeIndex, routes },
    descriptors,
    emitter: { emit: () => ({ defaultPrevented: false }) },
    navigateToTab: jest.fn(),
  } as unknown as ComponentProps<typeof TabBar>;
}

beforeEach(() => {
  mockRouter.push.mockClear();
  dimensions.mockReturnValue(PHONE);
});

describe('the row of sections', () => {
  it('is five tabs and their order is the operator’s day', () => {
    // A literal expectation and not a derivation: this IS the product decision,
    // and a test that recomputed it from the same table would pass whatever the
    // table said.
    expect(TABS.map((tab) => tab.name)).toEqual(['field', 'fly', 'flights', 'studio', 'settings']);
  });

  it('paints the five, in order, with the catalogue’s words', async () => {
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <TabBar {...navigatorState()} />
      </SafeAreaProvider>,
    );
    // `Hoy` and not `Campo`: what that screen shows is TODAY's shoot.
    expect(screen.getByRole('tab', { name: 'Hoy' })).toBeTruthy();
    for (const tab of TABS)
      expect(screen.getByRole('tab', { name: es.tabs[tab.copy] })).toBeTruthy();
    expect(screen.getAllByRole('tab')).toHaveLength(5);
  });

  it('marks the active one by state, so whoever sees no colour is told too', async () => {
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <TabBar {...navigatorState(1)} />
      </SafeAreaProvider>,
    );
    const active = screen.getByRole('tab', { name: 'Volar' });
    expect(active.props.accessibilityState).toEqual({ selected: true });
    expect(screen.getByRole('tab', { name: 'Hoy' }).props.accessibilityState).toEqual({
      selected: false,
    });
  });

  it('gives every tab a 44 pt floor, because every pointer here is a thumb', async () => {
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <TabBar {...navigatorState()} />
      </SafeAreaProvider>,
    );
    for (const tab of screen.getAllByRole('tab')) {
      expect(tab.props.style).toMatchObject({ minHeight: 44 });
    }
  });

  it('is what the layout renders, so the order cannot live in two places', () => {
    // TEXTUAL, and its blind spot is written: it checks that the layout builds its
    // screens from `TABS`, not that the loop is correct. What it does catch is the
    // failure that actually happens — somebody writing a sixth `Tabs.Screen` by
    // hand beside the loop, which would be a tab with no icon.
    const layout = readFileSync(join(__dirname, '../../app/(app)/_layout.tsx'), 'utf8');
    expect(layout).toMatch(/TABS\.map\(/);
    // One `Tabs.Screen`, inside that loop. A second one is a route the table does
    // not know about.
    expect(layout.match(/<Tabs\.Screen/g)).toHaveLength(1);
  });
});

describe('the studio’s index', () => {
  it('paints every entry, with its group and its one line', async () => {
    await paint(<StudioIndexScreen />);
    await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());

    // The four groups of the web plus `account`, which exists because a phone has
    // no account menu to reach Cuenta from.
    STUDIO_GROUPS.forEach((group, index) => {
      // The numeral travels WITH the label inside the kicker, so it is matched
      // together: «Cuenta» is both a group and an entry, and the numeral is what
      // tells the section header from the row.
      const numeral = groupNumeral(index);
      expect(
        screen.getByText(new RegExp(`// ${numeral}\\s+${es.studio.groups[group.key]}`)),
      ).toBeTruthy();
    });
    for (const entry of everyEntry()) {
      expect(screen.getAllByText(es.studio.sections[entry.key]).length).toBeGreaterThan(0);
      expect(screen.getByText(es.studio.lines[entry.key])).toBeTruthy();
    }
    // Vuelos is a TAB, so it must not also be a row here.
    expect(screen.queryByText('Vuelos')).toBeNull();
  });

  it('marks the sections with no screen «En camino», and they are not targets', async () => {
    await paint(<StudioIndexScreen />);
    await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());

    const pending = everyEntry().filter((entry) => entry.route === null);
    // The count is the table's, so a section that gains a screen moves this on its
    // own instead of leaving a number to update by hand — and `queryAllByText`
    // and not `getAllByText`, because the table is ALLOWED to reach zero closed
    // doors: wave 68 opened the last of them, and an assertion that could only
    // pass while something was still missing is one that goes red on the commit
    // that finishes the job.
    expect(screen.queryAllByText('En camino')).toHaveLength(pending.length);
    // And it is said ONCE where they DO open, rather than on every row — and not
    // at all when there is nothing left to say it about, which is what the screen
    // itself decides (`pending > 0`).
    if (pending.length > 0) expect(screen.getByText(es.studio.soonBody)).toBeTruthy();
    else expect(screen.queryByText(es.studio.soonBody)).toBeNull();

    // A closed door is not pressable: only the entries with a route publish the
    // button role the kit's `Card` gives an `onPress`.
    const open = everyEntry().filter((entry) => entry.route !== null);
    expect(screen.getAllByRole('button')).toHaveLength(open.length);
    for (const entry of open) {
      expect(screen.getByRole('button', { name: es.studio.sections[entry.key] })).toBeTruthy();
    }
  });

  it('pushes the route of the entry that has one', async () => {
    const { userEvent } = require('@testing-library/react-native');
    const user = userEvent.setup();
    await paint(<StudioIndexScreen />);
    await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: 'Incidencias' }));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/sucesos');
  });

  it('names every entry in BOTH languages, so a locale cannot ship half a row', () => {
    const { en } = require('@/i18n/en');
    for (const entry of everyEntry()) {
      for (const catalogue of [es, en]) {
        expect(catalogue.studio.sections[entry.key].length).toBeGreaterThan(0);
        expect(catalogue.studio.lines[entry.key].length).toBeGreaterThan(0);
      }
    }
  });

  describe('on an iPad', () => {
    it('lays each GROUP out three across in landscape, keeping its numbered heading', async () => {
      dimensions.mockReturnValue(IPAD_LANDSCAPE);
      await paint(<StudioIndexScreen />);
      await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());

      // One row per group of up to three entries: the table decides, not this
      // file, so a section that gains an entry moves the count on its own.
      const expected = STUDIO_GROUPS.reduce(
        (total, group) => total + Math.ceil(group.entries.length / 3),
        0,
      );
      expect(gridRows()).toHaveLength(expected);

      // The numerals are what a reader refers to, so they survive the columns.
      STUDIO_GROUPS.forEach((group, index) => {
        expect(
          screen.getByText(
            new RegExp(`// ${groupNumeral(index)}\\s+${es.studio.groups[group.key]}`),
          ),
        ).toBeTruthy();
      });
      for (const entry of everyEntry()) {
        expect(screen.getAllByText(es.studio.sections[entry.key]).length).toBeGreaterThan(0);
      }
    });

    it('lays them out two across in portrait', async () => {
      dimensions.mockReturnValue(IPAD_PORTRAIT);
      await paint(<StudioIndexScreen />);
      await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());
      const expected = STUDIO_GROUPS.reduce(
        (total, group) => total + Math.ceil(group.entries.length / 2),
        0,
      );
      expect(gridRows()).toHaveLength(expected);
    });

    it('leaves the PHONE with no grid at all', async () => {
      await paint(<StudioIndexScreen />);
      await waitFor(() => expect(screen.getByText('El estudio')).toBeTruthy());
      // `Grid` returns its children bare on a compact window: not one column, no
      // wrapper.
      expect(gridRows()).toHaveLength(0);
    });
  });
});
