// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, type StyleProp, Text, type ViewStyle } from 'react-native';
import type { Palette } from '@/theme/tokens';
import { type Theme, useTheme } from '@/theme/useTheme';

/**
 * The studio's button — mirrors `apps/web/src/components/ui/button-studio.tsx`
 * (`studioButtonVariants`) and, through it, the `.btn-*` classes of
 * `global.css`.
 *
 * The values are the web's to the pixel: mono 12 pt, uppercase, `tracking`
 * 0.08em (0.06em on `row`), radius `--radius` minus 2, padding 8/16 (5/10 on
 * `row`).
 *
 * ## Oleada 75 — la SEGUNDA sentencia del dueño, y lo que repinta
 *
 * 2026-09-11, iPhone real, TestFlight 10: «lo de grabar y otras tantas opciones
 * no se destaca porque es todo tan minimalista que parece todo texto plano sin
 * acciones; las cosas que hacen algo no destacan; tienen que destacar más en
 * TODAS las pantallas».
 *
 * La oleada 69 arregló el NIVEL de cada acción (qué es primaria, qué es atajo);
 * ésta arregla la PIEL de los dos niveles secundarios, que era el resto del
 * problema y el que se ve en un teléfono. Lo medido antes de tocar nada:
 *
 * - `outline` era transparente sobre `--background` con marco de `--input`:
 *   **1,26:1** en claro, 1,48:1 en oscuro. Un control cuyo único borde no llega
 *   ni a la mitad del 3:1 de WCAG 1.4.11 es, sobre una pantalla que es casi toda
 *   texto, un rótulo más.
 * - `row` era tinta `--muted-foreground` (**5,02:1** en claro) sobre marco
 *   `--border` (1,26:1). O sea: el MISMO gris que el párrafo de al lado, dentro
 *   de una caja que no se ve. Treinta y nueve usos así en la app.
 *
 * Lo que cambia, a la vez que en `apps/web` (mismo día, misma jerarquía):
 *
 * - **`outline` deja de ser transparente.** Relleno `--control`, marco
 *   `--control-border`, tinta `--foreground`: 17,06:1 de rótulo y un marco de
 *   3,64:1 sobre el fondo, 3,14:1 sobre su propio relleno. Los dos tokens son
 *   nuevos y nacen de que `--border` y `--input` NO se podían subir: son el
 *   marco de todos los campos del producto y en claro valen lo mismo.
 * - **`row` sube la tinta a `--foreground` (19,80:1) y el marco a
 *   `--control-border` (3,64:1), y se queda SIN relleno.** Lo que lo separa de
 *   `outline` pasa a ser el TAMAÑO y el relleno, no el contraste — exactamente
 *   la decisión que tomó `global.css`. Darle también el tinte habría fundido dos
 *   niveles en uno, y diez filas de una lista con diez cajas rellenas son las
 *   «ochenta cajas compitiendo» por las que este cuarto nivel existe.
 * - **`default` por fin responde al dedo.** Publicaba el mismo relleno pulsado
 *   que en reposo: cero realimentación en el único botón que manda. Hoy oscurece
 *   como `.btn-primary:hover`.
 * - **`quiet` no se toca, y es lo único que no se toca.** Sigue siendo texto sin
 *   marco y sigue reservado a cancelar/descartar/retirar y a las respuestas
 *   «no» — regla (c). La novedad es que ahora hay una SEÑAL que lo comprueba:
 *   `scripts/action_inventory.mjs` acusa todo `quiet` cuyo rótulo no esté en ese
 *   vocabulario, con una lista de excepciones que solo puede encoger.
 *
 * ## Y lo que ya diferenciaba a un teléfono
 *
 * - **44 pt is not a media query, it is the floor.** The web asks for it under
 *   `@media (pointer: coarse)` because a mouse also exists; here every pointer
 *   is a thumb, so `TOUCH` is the minimum height of every variant but `quiet`,
 *   which is inline text and not a target.
 * - **There is no hover, so every `:hover` rule of `global.css` became a PRESS
 *   rule here** — and `rowDanger` had to be re-decided because of it. On the web
 *   the warning colour only appears on hover: «a list of rows with the delete
 *   action in red is a red wall». A phone cannot hover, so the choice is between
 *   a red wall and a row action that never says it is destructive. Neither: at
 *   rest it is a `row` like any other (`--foreground` on `--control-border`,
 *   which is what wave 75 raised it to) and the PRESS turns the ink
 *   `destructive`. Confirmation is what carries the weight, exactly as
 *   `DESIGN.md` says for the studio's danger zone.
 * - **`quiet` was NARROWED by wave 69m, and wave 75 put a guard on it.** It was
 *   born for «the shortcut that is only text (Ver todos →)», and that shortcut
 *   is exactly what the owner's verdict names: «todo lo que sea una acción hacia
 *   algo tendría que destacar un poco más». A shortcut GOES somewhere, so it is
 *   a framed secondary — `outline` at section level, `row` inside a list — and
 *   this level is reserved for what goes NOWHERE: **cancel, discard, retire and
 *   «no» answers**, plus the second half of a confirm pair. `DESIGN.md`,
 *   «Jerarquía de acciones», rule (c). The measurement behind it is in the same
 *   chapter: this variant's label is `muted-foreground` with no frame at all,
 *   i.e. the same paint as the prose it sits in, which is why an action wearing
 *   it disappears.
 * - **`busy` exists and the web has no equivalent.** The studio's mutations are
 *   HTML forms and the browser paints its own progress; here nothing does, so a
 *   tap with no feedback reads as a tap that did not register — and the second
 *   tap is the one that sends the request twice. `busy` disables the button and
 *   swaps the label for a spinner.
 */
