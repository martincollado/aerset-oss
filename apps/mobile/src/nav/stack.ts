// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Stack } from 'expo-router';
import type { ComponentProps } from 'react';
import type { WidthClass } from '@/ui/layout';

/**
 * THE THREE STACKS' OPTIONS, IN ONE PLACE.
 *
 * The app has exactly three `Stack` navigators — `app/_layout.tsx`,
 * `app/(app)/flights/_layout.tsx` and `app/(app)/studio/_layout.tsx` — and this
 * module is what all three say, so that a decision about the stack is made ONCE
 * and can be READ.
 *
 * Nothing here imports a navigator or a screen at RUN time: the options are
 * plain objects, the registry is data and the three functions are arithmetic
 * over it. (The one import that names `expo-router` is `import type`, which the
 * compiler erases.) That is what lets `stack.test.ts` check them against the
 * real route tree in a bare Node environment instead of against a screenshot.
 *
 * ## Wave 80a: every stacked screen is a SHEET, and back is a drag DOWN
 *
 * The owner's verdict of **2026-09-12**, with screenshots of Trade Republic in
 * his hand: «me gusta la navegación actual pero la ajustaría más al ancho y
 * pondría en las pantallas, como hace TR, ese indicador que te dice que hacia
 * abajo vuelves atrás porque ves arriba esa marca». That is one sentence with
 * three demands in it and they only have one answer between them:
 *
 * 1. **«más al ancho»** — the twelve-point lateral gutter of wave 75d goes. A
 *    stacked screen is the full width of the window again.
 * 2. **«esa marca»** — the grabber, the small pill iOS draws at the top of a
 *    sheet. It is the affordance wave 73 and wave 75d were both trying to
 *    invent: it is drawn BY THE SYSTEM, everybody already knows it, and it
 *    names its own gesture.
 * 3. **«hacia abajo vuelves atrás»** — the gesture is no longer a horizontal
 *    swipe. It is the sheet's own downward drag.
 *
 * So the peek is retired (`src/nav/peek.ts` is deleted with it), the JavaScript
 * card stack goes with it, and the three layouts are back on the NATIVE stack —
 * which is the only one of the two that can present a UIKit sheet at all.
 *
 * ## Why `formSheet` and not `pageSheet`, which is what the sheet is CALLED
 *
 * Measured in the vendored source rather than taken from the prop's name.
 * `react-native-screens` 4.26.2 configures the sheet in `ios/RNSScreen.mm`,
 * `updateFormSheetPresentationStyle`, and its first four lines are the whole
 * answer (verbatim):
 *
 * > if (_stackPresentation != RNSScreenStackPresentationFormSheet) {
 * >   return;
 * > }
 *
 * Everything this wave needs — the grabber, the single full-height detent, the
 * corner radius — is written by that method, so `presentation: 'pageSheet'`
 * takes the UIKit defaults and NO grabber, and the grabber is the demand. On a
 * COMPACT window UIKit renders `UIModalPresentationFormSheet` at the full width
 * of the window, which is «más al ancho» satisfied by the platform and not by a
 * style of ours — measured on the iPhone 17 Pro Max: the sheet runs 0 → 439,67
 * pt on a 440 pt screen. On a REGULAR window it does NOT — and that is why a
 * regular window gets no sheet at all; see «What a regular window gets» below.
 *
 * ## What the sheet gives back, which the horizontal swipe never could
 *
 * The gesture is VERTICAL now, and that ends the conflict wave 73 opened and
 * wave 75d could not close. The seven screens that had given up the comfortable
 * back swipe had given it up to a HORIZONTAL drag — a map being panned, a strip
 * of photographs being scrolled — and a drag DOWN does not compete with either.
 * What could have competed is a map panned VERTICALLY, and **it does not**:
 * measured twice on the iPhone 17 Pro Max on 2026-09-12, a finger dragged down
 * over the `MapPicker` of «Subir un spot» PANS THE MAP and the sheet stays put.
 * MapLibre's own recogniser claims the touch before UIKit's sheet pan ever sees
 * it; the same drag started on the prose above the map dismisses the sheet. So
 * the seven exceptions of wave 75b are gone and `PUSH_SCREENS` is the roots.
 *
 * ## AND A PUSH CANNOT LIVE UNDER A SHEET, which is why that list CANNOT grow
 *
 * The second measurement of the wave, and it is the one that turns a preference
 * into a law. With `spots/nuevo` registered as `presentation: 'card'` on top of
 * the `formSheet` of `spots/index`, the screen **never appears**: the router
 * navigates, the URL changes, nothing renders and nothing is logged. Reproduced
 * three times — by tapping «Subir un spot» and by deep link — and the same
 * screen appeared instantly the moment it was registered as a sheet. So a push
 * is only available where there is no sheet underneath, i.e. at the BOTTOM of a
 * stack, and a mixed registry is not a design this navigator will serve.
 */

