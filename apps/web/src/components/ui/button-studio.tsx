// SPDX-License-Identifier: AGPL-3.0-or-later
import { cva, type VariantProps } from 'class-variance-authority';
import type * as React from 'react';

import { cn } from '@/lib/utils';

/**
 * # The studio's button — the second register of the SAME system
 *
 * This file does NOT come from the template: we wrote it, and it lives here
 * because `@/components/ui/` is the kit's place and this is the kit's button for
 * the product surfaces.
 *
 * ## Why it is not `@/components/ui/button`
 *
 * It was tried, and the plan (`PLAN-UI-STUDIO.md` F1) took it for granted:
 * «`.btn-primary` es `variant="default"`». It is not. Meridian's `Button` is the
 * HOME PAGE's button — a `rounded-full` pill 44 px tall, DM Sans
 * `font-semibold`, `text-base`, and its three filled variants (`default`,
 * `secondary`, `destructive`) do not paint a button: they mount a `<canvas>`
 * with a WebGL shader behind it for the chrome ring. Checked on `/dev/tokens`,
 * where the two families sit one on top of the other.
 *
 * Putting it into the panel would do exactly what `PLAN-UI-STUDIO.md` forbids in
 * its last section: «si al terminar parece otra aplicación, se ha hecho mal».
 * And along the way it would put one WebGL context per button in a ten-row table.
 *
 * DESIGN.md already says it in so many words — **one single system, two
 * registers**: the editorial one for selling and the instrument one for
 * working. What was missing was not using the other register's button, it was
 * that the instrument register should be a COMPONENT instead of four loose
 * classes in `global.css`.
 *
 * ## What changes with respect to `.btn-*`, and what does not
 *
 * The values are the same to the pixel (36 px tall, mono 12 px, caps,
 * `tracking` 0.08em, radius `--radius` minus 2 px, 44 px on coarse pointers), so
 * no screen moves on migrating. What changes:
 *
 * - **The variants have a type.** A misspelt `variant="danger"` does not
 *   compile; `class="btn-dangre"` painted a bare link saying nothing.
 * - **There is visible focus.** The `global.css` classes brought none and were
 *   left with the browser's outline, which over `.btn-primary`'s dark fill is
 *   almost invisible. **Since wave 75 they do bring one** — the same 3 px ring
 *   at `--ring`/50%, written as a `box-shadow` — because once the frame is THE
 *   signal saying «this is a control», the focus ring has to be the one saying
 *   «and it is THIS one». The two spellings are level again.
 *
 * ## How it is used from an `.astro`
 *
 * With `studioButtonVariants(...)` as a CLASS, not by mounting the component:
 *
 * ```astro
 * <a href="..." class={studioButtonVariants({ variant: 'outline' })}>Empezar</a>
 * <button type="submit" class={studioButtonVariants()}>Guardar</button>
 * ```
 *
 * This is not a style preference. The studio's mutations are HTML forms POSTing
 * to their own page (the PRG pattern), so the submit button has to be a real
 * `<button type="submit">` inside the `<form>` — a React component mounted from
 * Astro without `client:` would be one too, but the class avoids the whole
 * boundary and hydrates nothing. `StudioButton` is there for the islands that
 * are already React.
 */