export type StudioButtonVariant = 'default' | 'outline' | 'row' | 'rowDanger' | 'danger' | 'quiet';

/**
 * WHERE the action goes, drawn as a glyph after the label (before it, for
 * `back`). `DESIGN.md`, «Jerarquía de acciones», rule (b): the glyph says the
 * DESTINATION and nothing else.
 *
 * - `go` «→» — somewhere else inside the product: another screen of this app.
 * - `out` «↗» — out of it: the studio on the web, Maps, an official source, a
 *   video. The product's own web counts as leaving, because it opens a browser.
 * - `down` «↓» — a download, a file, a share sheet: what happens next is not
 *   navigation.
 * - `back` «←» — the way back. Drawn in FRONT of the label, which is the only
 *   asymmetry, because a back arrow after the word points the wrong way.
 *
 * There is no `⤓`. The web's chapter defines three glyphs and «llevar al campo»
 * hands the walker a file like every other download, so a fourth one would be a
 * fourth thing to learn for a distinction the reader does not make.
 */
export type ActionGlyph = 'go' | 'out' | 'down' | 'back';

const GLYPHS: Record<ActionGlyph, string> = { go: '→', out: '↗', down: '↓', back: '←' };

/**
 * The complete paint of one level, at rest and under the thumb.
 *
 * It is EXPORTED, with `lookFor`, because a phone has no hover and therefore no
 * way for a render test to reach the pressed half: React Native's `Pressable`
 * keeps `pressed` inside `Pressability`'s responder chain, so the host view a
 * test can query only ever publishes the resting style. Asserting the pressed
 * colours through a mocked responder would be asserting the mock. The function
 * is pure — variant plus theme in, table out — so `ui.test.tsx` walks it over
 * BOTH palettes and the rendered tests keep checking that what is drawn is what
 * the table says.
 */
export type Look = {
  background: string;
  pressedBackground: string;
  ink: string;
  pressedInk: string;
  border: string | null;
  pressedBorder?: string;
  minHeight: number;
  /** Extra touch area around the box, when the box is smaller than the floor. */
  hitSlop: number | null;
  paddingVertical: number;
  paddingHorizontal: number;
  radius: number;
  letterSpacing: number;
  gap: number;
};

