// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { motion, type Variants } from 'motion/react';

import { Button } from '@/components/ui/button';
import type { LedgerMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

const EASE = [0.16, 1, 0.3, 1] as const;
const DURATION = { base: 0.8 } as const;

declare global {
  interface Window {
    /** GA4, montado por `Analytics.astro` — solo en producción, con Consent
     *  Mode v2 denegado por defecto. Puede no existir, y entonces no se mide. */
    gtag?: (...args: unknown[]) => void;
  }
}

/**
 * El clic por plan de `/precios` (issue #175, instrumento del estudio de
 * precios de #63). Va al proveedor que YA está montado (`Analytics.astro`) en
 * vez de a un beacon propio: con consentimiento denegado GA4 manda pings sin
 * cookie, y nosotros no tocamos ni guardamos nada — mismo criterio de
 * privacidad que la lista de espera (#155), donde la IP no se guarda.
 *
 * No usa `preventDefault`: con `<ClientRouter />` la navegación no descarga el
 * documento, así que el evento no se pierde por navegar.
 */
const clicDePlan = (plan: string) => {
  window.gtag?.('event', 'select_plan', { plan });
};

const container: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.08, delayChildren: 0.05 } },
};

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: DURATION.base, ease: EASE },
  },
};

const PUNCH_MASK =
  'radial-gradient(circle at 0 50%, transparent 11.5px, black 12px), radial-gradient(circle at 100% 50%, transparent 11.5px, black 12px)';

type LineItem = { label: string; value: string };

export type Tier = {
  id: string;
  name: string;
  auth: string;
  tagline: string;
  cta: { label: string; variant: 'default' | 'ghost'; href?: string };
  includes: readonly string[];
  totals: readonly LineItem[];
  totalDue: { value: string; suffix?: string };
  featured: boolean;
  lean?: string;
};

type LedgerProps = {
  /** Los planes, con sus precios YA resueltos desde Stripe por el servidor. */
  tiers: readonly Tier[];
  /**
   * La copia de la sección, resuelta en el servidor (issue #226).
   *
   * Llega como PROPIEDAD y esta isla no importa el catálogo, que es la regla que
   * midió la fase del cromo: una isla que importa `lib/i18n` se lleva `es.ts` y
   * `en.ts` enteros al paquete del navegador, copia de páginas incluida, y las
   * propiedades de un objeto no se podan. Lo que sí sigue viviendo aquí es el
   * numeral y la marca — «Aerset», «Auth · 0x…» — que son identidad y no copia.
   */
  copy: LedgerMessages;
  /** Enlace y texto del pie: cambia según se mire mensual o anual. */
  pie: { texto: string; enlace?: { href: string; label: string } };
  /** Padding utility — defaults to `section-padding`. Pass `hero-padding` when mounted as the page hero. */
  className?: string;
  /** When true, render the heading as h1 with hero-scale sizing (matches `product/scene.tsx` hero). Default is h2 with canonical section sizing. */
  asHero?: boolean;
};

const Ledger = ({
  tiers,
  copy,
  pie,
  className = 'section-padding',
  asHero = false,
}: LedgerProps) => {
  const Heading = asHero ? motion.h1 : motion.h2;
  const headingClass = asHero
    ? 'mt-3 text-5xl leading-[1.05] tracking-tight text-balance md:text-7xl md:leading-[0.95] lg:text-8xl'
    : 'mt-3 text-4xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-[5.5rem]';

  return (
    <motion.section
      variants={container}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-100px' }}
      className="relative"
    >
      <div className={cn('container', className)}>
        <div className="mx-auto max-w-5xl text-center">
          <motion.span variants={fadeUp} className="text-meta text-muted-foreground">
            {copy.kicker}
          </motion.span>
          <Heading variants={fadeUp} className={headingClass}>
            {`${copy.headingLead} `}
            <br className="hidden md:block" />
            <em className="text-muted-foreground">{copy.headingEm}</em>
          </Heading>
        </div>

        <motion.div
          variants={container}
          className="mx-auto mt-10 grid max-w-7xl gap-10 md:mt-14 md:grid-cols-2 md:items-start md:gap-6 lg:mt-20 lg:gap-8 xl:grid-cols-4"
        >
          {tiers.map((tier) => (
            <TicketCard key={tier.id} tier={tier} copy={copy} />
          ))}
        </motion.div>

        <motion.p
          variants={fadeUp}
          className="text-meta-xs text-muted-foreground mt-12 text-center"
        >
          {pie.texto}
          {pie.enlace && (
            <>
              {' · '}
              <a className="underline underline-offset-4" href={pie.enlace.href}>
                {pie.enlace.label}
              </a>
            </>
          )}
        </motion.p>
      </div>
    </motion.section>
  );
};

