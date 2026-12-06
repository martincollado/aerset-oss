// SPDX-License-Identifier: AGPL-3.0-or-later
import { Stack } from 'expo-router';
import { INITIAL_ROUTE, screenOptions } from '@/nav/stack';
import { useLayout } from '@/ui/layout';

/**
 * The anchor of this stack — what expo-router 58 calls the route that is mounted
 * UNDER a deep link so «back» has somewhere to go. It used to be the
 * `initialRouteName` prop of `<Stack>`; that prop is gone in expo-router 58 and
 * the file-level setting is the one place it is read from.
 */
export const unstable_settings = { anchor: INITIAL_ROUTE };

/**
 * The logbook's own stack. The options are not written here: they are
 * `src/nav/stack.ts`, which is the ONE place the three stacks of this app say
 * what a pushed screen does — since wave 80a, that every screen on top of the
 * logbook comes up as an iOS sheet with a grabber and goes back by a drag down.
 *
 * The navigator is `expo-router`'s NATIVE `Stack` again (wave 75d had moved the
 * three of them to `expo-router/js-stack` for the lateral peek, which the owner
 * retired on 2026-09-12). A sheet is a UIKit presentation and the JavaScript
 * card stack has none.
 *
 * There are no `<Stack.Screen>` children: `screenOptions` is a function of the
 * route, so every screen expo-router derives from this folder is answered for,
 * including the ones nobody wrote down.
 */
export default function FlightsLayout() {
  const { widthClass } = useLayout();
  return <Stack screenOptions={screenOptions('flights', widthClass)} />;
}
