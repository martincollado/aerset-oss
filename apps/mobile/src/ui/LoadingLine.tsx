// SPDX-License-Identifier: AGPL-3.0-or-later
import { ActivityIndicator, Text, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * «Leyendo…», in the flow of a screen. The block-level counterpart of
 * `Loading`, which takes the whole display.
 *
 * ## Why the kit needed both
 *
 * `Loading` hard-codes `flex: 1` and its own `SafeAreaView` with both edges, so
 * it can only ever be a screen: dropped inside a section it asks the device for
 * insets it has no room for and pushes everything else off. And a screen that
 * has ALREADY answered — the logbook with its rows on screen, the shoot with its
 * header — must not blank itself to say that one more section is still arriving.
 * That is the case this exists for, and before it every screen wrote the same
 * row of a spinner and a `TYPE.meta` by hand, with the gap bouncing between 8
 * and 12 and half of them saying «cargando…» where the rest said what.
 *
 * It carries the label for the same reason `Loading` does: a bare spinner says
 * that something is happening and not WHAT, and on this app the waits mean very
 * different things — reading the logbook, asking ENAIRE, checking a credential.
 *
 * `accessibilityRole="progressbar"` is what makes the wait exist for whoever
 * sees neither the spinner nor the grey; the group is `accessible` so the role
 * and the label are announced as one thing rather than as a stray sentence.
 */
export function LoadingLine({
  label,
  /** Centred inside its block. The default reads as part of the column. */
  centered = false,
}: {
  label: string;
  centered?: boolean;
}) {
  const { colors, space, type } = useTheme();
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: centered ? 'center' : 'flex-start',
        gap: space.sm,
        paddingVertical: space.md,
      }}
    >
      <ActivityIndicator size="small" color={colors.mutedForeground} />
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{label}</Text>
    </View>
  );
}
