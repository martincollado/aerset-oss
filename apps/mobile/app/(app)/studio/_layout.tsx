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
 * The studio's own stack, the same shape as `flights/`.
 *
 * It exists so the sections that DO have a screen — `sucesos`, `papeles` — come
 * up on top of the index instead of replacing the tab, and so this tab keeps its
 * place in the row while somebody is three screens deep inside it. No chrome
 * here: the header and the safe area belong to `Screen`.
 *
 * The options come from `src/nav/stack.ts`. This is the stack with the most
 * screens by a wide margin and since wave 80a every one of them is a sheet with
 * a grabber; the exceptions, with a reason each, are the registry there.
 *
 * The navigator is `expo-router`'s NATIVE `Stack` again — a sheet is a UIKit
 * presentation, and the JavaScript card stack wave 75d used has none.
 */
export default function StudioLayout() {
  const { widthClass } = useLayout();
  return <Stack screenOptions={screenOptions('studio', widthClass)} />;
}
