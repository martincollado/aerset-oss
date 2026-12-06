// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * Las tres superficies del producto, con el diorama del template Meridian.
 *
 * Es su bloque `scene`: los tres mockups viven en el hero y, al bajar, cada uno
 * vuela a su ficha con una línea de tiempo fijada al scroll. Los mockups son
 * los que ya teníamos —panel, traza del motor y aviso—, así que lo que se porta
 * es la coreografía, no el contenido.
 *
 * Su copia y la de los tres mockups bajan por PROPIEDAD desde la #226: son
 * islas, y una isla que importa el catálogo se lleva `es.ts` y `en.ts` enteros
 * al paquete del navegador.
 *
 * **Trae GSAP con él, y es la única parte de la web que lo usa.** Se instaló en
 * vez de rehacerlo con `motion` porque esto es una línea de tiempo fijada con
 * `scrub` y posiciones medidas: reescribirla es fácil de hacer «parecido» y muy
 * difícil de hacer igual. Al ser `client:visible` y vivir solo en /producto, el
 * peso no toca la portada.
 */

import { useGSAP } from '@gsap/react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { motion, type Variants } from 'motion/react';
import { useEffect, useRef, useState } from 'react';

import { DottedBackdrop } from '@/components/layout/dotted-backdrop';
import Console from '@/components/mockups/dashboard';
import LogStream from '@/components/mockups/log-stream';
import WatchAlert from '@/components/mockups/watch-alert';
import { Button } from '@/components/ui/button';
import { useMediaQuery } from '@/hooks/use-media-query';
import type {
  DashboardMessages,
  LogStreamMessages,
  ProductSpecimen,
  ProductSurfacesMessages,
  WatchAlertMessages,
} from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

if (typeof window !== 'undefined') {
  gsap.registerPlugin(useGSAP, ScrollTrigger);
}

const EASE = [0.16, 1, 0.3, 1] as const;

/**
 * El panel encuadrado.
 *
 * `Console` es el panel del estudio entero: no tiene alto —mide lo que midan
 * sus tablas, 2.301 px— y por dentro no baja de 657 px de ancho. En el hero da
 * igual porque la sección lo recorta, pero en la ficha no lo recortaba nadie:
 * la ficha medía 2.910 px de alto y el panel se salía por el borde derecho.
 *
 * Aquí se enseña por una ventana de proporción fija, con el panel dibujado a su
 * ancho real y reducido para que quepa ENTERO. Recortarlo a lo ancho sería
 * peor que reducirlo: se vería media aplicación y parecería un fallo.
 *
 * **La ventana lleva `dark` y eso NO es decoración (issue #215).** `Console` se
 * pinta con tokens desde esa issue; en el hero hereda el `.dark` de la sección,
 * y aquí no hay ninguno, así que lo pone la ventana — el mismo patrón que el
 * pie, `CtaFinal` y los dos recuadros de esta misma página. `bg-card` es
 * exactamente el gris que la ventana ya tenía: `neutral-900` es `--card` en
 * oscuro, `#171717` los dos.
 */
const PANEL_WIDTH = 660;

/** El numeral del cajetín. Es identidad (`DESIGN.md`) y no se traduce. */
const numeral = (i: number) => String(i + 1).padStart(2, '0');

/** Las cifras del cajetín. Vienen del servidor: ver `lib/stats.ts`. */
export type SurfaceFigures = { value: string; label: string }[];

const ConsoleInWindow = ({ copy }: { copy: DashboardMessages }) => {
  const marco = useRef<HTMLDivElement>(null);
  const [escala, setEscala] = useState(1);

  useEffect(() => {
    const el = marco.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setEscala(e.contentRect.width / PANEL_WIDTH));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <div
      ref={marco}
      className="dark bg-card text-foreground relative aspect-[440/540] overflow-hidden rounded-sm shadow-2xl"
    >
      <div
        className="absolute top-0 left-0 origin-top-left"
        style={{ width: PANEL_WIDTH, transform: `scale(${escala})` }}
      >
        <Console copy={copy} />
      </div>
      {/* el panel se corta por abajo: el degradado evita que parezca un recorte. */}
      <div className="from-card pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t to-transparent" />
    </div>
  );
};

