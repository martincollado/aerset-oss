// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * Lo que hace la plataforma, en seis filas.
 *
 * Es el bloque `spec-images` del template Meridian: la tabla manda, la lámina
 * de la izquierda cambia al pasar por encima —y al hacer scroll en móvil—, y el
 * sello de la derecha es su cajetín de plano.
 *
 * Las ILUSTRACIONES SON CAPTURAS REALES del estudio. En una página que tiene
 * que explicar qué hacemos, un dibujo bonito de algo que no existe es la forma
 * más rápida de que alguien se dé de alta y se sienta engañado.
 *
 * **Y por eso son lo ÚNICO de la portada que no se traduce (issue #226).** El
 * mockup del hero es ficción y su copia viaja por propiedad; estos seis `.webp`
 * son fotos de un producto que se sirve en castellano, así que se quedan como
 * están y lo que se traduce es su rótulo. Traducir la captura anunciaría una
 * pantalla que no existe, que es exactamente el argumento por el que el primer
 * lote de la fase de páginas dejó esta portada fuera.
 */

import {
  AnimatePresence,
  motion,
  useScroll,
  useSpring,
  useTransform,
  type Variants,
} from 'motion/react';
import { useEffect, useRef, useState } from 'react';

import { MeridianFrame } from '@/components/layout/meridian-frame';
import type { HomeCapabilitiesMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

const EASE = [0.16, 1, 0.3, 1] as const;
const DURATION = { base: 0.8 } as const;
const STAGGER = { section: 0.08, row: 0.06 } as const;

const sectionOrchestration: Variants = {
  hidden: {},
  visible: {
    transition: { staggerChildren: STAGGER.section, delayChildren: 0.05 },
  },
};

const listOrchestration: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: STAGGER.row } },
};

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: DURATION.base, ease: EASE },
  },
};

const fadeIn: Variants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { duration: DURATION.base, ease: EASE },
  },
};

const VIEWPORT = { once: true, margin: '-100px' } as const;

type SpecKey = 'A' | 'B' | 'C' | 'D' | 'E' | 'F';

type SpecRow = {
  key: SpecKey;
  label: string;
  value: string;
  detail: string;
  image: string;
};

const KEYS: SpecKey[] = ['A', 'B', 'C', 'D', 'E', 'F'];

/** Lo que citan dos de las filas, ya formateado. `null` = hoy no se sabe. */
export type CapabilityFigures = {
  aerodromos: string;
  areasProtegidas: string;
  corpusDocumentos: string;
};

// Las seis capturas entran por `?url` en vez de vivir en `public/`, y NO es un
// cambio de bytes: ya eran WebP desde la oleada 84c. Lo que cambia es la
// dirección — medido contra producción el 2026-09-14, todo lo de `public/` sale
// con `cache-control: public, max-age=0`, así que Cloud CDN no lo guarda y
// estos 178 KB volvían a pedirse al pod en cada visita a `/` y a `/producto`.
// Bajo `/_astro/` salen con huella e `immutable`.
import shotAsistente from '@/assets/producto/asistente.webp?url';
import shotAviso from '@/assets/producto/aviso.webp?url';
import shotEquipo from '@/assets/producto/equipo.webp?url';
import shotMapa from '@/assets/producto/mapa.webp?url';
import shotNormativa from '@/assets/producto/normativa.webp?url';
import shotVolar from '@/assets/producto/volar.webp?url';

/**
 * Las capturas, en el orden de las filas. NO son copia y no se traducen: son
 * fotos del estudio, que se sirve en castellano.
 */
const IMAGES: Record<SpecKey, string> = {
  A: shotVolar,
  B: shotMapa,
  C: shotNormativa,
  D: shotAviso,
  E: shotEquipo,
  F: shotAsistente,
};

// Las filas se construyen CON las cifras porque dos de ellas las citan. Escritas
// a mano envejecen en silencio: el catálogo crece y la web sigue contando lo de
// hace seis meses. La frase de alrededor sale del catálogo y el número de la
// base, que es la misma división que hace `printLimit` en `/precios`.
const rows = (copy: HomeCapabilitiesMessages, cifras: CapabilityFigures | null): SpecRow[] => [
  { key: 'A', ...copy.where, image: IMAGES.A },
  {
    key: 'B',
    label: copy.airspace.label,
    value: cifras
      ? `${cifras.aerodromos}${copy.airspaceCountMiddle}${cifras.areasProtegidas}${copy.airspaceCountEnd}`
      : copy.airspace.value,
    detail: copy.airspace.detail,
    image: IMAGES.B,
  },
  { key: 'C', ...copy.filings, image: IMAGES.C },
  { key: 'D', ...copy.alerts, image: IMAGES.D },
  { key: 'E', ...copy.production, image: IMAGES.E },
  {
    key: 'F',
    label: copy.assistant.label,
    value: copy.assistant.value,
    detail: `${cifras ? `${cifras.corpusDocumentos}${copy.assistantDocsPrefix}` : ''}${copy.assistant.detail}`,
    image: IMAGES.F,
  },
];

