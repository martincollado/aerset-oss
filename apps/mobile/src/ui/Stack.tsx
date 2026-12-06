// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, type ReactNode, useContext } from 'react';
import { View, type ViewProps } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * A column that owns the space between its children.
 *
 * ## The problem it solves, and why it needed a context
 *
 * `Notice` carried its own `marginBottom`, which is how it shipped: every screen
 * drops notices one after another straight into the body, and without that
 * margin they touched. The cost is the one the review named — **two notices
 * cannot be GROUPED**, because a margin belongs to the child and no parent can
 * take it away. `gap` on a wrapper does not help: margins add to it.
 *
 * Three ways out were weighed:
 *
 * - **Strip the margin and give every caller a `gap` wrapper.** Correct, and it
 *   rewrites twenty screens that four other agents are editing right now — and
 *   every one of them collapses until it is rewritten.
 * - **A `flow={false}` prop on `Notice`.** Additive, and it puts the burden on
 *   whoever composes: the day somebody forgets it inside a group, the spacing is
 *   doubled and nothing says so.
 * - **A context, chosen.** `Stack` says «I own the spacing in here» and `Notice`
 *   reads that and drops its own margin. Outside a `Stack` — which is every
 *   screen today — the rendering is what it was, to the pixel, and inside one
 *   the gap is the only thing spacing anything.
 *
 * The default gap is `space.md`, which is exactly the margin `Notice` used to
 * carry, so wrapping a run of notices in a bare `<Stack>` changes nothing but
 * the trailing margin after the last one — which is strictly better, since that
 * one was always spacing against whatever came next rather than between things.
 *
 * ## What «inside» means, said out loud
 *
 * The context reaches every descendant, not only direct children: a `Notice`
 * nested two `View`s deep inside a `Stack` also drops its margin. That is the
 * intended reading — a `Stack` claims the spacing of what it contains — and it
 * is written here because the alternative (walking children and cloning them)
 * is the kind of magic that breaks the first time somebody maps over an array.
 */
const StackContext = createContext(false);

/** `true` when the caller is being laid out by a `Stack` that owns the gaps. */
export function useSpacedByParent(): boolean {
  return useContext(StackContext);
}

export function Stack({
  children,
  gap,
  style,
}: {
  children: ReactNode;
  /** Defaults to `space.md` — the margin `Notice` used to carry on its own. */
  gap?: number;
  style?: ViewProps['style'];
}) {
  const { space } = useTheme();
  return (
    <View style={[{ gap: gap ?? space.md }, style]}>
      <StackContext.Provider value={true}>{children}</StackContext.Provider>
    </View>
  );
}