const TicketCard = ({ tier, copy }: { tier: Tier; copy: LedgerMessages }) => {
  const dashed = tier.featured ? 'border-background/30' : 'border-foreground/30';
  const dotted = tier.featured ? 'border-background/30' : 'border-foreground/30';
  const muted = tier.featured ? 'opacity-70' : 'text-muted-foreground';
  const totalRule = tier.featured ? 'border-background/40' : 'border-foreground/40';

  return (
    // `min-w-0` is load-bearing, not tidiness: a grid item's `min-width` is
    // `auto`, so the track grew to the ticket's min-content (411 px measured at
    // a 375 px viewport) and the WHOLE page scrolled sideways — with the price
    // column, the `№` and the totals off the right edge. Measured on `/precios`
    // and on `/` (both mount this wall) during the oleada 66 review.
    <motion.div
      variants={fadeUp}
      className={cn('relative min-w-0', tier.lean, tier.featured && 'md:-mt-4 md:mb-2')}
    >
      <div
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute -inset-4 -z-10 rounded-3xl blur-3xl',
          tier.featured ? 'bg-foreground/15' : 'bg-foreground/5',
        )}
      />

      <div
        className={cn(
          'relative flex h-full flex-col rounded-[2px] border px-7 py-10 font-mono text-sm shadow-2xl md:px-9 md:py-14',
          tier.featured
            ? 'border-foreground bg-foreground text-background shadow-foreground/20'
            : 'border-foreground/15 bg-card text-foreground',
        )}
        style={{
          maskImage: PUNCH_MASK,
          WebkitMaskImage: PUNCH_MASK,
          maskComposite: 'intersect',
          WebkitMaskComposite: 'source-in',
        }}
      >
        <div
          className={cn(
            'text-meta flex items-baseline justify-between border-b border-dashed pb-4',
            dashed,
          )}
        >
          <span>Aerset · {tier.name}</span>
          <span className={muted}>№ {tier.auth}</span>
        </div>

        <p className="font-display mt-7 text-2xl leading-[1.1] tracking-tight md:text-[1.625rem]">
          {tier.tagline}
        </p>

        <div className={cn('text-meta mt-9', muted)}>{copy.includesLabel}</div>
        <ul className="mt-3 space-y-2.5">
          {tier.includes.map((item) => (
            <li key={item} className="flex items-baseline gap-2">
              <span className="shrink-0">·</span>
              <span className="grow">{item}</span>
              <span aria-hidden="true" className={cn('grow border-b border-dotted', dotted)} />
              <span className={cn('shrink-0', muted)}>{copy.includedShort}</span>
            </li>
          ))}
        </ul>

        <div className={cn('mt-10 border-t border-dashed pt-6', dashed)}>
          <ul className="space-y-2">
            {tier.totals.map((line) => (
              <li key={line.label} className={cn('flex items-baseline justify-between', muted)}>
                <span>{line.label}</span>
                <span>{line.value}</span>
              </li>
            ))}
          </ul>
          <div className={cn('mt-5 flex items-baseline justify-between border-t pt-4', totalRule)}>
            <span className="text-meta">{copy.total}</span>
            <span className="font-display text-3xl tracking-tight tabular-nums md:text-4xl">
              {tier.totalDue.value}
              {tier.totalDue.suffix && (
                <span className={cn('text-meta ml-2', muted)}>{tier.totalDue.suffix}</span>
              )}
            </span>
          </div>
        </div>

        <div
          className={cn(
            'text-meta mt-8 flex items-center justify-between border-t border-dashed pt-6',
            dashed,
            muted,
          )}
        >
          <span>Auth · 0x{tier.auth.replace(/-/g, '').toLowerCase()}</span>
          <span>{copy.holder}</span>
        </div>

        <Barcode className="mt-5" inverted={tier.featured} />

        <div className="mt-8 flex justify-center">
          {tier.cta.href ? (
            /* The action fills the ticket at every width (ADR-058), on the
               ring's frame AND on the pill: a `w-full` on the pill alone is
               lost inside the frame's `w-fit`, and the frame then hung 3 to
               35 px over the paper (sweep of 2026-10-01, four columns at
               1440 px). The label may wrap rather than overflow, so the pill
               grows in height instead of in width; `px-5` and `text-base`
               keep that to two lines in the narrowest ticket. */
            <Button
              asChild
              size="lg"
              variant={tier.cta.variant}
              frameClassName="w-full"
              className="h-auto min-h-13 w-full px-5 py-3 text-center text-base text-balance whitespace-normal"
            >
              <a href={tier.cta.href} onClick={() => clicDePlan(tier.id)}>
                {tier.cta.label}
              </a>
            </Button>
          ) : (
            // Sin destino no se pinta un botón: durante la beta cerrada un CTA
            // hacia una puerta cerrada es peor que decir que está cerrada.
            <span className={cn('text-meta', muted)}>{tier.cta.label}</span>
          )}
        </div>

        {/* «El más elegido» era una cifra de clientes inventada: no se puede
            contratar todavía, así que nadie ha elegido nada. Es justo lo que
            prohíbe DESIGN.md («no invented customer counts»), y encima es la
            clase de frase que nadie se acuerda de quitar cuando deja de ser
            cierta. «Recomendado» dice lo mismo sobre la decisión de compra y
            además es verdad: es NUESTRA recomendación, no la de un mercado que
            todavía no existe. */}
        {tier.featured && (
          <span
            aria-hidden="true"
            className="border-background/55 text-background/85 pointer-events-none absolute top-[5.5rem] right-7 -rotate-[11deg] border-2 px-3 py-1 text-[0.625rem] font-bold tracking-[0.22em] uppercase"
          >
            {copy.recommended}
          </span>
        )}
      </div>
    </motion.div>
  );
};

const BARS = [
  3, 1, 2, 1, 4, 1, 2, 3, 1, 1, 2, 1, 4, 2, 1, 3, 1, 2, 1, 3, 4, 1, 2, 1, 3, 1, 2, 4, 1, 2,
];

const Barcode = ({ className, inverted }: { className?: string; inverted: boolean }) => (
  <div aria-hidden="true" className={cn('flex h-7 items-end justify-center gap-[2px]', className)}>
    {BARS.map((w, i) => (
      <span
        key={i}
        className={cn('block h-full', inverted ? 'bg-background' : 'bg-foreground')}
        style={{ width: `${w}px` }}
      />
    ))}
  </div>
);

export default Ledger;
