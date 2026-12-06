// SPDX-License-Identifier: AGPL-3.0-or-later
import type { LucideIcon } from 'lucide-react-native';
import type { Palette } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';

/**
 * A lucide glyph wearing a token, and never a hexadecimal.
 *
 * ## Why the kit owns this and it is not «just call the icon»
 *
 * `lucide-react-native` takes `color` as a string, so every screen that drew a
 * glyph reached for `useTheme()` and passed `colors.something` — which is fine
 * until the ninth one passes `colors.foreground` where the row's ink is
 * `mutedForeground`, and nothing fails. Counted in the second pass of wave 68:
 * eleven call sites, five of them repeating the same four-line preamble to draw
 * a 16 pt tick. The tones below are the SAME five semantic roles as `Chip` and
 * `Notice`, so an icon cannot invent a sixth meaning.
 *
 * ## The stroke is a token too
 *
 * The web draws lucide at its default 2. Two places on this phone deliberately
 * differ and both are written down where they happen: the tab bar thickens the
 * ACTIVE glyph to 2.25 (ink and weight, never colour) and the tick inside a
 * checkbox is drawn at 3 because it is 16 pt of glyph inside a filled 24 pt box.
 * So `strokeWidth` is a prop with the web's default rather than a constant.
 *
 * ## It is not an accessibility element
 *
 * A glyph in this app is always beside the words it belongs to — a tick beside
 * the line it ticks, a cloud beside the sentence about the connection — so
 * announcing it would read the same fact twice. The SVG lucide renders is not
 * focusable on its own, and this component does not make it one; when a glyph is
 * the only thing in a target, the label goes on the target (see `Checkbox`).
 */
export type IconTone = 'default' | 'muted' | 'ok' | 'warn' | 'info' | 'bad' | 'inverse';

function inkFor(tone: IconTone, colors: Palette): string {
  switch (tone) {
    case 'default':
      return colors.foreground;
    case 'muted':
      return colors.mutedForeground;
    case 'ok':
      return colors.ok;
    case 'warn':
      return colors.warn;
    case 'info':
      return colors.info;
    case 'bad':
      return colors.destructive;
    /** On a filled surface: the ground colour, which is what a tick is drawn in. */
    case 'inverse':
      return colors.background;
  }
}

export function Icon({
  icon: Glyph,
  size = 16,
  tone = 'default',
  strokeWidth = 2,
}: {
  /** The lucide component itself, by NAME — the same name `apps/web` imports. */
  icon: LucideIcon;
  size?: number;
  tone?: IconTone;
  strokeWidth?: number;
}) {
  const { colors } = useTheme();
  return <Glyph size={size} color={inkFor(tone, colors)} strokeWidth={strokeWidth} />;
}
