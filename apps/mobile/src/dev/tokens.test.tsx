// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen } from '@testing-library/react-native';
import { getLocales } from 'expo-localization';
import { Redirect } from 'expo-router';
import { copyFor, DEFAULT_LOCALE, isLocale } from '@/i18n';
import { TYPE } from '@/theme/tokens';
import DevTokensScreen, { TYPE_ROLES } from '../../app/dev/tokens';

/**
 * The bench of `/dev/tokens`, and its gate.
 *
 * ## Why this file lives under `src/` and the screen it tests does not
 *
 * `jest.config.js` matches `<rootDir>/src/**` only, and that is not an oversight
 * to fix here: every `.tsx` under `app/` is a ROUTE, so a `tokens.test.tsx`
 * beside the screen would be published by expo-router as `/dev/tokens.test`.
 * The import reaches out of `src/` on purpose and it is the one place in the
 * suite that does.
 *
 * ## `Redirect` is mocked, and this is the reason
 *
 * `expo-router`'s `Redirect` calls `useNavigation` on render, which throws
 * outside a navigator («Couldn't find a navigation object») — measured, not
 * assumed. Mounting a whole `NavigationContainer` to assert that the bench is
 * absent in production would be testing expo-router; the mock keeps the
 * assertion on what this file owns, which is WHICH of the two branches renders.
 */
jest.mock('expo-router', () => ({ useSegments: () => [], Redirect: jest.fn(() => null) }));

const redirect = Redirect as unknown as jest.Mock;

/**
 * The copy the bench WILL render, resolved exactly as the bench resolves it.
 *
 * Not `es` imported directly: the locale of a phone screen comes from the
 * device, and the simulator this suite runs under answers whatever it is set to.
 * A test pinned to one language would go red on a machine configured in the
 * other and would say nothing about the screen — what is asserted here is that
 * every variant of the kit appears with the words the CATALOGUE gives it, in
 * whichever of the two languages the app is being read in.
 */
const tag = getLocales()[0]?.languageCode;
const copy = copyFor(isLocale(tag) ? tag : DEFAULT_LOCALE);

/** `__DEV__` is a global in this environment, so the gate can be flipped. */
async function withDev<T>(value: boolean, body: () => Promise<T>): Promise<T> {
  const globals = globalThis as unknown as { __DEV__: boolean };
  const previous = globals.__DEV__;
  globals.__DEV__ = value;
  try {
    // `await` inside the `try` and not `return body()`: the `finally` runs when
    // the function RETURNS, so returning the promise would restore the flag
    // before the render it is meant to govern had even started.
    return await body();
  } finally {
    globals.__DEV__ = previous;
  }
}

beforeEach(() => {
  redirect.mockClear();
});

