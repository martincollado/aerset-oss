// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * ═══ DIVERGENCE FROM THE VENDORED KIT — waves 78 and 79, 2026-09-12 ═══
 *
 * `components/ui/**` is copied from the Meridian template and this repo's rule
 * is NOT TO EDIT IT: the next `shadcn add` overwrites it. This file is the
 * exception, and the exception is written here so whoever reinstalls the kit
 * knows what has to be taken out — and put back — again.
 *
 * **There are TWO divergences: a subtraction (wave 78) and `asChild` on the
 * Meridian branch (wave 79).** Both were found by reading the HTML the server
 * WRITES, not this file.
 *
 * ── 1 · the `ButtonStyles` subtraction (wave 78) ──────────────────────────
 *
 * **It is a subtraction: the `ButtonStyles` component is gone.** It returned a
 * 6.712 B `<style>` from inside the render.
 * Its CSS lives whole and value-for-value untouched in
 * `src/styles/global.css`, at the end of the file and under its own heading.
 *
 * The comment that went with that `<style>` claimed `<style jsx global>`
 * injects it «once per unique CSS string, so several buttons share a single
 * copy». That describes styled-jsx, which is Next's and which this project
 * does not use: what was written is a bare `<style>`, and React's SSR
 * serialises it ONCE PER INSTANCE. Astro's `<style>` hoisting does not
 * deduplicate it either — it only collects `<style>` tags written inside an
 * `.astro`. Measured against the served production build: **13 byte-identical
 * copies on `/producto`, 15 on `/`, 10 on `/precios`**.
 *
 * It could not be fixed from outside: a wrapper cannot suppress a `<style>`
 * the component itself emits, and every call to `Button` — including the ones
 * inside `.tsx` islands — emitted it. Hence the subtraction here.
 *
 * `src/components/ui/button.styles.test.ts` guards it: it reads the SERVED
 * HTML of the build and fails if a page ships two identical `<style>` blocks
 * again.
 *
 * ── 2 · `MeridianButton` honours `asChild` (wave 79) ──────────────────────
 *
 * The kit read `asChild` in `Button` and then dropped it: only the branch
 * WITHOUT a Meridian theme (`ghost`, `link`) mounted `Slot.Root`. Every filled
 * variant went to `MeridianButton`, which never looked at the prop and wrapped
 * the caller's child in a `<button>` of its own. What ten call sites served was
 * `<button><span><a href>…</a></span></button>`: an interactive element inside
 * another one — invalid HTML, TWO tab stops for one action, and a `<button>`
 * half that does nothing when clicked, while the focus ring belonged to the
 * dead half.
 *
 * The fix is `Shell` below (`Slot.Root` when `asChild`, `'button'` otherwise),
 * plus `Slot.Slottable`'s render-prop form so the `relative z-10` span stays
 * INSIDE the element that ends up rendered. The shader canvas, its wrapper and
 * the padding ring are untouched, and the class string moves byte for byte from
 * the `<button>` to the `<a>`.
 *
 * **Measured on the served build** — `/`, `/producto`, `/precios`,
 * `/en/producto`, `/extension` and `/blog`: 23 anchors nested inside a kit
 * `<button>` before, **0 after**, and the same 23 now served as the anchor that
 * IS the pill, each with its `data-slot="button"` and its Meridian surface
 * class. Full-page captures at 1440 in light: `/producto` and `/precios` come
 * out pixel for pixel identical (0 differing pixels), and on `/` the four action
 * bands — hero, Comunidad, the closing primary and the footer — are identical
 * too. `/` as a whole is not deterministic between captures (its animated
 * islands land on different sub-pixel offsets), and the before/after delta is
 * SMALLER than two captures of the same build differ from each other: 48.037
 * pixels against 68.580.
 *
 * Two things this does NOT do, both on purpose:
 *
 *   - It does not reach a call site in an `.astro`. `@astrojs/react` hands the
 *     island a `StaticHtml` wrapper instead of the anchor, so `Slot` clones onto
 *     something that ignores props and the server writes a BARE `<a>` — measured
 *     on `/`, `<astro-slot><a href="/lista-de-espera">…</a></astro-slot>`. Those
 *     call sites use `components/MeridianAction.astro`, or
 *     `components/MeridianAction.tsx` when they need the ring.
 *   - It leaves the wrapper's `has-[button:disabled]:opacity-50` alone even
 *     though a slotted `<a>` can never match it. A link has no disabled state to
 *     show, and rewriting the selector would be a second divergence for nothing.
 *
 * This one is an ADDITION, so reinstalling the kit does not reintroduce a
 * silent bug it could hide behind: `action-frames.test.ts` pins ZERO anchors
 * inside a `<button>` on the served HTML and goes red the moment the vendored
 * behaviour comes back. Tried the other way round before being believed: with
 * `Shell` forced back to `'button'`, 19 of its assertions go red and
 * `action_inventory.py --check` stays at «0 finding(s)» — which is the whole
 * reason that file reads the output.
 */

