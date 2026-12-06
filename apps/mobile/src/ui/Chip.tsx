// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text, View } from 'react-native';
import type { Palette } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';

/**
 * A chip: `rounded-full`, hairline border, `.text-meta` inside. `DESIGN.md`
 * gives it the shape («chips `rounded-full`») and the studio uses it for state.
 *
 * **The tone is INK and a hairline, never a fill.** A filled chip in the
 * semantic colours reads as a badge on a dashboard; here `destructive` means
 * one concrete thing — this stops you flying — and a wall of coloured pills is
 * how that stops being read. Same argument the web's `Notice` writes down for
 * not painting itself red all over.
 *
 * `neutral` is the default and it is the one most chips should be: a state that
 * is merely a state (a section, a count) is not an operational verdict.
 *
 * ## Two sizes, and `sm` is the DEFAULT
 *
 * Every chip in the app is `.text-meta-xs` — 9 pt of uppercase mono — because
 * that is what the first one was written with and the twenty after it copied.
 * Nine points is small for a value somebody reads at arm's length in a field, so
 * `md` exists and is `.text-meta`, the same 11 pt register as a `Row`'s label.
 *
 * The default stays `sm` on purpose: the rule of this pass is that a change to
 * a kit piece keeps today's rendering unless the review asked otherwise, and
 * re-sizing every chip of twenty screens is a decision about the product's
 * density that belongs to whoever is looking at those screens — not to a props
 * addition. A screen that wants the bigger one asks for it.
 */
export type ChipSize = 'sm' | 'md';
export type ChipTone = 'neutral' | 'ok' | 'warn' | 'info' | 'bad';

function inkFor(tone: ChipTone, colors: Palette): string {
  switch (tone) {
    case 'ok':
      return colors.ok;
    case 'warn':
      return colors.warn;
    case 'info':
      return colors.info;
    case 'bad':
      return colors.destructive;
    case 'neutral':
      return colors.mutedForeground;
  }
}

export function Chip({
  label,
  tone = 'neutral',
  size = 'sm',
  accessibilityHint,
}: {
  label: string;
  tone?: ChipTone;
  size?: ChipSize;
  /**
   * What the state MEANS, when the label alone does not say it.
   *
   * A chip is read as one accessibility element, and its label is a word out of
   * a controlled vocabulary («ES-D-1234», «hecho», «rev»). A hint is where the
   * sentence goes — and it is a hint and not a longer label because a hint is
   * announced after a pause and only when the reader asks for it, which is the
   * difference between a chip that carries a fact and one that reads a
   * paragraph every time a list scrolls past it.
   */
  accessibilityHint?: string;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const ink = inkFor(tone, colors);
  return (
    <View
      // `accessible` is what groups the chip into ONE element, and it is what
      // makes the hint reachable at all: a hint on a node that is not an
      // accessibility element is never announced.
      accessible
      {...(accessibilityHint ? { accessibilityHint } : {})}
      style={{
        alignSelf: 'flex-start',
        borderWidth: border.hairline,
        borderColor: tone === 'neutral' ? colors.border : ink,
        borderRadius: radius.full,
        paddingHorizontal: space.sm,
        paddingVertical: 3,
      }}
    >
      <Text style={[size === 'md' ? type.meta : type.metaXs, { color: ink }]}>{label}</Text>
    </View>
  );
}