const studioButtonVariants = cva(
  // Explicit `cursor-pointer`: an <a> with no href and a <button> bring
  // different cursors, and these variants are put on both.
  'inline-flex cursor-pointer items-center justify-center rounded-md font-mono text-xs uppercase transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        /** The ONLY action the view exists for. It was `.btn-primary`. */
        default:
          'min-h-9 gap-2 border-0 bg-primary px-4 py-2 tracking-[0.08em] text-primary-foreground hover:bg-[color-mix(in_oklab,var(--primary)_88%,var(--background))]',
        /**
         * Supporting actions. It was `.btn-line`.
         *
         * Wave 75 gave it a fill of its own. It used to be `bg-transparent` with
         * a `border-input` frame, i.e. **1,26:1 against the page** — the reason
         * the owner's second verdict says the product «parece todo texto plano
         * sin acciones». The frame now has a token whose whole job is clearing
         * WCAG 1.4.11's 3:1 on every surface it lands on. `global.css` carries
         * the measurements.
         */
        outline:
          'min-h-9 gap-2 border border-control-border bg-control px-4 py-2 tracking-[0.08em] text-foreground shadow-xs hover:border-[color-mix(in_oklab,var(--control-border)_55%,var(--foreground))] hover:bg-[color-mix(in_oklab,var(--control)_92%,var(--foreground))] hover:text-foreground',
        /**
         * An action belonging to a ROW. Quieter than `outline` —a ten-row table
         * would be eighty boxes competing— but still a box with a border, not a
         * word floating in a cell. It was `.btn-row`.
         *
         * Wave 75: what separates it from `outline` becomes the SIZE and the
         * fill (it has none), never the contrast. Its ink goes from
         * `muted-foreground` —the same grey as the prose around it— to
         * `foreground`, and its frame from `border` to `control-border`.
         */
        row: 'min-h-8 gap-1.5 rounded-sm border border-control-border bg-transparent px-2.5 py-[5px] tracking-[0.06em] whitespace-nowrap text-foreground hover:border-[color-mix(in_oklab,var(--control-border)_55%,var(--foreground))] hover:bg-control hover:text-foreground',
        /**
         * The per-row destructive shows the warning colour ONLY on hover: a list
         * of rows with the delete action in red is a red wall, and in a red wall
         * nothing stands out.
         */
        rowDanger:
          'min-h-8 gap-1.5 rounded-sm border border-control-border bg-transparent px-2.5 py-[5px] tracking-[0.06em] whitespace-nowrap text-foreground hover:border-destructive/45 hover:bg-transparent hover:text-destructive',
        /** Truly destructive, the one presiding a section. Was `.btn-danger`. */
        danger:
          'min-h-9 gap-2 border border-destructive/45 bg-transparent px-4 py-2 tracking-[0.08em] text-destructive hover:border-destructive hover:bg-destructive hover:text-white',
        /**
         * The fourth level: the control that is only text.
         *
         * ## Wave 69 NARROWED it, and the narrowing is the rule
         *
         * It was born for «the shortcut that is only text (Ver todos →)», and
         * that is exactly what the owner's verdict names: «todo lo que sea una
         * acción hacia algo tendría que destacar un poco más». A shortcut GOES
         * somewhere, so it is a framed secondary — `outline` — and this level is
         * reserved for what goes NOWHERE: **cancel, discard, retire and «no»
         * answers**. Closing the `ActionPanel`, the `Cancelar` that occupies the
         * spot where the bin used to be, the «Ahora no» of the one-click
         * question.
         *
         * DESIGN.md, «Jerarquía de acciones», rule (c). The measurement behind
         * it is in the same chapter: this variant's label is
         * `--muted-foreground` with no frame at all, i.e. the same paint as the
         * prose it sits in, which is why an action wearing it disappears.
         */
        quiet:
          'gap-2 tracking-[0.08em] text-muted-foreground hover:text-foreground focus-visible:rounded-sm',
      },
    },
    // A 44 px touch target. The key is the POINTER and not the window's width:
    // a tablet in landscape is wide and is still handled with a thumb. `quiet`
    // stays out — it is inline text, not a target.
    compoundVariants: [
      {
        variant: ['default', 'outline', 'row', 'rowDanger', 'danger'],
        class: 'pointer-coarse:min-h-11',
      },
    ],
    defaultVariants: { variant: 'default' },
  },
);

type StudioButtonProps = React.ComponentProps<'button'> & VariantProps<typeof studioButtonVariants>;

function StudioButton({ className, variant, ...props }: StudioButtonProps) {
  return (
    <button
      data-slot="studio-button"
      data-variant={variant ?? 'default'}
      type={props.type ?? 'button'}
      className={cn(studioButtonVariants({ variant }), className)}
      {...props}
    />
  );
}

export { StudioButton, studioButtonVariants };