describe('the bench renders every variant the kit has', () => {
  it('names the six levels of the action hierarchy', async () => {
    await render(<DevTokensScreen />);
    for (const label of [
      copy.dev.variantDefault,
      copy.dev.variantOutline,
      copy.dev.variantRow,
      copy.dev.variantRowDanger,
      copy.dev.variantDanger,
      copy.dev.variantQuiet,
      copy.dev.variantDisabled,
    ]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    // `busy` swaps its label for a spinner — that IS the variant, so the
    // assertion is the absence and not the presence.
    expect(screen.queryByText(copy.dev.variantBusy)).toBeNull();
  });

  it('names the five tones of a notice, each with its own sentence', async () => {
    await render(<DevTokensScreen />);
    for (const label of [
      copy.dev.toneBad,
      copy.dev.toneNeutral,
      copy.dev.noticeBad,
      copy.dev.noticeOk,
      copy.dev.noticeNeutral,
    ]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    // Four labels are painted TWICE and each repetition is the point of a block
    // rather than an accident, so they are asked for by COUNT and not by
    // identity: `toneOk` is the `ok` notice's kicker and the chip trailing a
    // row's figure, and the `warn`/`info` pair appears once on its own and once
    // inside the `Stack` that shows two notices being grouped.
    for (const label of [
      copy.dev.toneOk,
      copy.dev.toneWarn,
      copy.dev.toneInfo,
      copy.dev.noticeWarn,
      copy.dev.noticeInfo,
    ]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(1);
    }
  });

  it('shows the pieces this pass added, each with the words that say why', async () => {
    await render(<DevTokensScreen />);
    // `dev.fields` is not asked for: a section's label is rendered INSIDE the
    // kicker, together with its numeral, so it is one string («// 08  Campos…»)
    // and not the label on its own. That is what `test_screen_numeral`'s rule
    // produces, and the bench's other eight labels are absent here for the same
    // reason.
    for (const label of [
      copy.dev.fieldsNote,
      copy.dev.fieldLabel,
      copy.dev.fieldHint,
      copy.dev.fieldErrorText,
      copy.dev.icons,
      copy.dev.iconsNote,
      copy.dev.loadingLine,
      copy.dev.chipsSizeNote,
      copy.dev.stackNote,
    ]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    // The mono field: the register the brand reserves for what an operator
    // transcribes, asked for by its placeholder because it has no value yet.
    expect(screen.getByPlaceholderText(copy.dev.fieldMonoPlaceholder)).toBeTruthy();
    // And the em dash a `Row` draws for a figure that does not exist.
    expect(screen.getByText('—')).toBeTruthy();
  });

  it('names the five tones of a chip, which are the same five roles', async () => {
    await render(<DevTokensScreen />);
    for (const tone of ['neutral', 'ok', 'warn', 'info', 'bad']) {
      expect(screen.getByText(tone)).toBeTruthy();
    }
  });

  it('shows EVERY role of the type scale, so a role added cannot go unpainted', async () => {
    expect([...TYPE_ROLES].sort()).toEqual(Object.keys(TYPE).sort());
    await render(<DevTokensScreen />);
    for (const role of TYPE_ROLES) {
      expect(screen.getByText(new RegExp(`^TYPE\\.${role} · `))).toBeTruthy();
    }
  });

  it('shows the colour tokens with the CSS variable each one came from', async () => {
    await render(<DevTokensScreen />);
    // The variable and not only the swatch: a swatch on its own cannot be read
    // against the web's page, and reading them side by side is the whole point.
    expect(screen.getByText('--muted-foreground')).toBeTruthy();
    expect(screen.getByText('--destructive')).toBeTruthy();
    expect(screen.getByText('--warn')).toBeTruthy();
  });

  it('carries real content and not filler: the app’s own labels', async () => {
    await render(<DevTokensScreen />);
    expect(screen.getByText(copy.flights.maxAltitude)).toBeTruthy();
    expect(screen.getByText(copy.flights.trackPoints)).toBeTruthy();
    expect(screen.getByText(copy.flights.empty)).toBeTruthy();
    expect(screen.getByText(copy.dev.checklistDone)).toBeTruthy();
    expect(screen.getByText('DJI Mavic 4 Pro')).toBeTruthy();
  });

  it('paints the bench and never the redirect while in development', async () => {
    await withDev(true, async () => {
      await render(<DevTokensScreen />);
      expect(screen.getByText(copy.dev.title)).toBeTruthy();
      expect(redirect).not.toHaveBeenCalled();
    });
  });
});

/**
 * WHAT THE KIT EXPORTS AND THE BENCH DOES NOT SHOW.
 *
 * The bench's own header claims it composes everything out of `@/ui`; this list
 * is what turns that from a sentence into a signal. Two of the entries were
 * already written down in prose there and are copied here so the reason travels
 * with the exception rather than with the file that granted it.
 *
 * It may only SHRINK. A primitive added to the kit and not put on this screen is
 * a primitive nobody can look at, which is the drift the bench exists to remove.
 */
const NOT_ON_THE_BENCH: Record<string, string> = {
  Loading:
    'whole-screen chrome: it hard-codes `flex: 1` and its own SafeAreaView with both edges, so inside a box it asks for insets it has no room for. `LoadingLine` is its block-level counterpart and IS here.',
  TabBar: "takes the navigator's own props; it is visible at the foot of every tab.",
  NavRail:
    "the same, on a regular window: it takes the navigator's own props and it is visible down the left of every tab there.",
  TABS: 'the table of routes the tab bar is built from — data, not a piece of chrome.',
  TAB_ICONS: 'the same table keyed by route name, shared by the bar and the rail — data.',
  useLayout:
    'a hook that answers how wide the window is: what it shows is `Screen` and `NavRail`, and the bench renders inside a `Screen` already.',
  REGULAR_MIN_WIDTH:
    'a number, not a piece of chrome: the width at which the rail replaces the bar.',
  CONTENT_MAX_WIDTH:
    'a number: the cap `Screen` puts on its reading column when the window is regular.',
  RAIL_WIDTH: 'a number: how wide `NavRail` draws itself.',
  useFormFactor:
    'a hook that answers WHICH EXPERIENCE the window gets (phone column or tablet command post): it draws nothing, and what shows it is «Rodando» on an iPad.',
  formFactorOf: 'the same decision as a pure function, so it is tested without rendering.',
  TABLET_MIN_SHORT_SIDE:
    'a number: the short side (600 pt/dp, Android sw600dp) from which a window is a tablet.',
  SplitPane:
    'a two-column layout for a REGULAR window: the bench renders inside one compact reading column, where a 360 pt list plus a sheet is not a drawing anybody would learn anything from. What shows it is the logbook on an iPad.',
  MASTER_WIDTH: 'a number: how wide `SplitPane` draws its list.',
  Grid: 'a grid of cards for a REGULAR window, and on a compact one it renders its children BARE — no wrapper, no style — which is the decision it exists to carry. On this bench, which is one compact column, it would draw a stack of cards and show nothing about itself. What shows it is «El estudio» on an iPad.',
  columnsFor:
    'a pure function: how many cards fit across, 1, 2 or 3. `Grid` is what paints its answer.',
  paneSplit:
    'a pure function: whether two panes fit in what is left of the window after the rail, and how wide the first one is. `SplitPane` and «Hoy» are what paint its answer.',
  useSpacedByParent:
    'a hook, not something that can be painted: `Stack` and `Notice` are what it shows, and both are here.',
};

/** Every VALUE the kit exports, read from the barrel rather than from a list. */
function kitExports(): string[] {
  const source = readFileSync(join(__dirname, '../ui/index.ts'), 'utf8');
  const names: string[] = [];
  for (const line of source.matchAll(/^export \{([^}]*)\} from/gm)) {
    for (const raw of (line[1] as string).split(',')) {
      const name = raw.trim();
      // `type X` is a type-only export: there is nothing to render.
      if (!name || name.startsWith('type ')) continue;
      names.push(name);
    }
  }
  return names;
}

describe('the bench shows the kit, and the kit is read from the barrel', () => {
  const exported = kitExports();

  it('reads a barrel that really exports things', () => {
    // Without this the loop below could iterate over nothing and pass by finding
    // nothing at all, which is the shape of every vacuous guard this repository
    // has already paid for.
    expect(exported.length).toBeGreaterThan(15);
    expect(exported).toContain('Notice');
  });

  it.each(exported)('`%s` is either on the bench or excused in writing', (name) => {
    const bench = readFileSync(join(__dirname, '../../app/dev/tokens.tsx'), 'utf8');
    const shown = new RegExp(`(<${name}[\\s/>]|\\b${name}\\.)`).test(bench);
    expect(shown || NOT_ON_THE_BENCH[name] !== undefined).toBe(true);
  });

  it('keeps no excuse for something the bench does show', () => {
    const bench = readFileSync(join(__dirname, '../../app/dev/tokens.tsx'), 'utf8');
    for (const name of Object.keys(NOT_ON_THE_BENCH)) {
      expect(exported).toContain(name);
      expect(new RegExp(`<${name}[\\s/>]`).test(bench)).toBe(false);
    }
  });
});

describe('the gate', () => {
  it('paints NOTHING outside development, and sends you back to the fork', async () => {
    await withDev(false, async () => {
      await render(<DevTokensScreen />);
      // Not one word of the bench, so a release bundle cannot show the design
      // system even to somebody who types the address.
      expect(screen.queryByText(copy.dev.title)).toBeNull();
      expect(screen.queryByText(copy.dev.variantDefault)).toBeNull();
      expect(screen.queryByText('--destructive')).toBeNull();
      expect(redirect).toHaveBeenCalledWith(expect.objectContaining({ href: '/' }), undefined);
    });
  });

  it('the flip is real: the same component paints the bench with the flag on', async () => {
    // Without this the test above would pass on a `__DEV__` that babel had
    // inlined, i.e. by never having flipped anything — the shape of a vacuous
    // guard this repository has already paid for twice.
    await withDev(true, async () => {
      await render(<DevTokensScreen />);
      expect(screen.getByText(copy.dev.title)).toBeTruthy();
    });
  });
});
