// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from 'react';
import { Text, TextInput, type TextInputProps, View, type ViewProps } from 'react-native';
import { useTheme } from '@/theme/useTheme';

/**
 * A text field: rótulo, casilla, pista y error. Mirrors the `input` ELEMENT of
 * `apps/web/src/styles/global.css` — not `components/ui/input.tsx`, and the
 * difference matters: the studio styles its fields at element level, so a plain
 * `<input>` in any of the 33 screens already wears the identity, and the React
 * component only adds shadcn's data-slots on top of it. What travels to a phone
 * is therefore the element's rule set, verbatim:
 *
 * | `global.css` | here |
 * |---|---|
 * | `background: transparent` | `transparent` |
 * | `border: 1px solid var(--input)` | `border.regular` + `colors.input` |
 * | `border-radius: calc(var(--radius) - 2px)` | `radius.button` |
 * | `color: var(--foreground)` | idem |
 * | `font-family: var(--font-sans)` | `TYPE.body`'s family — or the mono one, see below |
 * | `font-size: 1rem` («nunca por debajo de 16px: iOS hace zoom al enfocar») | 16 |
 * | `padding: 9px 12px` | 9 / `space.md` |
 * | `::placeholder { color: var(--muted-foreground) }` | `placeholderTextColor` |
 *
 * ## The two things a phone adds
 *
 * - **44 pt.** The web's box is 9 + 16 + 9 ≈ 34 pt tall, which is a comfortable
 *   click and a poor tap. `TOUCH` is the floor here as it is on every button.
 * - **The focus ring is drawn and not inherited.** `global.css` answers focus
 *   with `border-color: var(--ring)` and `box-shadow: 0 0 0 3px
 *   color-mix(in oklab, var(--ring) 25%, transparent)`. React Native has no
 *   `box-shadow` worth the name and no `:focus`, so the ring is a 3 pt padded
 *   wrapper that is ALWAYS 3 pt — transparent until the keyboard is on the field
 *   — which is what stops the layout jumping by six points when somebody taps.
 *   25 % of 255 is 64, i.e. `40` in hexadecimal, so the tint is exact.
 *   This is the one place `--ring` is used, and the reason the token survived
 *   the cull described in `tokens.ts`.
 *
 * ## `mono` is a decision about the CONTENT, not a preference
 *
 * `DESIGN.md` reserves the monospace for «data, coordinates, frequencies,
 * timestamps — anything an operator might transcribe». A coordinate typed into
 * `/fly` is exactly that; a shoot's notes are not. The default is prose, so a
 * screen has to ASK for the mono, which is the direction that makes the rule
 * survive.
 *
 * ## What the error does, beyond turning red
 *
 * `aria-invalid` on the web paints the border `--destructive` and the ring
 * `--destructive/20`; here it does both AND publishes `aria-invalid` itself,
 * because a red hairline is not a fact a screen reader can report. The message
 * is a sibling and never a placeholder: a placeholder disappears the moment
 * somebody starts fixing what it was complaining about.
 */
export type FieldProps = Omit<TextInputProps, 'style' | 'placeholderTextColor'> & {
  /** In lower case: the caps come from `TYPE.meta`, like every other label. */
  label: string;
  /** What to type, or where it is used. Under the box, always visible. */
  hint?: string;
  /** The sentence saying what is wrong. `null` is «nothing is». */
  error?: string | null;
  /** For a value an operator transcribes: coordinates, a serial, a frequency. */
  mono?: boolean;
  /** The BLOCK's style — margins and width. The box's own look is not a prop. */
  style?: ViewProps['style'];
};

export function Field({ label, hint, error = null, mono = false, style, ...input }: FieldProps) {
  const { colors, radius, space, type, border, touch } = useTheme();
  const [focused, setFocused] = useState(false);
  const invalid = Boolean(error);

  // `--ring` at 25 % (0.25 × 255 = 64 = 0x40) and, when the value is refused,
  // `--destructive` at 20 % (51 = 0x33) — the web's `aria-invalid:ring-3
  // ring-destructive/20`, to the hundredth.
  const halo = invalid ? `${colors.destructive}33` : `${colors.ring}40`;
  const borderColour = invalid ? colors.destructive : focused ? colors.ring : colors.input;

  return (
    <View style={[{ gap: space.xs }, style]}>
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{label}</Text>

      {/* The ring. Always three points of padding, so nothing moves on focus. */}
      <View
        style={{
          padding: 3,
          borderRadius: radius.button + 3,
          backgroundColor: focused || invalid ? halo : 'transparent',
        }}
      >
        <TextInput
          accessibilityLabel={label}
          {...(hint ? { accessibilityHint: hint } : {})}
          placeholderTextColor={colors.mutedForeground}
          // The caller's props go in FIRST: everything below this line is either
          // the identity (which is not a prop) or a handler that wraps the
          // caller's own, so a spread underneath would be a spread that silently
          // dropped the focus tracking this component exists to draw.
          {...input}
          // The platform's own flag for «this value is not accepted». The web
          // spells it `aria-invalid`; React Native forwards this one to both
          // VoiceOver and TalkBack.
          aria-invalid={invalid}
          accessibilityState={{ disabled: input.editable === false }}
          onFocus={(event) => {
            setFocused(true);
            input.onFocus?.(event);
          }}
          onBlur={(event) => {
            setFocused(false);
            input.onBlur?.(event);
          }}
          style={[
            mono ? type.mono : type.body,
            {
              // `1rem` of the web, and for the reason the web writes down: below
              // 16 pt iOS zooms the page — or, here, the field — on focus.
              fontSize: 16,
              lineHeight: 22,
              color: colors.foreground,
              backgroundColor: 'transparent',
              borderWidth: border.regular,
              borderColor: borderColour,
              borderRadius: radius.button,
              paddingHorizontal: space.md,
              paddingVertical: 9,
              minHeight: touch,
              // A multiline box has to grow downwards from the top; the default
              // centres the first line, which reads as a vertically centred
              // paragraph the moment there are two of them.
              textAlignVertical: input.multiline ? 'top' : 'center',
            },
          ]}
        />
      </View>

      {hint ? <Text style={[type.caption, { color: colors.mutedForeground }]}>{hint}</Text> : null}
      {error ? <Text style={[type.caption, { color: colors.destructive }]}>{error}</Text> : null}
    </View>
  );
}
