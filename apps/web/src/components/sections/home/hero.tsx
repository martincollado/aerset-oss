// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import HeroStage, { HeroCredit, type HeroPoster } from '@/components/sections/home/HeroStage';
import { Button } from '@/components/ui/button';
import type { HomeHeroMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The Aerset hero — the headline over the stage (issue #275).
 *
 * Until 2026-09-22 the right half was the studio mockup tilted in 3D with a
 * ±4° mouse parallax. It is now an aircraft half drawn and half built over the
 * operations sky, annotated with what the product keeps about each part — the
 * direction picked from nine sketches (`docs/decisiones/hero-bocetos/`). The
 * mockup did not disappear: it is still the product's own screen in
 * `/producto`'s `Superficies` and in the pricing page.
 *
 * The copy arrives as PROPERTIES since issue #226 (an island that imports the
 * catalogue pulls `es.ts` and `en.ts` into the browser bundle). The section is
 * `dark` regardless of theme — the identity's hero moment — and
 * `data-section-dark` is what tells the navbar to invert while it floats over it.
 *
 * ## The headline takes a column, the aircraft takes the rest
 *
 * On `md` and up the text is held to the left so the stage's wide framing —
 * which puts the aircraft right of centre with a lens shift, not by cropping —
 * has room. On a phone the text is centred and on top, and the narrow poster
 * puts the aircraft low: one scene, two cameras.
 */

// `ctaAlta` baja como prop desde la página: la decisión beta-cerrada/abierta
// vive en `lib/alta.ts` (solo servidor) y una isla no puede leerla. Its LABEL
// now comes from the catalogue too, resolved by the page — see `SignupCtaKey`.
const Hero = ({
  className,
  ctaAlta,
  copy,
  stage,
}: {
  className?: string;
  ctaAlta: { label: string; href: string };
  copy: HomeHeroMessages;
  stage: { modelUrl: string; wide: HeroPoster; narrow: HeroPoster };
}) => {
  return (
    <section
      data-section-dark
      className={cn(
        "dark bg-background text-foreground relative h-screen max-h-[1200px] min-h-[640px] overflow-hidden pt-32 font-sans after:pointer-events-none after:absolute after:inset-0 after:z-30 after:block after:w-full after:bg-[linear-gradient(to_bottom,var(--color-transparent)_62%,var(--color-background)_100%)] after:content-[''] md:pt-40",
        className,
      )}
    >
      <HeroStage
        modelUrl={stage.modelUrl}
        wide={stage.wide}
        narrow={stage.narrow}
        copy={copy.stage}
      />
      {/* A soft pool of light behind the headline, so the type never sits on
          bare mist. Axis-aligned radials only: rotated mega-gradients stopped
          Chromium painting everything below the hero (bisected, see DESIGN.md). */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute top-[12%] left-0 z-10 h-[70%] w-[55%] bg-radial-[ellipse_at_25%_40%] from-black/55 to-transparent to-70%"
      />
      <div className="relative z-20 container">
        <div className="flex flex-col gap-5 md:max-w-xl xl:max-w-2xl">
          <h1 className="text-5xl leading-[1.05] tracking-tight text-balance md:text-7xl md:leading-[0.95] lg:text-8xl">
            <span className="hidden md:block">
              {copy.headingBefore}
              <span className="text-chrome">{copy.headingAccent}</span>
              {copy.headingAfter}
            </span>
            <span className="mx-auto block max-w-[31.25rem] text-center md:hidden">
              {copy.headingBefore}
              <span className="text-chrome">{copy.headingAccent}</span>
              {copy.headingAfter}
            </span>
          </h1>
          <div className="max-w-xl md:max-w-md xl:max-w-xl">
            <p className="text-muted-foreground text-center text-xl font-medium md:text-left">
              {copy.lead}
            </p>
          </div>
          <div className="flex flex-col items-center gap-3 py-4 md:flex-row">
            <Button size="lg" asChild>
              <a href={ctaAlta.href}>{ctaAlta.label}</a>
            </Button>
            <Button size="lg" variant="ghost" className="border-control-border" asChild>
              <a href="#caminos">{copy.secondaryCta}</a>
            </Button>
          </div>
        </div>
      </div>
      <HeroCredit copy={copy.stage} />
    </section>
  );
};

export default Hero;