/**
 * The navigator's own options type, taken FROM the navigator.
 *
 * Not retyped and not `Record<string, unknown>`, and the difference is not
 * pedantry: with the loose type a misspelt `sheetGrabberVisble` compiles, ships,
 * and is a sheet with no pill — which is the one thing the owner asked for by
 * name. Derived through `ComponentProps` rather than reached for in
 * `expo-router/build/…` so that it is the PUBLIC surface of the package that
 * this module is pinned to.
 */
type Returned<T> = T extends (...args: never[]) => infer R ? R : never;
export type ScreenOptions = Returned<NonNullable<ComponentProps<typeof Stack>['screenOptions']>>;

/**
 * The one detent: the whole height the sheet is allowed.
 *
 * `1.0` is «the full height of the stack minus the top inset», which is what
 * leaves the screen underneath visible as a strip above the sheet's rounded
 * corners — the «ves arriba esa marca» half of the owner's sentence, where the
 * mark is the previous screen and not only the pill.
 *
 * ONE value and not two. A second, half-height detent would make the sheet's
 * resting place a thing the user can get wrong: this is not a picker over a
 * map, it is the app's ordinary push, and it has exactly one shape.
 *
 * It is also the navigator's own default (`NativeStackView.native.js`:
 * `sheetAllowedDetents = [1.0]`), and it is written anyway — the default of a
 * vendored file is not a decision until somebody writes it down.
 */
export const SHEET_DETENTS: number[] = [1];

/**
 * The sheet's own corner radius: the system's, deliberately unset.
 *
 * The app's ramp tops out at `RADIUS.xl` (14) and the sheet is by a wide margin
 * the biggest surface it would ever round, but this corner is not ours to pick:
 * it is the corner every sheet on the phone has, the reader recognises it as a
 * sheet BECAUSE it matches, and iOS 26 moves it with the display's own radius.
 * `undefined` reaches the navigator's `sheetCornerRadius = -1.0` default, which
 * `setCornerRadiusForSheet:` reads as «system». Written down as a constant so
 * that «nobody set it» is legible as a decision.
 */
export const SHEET_CORNER_RADIUS: number | undefined = undefined;

/**
 * What every screen of every stack gets, sheet or push.
 *
 * `headerShown: false` is not new and is not cosmetic: the header and the top
 * safe area belong to `Screen`, and two things drawing the top of a screen is
 * how a title ends up under the status bar again.
 *
 * `gestureEnabled` is written NOWHERE, and that is still deliberate. On a sheet
 * `react-native-screens` maps it straight onto UIKit's `modalInPresentation`
 * (`ios/RNSScreen.mm`, `setGestureEnabled:`), so writing `false` anywhere would
 * take the drag-down dismissal away — which is now the only gesture the app
 * has.
 */
export const STACK_SCREEN_OPTIONS: ScreenOptions = {
  headerShown: false,
};