/** `color-mix(in oklab, var(--destructive) 45%, transparent)` — 0.45 × 255 = 0x73. */
function destructiveHairline(colors: Palette): string {
  return `${colors.destructive}73`;
}

/**
 * `color-mix(in oklab, A <amount>, B)`, which is the shape every `:hover` rule
 * of `global.css` is written in and therefore the shape every PRESS rule here
 * has to be.
 *
 * **It mixes in sRGB and the web mixes in oklab, and that is a decision, not an
 * oversight.** Doing it in oklab would mean carrying the whole forward AND
 * inverse conversion into the runtime — `src/theme/oklch.ts` only has the
 * forward half, and on purpose: it exists for the TEST, so that the phone reads
 * hexadecimals that are already written down instead of doing arithmetic to
 * reach a constant on every launch. What the difference buys is nothing worth
 * that: these mixes are press feedback, they last as long as a thumb is down,
 * and NONE of them is a surface this file measures. Every number `DESIGN.md`
 * writes for this button — the 3:1 of the frame, the 17:1 and 19,8:1 of the ink
 * — is a RESTING value, and the resting values are tokens, not mixes.
 *
 * Alpha is refused rather than half-handled: the four tokens that carry an
 * alpha channel (`--border` and `--input` in the dark theme) are frames of
 * fields and none of them is mixed here, so accepting `#rrggbbaa` would be
 * writing a compositing rule for a case that does not exist.
 */
