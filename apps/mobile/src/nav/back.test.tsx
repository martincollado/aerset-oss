// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import { fireEvent, render, screen } from '@testing-library/react-native';
import type { ReactElement } from 'react';
import { useWindowDimensions } from 'react-native';
import { type Metrics, SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { BORDER, PALETTES } from '@/theme/tokens';
import { StudioHeader } from '@/ui/StudioHeader';
import { backTarget } from './back';

/**
 * THE WAY BACK: the arithmetic, the chevron and the line that says the gesture.
 *
 * Wave 73, lane c, from the owner's verdict of 2026-09-11: «me encanta la
 * navegación, pero no se sabe a primeras que se vuelve atrás deslizando con los
 * dedos». What is asserted here is the whole of the answer and nothing about how
 * it looks: the rule is decided from the ROUTE, so it can be checked over the
 * real route table; the chevron pops and falls back; and the line is shown once
 * in the life of an install.
 *
 * ## Three doubles, and each one is a seam this component really has
 *
 * `expo-router`, because a header outside a navigator has no segments to read —
 * the same double the twenty-odd screen suites already carry. `@/session/context`
 * — the declaration and NOT `SessionProvider`, which is the whole point of that
 * split: chrome reads the session without dragging a native module behind the
 * kit. And `@react-native-async-storage/async-storage` through the VENDOR's own
 * jest double, which is what `SessionProvider`'s `queueStorage` sits on in the
 * app: the key this suite asserts is the key a phone writes.
 */
const segments: { path: string[] } = { path: [] };
const mockRouter = { back: jest.fn(), replace: jest.fn(), canGoBack: jest.fn(() => true) };

jest.mock('expo-router', () => ({
  useSegments: () => segments.path,
  // A GETTER and never `router: mockRouter`. `jest.mock` is hoisted above the
  // `const` above it, and the factory runs the moment `expo-router` is first
  // imported — which is before that line has executed. A property read at call
  // time is what the twenty-odd screen suites already do with `useRouter`.
  get router() {
    return mockRouter;
  },
}));

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

/** `SessionProvider`'s own port, wired to the vendor's double. Not a fake queue. */
const storage = {
  read: (key: string) => AsyncStorage.getItem(key),
  write: (key: string, value: string) => AsyncStorage.setItem(key, value),
};

const session = { copy: es, queueStorage: storage };
const mockSession: { value: typeof session | null } = { value: session };

jest.mock('@/session/context', () => ({
  useOptionalSession: () => mockSession.value,
  useSession: () => mockSession.value,
}));

jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

/** An iPhone 16 Pro: compact, and the device every measurement of this kit was taken on. */
const PHONE = { width: 402, height: 874, scale: 3, fontScale: 1 };
/** An iPad Air 10.9" in portrait: regular, which is where the rail is on screen. */
const IPAD = { width: 820, height: 1180, scale: 2, fontScale: 1 };

const IPHONE: Metrics = {
  frame: { x: 0, y: 0, width: 402, height: 874 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

function paint(element: ReactElement) {
  return render(<SafeAreaProvider initialMetrics={IPHONE}>{element}</SafeAreaProvider>);
}

beforeEach(async () => {
  dimensions.mockReturnValue(PHONE);
  segments.path = [];
  mockSession.value = session;
  mockRouter.back.mockClear();
  mockRouter.replace.mockClear();
  mockRouter.canGoBack.mockReturnValue(true);
  // The write lives in an effect CLEANUP and is fire-and-forget, so the
  // previous test's unmount can still have one in flight when this runs —
  // landing AFTER the clear and leaving the next test looking at a phone that
  // has already been told. One turn of the loop is what lets it land first.
  await new Promise((resolve) => setTimeout(resolve, 0));
  await AsyncStorage.clear();
});

describe('where the way back leads, decided from the route', () => {
  // The rule in its pure form: no render, no router, no phone. This is what
  // makes «hidden on a tab root» checkable over the route table rather than
  // over a screenshot.
  it.each([
    ['the fork at the top of the app', ['index']],
    ['a tab root', ['(app)', 'field']],
    ['a tab root written with its index', ['(app)', 'flights', 'index']],
    ['the studio tab itself', ['(app)', 'studio', 'index']],
    ['no navigator at all', []],
  ])('has none from %s', (_what, path) => {
    expect(backTarget(path)).toBeNull();
  });

  it.each([
    ['a flight', ['(app)', 'flights', '[id]'], '/flights'],
    ['a list inside the studio', ['(app)', 'studio', 'spots', 'index'], '/studio'],
    ['a spot two deep', ['(app)', 'studio', 'spots', '[slug]', 'editar'], '/studio'],
    ['the import screen', ['(app)', 'flights', 'import'], '/flights'],
  ])('falls back to the parent tab from %s', (_what, path, fallback) => {
    expect(backTarget(path)).toEqual({ fallback });
  });

  it('falls back to the FIRST tab from a screen the bell pushed from anywhere', () => {
    // `/notices` hangs off no tab: it is pushed from whichever one you were on,
    // so there is no parent to name. The first tab is the operator's «Hoy».
    expect(backTarget(['notices'])).toEqual({ fallback: '/field' });
  });
});

describe('the chevron in the header', () => {
  it('is not drawn on a tab root, where the tab bar is how you leave', async () => {
    segments.path = ['(app)', 'studio', 'index'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    expect(screen.queryByRole('button', { name: es.common.back })).toBeNull();
    // And the wordmark is still the leading slot, untouched.
    expect(screen.getByText('AERSET')).toBeTruthy();
  });

  it('is drawn on a pushed screen, and TAKES the wordmark`s place', async () => {
    segments.path = ['(app)', 'studio', 'spots', '[slug]'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    expect(screen.getByRole('button', { name: es.common.back })).toBeTruthy();
    // The measurement in `StudioHeader`'s header: «AERSET · Studio · » is
    // three times the width of the chevron, and the studio's name is what the
    // swap gives that width back to.
    expect(screen.queryByText('AERSET')).toBeNull();
    expect(screen.getByText('Agencia AGL')).toBeTruthy();
  });

  it('stays on a REGULAR window, because a rail is not a way back', async () => {
    dimensions.mockReturnValue(IPAD);
    segments.path = ['(app)', 'studio', 'proyectos', '[id]'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    expect(screen.getByRole('button', { name: es.common.back })).toBeTruthy();
  });

  it('POPS when there is something to pop', async () => {
    segments.path = ['(app)', 'flights', '[id]'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    fireEvent.press(screen.getByRole('button', { name: es.common.back }));
    expect(mockRouter.back).toHaveBeenCalledTimes(1);
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it('lands on the parent TAB when a deep link opened it cold', async () => {
    // No history: the screen is the bottom of the stack. `replace` and not
    // `push`, so the tab root becomes the floor instead of a second copy.
    mockRouter.canGoBack.mockReturnValue(false);
    segments.path = ['(app)', 'studio', 'spots', '[slug]'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    fireEvent.press(screen.getByRole('button', { name: es.common.back }));
    expect(mockRouter.back).not.toHaveBeenCalled();
    expect(mockRouter.replace).toHaveBeenCalledWith('/studio');
  });
});

describe('the weight of the way back, decided by the width', () => {
  /**
   * 2026-09-16, build 24 on the real iPad: «no se ve como en el móvil esa rayita
   * que marca que la acción es bajar desde ahí». On the phone the system draws
   * the sheet's pill and the back stays quiet beside it; on a regular window
   * there is no sheet, no pill, and iOS marks the edge swipe with nothing — so
   * the back control is the only mark of the way out and wears the framed
   * secondary. `BackControl.tsx` carries the reasoning.
   */
  it('is FRAMED on a regular window, where nothing else marks the way out', async () => {
    dimensions.mockReturnValue(IPAD);
    segments.path = ['(app)', 'studio', 'papeles'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    expect(screen.getByRole('button', { name: es.common.back })).toHaveStyle({
      borderWidth: BORDER.regular,
      borderColor: PALETTES.light.controlBorder,
      backgroundColor: PALETTES.light.control,
    });
  });

  it('stays QUIET on the phone, beside the pill the system draws', async () => {
    dimensions.mockReturnValue(PHONE);
    segments.path = ['(app)', 'studio', 'papeles'];
    await paint(<StudioHeader studio="Agencia AGL" />);
    expect(screen.getByRole('button', { name: es.common.back })).toHaveStyle({ minHeight: 0 });
  });
});