/**
 * THE SHEET, and it is five options that only work together.
 *
 * - **`presentation: 'formSheet'`** — the only one of the eight presentations
 *   `react-native-screens` configures a sheet for (see the module header).
 * - **`sheetAllowedDetents`** — one detent, the full height.
 * - **`sheetGrabberVisible`** — the pill. This is the option the owner asked
 *   for by name; everything around it exists so that it can be drawn.
 * - **`sheetExpandsWhenScrolledToEdge: false`** — with a single detent there is
 *   nothing larger to expand TO, so this only decides who owns a drag that
 *   starts inside a scroll view sitting at its top: the navigator's default
 *   `true` leaves it to the scroll view, `false` leaves it to the sheet, which
 *   is the dismissal, which is the way back. What was MEASURED is the value that
 *   ships: a drag down started on the body of a flight and on the prose of
 *   «Subir un spot» dismisses the sheet. The navigator's default was not driven,
 *   so «it would rubber-band and go nowhere» is read from the documentation and
 *   is not a measurement of this app.
 * - **`sheetCornerRadius`** — the system's, and the constant above says why.
 */
export const SHEET_SCREEN_OPTIONS: ScreenOptions = {
  presentation: 'formSheet',
  sheetAllowedDetents: SHEET_DETENTS,
  sheetGrabberVisible: true,
  sheetExpandsWhenScrolledToEdge: false,
  sheetCornerRadius: SHEET_CORNER_RADIUS,
};

/**
 * What a screen that is NOT a sheet gets: the stock iOS push, flush with the
 * edges, with the screen underneath removed by UIKit as it always was.
 *
 * One kind of screen takes it, on every window: **the ROOT of a stack, and the
 * app arriving** — `index`, the tab group, `/link`. There is nothing behind
 * them, so there is nothing to be a sheet ON TOP of, and a sheet with no parent
 * is a card that cannot be dismissed. **And every stacked screen on a REGULAR
 * window** — the iPad, a phone on its side — takes it too, since the evening of
 * 2026-09-16; «What a regular window gets» below carries the two verdicts.
 *
 * `animation` is not written: the native stack's iOS default IS the push. The
 * horizontal back swipe comes back with it, from the left edge, because that is
 * what a `UINavigationController` does and nothing here turns it off.
 */
export const PUSH_SCREEN_OPTIONS: ScreenOptions = {
  presentation: 'card',
};

/** The three `Stack` navigators, by the folder whose `_layout.tsx` declares them. */
export type StackId = 'root' | 'flights' | 'studio';

/** One screen that is pushed instead of presented as a sheet, and why. */
export type PushScreen = {
  /** The route name, exactly as expo-router derives it from the file path. */
  name: string;
  /** Why. Read by a person; the test only checks that there is one. */
  why: string;
};

/**
 * THE SCREENS THAT ARE NOT SHEETS, and the rule is the other way round: a screen
 * is a SHEET unless it is named here.
 *
 * That direction is the same one wave 73 chose for the gesture and for the same
 * reason: it is the shorter list and it fails on the noisy side. A screen added
 * tomorrow is a sheet, which is what the app is.
 *
 * **IT HAS EXACTLY FIVE ENTRIES AND IT CANNOT GROW, and that is measured and
 * not a policy.** Wave 75b kept a list of seven screens that gave up the
 * comfortable back swipe because a map or a photo carousel fought it, and this
 * wave went looking for the same list. It is empty, for two independent
 * reasons, each of which would be enough on its own:
 *
 * 1. **The map WINS the drag.** Measured on the iPhone 17 Pro Max on
 *    2026-09-12, twice, on `spots/nuevo`: a downward drag that starts on the
 *    `MapPicker` pans the map from Market Street to Chinatown and the sheet does
 *    not move. The same drag started on the paragraph above it dismisses the
 *    sheet. So a map screen loses nothing by being one.
 * 2. **A push under a sheet does not render at all.** See the module header. So
 *    even a screen that wanted to be a push could not be one: everything above a
 *    stack root has a sheet underneath it.
 *
 * What is left is what was always a push for a reason that has nothing to do
 * with gestures: the bottom of each stack, and the app arriving.
 */