import { cva, type VariantProps } from 'class-variance-authority';
import { Slot } from 'radix-ui';
import type * as React from 'react';
import { useRef } from 'react';

import {
  MERIDIAN_DEFAULTS,
  MERIDIAN_THEMES,
  type MeridianConfig,
  type MeridianTheme,
  type Surface,
  useMeridianCanvas,
} from '@/lib/meridian-canvas';
import { cn } from '@/lib/utils';

const buttonVariants = cva(
  // `relative` stacks the button above the absolute WebGL canvas behind it —
  // without it the shader covers the whole pill, not just the padding ring.
  'group/button relative inline-flex shrink-0 cursor-pointer items-center justify-center rounded-full font-semibold tracking-tight whitespace-nowrap transition-all duration-300 [transition-timing-function:cubic-bezier(0.34,1.56,0.64,1)] outline-none select-none hover:scale-[1.02] focus-visible:ring-3 focus-visible:ring-ring/50 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 aria-invalid:ring-3 aria-invalid:ring-destructive/20 [&_svg]:pointer-events-none [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        // `default` and `secondary` surface classes are applied by the Button
        // component based on the `surface` prop, so they can swap interiors
        // (dark orb / light classic / silver) without proliferating cva entries.
        default: '',
        secondary: '',
        // Transparent border reserves the hover ring's 1.5px at rest so the
        // `chrome-ring-outline` hover state doesn't cause an inward shift.
        ghost: 'hover:chrome-ring-outline border-[1.5px] border-transparent text-foreground',
        destructive: 'meridian-destructive-surface',
        link: 'rounded-none bg-transparent text-foreground underline-offset-4 shadow-none hover:scale-100 hover:underline active:scale-100',
      },
      size: {
        xs: "h-8 gap-1.5 px-4 text-xs [&_svg:not([class*='size-'])]:size-3.5",
        sm: "h-9 gap-1.5 px-6 text-sm [&_svg:not([class*='size-'])]:size-4",
        default: "h-11 gap-2 px-8 text-base [&_svg:not([class*='size-'])]:size-4",
        lg: "h-13 gap-2 px-10 text-lg [&_svg:not([class*='size-'])]:size-5",
        'icon-xs': "size-8 px-0 [&_svg:not([class*='size-'])]:size-3.5",
        'icon-sm': "size-9 px-0 [&_svg:not([class*='size-'])]:size-4",
        icon: "size-11 px-0 [&_svg:not([class*='size-'])]:size-4",
        'icon-lg': "size-13 px-0 [&_svg:not([class*='size-'])]:size-5",
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
);

type ButtonProps = React.ComponentProps<'button'> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
    /** Interior + shader treatment. `dark` = glassy orb, `light` = classic pill. */
    surface?: Surface;
    /** Shader configuration — overrides the surface defaults. */
    meridian?: MeridianConfig;
    /** Force the CSS conic-gradient ring (skip WebGL). Useful for previewing
     *  the degraded state or when you know you're rendering many buttons. */
    fallback?: boolean;
    /** Classes for the RING's frame, not the pill. A `w-full` on the pill is
     *  lost inside the frame's `w-fit`, so filling a column has to reach the
     *  frame too (ADR-058). Ignored by the ringless variants, which have none. */
    frameClassName?: string;
  };

const MERIDIAN_VARIANT_THEMES: Partial<
  Record<NonNullable<VariantProps<typeof buttonVariants>['variant']>, MeridianTheme>
> = {
  default: 'chrome',
  secondary: 'silver',
  destructive: 'red',
};

const DEFAULT_SURFACE_CLASS: Record<Surface, string> = {
  dark: 'meridian-default-surface',
  light: 'meridian-default-surface-light',
};

