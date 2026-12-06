// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * El asistente, contado con preguntas reales.
 *
 * Es el bloque `oracle` del template: se escribe la pregunta sola, aparece el
 * plan y luego la respuesta. Las tres preguntas son de las que se hacen de
 * verdad antes de volar, y las tres enseñan la MISMA frontera que respeta el
 * producto: el motor decide qué papeleo hace falta —eso es determinista y
 * auditable— y el asistente explica y cita. Si discrepan, manda el motor.
 *
 * Las barras son días: de plazo en la primera, de citas en la segunda y de
 * margen hasta caducar en la tercera. Números pequeños y comparables, que es
 * para lo que sirve una barra.
 *
 * ## La segunda consulta CITA, y por eso su respuesta no viene del catálogo
 *
 * Decisión del dueño del 2026-08-20 (issue #226): **el pasaje se queda en
 * castellano en todos los idiomas, y la prosa inglesa de alrededor lo dice.** Es
 * el precedente de la #218 —un pasaje se cita en el idioma en que lo publicó su
 * autoridad— aplicado donde muerde: traducirlo daría una frase legible que
 * ningún regulador escribió, justo debajo de un rótulo que dice «citando fuente
 * y vigencia». `test_i18n_frontier.py` rechaza esa cadena en el catálogo, que es
 * el guardia funcionando; vive en `lib/quotations.ts` y entra por IMPORT y no
 * por propiedad, para que no se confunda con la copia. Las tres etiquetas de su
 * gráfica son referencias («RD 1036/2017») y viajan con ella por lo mismo.
 */

import { motion, useInView, useReducedMotion, type Variants } from 'motion/react';
import { useEffect, useRef, useState } from 'react';

import type { ProductAssistantMessages, ProductExchange } from '@/lib/i18n/messages';
import { OPEN_CATEGORY_CEILING } from '@/lib/quotations';
import { cn } from '@/lib/utils';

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

const CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789!@#$%&*+-=_';

/**
 * Las tres consultas de ejemplo, construidas con la copia.
 *
 * La segunda toma su respuesta y sus fuentes de `lib/quotations.ts`: es la que
 * cita, y una cita no es copia. El tamaño del corpus se cita también, así que
 * entra por parámetro y no escrito a mano.
 */
const intercambios = (
  copy: ProductAssistantMessages,
  fragmentos: string | null,
): readonly ProductExchange[] => [
  copy.askWhatIsNeeded,
  {
    prompt: copy.askHowHigh.prompt,
    plan: fragmentos ? `CORPUS · ${fragmentos}${copy.sourcesPlanCounted}` : copy.askHowHigh.plan,
    answer: OPEN_CATEGORY_CEILING.text,
    // Las barras son CITAS por fuente, y su número es el dibujo.
    bars: OPEN_CATEGORY_CEILING.sources.map((label, i) => ({
      label,
      value: 3 - i,
      bad: false,
    })),
  },
  copy.askWhatExpires,
];

const Asistente = ({
  fragmentos = null,
  copy,
}: {
  fragmentos?: string | null;
  copy: ProductAssistantMessages;
}) => {
  const EXCHANGES = intercambios(copy, fragmentos);
  const sectionRef = useRef<HTMLElement>(null);
  const inView = useInView(sectionRef, { once: true, amount: 0.25 });

  return (
    <motion.section
      ref={sectionRef}
      variants={container}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-100px' }}
      className="section-padding container"
    >
      <motion.div
        variants={fadeUp}
        className="text-meta text-muted-foreground mb-10 flex items-center border-b pb-4 md:mb-14 lg:mb-20"
      >
        <span className="flex flex-1 items-center gap-2">
          <span className="bg-foreground inline-block size-1.5 animate-pulse rounded-full" />
          {copy.metaLive}
        </span>
        <span className="hidden md:inline">{copy.metaMiddle}</span>
        <span className="flex-1 text-end">{copy.metaRight}</span>
      </motion.div>

      <motion.div variants={fadeUp} className="mb-10 max-w-5xl md:mb-14 lg:mb-20">
        <h2 className="text-4xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-[5.5rem]">
          {copy.headingLead}
          <em className="text-muted-foreground">{copy.headingEm}</em>
          <sup className="text-muted-foreground ml-1 align-super text-base md:text-xl lg:text-2xl">
            *
          </sup>
        </h2>

        <p className="text-meta text-muted-foreground mt-4 max-w-md md:mt-6">
          <span className="font-display text-base font-bold text-red-500">*</span> {copy.footnote}
          {/* Solo lo pinta el idioma que tiene algo que explicar: en castellano
              la página y el pasaje hablan la misma lengua y esto va vacío. */}
          {copy.assistantAsPublished && <span> {copy.assistantAsPublished}</span>}
        </p>
      </motion.div>

      <div className="space-y-4">
        {EXCHANGES.map((ex, i) => (
          <Exchange
            key={ex.prompt}
            exchange={ex}
            copy={copy}
            index={i}
            start={inView}
            delayMs={i * 2200}
          />
        ))}
      </div>
    </motion.section>
  );
};

type Phase = 'idle' | 'typing' | 'scrambling' | 'answering' | 'done';

type ExchangeProps = {
  exchange: ProductExchange;
  copy: ProductAssistantMessages;
  index: number;
  start: boolean;
  delayMs: number;
};

const Exchange = ({ exchange, copy, index, start, delayMs }: ExchangeProps) => {
  const [phase, setPhase] = useState<Phase>('idle');
  const [promptText, setPromptText] = useState('');
  const [planText, setPlanText] = useState('');
  const reduced = useReducedMotion();

  useEffect(() => {
    if (!start) return;
    if (reduced) {
      const timer = setTimeout(() => {
        setPromptText(exchange.prompt);
        setPlanText(exchange.plan);
        setPhase('done');
      }, delayMs);
      return () => clearTimeout(timer);
    }

    const timers: ReturnType<typeof setTimeout>[] = [];
    const intervals: ReturnType<typeof setInterval>[] = [];

    timers.push(
      setTimeout(() => {
        setPhase('typing');
        let i = 0;
        const typeInt = setInterval(() => {
          i++;
          setPromptText(exchange.prompt.slice(0, i));
          if (i >= exchange.prompt.length) {
            clearInterval(typeInt);

            timers.push(
              setTimeout(() => {
                setPhase('scrambling');
                const target = exchange.plan;
                let iter = 0;
                const maxIter = 18;
                const scrambleInt = setInterval(() => {
                  iter++;
                  const resolved = Math.floor((iter / maxIter) * target.length);
                  const scrambled = target
                    .split('')
                    .map((ch, idx) => {
                      if (idx < resolved) return ch;
                      if (ch === '') return '';
                      if (ch === '·') return '·';
                      return CHARS[Math.floor(Math.random() * CHARS.length)];
                    })
                    .join('');
                  setPlanText(scrambled);
                  if (iter >= maxIter) {
                    clearInterval(scrambleInt);
                    setPlanText(target);
                    timers.push(setTimeout(() => setPhase('answering'), 180));
                    timers.push(setTimeout(() => setPhase('done'), 900));
                  }
                }, 50);
                intervals.push(scrambleInt);
              }, 180),
            );
          }
        }, 22);
        intervals.push(typeInt);
      }, delayMs),
    );

    return () => {
      for (const t of timers) clearTimeout(t);
      for (const i of intervals) clearInterval(i);
    };
  }, [start, delayMs, exchange.prompt, exchange.plan, reduced]);

  const showAnswer = phase === 'answering' || phase === 'done';

  return (
    <motion.article
      className="bg-card relative border"
      initial={{ opacity: 0, y: 20 }}
      animate={start ? { opacity: 1, y: 0 } : { opacity: 0, y: 20 }}
      transition={{
        duration: 0.7,
        delay: delayMs / 1000 - 0.3,
        ease: [0.16, 1, 0.3, 1],
      }}
    >
      <div className="text-meta text-muted-foreground flex items-center justify-between border-b px-4 py-2.5 md:px-6">
        <span className="flex items-center gap-2">
          <span
            className={cn(
              'inline-block size-1.5 rounded-full',
              phase === 'done' ? 'bg-foreground' : 'bg-foreground animate-pulse',
            )}
          />
          {`${copy.queryPrefix}${index + 1}`}
        </span>
        <span className="hidden md:inline">{copy.windowNote}</span>
        <span>
          {phase === 'typing' && copy.phaseTyping}
          {phase === 'scrambling' && copy.phaseAsking}
          {phase === 'answering' && copy.phaseAnswering}
          {phase === 'done' && copy.phaseDone}
          {phase === 'idle' && copy.phaseQueued}
        </span>
      </div>

      <div className="flex items-start gap-3 px-4 py-4 md:px-6">
        <span className="text-muted-foreground shrink-0 pt-0.5 font-mono text-xs">?</span>
        <p className="text-foreground font-mono text-sm leading-relaxed md:text-base">
          {promptText}
          {phase === 'typing' && (
            <span
              aria-hidden
              className="bg-foreground ml-0.5 inline-block h-[1em] w-[0.6ch] translate-y-[2px] animate-pulse"
            />
          )}
        </p>
      </div>

      {(phase === 'scrambling' || phase === 'answering' || phase === 'done') && (
        <div className="flex items-start gap-3 border-t px-4 py-3 md:px-6">
          <span className="text-meta text-muted-foreground shrink-0 pt-0.5">{copy.planLabel}</span>
          <p
            className={cn(
              'font-mono text-xs leading-relaxed md:text-sm',
              phase === 'scrambling' ? 'text-muted-foreground' : 'text-foreground',
            )}
          >
            {planText}
          </p>
        </div>
      )}

      {/* grid-rows 0fr↔1fr is the transform-only equivalent of height: 0↔auto — */}
      {/* GPU-friendly and avoids layout thrash from re-measuring auto height. */}
      <div
        className={cn(
          'grid overflow-hidden border-t transition-[grid-template-rows,opacity] duration-500 ease-[cubic-bezier(0.16,1,0.3,1)]',
          showAnswer ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0',
        )}
      >
        <div className="min-h-0 space-y-5 px-4 py-5 md:px-6 md:py-6">
          <div className="flex items-start gap-3">
            <span className="text-meta text-muted-foreground shrink-0 pt-0.5">
              {copy.answerLabel}
            </span>
            <p className="font-display text-xl leading-snug tracking-tight md:text-2xl">
              {exchange.answer}
            </p>
          </div>

          <ul className="space-y-2 pl-0 md:pl-8">
            {exchange.bars.map((row, i) => {
              const max = Math.max(...exchange.bars.map((r) => r.value));
              const pct = (row.value / max) * 100;
              return (
                <li key={row.label} className="flex items-center gap-3">
                  <span className="text-foreground w-32 shrink-0 font-mono text-xs md:w-44">
                    {row.label}
                  </span>
                  <span className="bg-muted relative h-3 flex-1 overflow-hidden">
                    <motion.span
                      initial={{ width: 0 }}
                      animate={showAnswer ? { width: `${pct}%` } : { width: 0 }}
                      transition={{
                        duration: 0.8,
                        delay: 0.2 + i * 0.1,
                        ease: [0.16, 1, 0.3, 1],
                      }}
                      className={cn(
                        'absolute inset-y-0 left-0',
                        row.bad ? 'bg-foreground' : 'bg-foreground/45',
                      )}
                    />
                  </span>
                  <span className="text-foreground w-16 shrink-0 text-right font-mono text-xs">
                    {row.value}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </motion.article>
  );
};

export default Asistente;