export const PUSH_SCREENS: Readonly<Record<StackId, readonly PushScreen[]>> = {
  root: [
    {
      name: 'index',
      why:
        'The fork («Desbloquear»), which is the bottom of the root stack. Nothing is ' +
        'behind it, and a sheet with nothing behind it is a card whose dismissal has ' +
        'nowhere to land.',
    },
    {
      name: '(app)',
      why:
        'The whole tab group is ONE screen of the root stack, and it is the app ' +
        'ARRIVING rather than a screen pushed onto a screen. As a sheet the entire ' +
        'product would sit below a permanent strip of the fork and every tab could be ' +
        'dragged off to «Desbloquear» — and «Volar aquí», which is MapLibre at full ' +
        'screen, would be inside it.',
    },
    {
      name: 'link',
      why: 'The same arrival: the link screen REPLACES the fork, it is not pushed onto it.',
    },
  ],
  flights: [
    {
      name: 'index',
      why: 'The logbook itself, which is the root of this stack and the tab you are already on.',
    },
  ],
  studio: [
    {
      name: 'index',
      why: 'The studio hub, which is the root of this stack and the tab you are already on.',
    },
  ],
};

/**
 * The screen every stack OPENS ON.
 *
 * Written and not guessed: wave 75d's registry declared its exception screens
 * first and expo-router's `getSortedChildren` keeps declared `<Stack.Screen>`s
 * ahead of the sorted rest, so the studio stack opened on `spots/index`
 * («Comunidad») and the owner lost the hub on both the iPhone and the iPad
 * (2026-09-11, build 11). The layouts declare no children at all now, so the
 * trap is gone — and the prop stays anyway, because it costs one line and it is
 * the only place in the tree that says out loud which screen a stack opens on.
 */
export const INITIAL_ROUTE = 'index';

/** The names only, for whoever wants to read the exception list of one stack. */
export function pushScreens(stack: StackId): readonly string[] {
  return PUSH_SCREENS[stack].map((screen) => screen.name);
}

/**
 * Which `Stack` governs a route file, and under what name — the arithmetic the
 * test checks the registry with, and the reason it is here rather than in the
 * test: it is the app's own route table, and a rule that lives beside the list
 * it indexes cannot quietly stop agreeing with it.
 *
 * `file` is the path under `app/`, with the extension, exactly as the tree
 * spells it (`(app)/studio/spots/[slug].tsx`). The three cases:
 *
 * 1. **inside `flights/` or `studio/`** — that stack owns it, and the name is
 *    the rest of the path.
 * 2. **anywhere else under `(app)/`** — a TAB, which has no stack options at
 *    all; what governs it is the root stack's `(app)` screen.
 * 3. **the rest** — the root stack's own files (`index`, `link`, `notices`,
 *    `dev/tokens`).
 */
export function stackEntryOf(file: string): { stack: StackId; name: string } {
  const path = file.replace(/\.tsx?$/, '');
  const inGroup = path.startsWith('(app)/') ? path.slice('(app)/'.length) : null;
  if (inGroup === null) return { stack: 'root', name: path };
  if (inGroup.startsWith('flights/')) {
    return { stack: 'flights', name: inGroup.slice('flights/'.length) };
  }
  if (inGroup.startsWith('studio/')) {
    return { stack: 'studio', name: inGroup.slice('studio/'.length) };
  }
  return { stack: 'root', name: '(app)' };
}

/** Whether a route file is pushed rather than presented as a sheet. */
export function isPush(file: string): boolean {
  const { stack, name } = stackEntryOf(file);
  return pushScreens(stack).includes(name);
}

/** Whether a route file comes up as a sheet. The default, and the app's shape. */
export function isSheet(file: string): boolean {
  return !isPush(file);
}

/**
 * THE `screenOptions` OF ONE STACK, as a FUNCTION of the route.
 *
 * A function and not an object, and that is what lets the three layouts declare
 * no `<Stack.Screen>` children at all: the navigator asks this for every route
 * it mounts, including the ones expo-router derives from the file tree and
 * nobody ever wrote down. Wave 75d's layouts each ran a loop over a merged
 * registry precisely because options had to be attached to a NAME; with the
 * question asked per route, the name is the argument — and with no children
 * declared, the `initialRouteName` trap of build 11 cannot come back either.
 *
 * `widthClass` is what decides sheet or push on a stacked screen — see
 * `isSheetHere`.
 */
export function screenOptions(
  stack: StackId,
  widthClass: WidthClass,
): (props: { route: { name: string } }) => ScreenOptions {
  return ({ route }) => optionsFor(stack, route.name, widthClass);
}