function Button({
  className,
  variant = 'default',
  size = 'default',
  surface = 'dark',
  asChild = false,
  meridian,
  fallback = false,
  frameClassName,
  ...props
}: ButtonProps) {
  // Dark + secondary is a shortcut for the "light classic" treatment —
  // remap downstream so theme/defaults/surface class all line up.
  const isLightClassic = surface === 'dark' && variant === 'secondary';
  const effSurface: Surface = isLightClassic ? 'light' : surface;
  const effVariant = isLightClassic ? 'default' : variant;

  const meridianTheme = effVariant ? MERIDIAN_VARIANT_THEMES[effVariant] : undefined;
  const Comp = asChild ? Slot.Root : 'button';

  // Surface class is the only piece that differs between default/secondary
  // on the same `effSurface` — everything else (shader tuning, ring palette)
  // is already keyed on surface + theme.
  const surfaceClass =
    effVariant === 'default'
      ? DEFAULT_SURFACE_CLASS[effSurface]
      : effVariant === 'secondary'
        ? 'meridian-silver-surface'
        : '';

  return meridianTheme ? (
    <MeridianButton
      theme={meridianTheme}
      surface={effSurface}
      variant={effVariant}
      size={size}
      surfaceClass={surfaceClass}
      className={className}
      meridian={meridian}
      fallback={fallback}
      asChild={asChild}
      frameClassName={frameClassName}
      {...props}
    />
  ) : (
    <Comp
      data-slot="button"
      data-variant={effVariant}
      data-size={size}
      className={cn(buttonVariants({ variant: effVariant, size }), surfaceClass, className)}
      {...props}
    />
  );
}

type MeridianButtonProps = React.ComponentProps<'button'> & {
  variant?: VariantProps<typeof buttonVariants>['variant'];
  size?: VariantProps<typeof buttonVariants>['size'];
  theme?: MeridianTheme;
  surface?: Surface;
  /** Pre-resolved surface class (dark-orb or light-classic) for variant="default". */
  surfaceClass?: string;
  meridian?: MeridianConfig;
  fallback?: boolean;
  /** Render the caller's own element — an `<a href>` — instead of a `<button>`. */
  asChild?: boolean;
  frameClassName?: string;
};

function MeridianButton({
  variant = 'default',
  size = 'default',
  theme = 'chrome',
  surface = 'dark',
  surfaceClass = '',
  className,
  meridian = {},
  fallback = false,
  asChild = false,
  frameClassName,
  children,
  style,
  ...props
}: MeridianButtonProps) {
  const themeConfig = MERIDIAN_THEMES[surface][theme];
  const borderWidth = meridian.borderWidth ?? MERIDIAN_DEFAULTS[surface].borderWidth;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  // Hook flips this only on real WebGL failure (context cap, getContext null,
  // shader link failure), so the CSS conic fallback doesn't flash for a frame
  // before the shader's first paint.
  const webglFailed = useMeridianCanvas(canvasRef, {
    surface,
    theme,
    meridian,
    fallback,
  });

  // The ONE element the action is: the caller's `<a href>` when `asChild`, a
  // real `<button>` otherwise. See the divergence header — this branch used to
  // ignore `asChild` and nest the anchor inside a `<button>` of its own.
  const Shell = asChild ? Slot.Root : 'button';

  return (
    <div
      className={cn(
        // `w-fit` gives the wrapper a definite intrinsic width so flex-col
        // parents with the default `align-items: stretch` don't drag the
        // shader canvas across the full cross-axis. We intentionally do not
        // pin to `self-start` — the wrapper should inherit the parent's
        // align-items so callers using `items-center` actually get centered.
        'relative inline-flex w-fit rounded-full transition-opacity duration-200',
        // Dim the wrapper (not the button) when disabled so the canvas dims
        // with it — dimming the button alone makes its bg translucent and
        // the shader bleeds through the whole pill.
        'has-[button:disabled]:opacity-50',
        // Animated CSS conic-gradient ring applied only when WebGL actually
        // fails (context cap, getContext null, shader link failure). Keeping
        // it off by default avoids the fallback flashing for ~1 frame
        // before the shader's first paint.
        webglFailed && themeConfig.fallbackClass,
        frameClassName,
      )}
      style={{ padding: `${borderWidth}px` }}
    >
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full rounded-full"
      />
      <Shell
        // Only a real `<button>` needs its type pinned; putting it on a slotted
        // `<a>` would ship an attribute the anchor has no meaning for.
        {...(asChild ? {} : { type: 'button' as const })}
        {...props}
        data-slot="button"
        data-variant={variant}
        data-size={size}
        // Override base's `disabled:opacity-50` — the wrapper handles the
        // dim so the button stays opaque and keeps masking the canvas.
        className={cn(
          buttonVariants({ variant, size }),
          surfaceClass,
          'disabled:opacity-100',
          className,
        )}
        style={style}
      >
        {asChild ? (
          // `Slot.Slottable`'s render-prop form is what keeps the `z-10` span
          // when the shell is the caller's element: radix looks for a
          // `Slottable` only among Slot's DIRECT children, so wrapping it in
          // the span would hide it. Passing the child through `child=` and
          // returning the span around ITS content puts the wrapper back where
          // it was — inside the element that ends up rendered.
          <Slot.Slottable child={children}>
            {(content) => <span className="relative z-10">{content}</span>}
          </Slot.Slottable>
        ) : (
          <span className="relative z-10">{children}</span>
        )}
      </Shell>
    </div>
  );
}

export { Button, buttonVariants };
