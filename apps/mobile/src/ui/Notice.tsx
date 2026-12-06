// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text, View } from 'react-native';
import type { Palette } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';
import { useSpacedByParent } from './Stack';
import { type ActionGlyph, StudioButton } from './StudioButton';

/**
 * A notice: what claims attention without being the screen's work. Mirrors
 * `apps/web/src/components/Notice.astro`.
 *
 * ## The label goes in front and the colour behind
 *
 * The web's rule, kept verbatim: the notice is NOT painted in a solid tone. The
 * colour is carried by the kicker and by the hairline on the left; the headline
 * stays in `foreground` and the body in grey. A filled red box reads as an
 * application error, which is exactly what it is not — an insurance about to
 * lapse is not a bug in the program.
 *
 * The 2 pt rule on the left is carried only by `bad`. With three notices on
 * screen, if they all carry it it stops distinguishing anything.
 *
 * ## The tones are the five semantic roles, not three
 *
 * The web's component predates `--warn` and `--info` (issue #212) and paints its
 * `warn` in `destructive`. Here each tone uses its own token, which is what
 * `DESIGN.md` asks for: `destructive` is «this stops you flying», `warn` is «it
 * applies and does not stop you», `info` is «this is information», `ok` is
 * operational state and `neutral` is the plan-style notice — grey, no fill,
 * because there is nothing wrong, there is a closed door.
 *
 * ## What differs on a phone
 *
 * **`bad` announces itself.** `accessibilityRole="alert"` is the RN equivalent
 * of the `role="alert"` the web's `Alert` primitive brings — without it a screen
 * reader says nothing and the notice only exists for whoever looks. It is set on
 * `bad` alone on purpose: an alert role interrupts, and interrupting for
 * «information» teaches people to ignore it.
 *
 * ## Its way out is FRAMED since wave 69m
 *
 * A notice's action used to be `quiet` — text in the grey the notice's own body
 * is written in, i.e. a control indistinguishable from the sentence explaining
 * why it is there. `DESIGN.md` «Jerarquía de acciones» counted the same defect
 * on the web across «las salidas de los 44 avisos del estudio». It is `outline`
 * now: a retry, a way to the settings, a way to the studio. None of those is a
 * cancel, a discard or a «no», which is all rule (c) leaves at the quiet level.
 *
 * ## The margin belongs to the LAYOUT, and this is how it got there
 *
 * A notice used to carry its own `marginBottom`, so two of them could never be
 * grouped: a margin belongs to the child and no parent can take it back, and a
 * `gap` on a wrapper would have added to it rather than replaced it. Inside a
 * `Stack` — which declares that it owns the space between what it holds — this
 * component drops the margin and the gap does the work. Outside one, which is
 * every screen written before this pass, the rendering is what it was to the
 * pixel. See `Stack.tsx` for the two alternatives that lost.
 *
 * ## The headline is `--card-foreground` and that is not decoration
 *
 * `apps/web/src/components/ui/alert.tsx` sets its default variant to `bg-card
 * text-card-foreground`, and this component mirrors that one. The two tokens
 * hold the same value in both schemes today, so nothing moves on screen; what
 * moves is which token a screen is asking for, which is what `tokens.test.ts`
 * can check and a hexadecimal cannot.
 */
export type NoticeTone = 'neutral' | 'bad' | 'warn' | 'info' | 'ok';

function inkFor(tone: NoticeTone, colors: Palette): string {
  switch (tone) {
    case 'bad':
      return colors.destructive;
    case 'warn':
      return colors.warn;
    case 'info':
      return colors.info;
    case 'ok':
      return colors.ok;
    case 'neutral':
      return colors.mutedForeground;
  }
}

export function Notice({
  tone = 'neutral',
  kicker,
  title,
  description,
  actionLabel,
  onAction,
  actionGlyph,
}: {
  tone?: NoticeTone;
  /** The severity label, in lower case: «antes de volar», «atención», «aviso». */
  kicker?: string;
  /** The sentence that says what is happening, in plain Spanish. */
  title: string;
  /** The detail: why it happens and since when. */
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
  /**
   * Where the way out goes, when it goes anywhere. NOTHING by default, and that
   * is deliberate: most notices carry a RETRY, which reloads what is already on
   * screen. A «→» on a retry promises a screen that never arrives, and the glyph
   * is a statement about the destination — a notice with no destination has no
   * glyph. The ones that send somebody elsewhere pass `go` or `out`.
   */
  actionGlyph?: ActionGlyph;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const ink = inkFor(tone, colors);
  const grouped = useSpacedByParent();

  return (
    <View
      // `accessible` is what makes the group ONE element for a screen reader —
      // and, on this platform, what makes the role reachable at all: a plain
      // `View` with a role and no `accessible` is not an accessibility element,
      // so the announcement would never happen.
      {...(tone === 'bad' ? { accessible: true, accessibilityRole: 'alert' as const } : {})}
      style={{
        borderWidth: border.regular,
        borderColor: colors.border,
        borderLeftWidth: tone === 'bad' ? 2 : border.regular,
        borderLeftColor: tone === 'bad' ? colors.destructive : colors.border,
        borderRadius: radius.lg,
        backgroundColor: colors.card,
        paddingHorizontal: space.lg,
        paddingVertical: space.md,
        marginBottom: grouped ? 0 : space.md,
      }}
    >
      {kicker ? <Text style={[type.meta, { color: ink }]}>{kicker}</Text> : null}
      <Text
        style={[
          type.body,
          { color: colors.cardForeground, fontSize: 16, marginTop: kicker ? space.xs : 0 },
        ]}
      >
        {title}
      </Text>
      {description ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {description}
        </Text>
      ) : null}
      {actionLabel && onAction ? (
        <StudioButton
          label={actionLabel}
          {...(actionGlyph ? { glyph: actionGlyph } : {})}
          variant="outline"
          onPress={onAction}
          style={{ alignSelf: 'flex-start', marginTop: space.sm }}
        />
      ) : null}
    </View>
  );
}
