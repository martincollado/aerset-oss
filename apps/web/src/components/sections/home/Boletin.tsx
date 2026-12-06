// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * El motor de permisos, contado con las cifras del catálogo.
 *
 * Las cifras LLEGAN POR PROPS y salen de la base (`/v1/public/stats`): crecen
 * solas según se amplía el catálogo o la comunidad publica spots. Si la API no
 * contesta llega una lista vacía y el titular se queda con todo el ancho — el
 * texto sigue siendo cierto sin ellas, y un «—» donde debería haber un número
 * parece una avería.
 *
 * Es el bloque `bulletin` del template. Los números son los que hay CARGADOS de
 * verdad —se sacaron consultando la base, no se estimaron—, porque en una
 * sección cuyo argumento es «mantenemos esto al día» un número inventado es
 * justo lo que destruye el argumento.
 */

import { motion, type Variants } from 'motion/react';

import { DottedBackdrop } from '@/components/layout/dotted-backdrop';
import { Button } from '@/components/ui/button';
import type { HomeBulletinMessages } from '@/lib/i18n/messages';

const EASE = [0.16, 1, 0.3, 1] as const;
const DURATION = { base: 0.8 } as const;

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

type Figure = { value: string; label: string; inverted: boolean };

const Boletin = ({
  stats,
  ctaAlta,
  copy,
  productHref,
}: {
  stats: Figure[];
  ctaAlta: { label: string; href: string };
  copy: HomeBulletinMessages;
  /** `/producto` in the locale of the page, already resolved by `pathIn`. */
  productHref: string;
}) => (
  <motion.section
    variants={container}
    initial="hidden"
    whileInView="visible"
    viewport={{ once: true, margin: '-100px' }}
    className="border-foreground/20 relative border-y"
  >
    <motion.div
      variants={fadeUp}
      className="border-foreground/20 relative isolate overflow-hidden border-b"
    >
      <DottedBackdrop opacity={0.06} className="z-auto" />
      <div className="text-meta container flex flex-wrap items-center gap-4 py-4 md:py-5">
        <span className="text-foreground flex flex-1 items-center gap-2">
          <span className="bg-foreground size-1.5 animate-pulse rounded-full" />
          {copy.topLabel}
        </span>
        <span className="text-muted-foreground">{copy.topSources}</span>
        <span className="text-muted-foreground flex-1 text-end">{copy.topNote}</span>
      </div>
    </motion.div>

    <div className="container grid grid-cols-1 md:grid-cols-12">
      <motion.div
        variants={fadeUp}
        className={
          stats.length > 0
            ? 'border-foreground/20 border-b py-6 md:col-span-7 md:border-r md:border-b-0 md:py-12 md:pr-12 lg:py-16 lg:pr-16'
            : 'border-foreground/20 border-b py-6 md:col-span-12 md:border-b-0 md:py-12 lg:py-16'
        }
      >
        <span className="text-meta text-muted-foreground">{copy.kicker}</span>
        <h2 className="mt-3 text-4xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-[5.5rem]">
          {copy.headingLead}
          <em className="text-muted-foreground">{copy.headingEm}</em>
        </h2>
        <p className="text-muted-foreground mt-6 max-w-xl text-base leading-relaxed md:mt-8 md:text-lg">
          {copy.body}
        </p>
      </motion.div>

      <motion.ul
        variants={container}
        className="divide-foreground/20 flex flex-col divide-y md:col-span-5"
      >
        {stats.map((s) => (
          <motion.li
            key={s.label}
            variants={fadeUp}
            className={
              s.inverted
                ? 'bg-foreground text-background py-6 md:py-10 md:pl-12 lg:pl-16'
                : 'py-6 md:py-10 md:pl-12 lg:pl-16'
            }
          >
            <div className="font-display text-6xl leading-none tracking-tight md:text-7xl lg:text-8xl">
              {s.value}
            </div>
            <div
              className={
                s.inverted ? 'text-meta mt-3 opacity-70' : 'text-meta text-muted-foreground mt-3'
              }
            >
              {s.label}
            </div>
          </motion.li>
        ))}
      </motion.ul>
    </div>

    <motion.div
      variants={fadeUp}
      className="border-foreground/20 relative isolate overflow-hidden border-t"
    >
      <DottedBackdrop opacity={0.06} className="z-auto" />
      <div className="container flex flex-col items-baseline gap-6 py-6 md:flex-row md:items-center md:justify-between md:py-8">
        <span className="font-display text-xl leading-tight tracking-tight md:text-2xl">
          {copy.footLead}
          <em className="text-muted-foreground">{copy.footEm}</em>
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="lg" asChild>
            <a href={ctaAlta.href}>{ctaAlta.label}</a>
          </Button>
          <Button size="lg" variant="ghost" className="border-control-border" asChild>
            <a href={productHref}>{copy.secondaryCta}</a>
          </Button>
        </div>
      </div>
    </motion.div>
  </motion.section>
);

export default Boletin;
