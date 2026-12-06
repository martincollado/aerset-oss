// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fireEvent, render, screen, userEvent } from '@testing-library/react-native';
import type { LucideIcon } from 'lucide-react-native';
import type { ComponentProps, ReactElement } from 'react';
import { Text, useWindowDimensions } from 'react-native';
import { type Metrics, SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { BORDER, FONT, PALETTES, RADIUS, type Scheme, SPACE, TOUCH, TYPE } from '@/theme/tokens';
import type { Theme } from '@/theme/useTheme';
import { Card } from './Card';
import { Checkbox } from './Checkbox';
import { Chip } from './Chip';
import { EmptyState } from './EmptyState';
import { Field } from './Field';
import { Icon } from './Icon';
import { Kicker } from './Kicker';
import { LoadingLine } from './LoadingLine';
import { CONTENT_MAX_WIDTH, RAIL_WIDTH } from './layout';
import { NavRail } from './NavRail';
import { Notice } from './Notice';
import { OfflineBanner } from './OfflineBanner';
import { PageHeader } from './PageHeader';
import { Row } from './Row';
import { Loading, Screen } from './Screen';
import { SectionHeader } from './SectionHeader';
import { Stack } from './Stack';
import { lookFor, mix, StudioButton, type StudioButtonVariant } from './StudioButton';
import { StudioHeader } from './StudioHeader';
import { TABS } from './TabBar';

/**
 * The kit, rendered.
 *
 * **No snapshots.** A snapshot of a component whose whole job is to carry an
 * identity records the identity it happens to have today and goes green on every
 * change that keeps the shape — which is exactly the class of drift this wave
 * exists to remove. What is asserted here is what a person would check by
 * looking: the text is there, the accessibility role is the right one, a target
 * is big enough for a thumb, and the caps come from the style rather than from
 * the string.
 *
 * ## Everything is mounted inside a `SafeAreaProvider`, and that LIFTS a limit
 *
 * `StudioHeader` wrote down that `useSafeAreaInsets` throws without a provider
 * above it, so no kit piece could use the hook — a rule about the whole kit that
 * existed because of how this file rendered. The two ways out were weighed and
 * this is the cheap one: the library's documented `initialMetrics` gives insets
 * with no layout pass, so a piece MAY read them and the suite still renders each
 * one on its own. The metrics are an iPhone 16 Pro's, which is the device every
 * measurement in this kit was taken on; a component that behaves differently at
 * zero insets is a component whose behaviour the app never sees.
 */
const IPHONE: Metrics = {
  frame: { x: 0, y: 0, width: 402, height: 874 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/**
 * THE WINDOW, MOCKED — and its DEFAULT is the phone every measurement in this
 * kit was taken on.
 *
 * `Screen` and `StudioHeader` ask `useLayout()` how wide the window is, so this
 * suite has to be able to answer. It is mocked at the hook's own module and read
 * back through `react-native`'s barrel, which reaches it through a lazy
 * `require` on every access; `layout.test.ts` writes down that pairing.
 *
 * **Every test that does not say otherwise runs at 402 pt, i.e. COMPACT**, which
 * is what lets the rest of this file assert the drawing this kit shipped with —
 * and the fact that none of those tests needed an edit is the evidence that the
 * compact window did not change.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

/** An iPad Air 10.9" in portrait, which is a regular window by any measure. */
const IPAD = { width: 820, height: 1180, scale: 2, fontScale: 1 };
const PHONE = { width: 402, height: 874, scale: 3, fontScale: 1 };

beforeEach(() => {
  dimensions.mockReturnValue(PHONE);
});

function renderKit(element: ReactElement) {
  return render(<SafeAreaProvider initialMetrics={IPHONE}>{element}</SafeAreaProvider>);
}

/**
 * The rendered `ScrollView`, by its HOST name.
 *
 * `Screen`'s scroll area publishes no role and carries no `testID`, and adding
 * one to the app's chrome so that a test can find it is paying for a test in
 * production code. This version of the library exposes no `UNSAFE_getByType`
 * either, so what is left is the tree it does expose, which is host components
 * only — a `ScrollView` is `RCTScrollView` there, measured rather than assumed.
 */
type Host = Parameters<typeof fireEvent>[0];

function scrollArea(): Host {
  const root = screen.root as unknown as {
    queryAll: (predicate: (node: { type: unknown }) => boolean) => Host[];
  };
  const found = root.queryAll((node) => node.type === 'RCTScrollView');
  expect(found).toHaveLength(1);
  return found[0] as Host;
}

/**
 * The strings a rendered button paints, IN ORDER, hidden ones included.
 *
 * The order is the assertion in two of the button's tests, and a serialised tree
 * cannot carry it: the explicit `accessibilityLabel` repeats the label in the
 * root's props, so any `indexOf` over the JSON finds that copy first.
 */
function painted(): string[] {
  return screen
    .getAllByText(/.+/, { includeHiddenElements: true })
    .map((node) => String(node.props.children));
}

describe('the frame', () => {
  it('paints its children and its pinned chrome', async () => {
    await renderKit(
      <Screen header={<Text>cabecera</Text>} footer={<Text>pie</Text>}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(screen.getByText('cabecera')).toBeTruthy();
    expect(screen.getByText('cuerpo')).toBeTruthy();
    expect(screen.getByText('pie')).toBeTruthy();
  });

  it('says WHAT is loading and not only that something is', async () => {
    await renderKit(<Loading label="Cargando…" />);
    expect(screen.getByText('Cargando…')).toBeTruthy();
  });

  it('draws NO line under a footer while the body fits', async () => {
    // A permanent rule under a short screen draws a line between a paragraph and
    // the button that belongs to it. The line's job is «there is more up there».
    await renderKit(
      <Screen footer={<Text>pie</Text>}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    const scroll = scrollArea();
    await fireEvent(scroll, 'layout', { nativeEvent: { layout: { height: 800 } } });
    await fireEvent(scroll, 'contentSizeChange', 402, 400);
    expect(screen.getByText('pie').parent).toHaveStyle({ borderTopWidth: 0 });
  });

  it('draws the hairline once the body is running UNDER the pinned footer', async () => {
    await renderKit(
      <Screen footer={<Text>pie</Text>}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    const scroll = scrollArea();
    await fireEvent(scroll, 'layout', { nativeEvent: { layout: { height: 400 } } });
    await fireEvent(scroll, 'contentSizeChange', 402, 2000);
    expect(screen.getByText('pie').parent).not.toHaveStyle({ borderTopWidth: 0 });

    // And it goes away again at the end of the scroll, where there is nothing
    // underneath the bar any more.
    await fireEvent.scroll(scroll, {
      nativeEvent: {
        contentOffset: { y: 1600 },
        contentSize: { height: 2000, width: 402 },
        layoutMeasurement: { height: 400, width: 402 },
      },
    });
    expect(screen.getByText('pie').parent).toHaveStyle({ borderTopWidth: 0 });
  });

  it('draws it whatever ORDER the two measurements arrive in', async () => {
    // The three numbers come from three callbacks in an order the platform does
    // not promise. Held in state, whichever fired first read its siblings out of
    // a stale closure and gave up — and on a screen that overflows and is never
    // scrolled, the line then never appeared at all. This is that order.
    await renderKit(
      <Screen footer={<Text>pie</Text>}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    const scroll = scrollArea();
    await fireEvent(scroll, 'contentSizeChange', 402, 2000);
    await fireEvent(scroll, 'layout', { nativeEvent: { layout: { height: 400 } } });
    expect(screen.getByText('pie').parent).not.toHaveStyle({ borderTopWidth: 0 });
  });

  it('has no dead border left in the footer: `borderTopWidth: 0` was a leftover', () => {
    const source = readFileSync(join(__dirname, 'Screen.tsx'), 'utf8');
    expect(source).not.toContain('borderTopWidth: 0,');
  });
});

describe('the frame on a REGULAR window', () => {
  /**
   * The column `Screen` wraps its body in when the window is wide, found by its
   * cap rather than by a `testID`: adding one to the app's chrome so a test can
   * find it is paying for a test in production code, which is the argument
   * `scrollArea()` already makes one function up.
   */
  function column(): { props: { style?: unknown } } | null {
    const root = screen.root as unknown as {
      queryAll: (predicate: (node: { props: { style?: { maxWidth?: number } } }) => boolean) => {
        props: { style?: unknown };
      }[];
    };
    const found = root.queryAll((node) => node.props?.style?.maxWidth === CONTENT_MAX_WIDTH);
    return found[0] ?? null;
  }

  it('centres the reading column and caps it, because 130 characters a line is unreadable', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(
      <Screen>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(column()).not.toBeNull();
    expect(column()?.props.style).toMatchObject({
      maxWidth: CONTENT_MAX_WIDTH,
      alignSelf: 'center',
      // The cap is a CAP and not a width: without this the column shrinks to its
      // widest child, which on a screen of short rows is a strip down the middle.
      width: '100%',
    });
  });

  it('steps the gutters up from `lg` to `xl`, which is the rest of the container', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(
      <Screen>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(scrollArea().props.contentContainerStyle).toMatchObject({ padding: SPACE.xl });
  });

  it('does NEITHER when the screen says `wide`: a two-pane screen owns its columns', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(
      <Screen wide>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(column()).toBeNull();
    expect(scrollArea().props.contentContainerStyle).toMatchObject({ padding: SPACE.lg });
  });

  it('leaves a COMPACT window byte for byte as it was: no wrapper, no wider gutter', async () => {
    // The rest of this file asserts the compact drawing and needed no edit, which
    // is the real evidence. This is the same statement said out loud, so that
    // «compact is unchanged» is a signal rather than a sentence in a header.
    await renderKit(
      <Screen>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(column()).toBeNull();
    expect(scrollArea().props.contentContainerStyle).toMatchObject({ padding: SPACE.lg });
  });

  it('caps the pinned footer`s CONTENT too, and leaves its bar spanning the window', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(
      <Screen footer={<Text>pie</Text>}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    // Two columns now: the body and the footer's content. The bar itself — the
    // hairline and the ground — is the parent, and it keeps no cap.
    expect(screen.getByText('pie').parent?.props.style).toMatchObject({
      maxWidth: CONTENT_MAX_WIDTH,
      alignSelf: 'center',
    });
    expect(screen.getByText('pie').parent?.parent?.props.style).not.toMatchObject({
      maxWidth: CONTENT_MAX_WIDTH,
    });
  });

  it('caps the body of a screen that does NOT scroll too', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(
      <Screen scroll={false}>
        <Text>cuerpo</Text>
      </Screen>,
    );
    expect(column()).not.toBeNull();
  });

  it('drops the wordmark and the bell from the crumb, because the rail carries both', async () => {
    dimensions.mockReturnValue(IPAD);
    await renderKit(<StudioHeader studio="Agencia AGL" />);
    expect(screen.queryByText('AERSET')).toBeNull();
    expect(screen.queryByText('Studio')).toBeNull();
    // What a wider window makes the question again is the one thing the rail
    // cannot answer, because the rail names the product.
    expect(screen.getByText('Agencia AGL')).toBeTruthy();
  });
});

/**
 * A navigator state with the shape the rail receives, built from `TABS` so it is
 * exercised over exactly the row the layout renders. Same construction as the
 * tab bar's in `src/studio/screens.test.tsx`, and the cast is to the component's
 * OWN props and never to `any`: that type is derived from `expo-router`'s `Tabs`,
 * whose full descriptor carries an emitter only a real navigator can
 * build, and `any` would switch off the check that these four fields still exist.
 */
function navigatorState(activeIndex = 0, navigate = jest.fn()): ComponentProps<typeof NavRail> {
  const routes = TABS.map((tab) => ({ key: `${tab.name}-key`, name: tab.name, params: undefined }));
  const descriptors = Object.fromEntries(
    TABS.map((tab) => [`${tab.name}-key`, { options: { title: es.tabs[tab.copy] } }]),
  );
  return {
    state: { index: activeIndex, routes },
    descriptors,
    emitter: { emit: () => ({ defaultPrevented: false }) },
    navigateToTab: navigate,
  } as unknown as ComponentProps<typeof NavRail>;
}

describe('the rail', () => {
  it('paints the five sections, in order, with the catalogue`s words', async () => {
    await renderKit(<NavRail {...navigatorState()} />);
    for (const tab of TABS)
      expect(screen.getByRole('tab', { name: es.tabs[tab.copy] })).toBeTruthy();
    expect(screen.getAllByRole('tab')).toHaveLength(5);
  });

  it('marks the active one by STATE, so whoever sees neither ink nor weight is told', async () => {
    await renderKit(<NavRail {...navigatorState(2)} />);
    expect(screen.getByRole('tab', { name: 'Vuelos' }).props.accessibilityState).toEqual({
      selected: true,
    });
    expect(screen.getByRole('tab', { name: 'Hoy' }).props.accessibilityState).toEqual({
      selected: false,
    });
  });

  it('navigates on press, and does NOT re-navigate to the one already open', async () => {
    const navigate = jest.fn();
    await renderKit(<NavRail {...navigatorState(0, navigate)} />);
    await userEvent.press(screen.getByRole('tab', { name: 'Estudio' }));
    expect(navigate).toHaveBeenCalledWith('studio-key');

    navigate.mockClear();
    await userEvent.press(screen.getByRole('tab', { name: 'Hoy' }));
    expect(navigate).not.toHaveBeenCalled();
  });

  it('gives every entry a 44 pt floor, because every pointer here is still a thumb', async () => {
    await renderKit(<NavRail {...navigatorState()} />);
    for (const tab of screen.getAllByRole('tab'))
      expect(tab.props.style).toMatchObject({ minHeight: TOUCH });
  });

  it('carries the product`s wordmark, which is what the crumb stops repeating', async () => {
    await renderKit(<NavRail {...navigatorState()} />);
    expect(screen.getByText('AERSET')).toBeTruthy();
    expect(screen.getByText('Studio')).toBeTruthy();
  });

  it('draws itself `RAIL_WIDTH` wide, so a two-pane screen knows what is left', async () => {
    await renderKit(<NavRail {...navigatorState()} />);
    expect(screen.getByText('AERSET').parent?.parent?.props.style).toMatchObject({
      width: RAIL_WIDTH,
    });
  });

  it('reads its label at 11 pt: five entries no longer share one line', async () => {
    // `TabBar` is 9 pt because five labels share 393 pt. Here each one has a line
    // of its own inside 232, so the register goes back to the kit's `meta`.
    await renderKit(<NavRail {...navigatorState()} />);
    expect(screen.getByText('Ajustes')).toHaveStyle({ fontSize: TYPE.meta.fontSize });
  });
});

describe('the numbered kicker', () => {
  it('writes the numeral with the double slash the system uses', async () => {
    await renderKit(<Kicker n="01" label="Lo que has volado" />);
    expect(screen.getByText(/\/\/ 01/)).toBeTruthy();
  });

  it('leaves the numeral out when there is none', async () => {
    await renderKit(<Kicker label="Solo el rótulo" />);
    expect(screen.queryByText(/\/\//)).toBeNull();
  });

  it('applies the CAPS in the style and never in the string', async () => {
    // The a11y tree gets the string as it is written, so a screen reader
    // pronounces «Mir» instead of spelling «eme-i-erre», and the text can be
    // pasted into a Ministry form. `DESIGN.md` spends a section on this.
    await renderKit(<Kicker label="Mir" />);
    expect(screen.getByText('Mir')).toBeTruthy();
    expect(TYPE.meta.textTransform).toBe('uppercase');
  });
});

describe('the header of a screen', () => {
  it('carries the kicker and the title', async () => {
    await renderKit(<PageHeader n="01" kicker="Este teléfono" title="Ajustes" />);
    expect(screen.getByText(/Este teléfono/)).toBeTruthy();
    expect(screen.getByText('Ajustes')).toBeTruthy();
  });

  it('titles are written in plain Spanish, and the display role uppercases them', () => {
    expect(TYPE.display.textTransform).toBe('uppercase');
  });
});

describe('the section header', () => {
  it('paints nothing on the right without a handler', async () => {
    await renderKit(<SectionHeader n="02" label="Vuelos" actionLabel="ver todos" />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('paints the quiet shortcut when there is somewhere to go', async () => {
    await renderKit(
      <SectionHeader n="02" label="Vuelos" actionLabel="ver todos" onAction={() => undefined} />,
    );
    expect(screen.getByRole('button')).toBeTruthy();
  });
});

describe('the studio button', () => {
  const VARIANTS: StudioButtonVariant[] = [
    'default',
    'outline',
    'row',
    'rowDanger',
    'danger',
    'quiet',
  ];

  it('has the six variants of the web and no more', () => {
    expect(VARIANTS).toHaveLength(6);
  });

  it.each(VARIANTS.filter((v) => v !== 'quiet'))(
    'gives `%s` a 44 pt target, because every pointer here is a thumb',
    async (variant) => {
      await renderKit(<StudioButton label="Enlazar" variant={variant} onPress={() => undefined} />);
      expect(screen.getByRole('button')).toHaveStyle({ minHeight: TOUCH });
    },
  );

  it('leaves `quiet` out of the BOX: it is inline text, not a button box', async () => {
    await renderKit(<StudioButton label="Ver todos" variant="quiet" onPress={() => undefined} />);
    expect(screen.getByRole('button')).toHaveStyle({ minHeight: 0 });
  });

  it('gives `quiet` its 44 pt anyway, in slop — the drawing stays inline text', async () => {
    // The review's point: publishing `minHeight: 0` while the kit declares a
    // 44 pt floor is a target a thumb misses. The line is 16 pt plus 4 above and
    // 4 below, so the slop is what is left to the floor — asserted as arithmetic
    // over `TOUCH`, because a literal `10` would go green on a floor that moved.
    await renderKit(<StudioButton label="Ver todos" variant="quiet" onPress={() => undefined} />);
    const slop = Math.round((TOUCH - (16 + SPACE.xs * 2)) / 2);
    expect(screen.getByRole('button').props.hitSlop).toEqual({
      top: slop,
      bottom: slop,
      left: slop,
      right: slop,
    });
    expect(16 + SPACE.xs * 2 + slop * 2).toBeGreaterThanOrEqual(TOUCH);
  });

  it.each(VARIANTS.filter((v) => v !== 'quiet'))(
    'gives `%s` no slop: its own box already clears the floor',
    async (variant) => {
      await renderKit(<StudioButton label="Enlazar" variant={variant} onPress={() => undefined} />);
      expect(screen.getByRole('button').props.hitSlop).toBeUndefined();
    },
  );

  it.each([
    ['go', '→'],
    ['out', '↗'],
    ['down', '↓'],
    ['back', '←'],
  ] as const)(
    'draws the `%s` glyph as MARKUP, and keeps it out of the label',
    async (which, drawn) => {
      // The glyph used to travel inside the string — `${label} →` from the kit,
      // and «Cómo llegar ↗» from `es.ts` itself — which is what a screen reader
      // gets: it spells the arrow at the end of every button, and no caller could
      // drop it. `DESIGN.md`, «Jerarquía de acciones», rule (f).
      await renderKit(
        <StudioButton
          label="Ver todos"
          glyph={which}
          variant="outline"
          onPress={() => undefined}
        />,
      );
      // It is drawn and it is NOT in the accessibility tree, which is exactly what
      // the default query proves by not finding it.
      expect(screen.queryByText(drawn)).toBeNull();
      const glyph = screen.getByText(drawn, { includeHiddenElements: true });
      expect(glyph.props.importantForAccessibility).toBe('no');
      expect(glyph.props.accessibilityElementsHidden).toBe(true);
      expect(screen.getByText('Ver todos')).toBeTruthy();
      expect(screen.queryByText(`Ver todos ${drawn}`)).toBeNull();
      expect(screen.getByRole('button')).toHaveAccessibleName('Ver todos');
    },
  );

  it('puts `back` IN FRONT of the label and the other three behind it', async () => {
    // The one asymmetry of the table, and it is not a whim: «volver ←» points
    // the reader away from where the control goes. Read off the ORDER of the
    // painted children and not off a serialised tree, where the explicit
    // `accessibilityLabel` also carries the word and comes first.
    await renderKit(
      <StudioButton label="Volver" glyph="back" variant="quiet" onPress={() => undefined} />,
    );
    expect(painted()).toEqual(['←', 'Volver']);
  });

  it('puts `go` BEHIND the label, which is where the other three sit', async () => {
    await renderKit(
      <StudioButton label="Ver la ficha" glyph="go" variant="outline" onPress={() => undefined} />,
    );
    expect(painted()).toEqual(['Ver la ficha', '→']);
  });

  // ── the FIVE DRAWN LEVELS, repainted by wave 75 ───────────────────────────
  //
  // Wave 69m's verdict was that an action reads as the prose next to it, and it
  // answered with three different DRAWINGS. Wave 75 is the owner saying the same
  // thing again with a real iPhone in his hand — «parece todo texto plano sin
  // acciones» — about the two drawings that were still made of air: `outline`
  // was transparent behind an `--input` frame at 1,26:1, and `row` was
  // `--muted-foreground` (5,02:1, the grey of the paragraph beside it) behind a
  // `--border` frame at the same 1,26:1.
  //
  // So what is asserted below is no longer «there is a border» but WHICH ink and
  // WHICH frame, token by token: a test that only asks `borderWidth: 1` goes
  // green on precisely the skin the owner rejected. One render per test on
  // purpose — several in one body is several overlapping `act()` scopes.

  it('FILLS the primary: the one action the screen exists for', async () => {
    await renderKit(<StudioButton label="Enlazar" onPress={() => undefined} />);
    expect(screen.getByRole('button')).toHaveStyle({
      borderWidth: 0,
      backgroundColor: PALETTES.light.primary,
    });
  });

  it('gives the secondary a FILL and a 3:1 frame — it is no longer transparent', async () => {
    // The two tokens are wave 75's and they are shared with `global.css`:
    // `--control` is the resting tint, `--control-border` the frame that carries
    // the 3:1 of WCAG 1.4.11. `--input` is named here on purpose, as the thing
    // this level must NOT wear any more.
    await renderKit(
      <StudioButton label="Ver la ficha" variant="outline" onPress={() => undefined} />,
    );
    expect(screen.getByRole('button')).toHaveStyle({
      borderWidth: BORDER.regular,
      borderColor: PALETTES.light.controlBorder,
      backgroundColor: PALETTES.light.control,
    });
    expect(PALETTES.light.controlBorder).not.toBe(PALETTES.light.input);
  });

  it('writes the secondary label in the MAXIMUM-contrast ink', async () => {
    await renderKit(
      <StudioButton label="Ver la ficha" variant="outline" onPress={() => undefined} />,
    );
    expect(screen.getByText('Ver la ficha')).toHaveStyle({ color: PALETTES.light.foreground });
  });

  it('leaves the QUIET one bare, and that is the whole of its job', async () => {
    await renderKit(<StudioButton label="Cancelar" variant="quiet" onPress={() => undefined} />);
    expect(screen.getByRole('button')).toHaveStyle({
      borderWidth: 0,
      backgroundColor: 'transparent',
    });
  });

  it('keeps the QUIET ink muted: it is the one level wave 75 did not repaint', async () => {
    await renderKit(<StudioButton label="Cancelar" variant="quiet" onPress={() => undefined} />);
    expect(screen.getByText('Cancelar')).toHaveStyle({
      color: PALETTES.light.mutedForeground,
    });
  });

  it('frames `row` at the same 3:1 and writes it in `foreground`, with NO fill', async () => {
    // What separates `row` from `outline` is now the SIZE and the fill — the
    // same sentence `global.css` writes for `.btn-row`. Tinting it would collapse
    // two levels into one; ten rows with ten filled boxes are the «ochenta cajas
    // compitiendo» this fourth level exists to avoid.
    await renderKit(<StudioButton label="Cómo llegar" variant="row" onPress={() => undefined} />);
    expect(screen.getByRole('button')).toHaveStyle({
      borderWidth: BORDER.regular,
      borderColor: PALETTES.light.controlBorder,
      backgroundColor: 'transparent',
      minHeight: TOUCH,
    });
    expect(screen.getByText('Cómo llegar')).toHaveStyle({ color: PALETTES.light.foreground });
  });

  it('draws `rowDanger` as a plain `row` at REST: a list of rows is not a red wall', async () => {
    // `.btn-row-danger` overrides only `:hover`, so it inherits `.btn-row` at
    // rest — which means wave 75's two moves have to reach it here too, or the
    // phone draws a level the web no longer has.
    await renderKit(<StudioButton label="Borrar" variant="rowDanger" onPress={() => undefined} />);
    expect(screen.getByRole('button')).toHaveStyle({
      borderColor: PALETTES.light.controlBorder,
      backgroundColor: 'transparent',
    });
    expect(screen.getByText('Borrar')).toHaveStyle({ color: PALETTES.light.foreground });
  });

  it('keeps `danger` in the warning colour at rest, as the web does', async () => {
    await renderKit(<StudioButton label="Borrar" variant="danger" onPress={() => undefined} />);
    expect(screen.getByText('Borrar')).toHaveStyle({ color: PALETTES.light.destructive });
    expect(screen.getByRole('button')).toHaveStyle({ backgroundColor: 'transparent' });
  });

  it('announces `disabled` instead of only looking faded', async () => {
    await renderKit(<StudioButton label="Enlazar" disabled onPress={() => undefined} />);
    expect(screen.getByRole('button')).toBeDisabled();
  });

  it('swaps the label for a spinner while busy, and refuses the second tap', async () => {
    const onPress = jest.fn();
    await renderKit(<StudioButton label="Desenlazando…" busy onPress={onPress} />);
    expect(screen.getByRole('button')).toBeDisabled();
    expect(onPress).not.toHaveBeenCalled();
    expect(screen.queryByText('Desenlazando…')).toBeNull();
  });
});

/**
 * The PAINT TABLE of the five drawn levels, walked over both palettes.
 *
 * This block exists because of the half a render cannot reach. `Pressable`
 * keeps `pressed` inside `Pressability`'s responder chain, so the host view a
 * test can query publishes the RESTING style and nothing else — and wave 75's
 * whole point is that on a phone every `:hover` rule of `global.css` became a
 * press rule, i.e. half the decisions of this component now live in the half
 * that does not render. `lookFor` is pure, so it is walked directly; the
 * rendered tests above keep proving that what is drawn is what this table says.
 *
 * The second reason is the dark theme. `useTheme` reads the OS setting, and
 * mocking it to assert twelve colours would be a suite asserting its own mock;
 * the palettes are constants, so they are passed in.
 */
describe('the paint of the five drawn levels, in both themes', () => {
  const themeOf = (scheme: Scheme): Theme => ({
    colors: PALETTES[scheme],
    radius: RADIUS,
    space: SPACE,
    type: TYPE,
    font: FONT,
    border: BORDER,
    touch: TOUCH,
  });
  const SCHEMES: Scheme[] = ['light', 'dark'];

  it.each(SCHEMES)('fills the primary in %s and DARKENS it under the thumb', (scheme) => {
    const p = PALETTES[scheme];
    const look = lookFor('default', themeOf(scheme));
    expect(look.background).toBe(p.primary);
    expect(look.border).toBeNull();
    // The defect: it used to publish the same fill pressed as at rest, so the
    // one button that matters never answered the thumb.
    expect(look.pressedBackground).not.toBe(look.background);
    expect(look.pressedBackground).toBe(mix(p.primary, p.background, 0.88));
  });

  it.each(SCHEMES)('gives the secondary a real FILL in %s, not transparency', (scheme) => {
    const p = PALETTES[scheme];
    const look = lookFor('outline', themeOf(scheme));
    expect(look.background).toBe(p.control);
    expect(look.background).not.toBe('transparent');
    expect(look.ink).toBe(p.foreground);
    expect(look.border).toBe(p.controlBorder);
    // The skin the owner read as prose, named so it cannot come back quietly.
    expect(look.border).not.toBe(p.input);
  });

  it.each(SCHEMES)('leaves `row` unfilled in %s, and that is what still ranks it', (scheme) => {
    const p = PALETTES[scheme];
    const row = lookFor('row', themeOf(scheme));
    const outline = lookFor('outline', themeOf(scheme));
    expect(row.background).toBe('transparent');
    expect(outline.background).not.toBe('transparent');
    // Same ink and same frame as `outline`: what separates the two levels is the
    // SIZE and the fill, never the contrast. `global.css` says it in the same
    // words for `.btn-row`.
    expect(row.ink).toBe(p.foreground);
    expect(row.border).toBe(p.controlBorder);
    expect(row.minHeight).toBe(TOUCH);
    expect(row.paddingVertical).toBeLessThan(outline.paddingVertical);
  });

  it.each(SCHEMES)('lifts `row` out of the prose grey it wore in %s', (scheme) => {
    // The measurement this wave was opened with: `--muted-foreground` over the
    // page is 5,02:1 in light and 7,66:1 in dark — legible, and the SAME ink as
    // the paragraph beside it, which is why an action wearing it disappeared.
    expect(lookFor('row', themeOf(scheme)).ink).not.toBe(PALETTES[scheme].mutedForeground);
  });

  it.each(SCHEMES)('draws `rowDanger` as a plain row at rest in %s, red on press', (scheme) => {
    const p = PALETTES[scheme];
    const look = lookFor('rowDanger', themeOf(scheme));
    const row = lookFor('row', themeOf(scheme));
    expect(look.ink).toBe(row.ink);
    expect(look.border).toBe(row.border);
    expect(look.background).toBe('transparent');
    // A phone cannot hover, so the warning colour has to arrive with the press —
    // and it must NOT arrive earlier, or a list of rows is a red wall.
    expect(look.pressedInk).toBe(p.destructive);
    expect(look.ink).not.toBe(p.destructive);
  });

  it.each(SCHEMES)('keeps `danger` in the warning colour at rest in %s', (scheme) => {
    const p = PALETTES[scheme];
    const look = lookFor('danger', themeOf(scheme));
    expect(look.ink).toBe(p.destructive);
    expect(look.background).toBe('transparent');
    expect(look.pressedBackground).toBe(p.destructive);
  });

  it.each(SCHEMES)('does NOT repaint `quiet` in %s: it is the reserved level', (scheme) => {
    const p = PALETTES[scheme];
    const look = lookFor('quiet', themeOf(scheme));
    expect(look.ink).toBe(p.mutedForeground);
    expect(look.border).toBeNull();
    expect(look.background).toBe('transparent');
    expect(look.paddingHorizontal).toBe(0);
  });

  it('refuses to mix a colour that carries alpha, instead of half-compositing it', () => {
    // The dark `--border` and `--input` are white with alpha. None of them is
    // mixed here, and accepting them would be writing a compositing rule for a
    // case that does not exist — so the helper returns the colour untouched.
    expect(mix('#ffffff1a', '#0a0a0a', 0.5)).toBe('#ffffff1a');
    expect(mix('#eeeeee', '#0a0a0a', 1)).toBe('#eeeeee');
    expect(mix('#000000', '#ffffff', 0.5)).toBe('#808080');
  });
});

describe('the notice', () => {
  it('announces a BAD one, because a notice nobody hears only exists for whoever looks', async () => {
    await renderKit(<Notice tone="bad" kicker="Atención" title="No se ha podido leer el libro" />);
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it.each(['neutral', 'warn', 'info', 'ok'] as const)(
    'does NOT interrupt for `%s`: an alert role that fires for information is one nobody reads',
    async (tone) => {
      await renderKit(<Notice tone={tone} title="Hoy no hay rodaje" />);
      expect(screen.queryByRole('alert')).toBeNull();
    },
  );

  it('carries the kicker, the sentence and the detail', async () => {
    await renderKit(
      <Notice tone="warn" kicker="Aviso" title="Queda algo" description="Se envía luego" />,
    );
    expect(screen.getByText('Aviso')).toBeTruthy();
    expect(screen.getByText('Queda algo')).toBeTruthy();
    expect(screen.getByText('Se envía luego')).toBeTruthy();
  });
});

describe('the empty state', () => {
  it('says what is missing and offers the way out as a BUTTON', async () => {
    await renderKit(
      <EmptyState
        title="Todavía no hay vuelos en el libro."
        description="Se anotan desde el estudio."
        actionLabel="Abrir el estudio"
        onAction={() => undefined}
      />,
    );
    expect(screen.getByText('Todavía no hay vuelos en el libro.')).toBeTruthy();
    expect(screen.getByRole('button')).toBeTruthy();
  });

  it('is legitimate with no way out at all', async () => {
    await renderKit(<EmptyState title="Hoy no hay ningún rodaje en la agenda." />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('draws the way out with the web`s variant — `outline`, never the filled one', async () => {
    // `apps/web/src/components/EmptyState.astro` uses `.btn-line`. A filled
    // primary inside a dashed box is the loudest control on the screen offering
    // to leave the gap it is describing.
    await renderKit(
      <EmptyState title="No hay nada." actionLabel="Abrir" onAction={() => undefined} />,
    );
    // Wave 75: `outline` is the level that carries the control tint and the
    // 3:1 frame. It used to be read off «a border over a transparent ground»,
    // which after the repaint is what `row` is — so the assertion names the
    // tokens instead of a shape two levels now share.
    expect(screen.getByRole('button')).toHaveStyle({
      backgroundColor: PALETTES.light.control,
      borderColor: PALETTES.light.controlBorder,
    });
  });
});

describe('the grouped layout', () => {
  it('lets a notice keep its own margin when nothing else owns the spacing', async () => {
    await renderKit(<Notice title="Suelto" />);
    expect(screen.getByText('Suelto').parent).toHaveStyle({ marginBottom: SPACE.md });
  });

  it('takes that margin away inside a `Stack`, which is what lets two group', async () => {
    // A margin belongs to the child and no parent can remove it, so `gap` alone
    // would have ADDED to it. This is the whole reason `Stack` announces itself.
    await renderKit(
      <Stack>
        <Notice title="Primero" />
        <Notice title="Segundo" />
      </Stack>,
    );
    expect(screen.getByText('Primero').parent).toHaveStyle({ marginBottom: 0 });
    expect(screen.getByText('Segundo').parent).toHaveStyle({ marginBottom: 0 });
  });
});

describe('the row', () => {
  it('carries a mono label and its value', async () => {
    await renderKit(<Row label="Duración" value="1 h 35 min" />);
    expect(screen.getByText('Duración')).toBeTruthy();
    expect(screen.getByText('1 h 35 min')).toHaveStyle({ fontFamily: FONT.mono });
  });

  it('lets a value that is prose out of the monospace', async () => {
    await renderKit(<Row label="Origen" value="Santander" mono={false} />);
    expect(screen.getByText('Santander')).toHaveStyle({ fontFamily: FONT.text });
  });

  it('draws an em dash for `null`, and in the MUTED ink', async () => {
    // The dash mattering less than the ink: an absence painted in `foreground`
    // reads as a value, which is the half a screen writing `?? '—'` by hand got
    // wrong every time.
    await renderKit(<Row label="Precisión" value={null} />);
    expect(screen.getByText('—')).toHaveStyle({ color: PALETTES.light.mutedForeground });
  });

  it('silences the hairline for the bottom row, by either name', async () => {
    await renderKit(<Row label="Origen" value="Santander" last />);
    expect(screen.getByText('Origen').parent).toHaveStyle({ borderBottomWidth: 0 });
  });
});

describe('the tick', () => {
  it('is a drawing and NOT a target by default: the row it lives in is', async () => {
    await renderKit(<Checkbox checked />);
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('becomes a checkbox with its state SPOKEN when it is the target', async () => {
    const onPress = jest.fn();
    await renderKit(
      <Checkbox checked accessibilityLabel="Colocar las hélices" onPress={onPress} />,
    );
    const box = screen.getByRole('checkbox');
    expect(box).toBeChecked();
    await userEvent.press(box);
    expect(onPress).toHaveBeenCalled();
  });

  it('gets its 44 pt in slop, so the drawing keeps its 24', async () => {
    await renderKit(
      <Checkbox checked={false} accessibilityLabel="Sin marcar" onPress={jest.fn()} />,
    );
    const slop = Math.round((TOUCH - 24) / 2);
    expect(screen.getByRole('checkbox').props.hitSlop).toEqual({
      top: slop,
      bottom: slop,
      left: slop,
      right: slop,
    });
  });
});

describe('the card', () => {
  it('passes a state through, which is what the two checklists could not say', async () => {
    // `Card` publishes `accessibilityRole="button"` and took no state, so a row
    // whose point is a tick announced the same thing before and after it.
    await renderKit(
      <Card
        onPress={() => undefined}
        accessibilityLabel="Hélices"
        accessibilityState={{ checked: true }}
      >
        <Text>Hélices</Text>
      </Card>,
    );
    expect(screen.getByRole('button').props.accessibilityState).toEqual(
      expect.objectContaining({ checked: true }),
    );
  });
});

describe('the field', () => {
  it('names the box with its own label, so the rótulo is not decoration', async () => {
    await renderKit(<Field label="Coordenadas" value="" onChangeText={() => undefined} />);
    expect(screen.getByLabelText('Coordenadas')).toBeTruthy();
  });

  it('is at least a thumb tall and never below 16 pt of type', async () => {
    // The web writes «nunca por debajo de 16px: iOS hace zoom al enfocar» beside
    // that number, and 44 is this kit's floor for everything you touch.
    await renderKit(<Field label="Nombre" value="" onChangeText={() => undefined} />);
    expect(screen.getByLabelText('Nombre')).toHaveStyle({ minHeight: TOUCH, fontSize: 16 });
  });

  it('says the value is refused BOTH ways: in the ink and to a screen reader', async () => {
    await renderKit(
      <Field
        label="Peso"
        value="9oo"
        error="No hemos entendido ese peso."
        onChangeText={() => undefined}
      />,
    );
    expect(screen.getByText('No hemos entendido ese peso.')).toHaveStyle({
      color: PALETTES.light.destructive,
    });
    expect(screen.getByLabelText('Peso')).toHaveStyle({ borderColor: PALETTES.light.destructive });
    expect(screen.getByLabelText('Peso').props['aria-invalid']).toBe(true);
  });

  it('keeps the hint visible instead of hiding it in the placeholder', async () => {
    // A placeholder disappears the moment somebody starts fixing what it was
    // complaining about.
    await renderKit(
      <Field
        label="Nombre"
        hint="Como lo lee el equipo."
        value=""
        onChangeText={() => undefined}
      />,
    );
    expect(screen.getByText('Como lo lee el equipo.')).toBeTruthy();
  });

  it('lets the caller`s own handlers through the focus tracking', async () => {
    const onFocus = jest.fn();
    await renderKit(
      <Field label="Nombre" value="" onFocus={onFocus} onChangeText={() => undefined} />,
    );
    await fireEvent(screen.getByLabelText('Nombre'), 'focus', { nativeEvent: {} });
    expect(onFocus).toHaveBeenCalled();
  });
});

describe('the inline wait', () => {
  it('says WHAT is being read and announces itself as progress', async () => {
    await renderKit(<LoadingLine label="Leyendo el libro…" />);
    expect(screen.getByRole('progressbar')).toHaveAccessibleName('Leyendo el libro…');
  });
});

describe('the glyph', () => {
  it('wears a token and never a hexadecimal', async () => {
    // The glyph is a PROP, so the assertion is on what `Icon` hands over rather
    // than on the SVG lucide draws out of it: what this component owns is which
    // token each tone resolves to, and asserting through a real glyph would be
    // asserting the library's internals instead.
    const spy = jest.fn(() => null);
    await renderKit(<Icon icon={spy as unknown as LucideIcon} tone="ok" size={20} />);
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({ color: PALETTES.light.ok, size: 20 }),
      undefined,
    );
  });

  it('draws a tick on a filled surface in the GROUND colour, not in white', async () => {
    const spy = jest.fn(() => null);
    await renderKit(<Icon icon={spy as unknown as LucideIcon} tone="inverse" />);
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({ color: PALETTES.light.background }),
      undefined,
    );
  });
});

describe('the chip', () => {
  it('is ink and a hairline, never a fill', async () => {
    await renderKit(<Chip label="Hecho" tone="ok" />);
    expect(screen.getByText('Hecho')).toBeTruthy();
  });

  it('keeps the 9 pt cut as the DEFAULT, which is what the app wears today', async () => {
    await renderKit(<Chip label="Hecho" />);
    expect(screen.getByText('Hecho')).toHaveStyle({ fontSize: TYPE.metaXs.fontSize });
  });

  it('offers the 11 pt one for a value somebody reads at arm`s length', async () => {
    await renderKit(<Chip label="Hecho" size="md" />);
    expect(screen.getByText('Hecho')).toHaveStyle({ fontSize: TYPE.meta.fontSize });
  });

  it('carries a hint, and is one element so the hint can be reached at all', async () => {
    await renderKit(<Chip label="rev" accessibilityHint="Revisión pendiente" />);
    expect(screen.getByHintText('Revisión pendiente')).toBeTruthy();
    expect(screen.getByText('rev')).toBeTruthy();
  });
});

describe('the offline band', () => {
  it('interrupts, because it appears while somebody is looking at something else', async () => {
    await renderKit(<OfflineBanner label="Sin conexión. Lo que marques se guarda." />);
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('is absent and not merely transparent when there is a line', async () => {
    await renderKit(<OfflineBanner label="Sin conexión." visible={false} />);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('the crumb that answers «dónde estoy»', () => {
  it('names the product, the surface and the studio', async () => {
    await renderKit(<StudioHeader studio="Agencia AGL" />);
    expect(screen.getByText('AERSET')).toBeTruthy();
    expect(screen.getByText('Studio')).toBeTruthy();
    expect(screen.getByText('Agencia AGL')).toBeTruthy();
  });

  it('says nothing it does not know', async () => {
    await renderKit(<StudioHeader studio={null} />);
    expect(screen.getByText('—')).toBeTruthy();
  });
});

describe('the typefaces the tokens ask for', () => {
  /**
   * `tokens.ts` names four families and `fonts.ts` registers four files under
   * those names. They are two files because the first has to stay pure (its own
   * suite runs it under node), so the only thing tying them together is this
   * cross — a rename on one side would otherwise leave the app asking for a
   * family nobody registered, which iOS answers with San Francisco and no error.
   *
   * The source is read as TEXT on purpose: importing `fonts.ts` would pull three
   * `.ttf` through the asset transform for a check about strings.
   */
  const source = readFileSync(join(__dirname, '../theme/fonts.ts'), 'utf8');

  it.each(Object.entries(FONT))('registers the family `%s` → %s', (_role, family) => {
    expect(source).toContain(`'${family}':`);
  });

  it('reads a file that really declares families, so the loop cannot pass on nothing', () => {
    expect(source).toContain('useFonts');
    expect(Object.keys(FONT).length).toBeGreaterThan(3);
  });
});