/**
 * What the navigator ends up with for ONE route of one stack, merges and all.
 *
 * Exported because it is what `stack.test.ts` walks the route tree with: the
 * test asks this the same question the navigator asks, rather than re-deriving
 * the merge and then checking its own arithmetic.
 */
export function optionsFor(stack: StackId, name: string, widthClass: WidthClass): ScreenOptions {
  const sheet = isSheetHere(stack, name, widthClass);
  return { ...STACK_SCREEN_OPTIONS, ...(sheet ? SHEET_SCREEN_OPTIONS : PUSH_SCREEN_OPTIONS) };
}

/**
 * Whether THIS route, on THIS window, comes up as a sheet.
 *
 * Two questions, and the window answers first: a REGULAR window never presents a
 * sheet (see «What a regular window gets» below), and on a compact one a stack
 * root is a push and every other screen is a sheet. `optionsFor` then adds the
 * `formSheet` machinery only where the answer is «sheet», so a push never
 * carries sheet keys as dead weight.
 */
export function isSheetHere(stack: StackId, name: string, widthClass: WidthClass): boolean {
  return widthClass === 'compact' && !pushScreens(stack).includes(name);
}

/**
 * WHAT A REGULAR WINDOW GETS: the stock push, inside the pane, and NO sheet.
 *
 * Three verdicts in a week, each measured, and the third is the one that ships.
 *
 * ## 1 · Wave 80a (2026-09-12): the push, because `formSheet` is a card here
 *
 * `UIModalPresentationFormSheet` on a regular window is not a taller version of
 * the phone's sheet: it is iPadOS's CENTRED CARD, and the custom detent of `1.0`
 * does not stretch it, because a sheet is only edge-attached in compact width.
 * Measured on the iPad Pro 13 (M5), 1032 × 1376 pt, on «Papeles»: a floating card
 * of about **585 × 645 pt** in the middle of the display, over the studio dimmed
 * to `rgb(204,204,204)` — a reading column designed for 720 pt served in 585 and
 * cut off mid-section. That measurement stands, and it is why `formSheet` on the
 * iPad is not an option.
 *
 * ## 2 · The morning of 2026-09-16: `pageSheet`, at the owner's request
 *
 * «En el iPhone la navegación va perfecta como me gusta pero en el iPad se
 * pierden los detalles de la navegación que pusimos; no es igual de UX.» So a
 * regular window got iPadOS's WIDE sheet (`presentation: 'pageSheet'`, the one
 * Mail presents) and, since `react-native-screens` draws the grabber only on a
 * `formSheet`, a pill of our own (`SheetGrabber`, drawn by `StudioHeader`).
 * Measured on the same iPad in portrait: a sheet 936 pt wide with 48 pt margins,
 * its top edge 42 pt below the display's, the 720 pt column inside with room.
 *
 * ## 3 · The evening of 2026-09-16, build 23 on the real iPad: «queda horrible»
 *
 * In LANDSCAPE the same sheet is ~1370 pt wide: the 720 pt reading column floats
 * in a white card that covers the whole window, the rail dimmed behind it, and
 * what on the phone reads as «a sheet on top of where I was» reads on the iPad
 * as a modal that swallowed the app. The owner chose, from three options laid
 * out (push in the pane / `formSheet` card / a narrower sheet, which iPadOS does
 * not have): **«vamos con la A»** — the push, inside the pane, with the `← Atrás`
 * header that `StudioHeader` already draws on any screen that has a way back.
 * It is what Settings and Notes do on iPadOS, and the rail answers «where am I».
 *
 * So there is no regular-window sheet, no `pageSheet`, no `SheetGrabber`:
 * `isSheetHere` says «compact» first, and everything else follows from that one
 * word. A phone in LANDSCAPE is regular too (`REGULAR_MIN_WIDTH` is 768 and an
 * iPhone 17 Pro Max on its side is 956 pt), so turning the phone swaps the sheet
 * for the push mid-session — the same rule `Screen`, `NavRail` and `SplitPane`
 * already follow: the class is a property of the WIDTH and never of the device.
 * `stack.test.ts` walks the route tree on both widths and fixes all of it.
 */
