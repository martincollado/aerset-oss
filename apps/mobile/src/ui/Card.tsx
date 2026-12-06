// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import {
  type AccessibilityState,
  Pressable,
  type StyleProp,
  View,
  type ViewProps,
  type ViewStyle,
} from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * A card. `bg-card` + `border-border`, ALWAYS — `DESIGN.md`: «cards, panels:
 * always with a border; borderless cards float».
 *
 * On the web a card is a `div` with two classes and cards get grouped either as
 * `gap-px` cells inside one rounded border or as individually bordered cards
 * with `gap-4`. Only the second shape survives a phone: a hairline grid of one
 * column is a list with lines, and then the border is doing the work of a
 * `Divider`.
 *
 * `onPress` turns it into a target with the studio's press feedback
 * (`bg-accent`, which is shadcn's hover surface — NOT the old lime).
 *
 * ## `accessibilityState`, and the two screens that were paying for its absence
 *
 * A pressable card publishes `accessibilityRole="button"` and used to take no
 * state, so a row whose whole point is a tick — the field checklist and a
 * shoot's — announced «botón, colocar las hélices» identically before and after
 * being ticked. Both screens worked around it by folding the state into the
 * label by hand («… · hecho»), which is legible and is not what the platform
 * offers: `{ checked: true }` is spoken as the state it is, in the reader's own
 * words, and it is what a switch control reads. It is a passthrough and not a
 * `checked` prop because a card is a button, not a checkbox — what belongs on it
 * is whatever state its caller can actually assert.
 */
export function Card({
  children,
  onPress,
  style,
  accessibilityLabel,
  accessibilityState,
}: {
  children: ReactNode;
  onPress?: () => void;
  // `ViewProps['style']` and not `StyleProp<ViewStyle>`: since RN 0.88 (Expo SDK
  // 58) a `View` types its own `style` from the internal style type, while
  // `ViewStyle` is an INTERFACE that `expo/types` widens for the web (`position:
  // 'fixed' | 'sticky'`), so a `StyleProp<ViewStyle>` no longer fits a `View`.
  // Asking the component what it accepts cannot come apart from it again.
  style?: ViewProps['style'];
  accessibilityLabel?: string;
  /** Only meaningful with `onPress`: a `View` publishes no role to carry it. */
  accessibilityState?: AccessibilityState;
}) {
  const { colors, radius, space, border } = useTheme();
  const base = {
    borderWidth: border.regular,
    borderColor: colors.border,
    borderRadius: radius.lg,
    backgroundColor: colors.card,
    padding: space.lg,
  } satisfies ViewStyle;

  if (!onPress) return <View style={[base, style]}>{children}</View>;

  return (
    <Pressable
      accessibilityRole="button"
      {...(accessibilityLabel ? { accessibilityLabel } : {})}
      {...(accessibilityState ? { accessibilityState } : {})}
      onPress={onPress}
      // The cast is the one seam between the two style worlds of Expo SDK 58:
      // `expo/types` widens `PressableProps['style']` to the merged `ViewStyle`
      // (with the web's `backgroundImage: string`), which RN 0.88's own `View`
      // style — what `style` above is typed as — no longer converts to.
      style={({ pressed }) => [
        base,
        { backgroundColor: pressed ? colors.accent : colors.card },
        style as StyleProp<ViewStyle>,
      ]}
    >
      {children}
    </Pressable>
  );
}