export function mix(over: string, under: string, amount: number): string {
  const channels = (hex: string): [number, number, number] | null => {
    if (!/^#[0-9a-f]{6}$/i.test(hex)) return null;
    return [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as [
      number,
      number,
      number,
    ];
  };
  const a = channels(over);
  const b = channels(under);
  if (!a || !b) return over;
  const blended = a.map((c, i) =>
    Math.min(255, Math.max(0, Math.round(c * amount + (b[i] as number) * (1 - amount)))),
  );
  return `#${blended.map((c) => c.toString(16).padStart(2, '0')).join('')}`;
}

export function lookFor(variant: StudioButtonVariant, theme: Theme): Look {
  const { colors, radius, space, touch } = theme;
  const box = {
    minHeight: touch,
    hitSlop: null,
    paddingVertical: space.sm,
    paddingHorizontal: space.lg,
    radius: radius.button,
    letterSpacing: 0.96,
    gap: space.sm,
  };
  switch (variant) {
    /**
     * The ONLY action the view exists for. `.btn-primary`.
     *
     * The press used to repaint it with the SAME fill, which is a button that
     * does not answer the thumb — and this file's own header says why that
     * matters here and not on the web: with nothing acknowledging the tap, the
     * second tap is the one that sends the request twice. `busy` covers the
     * mutation; this covers the 120 ms before it.
     */
    case 'default':
      return {
        ...box,
        background: colors.primary,
        pressedBackground: mix(colors.primary, colors.background, 0.88),
        ink: colors.primaryForeground,
        pressedInk: colors.primaryForeground,
        border: null,
      };
    /**
     * Supporting actions, and everything that GOES somewhere. `.btn-line`.
     *
     * Wave 75: it stopped being transparent. Fill `--control`, frame
     * `--control-border`, ink `--foreground` — 17,06:1 / 14,50:1 of label and a
     * frame that measures 3,64:1 and 4,06:1 against the page. The old skin
     * (transparent over an `--input` frame at 1,26:1) is the one the owner read
     * as prose.
     */
    case 'outline':
      return {
        ...box,
        background: colors.control,
        pressedBackground: mix(colors.control, colors.foreground, 0.92),
        ink: colors.foreground,
        pressedInk: colors.foreground,
        border: colors.controlBorder,
        pressedBorder: mix(colors.controlBorder, colors.foreground, 0.55),
      };
    /**
     * An action belonging to a ROW. `.btn-row`.
     *
     * Wave 75 moved the two things that were making it prose — the ink, from
     * `--muted-foreground` (5,02:1, the same grey as the sentence beside it) to
     * `--foreground` (19,80:1); the frame, from `--border` (1,26:1) to
     * `--control-border` (3,64:1) — and deliberately did NOT give it a fill.
     * **What separates it from `outline` is now the SIZE and the fill, not the
     * contrast**, which is the wording `global.css` uses for the same decision:
     * tinting it too would collapse two levels into one, and ten rows of a list
     * wearing ten filled boxes are the «ochenta cajas compitiendo» this fourth
     * level exists to avoid. The tint is what the PRESS brings.
     */
    case 'row':
      return {
        minHeight: touch,
        hitSlop: null,
        paddingVertical: 5,
        paddingHorizontal: space.md,
        radius: radius.sm,
        letterSpacing: 0.72,
        gap: space.xs + 2,
        background: 'transparent',
        pressedBackground: colors.control,
        ink: colors.foreground,
        pressedInk: colors.foreground,
        border: colors.controlBorder,
        pressedBorder: mix(colors.controlBorder, colors.foreground, 0.55),
      };
    /**
     * The per-row destructive: at rest it is a `row` like any other, and the
     * warning colour appears on PRESS.
     *
     * `.btn-row-danger` on the web overrides only `:hover`, so it INHERITS
     * `.btn-row` at rest — which means wave 75's two moves reach it for free and
     * have to reach it here too, or the phone would be drawing a level the web
     * no longer has.
     */
    case 'rowDanger':
      return {
        minHeight: touch,
        hitSlop: null,
        paddingVertical: 5,
        paddingHorizontal: space.md,
        radius: radius.sm,
        letterSpacing: 0.72,
        gap: space.xs + 2,
        background: 'transparent',
        pressedBackground: 'transparent',
        ink: colors.foreground,
        pressedInk: colors.destructive,
        border: colors.controlBorder,
        pressedBorder: destructiveHairline(colors),
      };
    /** Truly destructive, the one presiding a section. Was `.btn-danger`. */
    case 'danger':
      return {
        ...box,
        background: 'transparent',
        pressedBackground: colors.destructive,
        ink: colors.destructive,
        pressedInk: '#ffffff',
        border: destructiveHairline(colors),
        pressedBorder: colors.destructive,
      };
    /**
     * The fifth level, and the ONLY one wave 75 did not repaint: text with no
     * frame, reserved by rule (c) to cancel / discard / retire / «no».
     *
     * It keeps `--muted-foreground` (5,02:1 light, 7,66:1 dark) on purpose —
     * that is the point of it. What is new is that the reservation is now
     * CHECKED: `scripts/action_inventory.mjs` counts every `quiet` whose label
     * is outside that vocabulary and its written exception list can only shrink.
     */
    case 'quiet':
      return {
        // The BOX stays inline text — growing it to 44 pt would draw a grey slab
        // under every «ver todos» in the app. What grows is the TARGET: the drawn
        // height is `TYPE.button`'s 16 pt line plus 4 above and 4 below, so the
        // slop is what is left to the floor, written as arithmetic rather than as
        // `10` so it follows `TOUCH` if the floor ever moves. Same trick as
        // `Checkbox`, and the review's point: publishing `minHeight: 0` while the
        // kit declares a 44 pt floor was a target a thumb misses.
        minHeight: 0,
        hitSlop: Math.max(0, Math.round((touch - (16 + space.xs * 2)) / 2)),
        paddingVertical: space.xs,
        paddingHorizontal: 0,
        radius: 0,
        letterSpacing: 0.96,
        gap: space.sm,
        background: 'transparent',
        pressedBackground: 'transparent',
        ink: colors.mutedForeground,
        pressedInk: colors.foreground,
        border: null,
      };
  }
}

export function StudioButton({
  label,
  onPress,
  variant = 'default',
  disabled = false,
  busy = false,
  icon,
  glyph,
  style,
}: {
  /** In lower case: the caps are applied by `textTransform`. */
  label: string;
  onPress: () => void;
  variant?: StudioButtonVariant;
  disabled?: boolean;
  /** In flight: disables the button and swaps the label for a spinner. */
  busy?: boolean;
  icon?: ReactNode;
  /**
   * WHERE this action goes, drawn as MARKUP and never as part of the label.
   *
   * `Notice` and `SectionHeader` used to pass `` `${label} →` ``, and the
   * catalogue itself carried «Cómo llegar ↗» and «Algo va mal ↓». That string is
   * what the accessibility tree gets: a screen reader spells the glyph («cómo
   * llegar, flecha hacia el nordeste»), and no caller could drop it without
   * dropping the component. Here it is a sibling `Text` hidden from the
   * accessibility tree on both platforms, and the label stays a sentence — the
   * same decision `DESIGN.md` takes for the web, rule (f), and the same one that
   * puts the caps in `textTransform` instead of in `es.ts`.
   *
   * The button also gets an explicit `accessibilityLabel` when a glyph is on: a
   * `Pressable` computes its name from its children, and leaving that to a tree
   * with a hidden node in it is leaving it to the platform.
   */
  glyph?: ActionGlyph;
  style?: StyleProp<ViewStyle>;
}) {
  const theme = useTheme();
  const look = lookFor(variant, theme);
  const inert = disabled || busy;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: inert, busy }}
      {...(glyph ? { accessibilityLabel: label } : {})}
      {...(look.hitSlop === null
        ? {}
        : {
            hitSlop: {
              top: look.hitSlop,
              bottom: look.hitSlop,
              left: look.hitSlop,
              right: look.hitSlop,
            },
          })}
      disabled={inert}
      onPress={onPress}
      style={({ pressed }) => [
        {
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'center',
          gap: look.gap,
          minHeight: look.minHeight,
          paddingVertical: look.paddingVertical,
          paddingHorizontal: look.paddingHorizontal,
          borderRadius: look.radius,
          backgroundColor: pressed ? look.pressedBackground : look.background,
          borderWidth: look.border === null ? 0 : theme.border.regular,
          borderColor: (pressed ? (look.pressedBorder ?? look.border) : look.border) ?? undefined,
          // The web uses `disabled:opacity-50`, and so does this.
          opacity: inert ? 0.5 : 1,
        },
        style,
      ]}
    >
      {({ pressed }) =>
        busy ? (
          <ActivityIndicator color={look.ink} />
        ) : (
          <>
            {icon}
            {glyph === 'back' ? <Glyph which={glyph} look={look} pressed={pressed} /> : null}
            <Text
              style={[
                theme.type.button,
                { color: pressed ? look.pressedInk : look.ink, letterSpacing: look.letterSpacing },
              ]}
            >
              {label}
            </Text>
            {glyph && glyph !== 'back' ? (
              <Glyph which={glyph} look={look} pressed={pressed} />
            ) : null}
          </>
        )
      }
    </Pressable>
  );
}

/**
 * The destination mark. Out of the accessibility tree on both platforms, and
 * painted in the button's own ink so it presses with the label instead of
 * staying behind.
 */
function Glyph({ which, look, pressed }: { which: ActionGlyph; look: Look; pressed: boolean }) {
  const theme = useTheme();
  return (
    <Text
      accessibilityElementsHidden
      importantForAccessibility="no"
      style={[
        theme.type.button,
        { color: pressed ? look.pressedInk : look.ink, letterSpacing: look.letterSpacing },
      ]}
    >
      {GLYPHS[which]}
    </Text>
  );
}
