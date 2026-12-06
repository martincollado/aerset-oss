// SPDX-License-Identifier: AGPL-3.0-or-later
import { Check } from 'lucide-react-native';
import { Pressable, View, type ViewStyle } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import { Icon } from './Icon';

/**
 * The tick. Extracted, not redesigned — `app/(app)/field.tsx` and
 * `app/(app)/studio/rodajes/[id].tsx` had drawn the same twelve lines twice, to
 * the pixel, and this file is those twelve lines with a name.
 *
 * ## What it looks like, and why none of it is a new decision
 *
 * A 24 pt square, `radius.sm`, a 1 pt border. Unticked it is `--border` on
 * nothing; ticked it fills with `--ok` and the glyph is drawn in the GROUND
 * colour on top. `--ok` and not `--primary` because a ticked line of a
 * pre-flight checklist is operational state — «this is done» — which is exactly
 * what `DESIGN.md` reserves that token for, and it is the one the two screens
 * already used.
 *
 * ## It is 24 pt and the target is 44, and those are two different things
 *
 * Both screens put this box inside a `Card` that is itself the target: the whole
 * row is pressable, 44 pt tall, and the box is a state indicator that happens to
 * live in it. That shape is kept and is the DEFAULT here — no `onPress`, no
 * `Pressable`, nothing that steals the row's tap.
 *
 * `onPress` exists for the other shape, the one a form has: a box beside a
 * sentence with nothing else to press. Then it becomes a `Pressable` with
 * `hitSlop` — the thumb gets its 44 pt and the drawing keeps its 24, which is
 * the same trick `StudioButton`'s `quiet` variant uses and the reason the box
 * does not grow into a grey slab in the middle of a form.
 *
 * ## The role is `checkbox`, so the state is SPOKEN
 *
 * The two screens that inlined this could not say it: `Card` publishes
 * `accessibilityRole="button"` and took no state, so both had to fold the state
 * into the label by hand («colocar las hélices · hecho»). With `onPress` here
 * the platform's own role carries it, and `Card` learned `accessibilityState` in
 * the same pass — so the row shape can now say it too.
 */
export function Checkbox({
  checked,
  onPress,
  accessibilityLabel,
  disabled = false,
}: {
  checked: boolean;
  /** Present only when the box itself is the target. See the header. */
  onPress?: () => void;
  /** The sentence the box is ticking. Required as soon as it is pressable. */
  accessibilityLabel?: string;
  disabled?: boolean;
}) {
  const { colors, radius, border, touch } = useTheme();

  const box = {
    width: 24,
    height: 24,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: border.regular,
    borderColor: checked ? colors.ok : colors.border,
    backgroundColor: checked ? colors.ok : 'transparent',
    borderRadius: radius.sm,
  } satisfies ViewStyle;

  const drawing = (
    <View style={box}>
      {checked ? <Icon icon={Check} size={16} tone="inverse" strokeWidth={3} /> : null}
    </View>
  );

  if (!onPress) return drawing;

  // (44 − 24) / 2. Written as arithmetic rather than as `10` so it follows the
  // floor if the floor ever moves.
  const slop = Math.max(0, Math.round((touch - 24) / 2));

  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityState={{ checked, disabled }}
      {...(accessibilityLabel ? { accessibilityLabel } : {})}
      disabled={disabled}
      onPress={onPress}
      hitSlop={{ top: slop, bottom: slop, left: slop, right: slop }}
      style={{ opacity: disabled ? 0.5 : 1 }}
    >
      {drawing}
    </Pressable>
  );
}
