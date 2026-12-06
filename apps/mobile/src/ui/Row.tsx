// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { Text, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * A label and its value, over a hairline divider — the shape of a detail screen
 * and of the studio's `<table>`, which `global.css` styles at element level.
 *
 * The label is `.text-meta` (mono, uppercase, wide tracking) and the value is
 * mono by default, because that is what the brand reserves the monospace for:
 * «data, coordinates, frequencies, timestamps — anything an operator might
 * transcribe» (`DESIGN.md`). A value that is prose (a place name, a pilot) sets
 * `mono={false}`.
 *
 * ## Why `stacked` exists and why it is the default
 *
 * On the web this is a two-column table row. At 393 pt a mono value of any
 * length pushes the label off its own line, so the phone stacks: label above,
 * value below. `stacked={false}` puts them on one row for values that are short
 * by construction (a duration, a count) — and even then the value keeps
 * `flexShrink`, because a long one has to be allowed to wrap rather than to
 * overflow the card silently.
 */
export function Row({
  label,
  value,
  mono = true,
  stacked = true,
  divider = true,
  last = false,
  trailing,
}: {
  /** In lower case: the caps come from `TYPE.meta`. */
  label: string;
  /** `null` is «no consta» and paints an em dash in the muted ink. */
  value: string | null;
  mono?: boolean;
  stacked?: boolean;
  divider?: boolean;
  /** The bottom row of a card: no hairline under it. Same as `divider={false}`. */
  last?: boolean;
  trailing?: ReactNode;
}) {
  const { colors, space, type, border } = useTheme();
  const absent = value === null;
  const valueStyle = [
    mono ? type.mono : type.body,
    { color: absent ? colors.mutedForeground : colors.foreground, flexShrink: 1 },
  ];

  return (
    <View
      style={{
        paddingVertical: space.md,
        borderBottomWidth: divider && !last ? border.hairline : 0,
        borderBottomColor: colors.border,
        flexDirection: stacked ? 'column' : 'row',
        alignItems: stacked ? 'stretch' : 'center',
        justifyContent: stacked ? undefined : 'space-between',
        gap: stacked ? space.xs : space.md,
      }}
    >
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{label}</Text>
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: space.sm,
          flexShrink: 1,
          justifyContent: stacked ? 'flex-start' : 'flex-end',
        }}
      >
        <Text style={valueStyle}>{absent ? '—' : value}</Text>
        {trailing}
      </View>
    </View>
  );
}
