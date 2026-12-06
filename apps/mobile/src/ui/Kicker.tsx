// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * `// NN  Nombre` — mirrors `apps/web/src/components/Kicker.astro`.
 *
 * The most recognisable habit of the system, and the one thing that makes a
 * phone screen read as the same product as the studio.
 *
 * **The numeral is NOT dimmed**, exactly as on the web: it used to carry
 * `text-muted-foreground/70`, which measures 2,81:1 in light at this size, and
 * `--muted-foreground` IS the floor of the light theme — there is no dimmer
 * variant to create. What separates the numeral from the name is the double
 * slash and the gap.
 *
 * **The caps come from `textTransform`** (in `TYPE.meta`), never from the source
 * string: a screen reader spells «MIR» and pronounces «Mir», and a title written
 * in capitals cannot be pasted into a Ministry form.
 */
export function Kicker({ n, label }: { n?: string; label: string }) {
  const { colors, type } = useTheme();
  return (
    <Text style={[type.meta, { color: colors.mutedForeground }]}>
      {n ? `// ${n}  ` : ''}
      {label}
    </Text>
  );
}
