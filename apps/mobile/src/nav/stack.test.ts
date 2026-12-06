// SPDX-License-Identifier: AGPL-3.0-or-later
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, posix, relative } from 'node:path';
import {
  INITIAL_ROUTE,
  isPush,
  isSheet,
  isSheetHere,
  optionsFor,
  PUSH_SCREEN_OPTIONS,
  PUSH_SCREENS,
  pushScreens,
  SHEET_CORNER_RADIUS,
  SHEET_DETENTS,
  SHEET_SCREEN_OPTIONS,
  STACK_SCREEN_OPTIONS,
  type StackId,
  stackEntryOf,
} from './stack';

/**
 * THE SHEET, CHECKED AGAINST THE ROUTE TREE AND NOT AGAINST A LIST.
 *
 * Since wave 80a every screen pushed on top of another one comes up as an iOS
 * `formSheet` — full width, grabber at the top, the screen underneath scaled
 * behind it, and back is a drag DOWN. `src/nav/stack.ts` says so once for the
 * three stacks and names the screens that keep a plain push instead.
 *
 * A list of names is exactly the thing that rots: somebody adds a screen with a
 * map on it and the list does not know. So this file does not read the list to
 * confirm the list. It **walks the import graph of every route file** and finds
 * the screens that can reach a draggable map — `@maplibre/maplibre-react-native`
 * directly, or `react-native-webview`, which is how the flight replay hosts one —
 * and then asks the registry about each of them. A new map screen fails here
 * with its own path in the message, whoever wrote it and whatever they
 * remembered.
 *
 * The graph is walked over the SOURCE, as text, which is the idiom this suite
 * already uses for a cross-file check (`src/api/production-target.test.ts` reads
 * two configs, `src/map/style.test.ts` reads the web's module). Importing the
 * screens instead is not on the table: they pull `expo-router`, MapLibre and
 * `AsyncStorage`, none of which exists in this Node environment.
 */
const MOBILE = join(__dirname, '../..');
const ROUTES = join(MOBILE, 'app');
const SOURCE = join(MOBILE, 'src');

/** Every route file under `app/`, as the path expo-router names it by. */
function routeFiles(dir: string = ROUTES): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...routeFiles(full));
    else if (entry.name.endsWith('.tsx') && entry.name !== '_layout.tsx') {
      out.push(relative(ROUTES, full).split(/[\\/]/).join(posix.sep));
    }
  }
  return out.sort();
}

/**
 * Every `from '…'` and bare `import '…'` of a file.
 *
 * A regular expression and not a parser, and the shortcut is checked rather than
 * assumed: a comment that MENTIONS a module is not an import of it, and half a
 * dozen files in this tree name `src/map` in prose (`src/session/context.ts`,
 * `src/fly/point.ts`, `src/locations/tiles.ts`). Anchoring on the two spellings
 * of a real import is what keeps those out — and `expect` below proves the
 * resolver found something, so a regex that silently matched nothing would fail
 * rather than pass everything.
 */