const useIsMobile = () => {
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 767px)');
    const onChange = () => setIsMobile(mq.matches);
    onChange();
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return isMobile;
};

const useRafScroll = (callback: () => void, enabled = true) => {
  const callbackRef = useRef(callback);
  useEffect(() => {
    callbackRef.current = callback;
  });
  useEffect(() => {
    if (!enabled) return;
    let rafId = requestAnimationFrame(() => callbackRef.current());
    const onScroll = () => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => callbackRef.current());
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
      cancelAnimationFrame(rafId);
    };
  }, [enabled]);
};

const Capacidades = ({
  cifras = null,
  copy,
}: {
  cifras?: CapabilityFigures | null;
  copy: HomeCapabilitiesMessages;
}) => {
  const SPEC_ROWS = rows(copy, cifras);
  const [active, setActive] = useState<SpecKey | null>(null);
  const isMobile = useIsMobile();
  const sectionRef = useRef<HTMLElement>(null);
  const figureRef = useRef<HTMLElement>(null);
  const rowRefs = useRef<Partial<Record<SpecKey, HTMLDivElement>>>({});

  const { scrollYProgress } = useScroll({
    target: sectionRef,
    offset: ['start end', 'end start'],
  });
  const progress = useSpring(scrollYProgress, {
    stiffness: 140,
    damping: 30,
    mass: 0.3,
  });
  const headlineParallax = useTransform(progress, [0, 1], [60, -60]);

  useRafScroll(() => {
    const figure = figureRef.current;
    const figureBottom = figure ? Math.max(0, figure.getBoundingClientRect().bottom) : 0;
    let activeKey: SpecKey | null = null;
    let smallestValidTop = Infinity;
    for (const key of KEYS) {
      const el = rowRefs.current[key];
      if (!el) continue;
      const top = el.getBoundingClientRect().top;
      if (top >= figureBottom && top < smallestValidTop) {
        smallestValidTop = top;
        activeKey = key;
      }
    }
    if (activeKey) {
      setActive((prev) => (prev === activeKey ? prev : activeKey));
    }
  }, isMobile);

  const activeRow = SPEC_ROWS.find((r) => r.key === active) ?? SPEC_ROWS[0];

  return (
    <motion.section
      ref={sectionRef}
      className="relative"
      variants={sectionOrchestration}
      initial="hidden"
      whileInView="visible"
      viewport={VIEWPORT}
    >
      <div className="section-padding container">
        <div className="grid grid-cols-1 items-start gap-10 md:grid-cols-[1fr_auto] md:gap-16">
          <motion.h2
            variants={fadeIn}
            style={{ y: headlineParallax, willChange: 'transform' }}
            className="text-4xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-[5.5rem]"
          >
            {copy.headingLead}
            <em className="text-muted-foreground">{copy.headingEm}</em>
          </motion.h2>
          <Stamp copy={copy.stamp} />
        </div>

        <div className="mt-10 flex flex-col gap-12 md:mt-14 md:grid md:grid-cols-[0.95fr_1.05fr] md:gap-16 lg:mt-20 lg:gap-24">
          {/* On desktop the figure SHARES the row with a six-row list that is
              far taller than it. Stretched to that height with
              `justify-between`, it left the caption at the bottom and a blank
              block the size of the picture in between. Sized to its content
              and sticky, the picture travels with the row being hovered. */}
          <figure
            ref={figureRef}
            className="group/fig sticky top-16 z-20 flex flex-col gap-4 md:top-28 md:z-auto md:self-start md:gap-6"
          >
            <motion.div variants={fadeUp}>
              <MeridianFrame borderWidth={8} radius={0}>
                <div className="bg-card relative aspect-[4/3] overflow-hidden">
                  <AnimatePresence mode="wait">
                    <motion.div
                      key={activeRow.image}
                      initial={{ opacity: 0, scale: 1.05 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.98 }}
                      transition={{ duration: 0.5, ease: EASE }}
                      className="absolute inset-0"
                    >
                      <img
                        src={activeRow.image}
                        alt={`${activeRow.label} — ${copy.imageAltSuffix}`}
                        // `object-contain`: la captura se ve ENTERA. Con `cover`
                        // —lo que traía el template para sus ilustraciones— se
                        // ampliaba un trozo y no se leía la pantalla.
                        className="absolute inset-0 size-full object-contain"
                        sizes="(max-width: 768px) 100vw, 45vw"
                      />
                    </motion.div>
                  </AnimatePresence>
                  <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-center bg-gradient-to-t from-black/60 to-transparent pt-10 pb-3">
                    <AnimatePresence mode="wait">
                      <motion.span
                        key={activeRow.key}
                        initial={{ opacity: 0, y: 8, filter: 'blur(8px)' }}
                        animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                        exit={{ opacity: 0, y: -8, filter: 'blur(8px)' }}
                        transition={{ duration: 0.4, ease: EASE }}
                        className="font-mono text-base font-bold tracking-widest text-white/80 uppercase drop-shadow-lg md:text-lg"
                      >
                        {activeRow.label}
                      </motion.span>
                    </AnimatePresence>
                  </div>
                </div>
              </MeridianFrame>
            </motion.div>
            <motion.figcaption
              variants={fadeUp}
              className="text-meta text-muted-foreground group-hover/fig:text-foreground flex items-baseline justify-between border-b pb-3 transition-colors duration-300"
            >
              <span>{copy.figcaption}</span>
              <span className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className={cn(
                    'bg-foreground size-1 rounded-full transition-opacity duration-300',
                    active ? 'opacity-100' : 'opacity-0',
                  )}
                />
                {active ? `${active} — ${activeRow.label}` : copy.hoverHint}
              </span>
            </motion.figcaption>
          </figure>

          <motion.dl
            variants={listOrchestration}
            className="relative divide-y border-y md:grid md:grid-rows-6"
            onPointerLeave={!isMobile ? () => setActive(null) : undefined}
          >
            {SPEC_ROWS.map((row) => (
              <motion.div key={row.key} variants={fadeUp}>
                <SpecTableRow
                  row={row}
                  active={active}
                  onHover={setActive}
                  isMobile={isMobile}
                  rowRef={(el) => {
                    if (el) rowRefs.current[row.key] = el;
                    else delete rowRefs.current[row.key];
                  }}
                />
              </motion.div>
            ))}
          </motion.dl>
        </div>
      </div>
    </motion.section>
  );
};

