// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { type ActionGlyph, StudioButton, type StudioButtonVariant } from './StudioButton';

/**
 * «Aquí no hay nada, y esto es lo que puedes hacer». Mirrors
 * `apps/web/src/components/EmptyState.astro`.
 *
 * Two decisions travel from the web unchanged, and both are visible:
 *
 * - **Dashed border.** A solid box says «there is a thing here»; the gap of what
 *   does not exist yet has to say the opposite.
 * - **The action is a BUTTON, not a word inside the sentence.** «Sin rodajes
 *   programados. Planificar uno» had the link in `text-foreground` and with no
 *   underline, so it read as the end of the sentence.
 *
 * The tone rule is `DESIGN.md`'s: honesty. An empty state says what is missing
 * and why, never «¡empieza tu aventura!».
 *
 * What differs on a phone: the web's `action` is a URL into a panel of the same
 * screen (`?nueva=1#nueva`, so it works with no JavaScript). There are no URLs
 * to fall back to here, so it is a callback — and a screen with no way out
 * simply passes none, which is legitimate and is what the logbook does.
 *
 * ## The action is `outline`, and that IS the web's
 *
 * This shipped drawing a `default` button — the filled, primary one, the level
 * of the hierarchy reserved for «the ONE action the view exists for». Inside a
 * dashed box that says a thing does not exist yet, that is the loudest control
 * on the screen offering to leave it: `apps/web/src/components/EmptyState.astro`
 * draws `.btn-line`, i.e. `outline`, the supporting level. So does every empty
 * state of the studio. `variant` is a prop for the rare screen whose empty state
 * really is its whole purpose (a first-run wizard), and it defaults to the web's.
 */
export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
  actionVariant = 'outline',
  actionGlyph,
}: {
  /** The sentence, in plain Spanish. No caps: this is not a label. */
  title: string;
  /** The why, or the next step. */
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
  /** The web draws `.btn-line` here. Only move it for a screen that IS its gap. */
  actionVariant?: StudioButtonVariant;
  /** Where the way out goes, when it goes anywhere. See `Notice`'s. */
  actionGlyph?: ActionGlyph;
}) {
  const { colors, radius, space, type, border } = useTheme();
  return (
    <View
      style={{
        borderWidth: border.regular,
        borderStyle: 'dashed',
        borderColor: colors.border,
        borderRadius: radius.lg,
        paddingHorizontal: space.lg,
        paddingVertical: space.xl,
        alignItems: 'center',
        gap: space.sm,
      }}
    >
      <Text style={[type.heading, { color: colors.foreground, textAlign: 'center' }]}>{title}</Text>
      {description ? (
        <Text style={[type.caption, { color: colors.mutedForeground, textAlign: 'center' }]}>
          {description}
        </Text>
      ) : null}
      {actionLabel && onAction ? (
        <StudioButton
          label={actionLabel}
          {...(actionGlyph ? { glyph: actionGlyph } : {})}
          variant={actionVariant}
          onPress={onAction}
          style={{ marginTop: space.sm }}
        />
      ) : null}
    </View>
  );
}