function specifiers(file: string): string[] {
  const source = readFileSync(file, 'utf8');
  const out: string[] = [];
  for (const match of source.matchAll(
    /(?:^|\n)\s*import\s+(?:[^'"]*?\sfrom\s+)?['"]([^'"]+)['"]/g,
  )) {
    out.push(match[1] as string);
  }
  for (const match of source.matchAll(/\bfrom\s+['"]([^'"]+)['"]/g)) out.push(match[1] as string);
  return out;
}

/** `@/x` and `./x` to a file on disk; anything else is a package and stays a name. */
function resolve(from: string, specifier: string): string | null {
  const base = specifier.startsWith('@/')
    ? join(SOURCE, specifier.slice(2))
    : specifier.startsWith('.')
      ? join(dirname(from), specifier)
      : null;
  if (base === null) return null;
  for (const candidate of [
    `${base}.ts`,
    `${base}.tsx`,
    join(base, 'index.ts'),
    join(base, 'index.tsx'),
  ]) {
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

/**
 * The packages a route reaches, through as many of our own files as it takes.
 *
 * Two of them are what this test is about:
 *
 * - **`@maplibre/maplibre-react-native`** — the engine. Only three files import
 *   it (`src/map/MapView.tsx`, `MapPicker.tsx`, `ZonesLayer.tsx`), and `@/map`
 *   re-exports all three, so importing the kit is importing the drag.
 * - **`react-native-webview`** — one file, the flight replay, and the page it
 *   loads is a MapLibre map filling the view. The navigator cannot see inside a
 *   web view, so from out here it is the same screen as a map.
 *
 * `src/map/style.ts` is deliberately NOT a signal: `src/locations/StaticMap.tsx`
 * imports `toneInk` from it to colour nine raster tiles under an `<Svg>`, and a
 * picture of a place has no gesture to lose. Keying on the folder would have
 * marked every location card as a map; keying on the engine marks what drags.
 */
function packagesReached(entry: string): Set<string> {
  const packages = new Set<string>();
  const seen = new Set<string>([entry]);
  const queue = [entry];
  while (queue.length > 0) {
    const file = queue.pop() as string;
    for (const specifier of specifiers(file)) {
      const resolved = resolve(file, specifier);
      if (resolved === null) {
        packages.add(specifier);
        continue;
      }
      if (seen.has(resolved)) continue;
      seen.add(resolved);
      queue.push(resolved);
    }
  }
  return packages;
}

const DRAGGABLE_MAP = ['@maplibre/maplibre-react-native', 'react-native-webview'];

/** The routes that can reach a map somebody drags, found and not listed. */
const mapScreens = routeFiles().filter((file) => {
  const packages = packagesReached(join(ROUTES, file));
  return DRAGGABLE_MAP.some((name) => packages.has(name));
});

/**
 * The source of a layout with its COMMENTS removed.
 *
 * The three layouts explain their own decisions in prose, and the prose names
 * the very shapes this file forbids — `<Stack.Screen>` and `expo-router/js-stack`
 * are both written out in the headers of `_layout.tsx` and `flights/_layout.tsx`,
 * because a file that says «there are no `<Stack.Screen>` children here» is doing
 * exactly what it should. A textual guard that read the raw file would accuse the
 * comment that explains the fix, which is the `CamposVolar` trap of wave 75b's
 * sibling guard: the way out is to strip the comments, never to loosen the rule.
 *
 * `/*` opens a comment only in CODE state — never inside a string — and the
 * blind spot is written down: this is a lexer and not a parser, so a `/*` inside
 * a template literal with an interpolation in it would fool it. No layout in this
 * app has one, and `expect` below proves the stripper kept the imports, so a
 * regular expression that quietly ate the whole file would fail rather than pass
 * everything.
 */
function codeOf(source: string): string {
  let out = '';
  let i = 0;
  let quote: string | null = null;
  while (i < source.length) {
    const two = source.slice(i, i + 2);
    if (quote === null && two === '/*') {
      const end = source.indexOf('*/', i + 2);
      i = end === -1 ? source.length : end + 2;
      continue;
    }
    if (quote === null && two === '//') {
      const end = source.indexOf('\n', i);
      i = end === -1 ? source.length : end;
      continue;
    }
    const ch = source[i] as string;
    if (quote !== null) {
      if (ch === '\\') {
        out += source.slice(i, i + 2);
        i += 2;
        continue;
      }
      if (ch === quote) quote = null;
    } else if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch;
    }
    out += ch;
    i += 1;
  }
  return out;
}

const STACKS: StackId[] = ['root', 'flights', 'studio'];

describe('the walk over the route tree', () => {
  it('found the routes at all, so a silent zero cannot pass this file', () => {
    expect(routeFiles().length).toBeGreaterThan(30);
    expect(routeFiles()).toContain('(app)/fly.tsx');
    // The resolver has to cross `@/` AND a relative hop to see the map: `fly`
    // imports `@/map`, which is `src/map/index.ts`, which re-exports `./MapView`.
    expect(packagesReached(join(ROUTES, '(app)/fly.tsx'))).toContain(
      '@maplibre/maplibre-react-native',
    );
  });

  it('does not mistake a MENTION of the map kit for an import of it', () => {
    // `src/locations/StaticMap.tsx` imports `@/map/style` — a colour helper — and
    // draws raster tiles under an `<Svg>`. No engine, no drag, nothing that
    // competes with a sheet being dragged down.
    const packages = packagesReached(join(ROUTES, '(app)/studio/localizaciones/[id].tsx'));
    expect([...packages]).not.toContain('@maplibre/maplibre-react-native');
    expect(isSheet('(app)/studio/localizaciones/[id].tsx')).toBe(true);
  });
});

/**
 * THE MEASUREMENT, KEPT HONEST — and it went the OTHER way.
 *
 * Wave 75b kept seven screens off the comfortable back swipe because a map or a
 * photo carousel fought it, and this file is where that list would live again.
 * It does not, and the reason is measured: on the iPhone 17 Pro Max, twice, on
 * 2026-09-12, a downward drag that starts on the `MapPicker` of «Subir un spot»
 * PANS THE MAP and leaves the sheet exactly where it was (top edge 72,00 pt
 * before and after, 95% of the map's pixels changed). MapLibre's own recogniser
 * claims the touch before UIKit's sheet pan ever sees it. The same drag started
 * on the paragraph above the map dismisses the sheet, so the way back is still
 * there — it is just not on top of the map, which is where it competed.
 *
 * So this block asserts the OPPOSITE of what wave 75b's did, and the walk over
 * the import graph is kept for the same reason it was written: a map screen
 * added tomorrow is found here with its own path in the message, and whoever
 * reads this comes to a measurement rather than to an inherited list.
 */
describe('every screen that hosts a map is a SHEET, because the map wins the drag', () => {
  it('found the five the app has today', () => {
    expect(mapScreens).toEqual([
      '(app)/flights/[id]/replay.tsx',
      '(app)/fly.tsx',
      '(app)/studio/rodajes/[id]/rodando.tsx',
      '(app)/studio/spots/[slug]/editar.tsx',
      '(app)/studio/spots/nuevo.tsx',
    ]);
  });

  it.each(mapScreens.filter((file) => stackEntryOf(file).name !== '(app)'))(
    '%s comes up as a sheet on a phone',
    (file) => {
      expect(isSheet(file)).toBe(true);
      const { stack, name } = stackEntryOf(file);
      expect(optionsFor(stack, name, 'compact').presentation).toBe('formSheet');
    },
  );

  /**
   * `fly.tsx` is a TAB, and a tab has no stack options: what governs it is the
   * root stack's `(app)` screen, which is the whole group and is a push because
   * the app is ARRIVING. Pinned because it is the one case where the screen that
   * is protected and the screen that carries the option are not the same file.
   */
  it('protects «Volar aquí» through the group, since a tab has no stack of its own', () => {
    expect(stackEntryOf('(app)/fly.tsx')).toEqual({ stack: 'root', name: '(app)' });
    expect(isPush('(app)/fly.tsx')).toBe(true);
    expect(stackEntryOf('(app)/studio/spots/[slug]/grabar.tsx')).toEqual({
      stack: 'studio',
      name: 'spots/[slug]/grabar',
    });
    expect(stackEntryOf('(app)/flights/[id].tsx')).toEqual({ stack: 'flights', name: '[id]' });
    expect(stackEntryOf('notices.tsx')).toEqual({ stack: 'root', name: 'notices' });
  });

  /**
   * The carousel screens go the same way, and that is the wave's whole point:
   * what a strip of photographs fights is a HORIZONTAL drag, and the sheet's
   * gesture is vertical. They were edge-only under wave 75b and are ordinary
   * sheets now.
   */
  it('leaves the photo carousel a sheet, because the conflict was horizontal', () => {
    expect(isSheet('(app)/studio/spots/[slug].tsx')).toBe(true);
    expect(isSheet('(app)/studio/spots/index.tsx')).toBe(true);
  });

  /**
   * The recorder was on wave 75b's list for something that is not a gesture —
   * «it is RECORDING a walk» — and it is a sheet now too, measured against its
   * own design rather than against the fear: `session.ts` registers the walk as
   * a background `TaskManager` task and `grabar.tsx` calls `endUpdates` only
   * from «Pausar» and «Parar», never from an unmount, and the walk is on disk
   * with a recovery path (`storedWalk`, `recovered`). So leaving the screen does
   * not stop the recording and does not lose it.
   */
  it('lets the recorder be a sheet, since leaving it neither stops nor loses the walk', () => {
    expect(isSheet('(app)/studio/spots/[slug]/grabar.tsx')).toBe(true);
  });
});

describe('every stacked screen is one of the two, and a push says why', () => {
  it.each(routeFiles())('%s is either a sheet or a push', (file) => {
    expect(isSheet(file)).toBe(!isPush(file));
  });

  it('says why for every screen it takes the sheet away from', () => {
    for (const stack of STACKS) {
      for (const screen of PUSH_SCREENS[stack]) {
        expect(screen.why.length).toBeGreaterThan(40);
      }
    }
  });

  /**
   * THE LIST CANNOT GROW, AND THIS IS WHAT SAYS SO.
   *
   * A push renders only where there is no sheet underneath it: registered as
   * `presentation: 'card'` on top of the `formSheet` of `spots/index`, the
   * screen `spots/nuevo` NEVER APPEARED — the router navigated, the address
   * changed, nothing rendered and nothing was logged (reproduced three times on
   * the iPhone 17 Pro Max on 2026-09-12, by tapping and by deep link, and the
   * same screen appeared the moment it was registered as a sheet). So the only
   * screens that may be here are the ones with nothing above them: a stack root,
   * or the app arriving on the root stack.
   *
   * Adding a sixth entry makes this red, and the way out is not to widen the
   * list: it is `gestureEnabled: false`, which on a sheet maps onto UIKit's
   * `modalInPresentation` and leaves the screen where it is with `← Atrás` as
   * the only way back. That lever is written down in `STACK_SCREEN_OPTIONS` and
   * is deliberately not used by anything today.
   */
  it('names only screens that have nothing above them, which is why it cannot grow', () => {
    const arrivals = new Set(['(app)', 'link']);
    for (const stack of STACKS) {
      for (const name of pushScreens(stack)) {
        const isRoot = name === INITIAL_ROUTE;
        const isArrival = stack === 'root' && arrivals.has(name);
        expect(isRoot || isArrival).toBe(true);
      }
    }
    expect(pushScreens('flights')).toEqual([INITIAL_ROUTE]);
    expect(pushScreens('studio')).toEqual([INITIAL_ROUTE]);
  });

  /**
   * A registry entry that names no file is not an error anybody sees: the
   * option is simply applied to nothing. So the name of every entry has to
   * resolve to a real route — or, for `(app)`, to the group's own layout.
   */
  it.each(STACKS)('%s names only screens that exist', (stack) => {
    const files = routeFiles();
    for (const name of pushScreens(stack)) {
      const matches = files.filter(
        (file) => stackEntryOf(file).stack === stack && stackEntryOf(file).name === name,
      );
      if (name === '(app)') {
        expect(existsSync(join(ROUTES, '(app)/_layout.tsx'))).toBe(true);
        expect(matches.length).toBeGreaterThan(0);
      } else {
        expect(matches).toHaveLength(1);
      }
    }
  });

  it('names each screen once per stack', () => {
    for (const stack of STACKS) {
      const names = pushScreens(stack);
      expect(new Set(names).size).toBe(names.length);
    }
  });

  it('pushes the root of every stack, which has nothing to be a sheet over', () => {
    for (const stack of STACKS) expect(pushScreens(stack)).toContain(INITIAL_ROUTE);
    // And the app ARRIVING, which is the other kind of non-push.
    expect(pushScreens('root')).toContain('(app)');
    expect(pushScreens('root')).toContain('link');
    // Pushed on top of a TAB, so they are sheets like everything else.
    expect(isSheet('notices.tsx')).toBe(true);
    expect(isSheet('dev/tokens.tsx')).toBe(true);
    expect(isSheet('(app)/studio/papeles.tsx')).toBe(true);
  });
});

describe('the options themselves', () => {
  it('gives every screen of every stack the same shared base', () => {
    expect(STACK_SCREEN_OPTIONS).toEqual({ headerShown: false });
  });

  /**
   * The sheet is FIVE options and not one, and three of them are silent when
   * they go missing: without `formSheet` `react-native-screens` configures no
   * sheet at all (`updateFormSheetPresentationStyle` returns on its first line),
   * without the grabber there is no pill — which is the thing the owner asked
   * for by name — and with `sheetExpandsWhenScrolledToEdge` left at the
   * navigator's `true` a drag down on a scroll view at its top rubber-bands
   * instead of dismissing. Each is pinned on its own so that removing one is a
   * red test and not a duller screen.
   */
  it('presents a full-height sheet with a grabber, dismissed by the drag', () => {
    expect(SHEET_SCREEN_OPTIONS).toEqual({
      presentation: 'formSheet',
      sheetAllowedDetents: SHEET_DETENTS,
      sheetGrabberVisible: true,
      sheetExpandsWhenScrolledToEdge: false,
      sheetCornerRadius: SHEET_CORNER_RADIUS,
    });
    expect(SHEET_SCREEN_OPTIONS.presentation).toBe('formSheet');
    expect(SHEET_SCREEN_OPTIONS.sheetGrabberVisible).toBe(true);
    expect(SHEET_SCREEN_OPTIONS.sheetExpandsWhenScrolledToEdge).toBe(false);
  });

  it('allows exactly one detent, and it is the whole height', () => {
    expect(SHEET_DETENTS).toEqual([1]);
  });

  /**
   * The corner is the SYSTEM's. `undefined` is what reaches the navigator's own
   * `sheetCornerRadius = -1.0` default, which `react-native-screens` reads as
   * «leave it alone»; a number here would be this app inventing a corner every
   * other sheet on the phone already has.
   */
  it('does not pick the sheet’s corner radius', () => {
    expect(SHEET_CORNER_RADIUS).toBeUndefined();
  });

  /**
   * `gestureEnabled` is the one option that must stay UNWRITTEN: on a sheet
   * `react-native-screens` maps it onto UIKit's `modalInPresentation`, so a
   * `false` anywhere would take away the drag-down dismissal, which is now the
   * only gesture the app has.
   */
  it('never writes gestureEnabled, which on a sheet is the way back', () => {
    for (const options of [STACK_SCREEN_OPTIONS, SHEET_SCREEN_OPTIONS, PUSH_SCREEN_OPTIONS]) {
      expect(Object.keys(options)).not.toContain('gestureEnabled');
    }
    for (const widthClass of ['compact', 'regular'] as const) {
      expect(Object.keys(optionsFor('studio', 'papeles', widthClass))).not.toContain(
        'gestureEnabled',
      );
    }
  });

  it('gives a push the stock card, and nothing of the sheet', () => {
    expect(PUSH_SCREEN_OPTIONS).toEqual({ presentation: 'card' });
    for (const key of Object.keys(SHEET_SCREEN_OPTIONS)) {
      if (key === 'presentation') continue;
      expect(Object.keys(PUSH_SCREEN_OPTIONS)).not.toContain(key);
    }
  });

  /**
   * Walked over the real route tree: every file gets exactly one of the two
   * shapes, and the arithmetic that decides which is the registry's.
   */
  it.each(routeFiles())('%s gets the shape its screen can afford', (file) => {
    const { stack, name } = stackEntryOf(file);
    const options = optionsFor(stack, name, 'compact');
    expect(options.presentation).toBe(isPush(file) ? 'card' : 'formSheet');
    expect(options.headerShown).toBe(false);
    expect(options.sheetGrabberVisible).toBe(isPush(file) ? undefined : true);
  });

  /**
   * A push carries NONE of the sheet's keys, and that is why `optionsFor` picks
   * one shape or the other instead of spreading a width override on top of the
   * sheet. The four are inert on a `card` — `updateFormSheetPresentationStyle`
   * returns on its first line — and «inert» is exactly what somebody reads later
   * as a decision.
   */
  it.each(routeFiles())('%s carries no dead sheet keys when it is a push', (file) => {
    const { stack, name } = stackEntryOf(file);
    for (const widthClass of ['compact', 'regular'] as const) {
      const options = optionsFor(stack, name, widthClass);
      if (options.presentation === 'card') {
        expect(Object.keys(options)).toEqual(['headerShown', 'presentation']);
      }
    }
  });

  /**
   * THE iPad GETS THE PUSH, INSIDE THE PANE; THE PHONE KEEPS ITS SHEET (2026-09-16, evening).
   *
   * Three verdicts in a week, all in `stack.ts`: wave 80a's push (a `formSheet` on
   * the iPad is a 585 × 645 pt card), the morning's `pageSheet` with our own pill
   * («se pierden los detalles de la navegación»), and — on build 23, on the real
   * iPad in landscape — «queda horrible»: a ~1370 pt white card with a 720 pt
   * column floating in it. The owner chose the push («vamos con la A»). So a
   * regular window presents NO sheet: every stacked screen is the stock push with
   * the `← Atrás` header, and the width decides before the route does.
   */
  it('gives the phone the formSheet and a regular window the push', () => {
    expect(optionsFor('studio', 'papeles', 'compact').presentation).toBe('formSheet');
    expect(optionsFor('studio', 'papeles', 'regular').presentation).toBe('card');
    expect(isSheetHere('studio', 'papeles', 'compact')).toBe(true);
    expect(isSheetHere('studio', 'papeles', 'regular')).toBe(false);
  });

  /**
   * On a regular window every screen — root or stacked — is a push and carries
   * NONE of the sheet machinery: the grabber, the detent, the expand flag, the
   * corner radius would be inert on a card, and an inert option is later read as
   * a decision. Walked over the real route tree rather than asserted about one.
   */
  it.each(routeFiles())('%s is a push on a regular window', (file) => {
    const { stack, name } = stackEntryOf(file);
    const options = optionsFor(stack, name, 'regular');
    expect(isSheetHere(stack, name, 'regular')).toBe(false);
    expect(options.presentation).toBe('card');
    for (const key of [
      'sheetGrabberVisible',
      'sheetAllowedDetents',
      'sheetExpandsWhenScrolledToEdge',
      'sheetCornerRadius',
    ]) {
      expect(options).not.toHaveProperty(key);
    }
  });

  /** A stack root is a push whatever the window is; the width only moves the rest. */
  it('keeps a stack root a push on both windows', () => {
    for (const stack of STACKS) {
      expect(isSheetHere(stack, INITIAL_ROUTE, 'compact')).toBe(false);
      expect(isSheetHere(stack, INITIAL_ROUTE, 'regular')).toBe(false);
    }
    expect(isSheetHere('studio', 'papeles', 'compact')).toBe(true);
  });
});

describe('the initial route', () => {
  it('is the hub of every stack', () => {
    expect(INITIAL_ROUTE).toBe('index');
  });
});

describe('the three layouts', () => {
  /**
   * The stripper has to bite in BOTH directions, or the guard above is one that
   * cannot go red: a lexer that removed everything would pass every assertion,
   * and one that removed nothing would accuse the prose it exists to spare.
   */
  it('strips the prose and keeps the code, which is what makes the guard real', () => {
    const withProse = '// there are no <Stack.Screen> children\nconst a = 1;\n';
    expect(codeOf(withProse)).not.toContain('<Stack.Screen');
    expect(codeOf(withProse)).toContain('const a = 1;');
    // A string is code, so an option really written in one is still caught.
    expect(codeOf('const s = "<Stack.Screen";')).toContain('<Stack.Screen');
    // A block comment is a block comment wherever it starts.
    expect(codeOf('/* <Stack.Screen> */ const b = 2;')).not.toContain('<Stack.Screen');
    expect(codeOf('/* <Stack.Screen> */ const b = 2;')).toContain('const b = 2;');
  });
  /**
   * The point of `src/nav/stack.ts` is that the decision is made once. A
   * `_layout.tsx` that wrote its own options again would put that back to three
   * places with nothing failing, so the three are read as text and checked for
   * the import — and for the NAVIGATOR too: a sheet is a UIKit presentation, so
   * a layout left on `expo-router/js-stack` (which is where wave 75d put all
   * three) would render every screen as a flat card with no grabber and without
   * a single type error.
   */
  it.each([
    ['_layout.tsx', 'root'],
    ['(app)/flights/_layout.tsx', 'flights'],
    ['(app)/studio/_layout.tsx', 'studio'],
  ])('%s takes its options — and its navigator — from one place', (layout, stack) => {
    const source = codeOf(readFileSync(join(ROUTES, layout), 'utf8'));
    // The stripper kept the code: a lexer that ate the file would pass everything.
    expect(source).toContain('export default function');
    expect(source).toContain("from '@/nav/stack'");
    expect(source).toContain("import { Stack } from 'expo-router'");
    expect(source).not.toContain("from 'expo-router/js-stack'");
    expect(source).toContain(`screenOptions={screenOptions('${stack}', widthClass)}`);
    // Told and not guessed. The setting costs one line and it is the only place
    // in the tree that says out loud which screen a stack opens on — as the
    // file-level `anchor` since expo-router 58, which dropped the prop.
    expect(source).toContain('export const unstable_settings = { anchor: INITIAL_ROUTE }');
    expect(source).not.toContain('initialRouteName=');
    // NO `<Stack.Screen>` children at all: options are asked per ROUTE now, and
    // a declared child is also what reordered the studio stack in build 11.
    expect(source).not.toContain('<Stack.Screen');
    // An inline `screenOptions={{ … }}` is the shape that would fork the
    // decision; naming an option in PROSE, as these files do, does not.
    expect(source).not.toContain('screenOptions={{');
    expect(source).not.toContain('SHEET_SCREEN_OPTIONS');
    expect(source).not.toContain('PUSH_SCREEN_OPTIONS');
  });
});
