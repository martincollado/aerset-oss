// SPDX-License-Identifier: AGPL-3.0-or-later
import { View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { Kicker } from './Kicker';
import { type ActionGlyph, StudioButton } from './StudioButton';

/**
 * The kicker of a section inside a screen, with its shortcut underneath.
 * Mirrors `apps/web/src/components/SectionHeader.astro`.
 *
 * On the web this row is a `flex justify-between` that wraps, because at 375 px
 * the kicker and the shortcut used to touch. On a phone the two never fit on one
 * line comfortably, so the shortcut goes UNDERNEATH: the same decision the web's
 * `flex-wrap` reaches at this width, made once instead of per render.
 *
 * ## Wave 69m moved it from `quiet` to `outline`, and that is the whole point
 *
 * «Ver todos» was the fourth level — text in `muted-foreground`, the same paint
 * as the prose above it. It is a SHORTCUT, i.e. an action that goes to another
 * screen, and `DESIGN.md` «Jerarquía de acciones» rule (b) says every one of
 * those is a framed secondary. It is `outline` and not `row` because a section
 * heading is not a row of a list; `row` is deliberately quieter and is what
 * belongs inside one.
 *
 * The glyph is MARKUP and not part of the label — it used to travel inside the
 * string, so a screen reader spelled it and no caller could drop it. `go` is the
 * default because a section shortcut goes to another screen of this app; a
 * section whose shortcut LEAVES passes `glyph="out"` and gets «↗».
 */
export function SectionHeader({
  n,
  label,
  actionLabel,
  onAction,
  actionGlyph = 'go',
}: {
  n?: string;
  label: string;
  /** The shortcut's text, in lower case. Without `onAction` nothing is painted. */
  actionLabel?: string;
  onAction?: () => void;
  /** Where the shortcut goes. `go` unless the section's shortcut leaves the app. */
  actionGlyph?: ActionGlyph;
}) {
  const { space } = useTheme();
  return (
    <View style={{ marginBottom: space.md, gap: space.xs }}>
      <Kicker n={n} label={label} />
      {actionLabel && onAction ? (
        <StudioButton
          label={actionLabel}
          glyph={actionGlyph}
          variant="outline"
          onPress={onAction}
          style={{ alignSelf: 'flex-start' }}
        />
      ) : null}
    </View>
  );
}