/**
 * Las tres fichas, construidas CON la copia y con la cifra de reglas.
 *
 * La cifra ENTRA POR PARÁMETRO, igual que en `Capacidades` y en `Asistente`:
 * estaba escrita a mano («10 reglas») y el cajetín de arriba, dos secciones
 * antes, ya pinta ese mismo número leyéndolo de la base. Dos sitios con el mismo
 * dato y uno solo vivo es el envejecimiento en silencio que esta web ya ha
 * decidido evitar en todas partes. Sin API se dice la frase sin número, que
 * sigue siendo cierta — y esa frase es la que trae el catálogo.
 */
const especimenes = (
  copy: ProductSurfacesMessages,
  reglas: string | null,
): readonly ProductSpecimen[] =>
  copy.specimens.map((s, i) =>
    i === 1 && reglas
      ? {
          ...s,
          metricValue: `${reglas}${copy.engineMetricSuffix}`,
          metricLabel: copy.engineMetricLabelCounted,
        }
      : s,
  );

const heroContainer: Variants = {
  initial: {},
  animate: { transition: { staggerChildren: 0.08, delayChildren: 0.1 } },
};

const fadeUp: Variants = {
  initial: { opacity: 0, y: 24 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.8, ease: EASE } },
};

const Superficies = ({
  cifras = [],
  ctaAlta,
  reglas = null,
  copy,
  dashboard,
  logStream,
  watchAlert,
  isPageHeading = false,
}: {
  cifras?: SurfaceFigures;
  ctaAlta: { label: string; href: string };
  reglas?: string | null;
  copy: ProductSurfacesMessages;
  dashboard: DashboardMessages;
  logStream: LogStreamMessages;
  watchAlert: WatchAlertMessages;
  /**
   * Whether this section's opening headline is the PAGE's `h1`.
   *
   * Defaults to `false`, which keeps the argument written below the fold: a
   * reusable section cannot decide it is the title of wherever it gets mounted.
   * What it can do is take the answer from the page that mounts it — and on
   * `/producto` the answer is yes, because this section is the first thing on
   * it, so the five `h2` it contributed used to precede that page's `h1`.
   *
   * Only the TAG moves. The classes are untouched, so nothing changes on screen.
   */
  isPageHeading?: boolean;
}) => {
  const HeroHeading = isPageHeading ? 'h1' : 'h2';
  const SPECIMENS = especimenes(copy, reglas);
  const sceneRef = useRef<HTMLDivElement>(null);

  const consoleRef = useRef<HTMLDivElement>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const watchRef = useRef<HTMLDivElement>(null);

  const consoleHeroSlot = useRef<HTMLDivElement>(null);
  const logHeroSlot = useRef<HTMLDivElement>(null);
  const watchHeroSlot = useRef<HTMLDivElement>(null);

  const consoleFocalSlot = useRef<HTMLDivElement>(null);
  const logFocalSlot = useRef<HTMLDivElement>(null);
  const watchFocalSlot = useRef<HTMLDivElement>(null);

  const { isAtLeast, ready } = useMediaQuery();
  const isDesktop = isAtLeast('lg');

  useGSAP(
    () => {
      if (!ready) return;

      // top-align (not center) — width-scaling can make the mockup taller than its slot; pair with origin-top wrapper.
      const fit = (target: HTMLElement, slot: HTMLElement) => {
        const slotR = slot.getBoundingClientRect();
        const targetR = target.getBoundingClientRect();
        return {
          x: slotR.left + slotR.width / 2 - (targetR.left + targetR.width / 2),
          y: slotR.top - targetR.top,
          scale: slotR.width / targetR.width,
        };
      };
      const dur = (a: number, b: number) => Math.max(0.001, b - a);

      gsap.utils.toArray<HTMLElement>('.js-specimen-copy').forEach((el) => {
        gsap.from(el, {
          autoAlpha: 0,
          y: 24,
          duration: 0.8,
          ease: 'expo.out',
          scrollTrigger: {
            trigger: el,
            start: 'top 75%',
            toggleActions: 'play none none reverse',
          },
        });
      });

      const consoleEl = consoleRef.current;
      const logEl = logRef.current;
      const watchEl = watchRef.current;
      const heroSection = sceneRef.current?.querySelector<HTMLElement>('.js-hero-section');
      const briefPanels = gsap.utils.toArray<HTMLElement>('.js-brief-panel');
      const heroSlots = [consoleHeroSlot.current, logHeroSlot.current, watchHeroSlot.current];
      const focalSlots = [consoleFocalSlot.current, logFocalSlot.current, watchFocalSlot.current];

      if (
        !consoleEl ||
        !logEl ||
        !watchEl ||
        !heroSection ||
        briefPanels.length !== 3 ||
        heroSlots.some((s) => !s) ||
        focalSlots.some((s) => !s)
      ) {
        return;
      }

      const mockups = [consoleEl, logEl, watchEl];

      // killed and rebuilt on each ScrollTrigger refresh with fresh measurements.
      let timelines: gsap.core.Timeline[] = [];

      const build = () => {
        timelines.forEach((tl) => {
          tl.kill();
        });
        timelines = [];

        // critical: clear any prior transform from a previous build, otherwise
        // getBoundingClientRect() inside fit() reads the already-translated
        // position and computes a delta of ~0 → gsap.set then *removes* the
        // transform and the mockup jumps back to its natural mid-page slot.
        gsap.set(mockups, { clearProps: 'transform' });

        const heroStates = mockups.map((m, i) => fit(m, heroSlots[i]!));

        // match focal width to stage width so scale stays 1× — mockups have pixel-locked heights and would overflow on width-only scaling.
        mockups.forEach((m, i) => {
          const w = m.getBoundingClientRect().width;
          focalSlots[i]!.style.maxWidth = `${w}px`;
        });

        const focalStates = mockups.map((m, i) => fit(m, focalSlots[i]!));

        const heroBox = heroSection.getBoundingClientRect();
        const heroTopDoc = heroBox.top + window.scrollY;
        const heroH = heroBox.height;
        const briefDoc = briefPanels.map((p) => p.getBoundingClientRect().top + window.scrollY);
        const vh = window.innerHeight;

        const m_heroExit = heroH;
        const m_b01Entry = briefDoc[0]! - vh - heroTopDoc;
        const m_b01Settled = briefDoc[0]! - vh / 2 - heroTopDoc;
        const m_b02Entry = briefDoc[1]! - vh - heroTopDoc;
        const m_b02Settled = briefDoc[1]! - vh / 2 - heroTopDoc;
        const m_b03Entry = briefDoc[2]! - vh - heroTopDoc;
        const m_b03Settled = briefDoc[2]! - vh / 2 - heroTopDoc;

        mockups.forEach((m, i) => {
          gsap.set(m, heroStates[i]!);
        });

        // Console: hero → stage → focal_01 (then natural scroll carries it off).
        timelines.push(
          gsap
            .timeline({
              defaults: { ease: 'none' },
              scrollTrigger: {
                trigger: heroSection,
                start: 'top top',
                endTrigger: briefPanels[1]!,
                end: 'top center',
                scrub: 1,
              },
            })
            .to(consoleEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(0, m_heroExit),
            })
            .to(consoleEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(m_heroExit, m_b01Entry),
            })
            .to(consoleEl, {
              ...focalStates[0]!,
              duration: dur(m_b01Entry, m_b01Settled),
            })
            .to(consoleEl, {
              ...focalStates[0]!,
              duration: dur(m_b01Settled, m_b02Settled),
            }),
        );

        // Log: hero → stage → fade out → focal_02 (fades back in for brief 02).
        timelines.push(
          gsap
            .timeline({
              defaults: { ease: 'none' },
              scrollTrigger: {
                trigger: heroSection,
                start: 'top top',
                endTrigger: briefPanels[2]!,
                end: 'top center',
                scrub: 1,
              },
            })
            .to(logEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(0, m_heroExit),
            })
            .to(logEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(m_heroExit, m_b01Entry),
            })
            .to(logEl, {
              autoAlpha: 0,
              duration: dur(m_b01Entry, m_b01Settled),
            })
            .to(logEl, {
              autoAlpha: 0,
              duration: dur(m_b01Settled, m_b02Entry),
            })
            .to(logEl, {
              ...focalStates[1]!,
              autoAlpha: 1,
              duration: dur(m_b02Entry, m_b02Settled),
            })
            .to(logEl, {
              ...focalStates[1]!,
              duration: dur(m_b02Settled, m_b03Settled),
            }),
        );

        // Watch: hero → stage → fade out → focal_03 (last brief, settles there).
        timelines.push(
          gsap
            .timeline({
              defaults: { ease: 'none' },
              scrollTrigger: {
                trigger: heroSection,
                start: 'top top',
                endTrigger: briefPanels[2]!,
                end: 'top center',
                scrub: 1,
              },
            })
            .to(watchEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(0, m_heroExit),
            })
            .to(watchEl, {
              x: 0,
              y: 0,
              scale: 1,
              duration: dur(m_heroExit, m_b01Entry),
            })
            .to(watchEl, {
              autoAlpha: 0,
              duration: dur(m_b01Entry, m_b01Settled),
            })
            .to(watchEl, {
              autoAlpha: 0,
              duration: dur(m_b01Settled, m_b03Entry),
            })
            .to(watchEl, {
              ...focalStates[2]!,
              autoAlpha: 1,
              duration: dur(m_b03Entry, m_b03Settled),
            }),
        );
      };

      build();

      // rebuild on refresh so new triggers replace old ones during the same ScrollTrigger refresh cycle.
      ScrollTrigger.addEventListener('refreshInit', build);

      // hard refresh races GSAP setup ahead of webfont load AND the hero's
      // motion fadeUp (0.8s y:24→0). Re-measure once both have settled so the
      // cached hero/focal positions match the laid-out DOM.
      let cancelled = false;
      const refresh = () => {
        if (!cancelled) ScrollTrigger.refresh();
      };
      if (typeof document !== 'undefined' && 'fonts' in document) {
        document.fonts.ready.then(refresh);
      }
      const settleTimer = window.setTimeout(refresh, 1000);

      return () => {
        cancelled = true;
        window.clearTimeout(settleTimer);
        ScrollTrigger.removeEventListener('refreshInit', build);
        timelines.forEach((tl) => {
          tl.kill();
        });
      };
    },
    { scope: sceneRef, dependencies: [ready, isDesktop] },
  );

  return (
    <div ref={sceneRef} className="relative overflow-x-hidden">
      <motion.section
        initial="initial"
        animate="animate"
        variants={heroContainer}
        className="js-hero-section hero-padding relative overflow-hidden"
      >
        <DottedBackdrop opacity={0.04} />

        <div className="container">
          <motion.div
            variants={fadeUp}
            className="text-meta text-muted-foreground flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b pb-4"
          >
            <span className="text-foreground flex items-center gap-2">
              <span className="bg-foreground size-1.5 animate-pulse rounded-full" />§{' '}
              {copy.metaLive}
            </span>
            <span className="hidden md:inline">{copy.metaMiddle}</span>
            <span className="ml-auto">{copy.metaRight}</span>
          </motion.div>

          <div className="mt-10 grid gap-4 md:mt-14 md:gap-12 lg:mt-20 lg:grid-cols-[1fr_1.1fr] lg:items-center lg:gap-24">
            <motion.div variants={fadeUp} className="flex flex-col">
              {/* El nivel lo decide la PAGINA (`isPageHeading`) y nunca esta
                  seccion: una seccion reutilizable no puede decidir que ella es
                  el titulo de donde la metan. El tamano se lo dan las clases, que
                  son las mismas en los dos casos — un `h1` se puede pintar
                  pequeno y un `h2` grande, asi que mover la etiqueta no mueve un
                  pixel. */}
              <HeroHeading className="text-5xl leading-[1.05] tracking-tight text-balance md:text-7xl md:leading-[0.95] lg:text-8xl">
                {copy.headingLead}
                <em className="text-muted-foreground">{copy.headingEm}</em>
              </HeroHeading>
              <p className="text-muted-foreground mt-6 max-w-md text-base leading-relaxed md:mt-8 md:text-lg">
                {copy.lead}
              </p>
              <div className="mt-8 flex flex-wrap items-center gap-3 md:mt-10">
                <Button size="lg" asChild>
                  <a href={ctaAlta.href}>{ctaAlta.label}</a>
                </Button>
                <Button variant="ghost" size="lg" className="border-control-border" asChild>
                  <a href="#superficies">{copy.seeAllCta}</a>
                </Button>
              </div>
            </motion.div>

            {/* No fadeUp here — slots inside are invisible (measurement-only),
                and y:24→0 motion would leave GSAP's getBoundingClientRect()
                reading a transformed y until 0.8s after mount, which races
                webfont load on hard refresh and shifts cached hero positions. */}
            <div className="relative mx-auto h-[400px] w-full max-w-[600px] lg:h-[560px]">
              <div
                aria-hidden
                className="from-foreground/10 pointer-events-none absolute inset-0 -z-10 bg-radial-[ellipse_at_50%_50%] to-transparent to-65% blur-3xl"
              />

              <div
                ref={consoleHeroSlot}
                className="invisible absolute top-0 left-0 w-full origin-top-left scale-[0.7] lg:scale-[0.8]"
              >
                <Console copy={dashboard} />
              </div>
              <div
                ref={logHeroSlot}
                className="invisible absolute top-10 right-0 w-full origin-top-right scale-[0.7] lg:top-13 lg:-right-13"
              >
                <LogStream copy={logStream} />
              </div>
              <div
                ref={watchHeroSlot}
                className="invisible absolute top-3/5 left-1/2 origin-center -translate-x-1/2 -translate-y-1/2 scale-50 lg:scale-[0.6]"
              >
                <WatchAlert copy={watchAlert} />
              </div>
            </div>
          </div>

          {cifras.length > 0 && (
            <motion.dl
              variants={fadeUp}
              className="mt-10 grid grid-cols-2 border-y md:mt-14 md:grid-cols-4 lg:mt-20"
            >
              {cifras.map((f, i) => (
                <div
                  key={f.label}
                  className={cn(
                    'py-6 not-first:border-l md:py-10',
                    i < 2 && 'border-b md:border-b-0',
                  )}
                >
                  <dt className="text-meta text-muted-foreground px-4 md:px-6">{f.label}</dt>
                  <dd className="font-display mt-3 px-4 text-5xl leading-none tracking-tighter md:px-6 md:text-6xl lg:text-7xl">
                    {f.value}
                  </dd>
                </div>
              ))}
            </motion.dl>
          )}
        </div>
      </motion.section>

      <section className="section-padding relative">
        <DottedBackdrop opacity={0.03} />

        <div className="container">
          <div className="text-meta text-muted-foreground flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b pb-4">
            <span className="text-foreground flex items-center gap-2">
              <span className="bg-foreground size-1.5 animate-pulse rounded-full" />§{' '}
              {copy.detailMetaLive}
            </span>
            <span className="hidden md:inline">{copy.detailMetaMiddle}</span>
            <span className="ml-auto">{copy.detailMetaRight}</span>
          </div>

          <div className="mt-10 grid grid-cols-1 items-end gap-6 md:mt-14 md:grid-cols-[1fr_auto] md:gap-16 lg:mt-20">
            <h2 className="text-4xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-[5.5rem]">
              {copy.detailHeadingLead}
              <em className="text-muted-foreground">{copy.detailHeadingEm}</em>
            </h2>
            <span className="text-meta text-muted-foreground hidden text-right md:block">
              {copy.figLines[0]}
              <br />
              {copy.figLines[1]}
              <br />
              {copy.figLines[2]}
            </span>
          </div>

          {ready && !isDesktop ? (
            <ul className="mt-10 flex flex-col gap-12">
              {copy.cards.map((card, i) => (
                <li
                  key={card.title}
                  className="flex flex-col gap-6 border-t pt-8 first:border-t-0 first:pt-0"
                >
                  <div
                    ref={i === 0 ? consoleRef : i === 1 ? logRef : watchRef}
                    className={cn(
                      'mx-auto w-full origin-top',
                      i === 0 && 'max-w-[440px]',
                      i === 1 && 'max-w-[360px]',
                      i === 2 && 'max-w-[287px]',
                    )}
                  >
                    {i === 0 ? (
                      <ConsoleInWindow copy={dashboard} />
                    ) : i === 1 ? (
                      <LogStream copy={logStream} />
                    ) : (
                      <WatchAlert copy={watchAlert} />
                    )}
                  </div>

                  <div className="flex flex-col">
                    <div className="text-meta text-muted-foreground flex items-center gap-2">
                      <span className="font-display text-foreground text-base tracking-tight">
                        № {numeral(i)}
                      </span>
                      <span className="bg-foreground/15 h-px flex-1" />
                      <span>{card.role}</span>
                    </div>
                    <div className="font-display mt-3 text-2xl leading-tight tracking-tight">
                      {card.title}
                    </div>
                    <p className="text-muted-foreground mt-3 text-base leading-relaxed">
                      {card.caption}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <>
              <div className="relative mt-14 grid grid-cols-3 items-center gap-8 lg:mt-20 lg:gap-16">
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-x-0 top-1/2 -z-10 -translate-y-1/2"
                >
                  <div className="bg-foreground/5 absolute inset-x-0 top-1/2 h-px -translate-y-1/2" />
                  <svg
                    aria-hidden="true"
                    className="text-foreground/10 block h-2 w-full"
                    preserveAspectRatio="none"
                  >
                    <defs>
                      <pattern
                        id="stage-ticks"
                        x="0"
                        y="0"
                        width="32"
                        height="8"
                        patternUnits="userSpaceOnUse"
                      >
                        <line x1="0" y1="0" x2="0" y2="8" stroke="currentColor" strokeWidth="1" />
                      </pattern>
                    </defs>
                    <rect width="100%" height="100%" fill="url(#stage-ticks)" />
                  </svg>
                </div>
                <div ref={consoleRef} className="mx-auto w-full max-w-[440px] origin-top">
                  <ConsoleInWindow copy={dashboard} />
                </div>
                <div ref={logRef} className="mx-auto w-full max-w-[348px] origin-top">
                  <LogStream copy={logStream} />
                </div>
                <div ref={watchRef} className="mx-auto w-full max-w-[327px] origin-top">
                  <WatchAlert copy={watchAlert} />
                </div>
              </div>

              <div className="mt-14 grid grid-cols-3 gap-12 border-t pt-6 lg:mt-20 lg:gap-16">
                {copy.cards.map((card, i) => (
                  <div key={card.title} className="flex flex-col">
                    <div className="text-meta text-muted-foreground flex items-center gap-2">
                      <span className="font-display text-foreground text-base tracking-tight">
                        № {numeral(i)}
                      </span>
                      <span className="bg-foreground/15 h-px flex-1" />
                      <span>{card.role}</span>
                    </div>
                    <div className="font-display mt-3 text-2xl leading-tight tracking-tight md:text-3xl">
                      {card.title}
                    </div>
                    <p className="text-muted-foreground mt-3 max-w-xs text-base leading-relaxed md:text-lg">
                      {card.caption}
                    </p>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </section>

      <section className="relative">
        {SPECIMENS.map((s, i) => (
          <SpecimenPanel
            key={s.headlineLead}
            s={s}
            num={numeral(i)}
            slotRef={i === 0 ? consoleFocalSlot : i === 1 ? logFocalSlot : watchFocalSlot}
            mockupKind={i === 0 ? 'console' : i === 1 ? 'log' : 'watch'}
            dashboard={dashboard}
            logStream={logStream}
            watchAlert={watchAlert}
          />
        ))}
      </section>
    </div>
  );
};

const SpecimenPanel = ({
  s,
  num,
  slotRef,
  mockupKind,
  dashboard,
  logStream,
  watchAlert,
}: {
  s: ProductSpecimen;
  num: string;
  slotRef: React.RefObject<HTMLDivElement | null>;
  mockupKind: 'console' | 'log' | 'watch';
  dashboard: DashboardMessages;
  logStream: LogStreamMessages;
  watchAlert: WatchAlertMessages;
}) => (
  <div id={`brief-${mockupKind}`} className="js-brief-panel relative scroll-mt-24">
    <DottedBackdrop opacity={0.025} />
    <div className="section-padding container flex h-full flex-col">
      <div className="mx-auto flex w-full flex-1 flex-col">
        <div className="js-specimen-copy">
          <div className="text-meta text-muted-foreground flex items-center gap-2">
            <span className="font-display text-foreground text-base tracking-tight">№ {num}</span>
            <span className="bg-foreground/15 h-px flex-1" />
            <span>{s.role}</span>
          </div>
          <h2 className="mt-6 text-4xl leading-[0.9] tracking-tighter text-balance md:mt-8 md:text-6xl lg:text-[8rem]">
            {s.headlineLead} <em className="text-muted-foreground">{s.headlineTail}</em>
          </h2>
        </div>

        <div className="mt-12 grid flex-1 gap-12 md:mt-16 lg:grid-cols-[1fr_1.4fr] lg:items-center lg:gap-24">
          <div className="js-specimen-copy order-2 flex flex-col lg:order-1">
            <p className="text-muted-foreground text-base leading-relaxed md:text-lg">{s.body}</p>

            <ul className="mt-8 space-y-3 border-t pt-6 md:mt-10">
              {s.bullets.map((b) => (
                <li key={b} className="text-meta text-muted-foreground flex items-start gap-3">
                  <span className="bg-foreground mt-1.5 size-1 shrink-0 rounded-full" />
                  <span className="leading-relaxed tracking-normal normal-case">{b}</span>
                </li>
              ))}
            </ul>

            <div className="mt-8 inline-flex items-baseline gap-3 self-start border-t pt-4 md:mt-10">
              <span className="font-display text-4xl leading-none tracking-tight tabular-nums md:text-5xl">
                {s.metricValue}
              </span>
              <span className="text-meta text-muted-foreground">{s.metricLabel}</span>
            </div>
          </div>

          {/* invisible slot — GSAP measures its rect to compute the travel transform. */}
          <div className="relative order-1 flex items-center justify-center lg:order-2">
            <div
              aria-hidden
              className="from-foreground/10 pointer-events-none absolute inset-0 -z-10 bg-radial-[ellipse_at_50%_50%] to-transparent to-65% blur-3xl"
            />
            <div aria-hidden className="w-full">
              <div ref={slotRef} className={cn('invisible mx-auto', FOCAL_WIDTHS[mockupKind])}>
                <FocalMockup
                  kind={mockupKind}
                  dashboard={dashboard}
                  logStream={logStream}
                  watchAlert={watchAlert}
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
);

// pixel caps (Watch is locked at 287×360 / 327×420 internally — face plus 7px button protrusion).
const FOCAL_WIDTHS = {
  console: 'w-full max-w-[420px] lg:max-w-[520px]',
  log: 'w-full max-w-[360px] lg:max-w-[420px]',
  watch: 'w-full max-w-[287px] lg:max-w-[380px]',
} as const;

const FocalMockup = ({
  kind,
  dashboard,
  logStream,
  watchAlert,
}: {
  kind: 'console' | 'log' | 'watch';
  dashboard: DashboardMessages;
  logStream: LogStreamMessages;
  watchAlert: WatchAlertMessages;
}) =>
  kind === 'console' ? (
    <ConsoleInWindow copy={dashboard} />
  ) : kind === 'log' ? (
    <LogStream copy={logStream} />
  ) : (
    <WatchAlert copy={watchAlert} />
  );

export default Superficies;
