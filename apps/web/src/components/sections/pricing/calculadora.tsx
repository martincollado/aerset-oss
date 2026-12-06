// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { useMemo, useState } from 'react';

import { Button } from '@/components/ui/button';
import type { CalculatorMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * «¿Qué plan me toca?» — la calculadora de `/precios` (issue #104).
 *
 * ## Qué se portó, y por qué NO es la calculadora de presupuesto de Meridian
 *
 * La issue pedía traer `quote.tsx` de la plantilla Meridian. Ese fichero **no
 * está en el registro de bloques**: `pnpm dlx shadcn@latest search @shadcnblocks
 * -q quote` devuelve 222 resultados y todos son testimonios (una «quote» es una
 * cita, no un presupuesto), y `view @shadcnblocks/quote` / `meridian` /
 * `meridian-quote` contestan «not found» — vive dentro de la plantilla, igual
 * que vivía `ledger.tsx`. Lo más cercano que sí publica el registro es
 * `pricing33`, que se abrió entero para comprobarlo: son filas de complementos
 * con **el importe escrito dentro del fichero** («$39 / mes por quitar la marca
 * de agua»). O sea las dos cosas que aquí no pueden pasar — un modelo de coste
 * por complemento que este producto no tiene, y un precio en el árbol, que
 * sería el quinto sitio donde el precio puede mentir.
 *
 * Cuarto desenlace igual seguido —`bento` (#100), `team` (#114),
 * `timeline`/`data table` (#113)— y por el mismo motivo de fondo: el catálogo es
 * de VENTA y lo que hace falta aquí es un control. Así que la sección se compone
 * a mano con el kit, y del billete de al lado (`ledger.tsx`) se conserva lo que
 * sí se puede conservar, que es el registro: monoespaciada versal, filetes de un
 * pelo, el gris como caballo de batalla y ni un color.
 *
 * ## La forma: «¿qué plan me toca?», no «¿cuánto me sale?»
 *
 * Una calculadora de presupuesto suma líneas: tantos usuarios × tanto, tanto
 * consumo × tanto. **Aquí no hay nada que sumar y no puede haberlo**:
 * `planes.ts` publica «Coste por miembro: 0 €» y «Alta: 0 €» en los cuatro
 * billetes, y las funciones de IA van por cupo mensual del plan, no por uso
 * facturado. Una calculadora que sumase produciría una cifra que Stripe no cobra
 * — que es exactamente lo que la issue prohíbe.
 *
 * Lo que sí es una pregunta de verdad, y la que trae a alguien a esta página, es
 * **cuál de los cuatro peldaños le toca**. Así que se marca lo que se necesita y
 * se contesta con el peldaño MÁS BARATO que cabe, con su precio de Stripe.
 *
 * ## Las tres propiedades que la hacen honesta
 *
 * 1. **No conoce ni un número.** Los topes, las puertas, los cupos, los nombres
 *    y los importes llegan como propiedades, calculados en el frontmatter por
 *    `planCalculator` (`lib/planes.ts`), que los lee de la MISMA tabla
 *    que pinta la comparativa de debajo y del MISMO catálogo de Stripe que pone
 *    el precio en los billetes. Esta isla no importa `planes.ts` —no podría: eso
 *    lee `astro:env/server`— y **no hace ni una petición**, que además es lo que
 *    exige la CSP (`connect-src 'self'`, regla de la #183). Aquí solo hay
 *    comparaciones sobre lo recibido.
 * 2. **Las PREGUNTAS también se derivan de la tabla.** Los tramos de «¿cuántas
 *    personas?» son los topes de miembros que hay en la tabla, no unos números
 *    elegidos: ver `planCalculator`. El día que #63 vuelva a mover un
 *    tope, la pregunta se mueve con él.
 * 3. **Lo que viene marcado de fábrica es lo más barato.** Todas las respuestas
 *    empiezan en el tramo más pequeño y todas las puertas en «No», así que sin
 *    tocar nada la recomendación es el plan Gratis. Una calculadora cuyo estado
 *    inicial recomienda un plan de pago no es una calculadora, es un escaparate.
 *
 * ## Y lo que NO hace
 *
 * - **No pinta ningún cupo mensual como pregunta.** «¿Cuántas consultas al
 *   asistente vas a hacer al mes?» no la puede contestar nadie que todavía no ha
 *   usado el producto, así que preguntarlo sería fabricar una respuesta. Lo que
 *   se hace es lo contrario: el cupo del plan recomendado se IMPRIME en la
 *   ficha, con la cifra tal y como está escrita en la tabla.
 * - **No recalcula la oferta de fundadores.** El descuento lo aplica Stripe al
 *   crear la sesión de pago; aquí solo se dice que sigue abierta, con los mismos
 *   tres estados que la página de arriba (con cifra / sin cifra / ausente) y sin
 *   inventar nunca un «quedan 25».
 * - **No decide qué es de pago comparando el plan con un literal.** No hay ni un
 *   `'FREE'` en este fichero, a propósito: eso es la issue #65 y lo caza
 *   `test_plan_capabilities_web.py`.
 *
 * Sin JavaScript la isla se sirve con sus respuestas por defecto y la
 * recomendación que les corresponde, y los controles no responden. **No se
 * pierde ni un dato**: la afirmación completa es la tabla de debajo, y esto solo
 * es el atajo para llegar a una de sus filas — que es la condición que este
 * repositorio le pone a cualquier isla (#183).
 */

/** Lo que se puede marcar en una pregunta. */
export type QuestionOption = {
  etiqueta: string;
  /**
   * Un tramo de volumen (`15` = «hasta quince»), `null` = «más de lo que hay en
   * la tabla», o el sí/no de una puerta.
   *
   * **`null` y nunca `Infinity`**: las propiedades de una isla cruzan la
   * frontera Astro→React serializadas, y el infinito no sobrevive a ese viaje —
   * llegaría como `null` de todas formas, pero por accidente y sin que nadie lo
   * hubiera decidido.
   */
  valor: number | null | boolean;
};

export type Question = {
  /** La columna de la tabla de límites a la que pregunta. */
  clave: string;
  /** El MISMO rótulo que lleva esa fila en la comparativa de debajo. */
  etiqueta: string;
  nota?: string;
  /** `volumen` = «cuántos»; `puerta` = «lo quiero / no lo quiero». */
  tipo: 'volumen' | 'puerta';
  opciones: readonly QuestionOption[];
};

export type PlanCalculado = {
  clave: string;
  nombre: string;
  tagline: string;
  /** Por columna de volumen: el tope, o `null` cuando no lo tiene. */
  topes: Readonly<Record<string, number | null>>;
  /** Por columna de puerta: si el plan la abre. */
  puertas: Readonly<Record<string, boolean>>;
  /** Ya formateados por `euros()`, o «—» cuando Stripe no se pudo leer. */
  precioMes: string;
  precioAnio: string;
  /** El ahorro de pagar por año. `null` cuando falta alguno de los dos precios. */
  ahorroAnual: string | null;
  /** Lo que se cuenta por mes en ese plan, con la cifra tal cual la escribe la tabla. */
  cupos: readonly { etiqueta: string; valor: string; nota?: string }[];
  /**
   * El MISMO destino y el MISMO rótulo que lleva su billete, para que no haya
   * dos puertas distintas al mismo plan — durante la beta cerrada las dos van a
   * la lista de espera, y el día que se abra las dos irán al alta.
   *
   * **La `variant` no viaja**: allí distingue el peldaño recomendado del resto y
   * aquí solo hay uno, que además es LA acción de la ficha. La jerarquía es de
   * quien compone la pantalla, no del dato.
   */
  cta?: { label: string; href?: string };
};

export type OfferOnTheCard = {
  activa: boolean;
  total: number | null;
  quedan: number | null;
};

type CalculadoraProps = {
  preguntas: readonly Question[];
  /**
   * La copia de la sección, resuelta en el servidor (issue #226).
   *
   * Por PROPIEDAD y sin importar el catálogo, igual que el billete de al lado:
   * una isla que lo importa arrastra `es.ts` y `en.ts` enteros al navegador. Lo
   * que NO viaja aquí son los rótulos de las preguntas ni los de los tramos:
   * esos los resuelve `planCalculator`, porque salen de la misma tabla que pinta
   * la comparativa de debajo y tienen que ser la misma palabra.
   */
  copy: CalculatorMessages;
  /**
   * El rótulo de la tabla de debajo, para que el aviso sin JavaScript pueda
   * NOMBRARLA. Llega aparte y no dentro de `copy` a propósito: es la MISMA
   * cadena que pinta esa sección (`pricing.tableKicker`), y una copia suya
   * dentro del bloque de la calculadora se separaría el día que alguien
   * renombre la sección — y el aviso mandaría a un sitio que ya no se llama así.
   */
  tableKicker: string;
  /** En el orden de la escalera: el primero que cabe es el que se recomienda. */
  planes: readonly PlanCalculado[];
  /** La oferta de fundadores tal cual la publica la API, o `null` si no se pudo leer. */
  oferta?: OfferOnTheCard | null;
  /** A dónde escribir cuando ningún peldaño llega. Llega como propiedad para no
   *  tener una segunda copia de la dirección de contacto. */
  contacto: string;
  className?: string;
};

type Answers = Record<string, number | null | boolean>;

/** ¿Cabe lo marcado dentro de este plan? */
function cabe(plan: PlanCalculado, pregunta: Question, respuesta: Answers[string]): boolean {
  if (pregunta.tipo === 'puerta') {
    // Marcar «No» no descarta a nadie: quien no lo necesita puede estar en
    // cualquier peldaño, también en los que lo traen.
    return respuesta !== true || plan.puertas[pregunta.clave] === true;
  }
  const cap = plan.topes[pregunta.clave];
  if (cap === null) return true;
  if (typeof respuesta !== 'number') return false;
  return cap >= respuesta;
}

const Calculadora = ({
  preguntas,
  copy,
  tableKicker,
  planes,
  oferta,
  contacto,
  className = 'section-padding',
}: CalculadoraProps) => {
  const iniciales = useMemo<Answers>(
    () => Object.fromEntries(preguntas.map((p) => [p.clave, p.opciones[0]?.valor ?? null])),
    [preguntas],
  );
  const [respuestas, setRespuestas] = useState<Answers>(iniciales);

  const recomendado = useMemo(
    () => planes.find((plan) => preguntas.every((p) => cabe(plan, p, respuestas[p.clave]))) ?? null,
    [planes, preguntas, respuestas],
  );

  return (
    <section className={cn('container', className)}>
      {/* El numeral es identidad (DESIGN.md), así que viaja con la sección y no
          con la página: esta isla se coloca en un sitio concreto de `/precios`.
          Va entre llaves porque en JSX una barra doble suelta se lee como un
          comentario y desaparecería de la pantalla sin dar ningún error. */}
      <p className="text-meta text-muted-foreground">{`// 02 · ${copy.kicker}`}</p>
      <h2 className="font-display mt-4 max-w-2xl text-3xl leading-[0.95] tracking-tight text-balance md:text-5xl">
        {copy.heading}
      </h2>
      <p className="text-muted-foreground mt-6 max-w-2xl text-sm leading-relaxed">{copy.lead}</p>
      <p className="text-meta-xs text-muted-foreground mt-3 max-w-2xl">{copy.sourceNote}</p>

      <div className="mt-10 grid gap-10 lg:grid-cols-[1fr_22rem] lg:items-start lg:gap-12">
        <div>
          <noscript>
            <p className="border-border text-muted-foreground mb-8 border-l pl-4 text-sm leading-relaxed">
              {`${copy.noscriptBefore} `}
              <span className="font-mono">{`// 03 · ${tableKicker}`}</span>
              {copy.noscriptAfter}
            </p>
          </noscript>

          <div className="grid gap-x-10 gap-y-7 sm:grid-cols-2">
            {preguntas.map((pregunta) => (
              <fieldset key={pregunta.clave} className="min-w-0">
                <legend className="text-meta text-muted-foreground mb-2.5">
                  {pregunta.etiqueta}
                  {pregunta.nota && <span className="ml-2 normal-case">{pregunta.nota}</span>}
                </legend>
                <div className="flex flex-wrap gap-2">
                  {pregunta.opciones.map((opcion) => {
                    const marcada = respuestas[pregunta.clave] === opcion.valor;
                    return (
                      <button
                        key={opcion.etiqueta}
                        type="button"
                        aria-pressed={marcada}
                        onClick={() =>
                          setRespuestas((previas) => ({
                            ...previas,
                            [pregunta.clave]: opcion.valor,
                          }))
                        }
                        // `.btn-line` y no `<Button>`: el botón de Meridian monta
                        // un <canvas> con un shader WebGL detrás de cada variante
                        // con relleno, y aquí hay treinta y tantas opciones en
                        // pantalla. El de abajo, que es uno, sí es el de la marca.
                        className={cn(
                          'btn-line',
                          marcada &&
                            'border-foreground bg-foreground text-background hover:bg-foreground hover:text-background',
                        )}
                      >
                        {opcion.etiqueta}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            ))}
          </div>
        </div>

        <Card
          plan={recomendado}
          copy={copy}
          oferta={oferta}
          contacto={contacto}
          /* El plan de arriba del todo: cuando nada cabe, es el que se queda
             corto, y nombrarlo es lo que convierte un «no» en una salida. */
          ultimo={planes[planes.length - 1] ?? null}
        />
      </div>
    </section>
  );
};

/**
 * La ficha del resultado.
 *
 * Sin plan NO se pinta un plan de mentira ni un botón: se dice que ningún
 * peldaño llega y se manda a Soporte, que es lo que hace el resto del producto
 * cuando no hay a dónde subir (`QuotaExceeded.upgradable`, `PlanNotice`).
 */
const Card = ({
  plan,
  copy,
  oferta,
  contacto,
  ultimo,
}: {
  plan: PlanCalculado | null;
  copy: CalculatorMessages;
  oferta?: OfferOnTheCard | null;
  contacto: string;
  ultimo: PlanCalculado | null;
}) => (
  <div className="border-border bg-card rounded-lg border p-6 md:p-7">
    <p className="text-meta text-muted-foreground">{copy.resultKicker}</p>

    {plan ? (
      <>
        <p className="font-display mt-4 text-4xl tracking-tight">{plan.nombre}</p>
        <p className="text-muted-foreground mt-2 text-sm leading-relaxed">{plan.tagline}</p>

        <dl className="border-border mt-6 space-y-2 border-t pt-5 font-mono text-xs">
          <div className="flex items-baseline justify-between gap-4">
            <dt className="text-muted-foreground">{copy.perMonth}</dt>
            <dd className="text-foreground tabular-nums">{plan.precioMes}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-4">
            <dt className="text-muted-foreground">{copy.perYear}</dt>
            <dd className="text-foreground tabular-nums">{plan.precioAnio}</dd>
          </div>
          {/* Sin los dos importes no hay ahorro que afirmar, y no se escribe
              ninguno: es la regla de la oferta de fundadores llevada aquí. */}
          {plan.ahorroAnual && (
            <div className="flex items-baseline justify-between gap-4">
              <dt className="text-muted-foreground">{copy.annualSaving}</dt>
              <dd className="text-foreground tabular-nums">{plan.ahorroAnual}</dd>
            </div>
          )}
        </dl>

        {plan.cupos.length > 0 && (
          <>
            <p className="text-meta text-muted-foreground mt-6">{copy.monthlyAllowance}</p>
            <dl className="mt-3 space-y-2 font-mono text-xs">
              {plan.cupos.map((cupo) => (
                <div key={cupo.etiqueta} className="flex items-baseline justify-between gap-4">
                  <dt className="text-muted-foreground">{cupo.etiqueta}</dt>
                  <dd className="text-foreground text-right tabular-nums">
                    {cupo.valor}
                    {cupo.nota && (
                      <span className="text-muted-foreground block font-sans">{cupo.nota}</span>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </>
        )}

        <LiveOffer oferta={oferta} copy={copy} />

        {plan.cta?.href && (
          <div className="mt-7">
            <Button asChild size="lg" className="w-full">
              <a href={plan.cta.href}>{plan.cta.label}</a>
            </Button>
          </div>
        )}

        <p className="text-meta-xs text-muted-foreground mt-5">{copy.finePrint}</p>
      </>
    ) : (
      <>
        <p className="font-display mt-4 text-3xl leading-tight tracking-tight">
          {copy.noStepHeading}
        </p>
        <p className="text-muted-foreground mt-3 text-sm leading-relaxed">
          {`${copy.noStepBefore}${
            ultimo ? `: ${ultimo.nombre} ${copy.noStepHighestAfter}` : ''
          }${copy.noStepAfter}`}
        </p>
        <p className="mt-5 font-mono text-xs">
          <a href={`mailto:${contacto}`} className="text-foreground underline underline-offset-4">
            {contacto}
          </a>
        </p>
      </>
    )}
  </div>
);

/**
 * La oferta de fundadores, con los tres estados de `/precios` (issue #175).
 *
 * Con cifra, sin cifra y ausente. **No se recalcula ningún importe**: el
 * descuento lo aplica Stripe al crear la sesión de pago, así que aquí se dice
 * que sigue abierta y el número que se pinta —cuando lo hay— es el que contó
 * Stripe, nunca uno deducido.
 */
const LiveOffer = ({
  oferta,
  copy,
}: {
  oferta?: OfferOnTheCard | null;
  copy: CalculatorMessages;
}) => {
  if (!oferta?.activa) return null;
  const hasCounter = typeof oferta.quedan === 'number' && typeof oferta.total === 'number';
  return (
    <p className="border-border text-muted-foreground mt-6 border-l pl-4 text-xs leading-relaxed">
      {copy.offerBefore}
      {hasCounter ? (
        <>
          {copy.offerSeatsBefore}
          <span className="text-foreground font-mono">
            {`${oferta.quedan}${copy.offerSeatsMiddle}${oferta.total}`}
          </span>
          {copy.offerSeatsAfter}
        </>
      ) : (
        '.'
      )}
    </p>
  );
};

export default Calculadora;
