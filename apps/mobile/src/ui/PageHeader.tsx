// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { Text, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { Kicker } from './Kicker';

/**
 * The header of a screen: `// NN` kicker + title. Mirrors
 * `apps/web/src/components/PageHeader.astro`.
 *
 * **`n` is the screen's FIRST numeral and it is `01`** — the rule of issue #204,
 * settled on the web on 2026-08-13 after two conventions had been living side by
 * side. Sections follow with `02`, `03`, … in render order, which on a phone is
 * also reading order. A screen may carry no numeral at all, and then NO section
 * of that screen carries one: an index that starts halfway is not an index.
 *
 * **The title is written in plain Spanish and the caps are applied by
 * `textTransform`** — see `Kicker` and `DESIGN.md`. Never write a title in
 * capitals in the catalogue.
 *
 * ## What differs from the web
 *
 * The web's `<h1>` is `text-3xl` (30 pt) at this width. At 393 pt an uppercase
 * display line of 30 pt breaks «Enlazar con tu estudio» into three lines, so
 * `TYPE.display` is 28. And the action does not sit on the headline's baseline:
 * a phone has no room for a headline and a 44 pt target on the same row, so it
 * falls underneath — which is what the web itself does at 375 px via
 * `flex-wrap`.
 */
export function PageHeader({
  n,
  kicker,
  title,
  action,
}: {
  n?: string;
  /** What the screen answers, in lower case. */
  kicker: string;
  /** The title, in plain Spanish. Never in capitals. */
  title: string;
  action?: ReactNode;
}) {
  const { colors, space, type } = useTheme();
  return (
    <View style={{ marginBottom: space.xl }}>
      <Kicker n={n} label={kicker} />
      <Text style={[type.display, { color: colors.foreground, marginTop: space.md }]}>{title}</Text>
      {action ? <View style={{ marginTop: space.lg }}>{action}</View> : null}
    </View>
  );
}
