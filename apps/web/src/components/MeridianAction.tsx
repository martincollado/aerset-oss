// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A framed marketing action WITH its shader ring, for a call site that lives in
 * an `.astro`: the kit's pill drawn around a real `<a>`, with the anchor built
 * HERE so the kit has a React element to clone its classes onto.
 *
 * ## Why this exists, and why it is not `MeridianAction.astro` (wave 79)
 *
 * Wave 79 made `MeridianButton` honour `asChild` (see the divergence header of
 * `ui/button.tsx`), which fixes the eight `.tsx` call sites outright: they hand
 * the kit a real `<a>` and the server now writes ONE element carrying the kit's
 * classes. **It does not fix a call site in an `.astro`, and it cannot.**
 * `@astrojs/react` does not hand the island the anchor: it hands it a
 * `StaticHtml` component wrapping the slotted markup, so radix's `Slot` clones
 * its props onto a component that ignores them — the class lands nowhere and the
 * server writes `<astro-slot><a href="…">…</a></astro-slot>`, an action with no
 * class at all, which is the wave-69 anti-pattern and strictly worse than the
 * nesting it replaced. Measured on the built HTML of `/`, which is exactly how
 * this component came to exist.
 *
 * So the anchor has to be born inside React. That is all this file does: take
 * the destination and the label as PROPS — props cross the boundary, children do
 * not — and let the kit do the rest.
 *
 * ## `MeridianAction.astro` is still the right answer for most of them
 *
 * That component writes the kit's classes onto a real `<a>` with no React at
 * all, and it is what the ELEVEN `.astro` call sites of wave 78 use. Use it.
 * This island is for the two that need the animated chrome RING: the home page's
 * closing primary and the community section's, which ship `client:visible`
 * already and would otherwise be the only primaries on the page without one —
 * the asymmetry wave 78 refused to create, now avoidable because the kit no
 * longer nests the anchor.
 *
 * Measured on the built `/`: both call sites keep the island count they had
 * (12 before, 12 after), their pixel band is identical before and after, and
 * `action-frames.test.ts` counts them among the 23 anchors that ARE the pill.
 *
 * ## What it costs
 *
 * Nothing new. Both call sites were already hydrated islands, so the island
 * count and the JavaScript are the ones they were paying: what changes is that
 * the server writes one `<a>` instead of `<button><span><a></span></button>`.
 * Un-hydrated the canvas is empty, same as before, so the anchor is framed and
 * ringless until the shader's first paint.
 */
import { Button } from '@/components/ui/button';

interface Props {
  href: string;
  /** The label, as a prop: an `.astro` child never reaches React as an element. */
  label: string;
  /** `default` = dark orb, `secondary` = light classic. `ghost` belongs to
   *  `MeridianAction.astro`, which needs no island to draw a ringless pill. */
  variant?: 'default' | 'secondary';
  size?: 'xs' | 'sm' | 'default' | 'lg';
  /** `_blank` pairs with `rel="noopener"`, as the hierarchy's `↗` announces. */
  target?: string;
  rel?: string;
  className?: string;
  'aria-label'?: string;
}

export default function MeridianActionIsland({
  href,
  label,
  variant = 'default',
  size = 'default',
  target,
  rel,
  className,
  'aria-label': ariaLabel,
}: Props) {
  return (
    <Button variant={variant} size={size} className={className} asChild>
      <a
        href={href}
        target={target}
        rel={target === '_blank' && !rel ? 'noopener' : rel}
        aria-label={ariaLabel}
      >
        {label}
      </a>
    </Button>
  );
}