type SpecTableRowProps = {
  row: SpecRow;
  active: SpecKey | null;
  onHover: (key: SpecKey | null) => void;
  isMobile: boolean;
  rowRef: (el: HTMLDivElement | null) => void;
};

const SpecTableRow = ({ row, active, onHover, isMobile, rowRef }: SpecTableRowProps) => {
  const isActive = active === row.key;
  const isDimmed = active !== null && !isActive;

  const handlePointerEnter = isMobile ? undefined : () => onHover(row.key);

  return (
    <motion.div
      ref={rowRef}
      onPointerEnter={handlePointerEnter}
      animate={{ opacity: isDimmed ? 0.4 : 1 }}
      transition={{ duration: 0.25, ease: 'easeOut' }}
      className="relative flex h-full min-h-36 cursor-pointer items-center md:min-h-24"
    >
      <motion.span
        aria-hidden="true"
        className="from-foreground/[0.035] via-foreground/[0.01] pointer-events-none absolute inset-0 origin-left bg-gradient-to-r to-transparent"
        initial={false}
        animate={{ scaleX: isActive ? 1 : 0 }}
        transition={{ type: 'spring', stiffness: 260, damping: 28 }}
      />

      <div className="relative grid w-full grid-cols-[2.5rem_1fr] items-baseline gap-6 py-5 md:grid-cols-[3rem_8rem_1fr]">
        <motion.dt
          className={cn(
            'font-display ml-2 text-2xl leading-none transition-colors duration-200',
            isActive ? 'text-foreground' : 'text-muted-foreground',
          )}
          animate={{ scale: isActive ? 1.85 : 1 }}
          transition={{ type: 'spring', stiffness: 300, damping: 22 }}
          style={{ transformOrigin: 'left bottom' }}
        >
          {row.key}.
        </motion.dt>

        <span
          className={cn(
            'text-meta hidden transition-colors duration-200 md:block',
            isActive ? 'text-foreground' : 'text-muted-foreground',
          )}
        >
          {row.label}
        </span>
        <dd className="space-y-1">
          <span className="text-meta text-muted-foreground mb-1 block md:hidden">{row.label}</span>
          <span className="block text-lg leading-snug tracking-tight text-balance md:text-xl">
            {row.value}
          </span>
          <span className="text-muted-foreground block text-xs leading-relaxed md:text-sm">
            {row.detail}
          </span>
        </dd>
      </div>
    </motion.div>
  );
};

const Stamp = ({ copy }: { copy: HomeCapabilitiesMessages['stamp'] }) => (
  <motion.div
    variants={fadeUp}
    whileHover={{
      y: -2,
      transition: { type: 'spring', stiffness: 300, damping: 22 },
    }}
    className="group/stamp border-foreground/20 hover:border-foreground/50 hidden border p-4 transition-colors duration-200 select-none md:block md:min-w-56"
  >
    <div className="text-meta text-muted-foreground group-hover/stamp:text-foreground flex items-center justify-between border-b pb-2 transition-colors duration-200">
      <span>§ LL / 01</span>
      <span>Rev A</span>
    </div>
    <dl className="text-meta text-muted-foreground mt-2 space-y-1">
      <div className="flex items-baseline justify-between">
        <dt>{copy.issued}</dt>
        <dd className="text-foreground">2026.08</dd>
      </div>
      <div className="flex items-baseline justify-between">
        <dt>{copy.scale}</dt>
        <dd className="text-foreground">1 : 1</dd>
      </div>
      <div className="flex items-baseline justify-between">
        <dt>{copy.sheet}</dt>
        <dd className="text-foreground">1 / 1</dd>
      </div>
    </dl>
  </motion.div>
);

export default Capacidades;
