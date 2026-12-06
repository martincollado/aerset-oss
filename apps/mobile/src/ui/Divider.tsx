// SPDX-License-Identifier: AGPL-3.0-or-later
import { View } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * A hairline. One DEVICE pixel (`StyleSheet.hairlineWidth`), so it reads as the
 * filet the studio's `gap-px` grids draw and not as a rule.
 *
 * It exists as a component because `Row` already owns its own bottom line, and a
 * screen that needs a separator between two blocks was otherwise going to write
 * a `View` with three inline styles — which is how three slightly different
 * separators end up on the same screen.
 */
export function Divider({ spacing }: { spacing?: number }) {
  const { colors, space, border } = useTheme();
  return (
    <View
      style={{
        height: border.hairline,
        backgroundColor: colors.border,
        marginVertical: spacing ?? space.lg,
      }}
    />
  );
}
