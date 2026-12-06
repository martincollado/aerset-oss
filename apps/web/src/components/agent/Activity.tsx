// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * LO QUE SE VE MIENTRAS EL ASISTENTE TRABAJA.
 *
 * ## HAY DOS COPIAS DE ESTE FICHERO Y ES DELIBERADO
 *
 * La otra vive en la otra web y son la misma pantalla; lo que impide que se
 * separen es `packages/shared-domain/tests/test_activity_twins.py`, que cruza
 * los CUERPOS de sus funciones. Es la forma de `maplibre-comun.ts` /
 * `maplibre-panel.ts`, y por la misma razón MEDIDA: un `.tsx` en `packages/`
 * **no resuelve `react`** —comprobado el 2026-09-17: `astro check` contesta
 * «Cannot find module 'react'», porque la resolución sube por directorios desde
 * el fichero y ahí arriba no hay ningún `node_modules` con React—. Aliasarlo
 * contra el árbol de la otra aplicación ataría la imagen de una al lock de la
 * otra, que es justo lo que aquel fichero ya rechazó.
 *
 * Lo que SÍ se comparte de verdad es `@agent-ui` (`activity-core.ts`): la
 * aritmética, que no importa nada y es lo único de aquí que puede equivocarse
 * EN SILENCIO. El marcado se mira.
 *
 * Del encargo del dueño del 2026-09-17: «algo parecido a lo que tengo contigo,
 * que veo qué haces en cada momento, cuánto tiempo llevas haciendo cosas … unas
 * animaciones de que hay acción en el agente».
 *
 * Tres piezas y cada una contesta una pregunta distinta:
 *
 * - `Rotor` — ¿está vivo? Un dron visto desde arriba con las cuatro hélices
 *   girando. Es la única animación, y existe porque un texto que no cambia no
 *   distingue «pensando» de «colgado».
 * - `Activity` — ¿qué está haciendo, y desde cuándo? El cronómetro del turno y
 *   la lista de consultas, cada una con su estado y lo que tardó.
 * - `ActivitySummary` — lo que queda DESPUÉS, plegado: «3 consultas · 4,1 s».
 *   Porque una lista de pasos que se queda abierta convierte una transcripción
 *   de diez turnos en un muro, y lo que hizo el agente hace cinco preguntas no
 *   es lo que alguien está mirando.
 *
 * ## El cronómetro lo lleva el CLIENTE y no el servidor
 *
 * Los `ms` de un paso los mide quien lo ejecutó, que es el único que puede; el
 * tiempo TRANSCURRIDO lo cuenta esta pantalla, porque es un reloj que corre
 * mientras nadie manda nada — y un servidor que lo mandara tendría que emitir un
 * latido por segundo para decir algo que el navegador ya sabe.
 *
 * ## `prefers-reduced-motion` apaga el giro y NO el componente
 *
 * Con el movimiento reducido las hélices se quedan quietas y lo que dice que hay
 * trabajo es el cronómetro, que sigue subiendo. La regla de `DESIGN.md`: se
 * enseña menos, nunca algo distinto.
 */

import { type ActivityCopy, applyCall, elapsed, type Step, took } from '@agent-ui';
import type { ReactNode } from 'react';
import { useEffect, useState } from 'react';

export type { ActivityCopy, Step };
export { applyCall, elapsed, took };

/**
 * Un cronómetro vivo desde `startedAt`. `null` lo para y lo deja donde estaba.
 *
 * **Doscientos cincuenta milisegundos, y el número cambió con la décima.**
 * Mientras `elapsed` llevaba un decimal hacían falta cien —se movía diez veces
 * por segundo—; desde que cuenta en enteros (2026-09-18) lo único que hay que
 * acotar es CUÁNDO se ve el salto, y el intervalo no está alineado con el
 * reloj: con mil, un turno que empieza a mitad de segundo enseña cada número
 * hasta 999 ms tarde. Un cuarto de segundo deja ese error donde no se nota y
 * repinta cuatro veces por cambio en vez de diez.
 *
 * Se para solo en cuanto `startedAt` es `null`, así que un turno terminado no
 * deja un intervalo corriendo por cada mensaje de la transcripción.
 */
export function useElapsed(startedAt: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (startedAt === null) return;
    setNow(Date.now());
    const tick = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(tick);
  }, [startedAt]);
  return startedAt === null ? 0 : Math.max(0, now - startedAt);
}

/**
 * UN DRON VISTO DESDE ARRIBA, con las cuatro hélices girando.
 *
 * Dibujado y no un `animate-spin` sobre un icono redondo, porque lo segundo es
 * el spinner de cualquier sitio y esto es un producto de drones: la marca está
 * en la composición (`DESIGN.md`), y aquí la composición es el aparato con el
 * que vuela quien está mirando.
 *
 * Las hélices son dos elipses cruzadas por rotor y giran a velocidades
 * ligeramente distintas — un dron real no tiene los cuatro motores en fase, y
 * cuatro giros idénticos se leen como una rueda. Las diagonales opuestas van en
 * sentidos contrarios, que es como vuela de verdad.
 *
 * `transform-box: fill-box` es obligatorio: sin él, `transform-origin` en un
 * `<g>` de SVG se resuelve contra el lienzo y las hélices orbitan alrededor del
 * centro del dron en vez de girar sobre su eje. Se ve raro y no da ningún error.
 */
export function Rotor({
  spinning = true,
  className = '',
}: {
  spinning?: boolean;
  className?: string;
}) {
  // Orden: las dos diagonales, para que los sentidos opuestos queden cruzados.
  const arms: { cx: number; cy: number; secs: number; reverse: boolean }[] = [
    { cx: 4.5, cy: 4.5, secs: 0.55, reverse: false },
    { cx: 13.5, cy: 13.5, secs: 0.62, reverse: false },
    { cx: 13.5, cy: 4.5, secs: 0.5, reverse: true },
    { cx: 4.5, cy: 13.5, secs: 0.68, reverse: true },
  ];
  return (
    <svg
      viewBox="0 0 18 18"
      className={`h-[1.05em] w-[1.05em] shrink-0 ${className}`}
      aria-hidden="true"
      focusable="false"
    >
      <title>rotor</title>
      {/* Los brazos y el cuerpo: quietos siempre, porque lo que gira es la hélice. */}
      <g stroke="currentColor" strokeWidth="1.1" strokeLinecap="round" opacity="0.55">
        <line x1="6.4" y1="6.4" x2="11.6" y2="11.6" />
        <line x1="11.6" y1="6.4" x2="6.4" y2="11.6" />
      </g>
      <circle cx="9" cy="9" r="1.7" fill="currentColor" opacity="0.75" />
      {arms.map((arm) => (
        <g
          key={`${arm.cx}-${arm.cy}`}
          style={{
            transformBox: 'fill-box',
            transformOrigin: 'center',
            animation: spinning
              ? `aerset-rotor ${arm.secs}s linear infinite${arm.reverse ? ' reverse' : ''}`
              : undefined,
          }}
        >
          {/* Dos palas cruzadas. Achatadas a propósito: una circunferencia
              girando no se ve girar, y el punto entero es que se vea. */}
          <ellipse cx={arm.cx} cy={arm.cy} rx="3.1" ry="0.8" fill="currentColor" opacity="0.9" />
          <ellipse cx={arm.cx} cy={arm.cy} rx="0.8" ry="3.1" fill="currentColor" opacity="0.5" />
        </g>
      ))}
    </svg>
  );
}

/**
 * Los `@keyframes` del rotor, una vez por página.
 *
 * Van en un `<style>` propio y no en el `global.css` de cada web por lo que
 * este paquete existe: una animación definida en dos hojas es una animación que
 * se corrige en una. El bloque es idempotente — el mismo nombre declarado dos
 * veces es la misma animación — así que montar dos asistentes en una página no
 * rompe nada.
 *
 * **La media query va DENTRO**: el que pide menos movimiento no puede depender
 * de que cada aplicación se acuerde de apagarlo.
 */
export function RotorStyle() {
  return (
    <style>{`
@keyframes aerset-rotor { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  [style*="aerset-rotor"] { animation: none !important; }
}
`}</style>
  );
}

function Mark({ state }: { state: Step['state'] }) {
  if (state === 'running') return <Rotor className="text-muted-foreground" />;
  if (state === 'failed')
    return (
      <span aria-hidden="true" className="text-destructive font-mono leading-none">
        ✕
      </span>
    );
  return (
    <span aria-hidden="true" className="text-ok font-mono leading-none">
      ✓
    </span>
  );
}

/**
 * LO QUE ESTÁ PASANDO AHORA. Se pinta mientras el turno corre y desaparece con él.
 *
 * `label` traduce el nombre de una herramienta a algo que una persona lee; lo
 * pasa cada aplicación porque el estudio es bilingüe y el panel no. Un nombre
 * que ese mapa no conoce se enseña TAL CUAL en vez de esconderse: una consulta
 * sin nombre sigue siendo una consulta, y un hueco donde hay trabajo es la
 * mentira que todo esto viene a quitar.
 */
export function Activity({
  steps,
  startedAt,
  copy,
  label,
}: {
  steps: Step[];
  /** `Date.now()` de cuando empezó el turno. `null` lo congela. */
  startedAt: number | null;
  copy: ActivityCopy;
  label: (name: string) => string;
}) {
  const ms = useElapsed(startedAt);
  return (
    <div className="border-border bg-muted/40 rounded-lg border px-3 py-2">
      <p className="text-muted-foreground flex items-center gap-2 font-mono text-[0.65rem] tracking-widest uppercase">
        <Rotor spinning={startedAt !== null} />
        <span className="flex-1 truncate">{steps.length ? copy.working : copy.thinking}</span>
        {/* `tabular-nums` o el cronómetro baila de ancho con cada décima. */}
        {/* `role="timer"` y no un `<span>` pelado: es el rol que admite
            un nombre accesible, y sin él un lector de pantalla lee «4,1 s»
            sin decir de qué. */}
        <span role="timer" className="tabular-nums" aria-label={copy.busyLabel}>
          {elapsed(ms)}
        </span>
      </p>
      {steps.length > 0 && (
        <ul className="mt-2 space-y-1">
          {steps.map((step) => (
            <li key={step.id} className="flex items-center gap-2 text-sm">
              <Mark state={step.state} />
              <span
                className={
                  step.state === 'running'
                    ? 'flex-1 truncate'
                    : 'text-muted-foreground flex-1 truncate'
                }
              >
                {label(step.name)}
                {step.state === 'failed' ? ` · ${copy.failed}` : ''}
              </span>
              {step.ms > 0 && (
                <span className="text-muted-foreground font-mono text-[0.65rem] tabular-nums">
                  {took(step.ms)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * LO QUE QUEDA DESPUÉS: una línea plegada que se puede abrir.
 *
 * `<details>` y no un estado de React, porque sin JavaScript sigue abriéndose y
 * porque el navegador ya sabe hacerlo — la regla de `Isla.astro` aplicada a un
 * detalle de cromo.
 *
 * No se pinta cuando el turno no consultó nada: «0 consultas» es ruido debajo de
 * cada respuesta, y la ausencia de la línea ya dice que no miró nada.
 */
export function ActivitySummary({
  steps,
  copy,
  label,
  children,
}: {
  steps: Step[];
  copy: ActivityCopy;
  label: (name: string) => string;
  /** Lo que va debajo de la lista, si la aplicación quiere añadir algo. */
  children?: ReactNode;
}) {
  if (!steps.length) return null;
  // `took` y no `elapsed`: el total de un turno rápido son milisegundos, y
  // `elapsed` los redondea a «0,0 s» — que al lado de una consulta que SÍ
  // ocurrió se lee como que no ocurrió. Visto en el navegador el
  // 2026-09-17: «1 CONSULTA · 0,0 S» sobre una lectura de 8 ms.
  const total = steps.reduce((sum, step) => sum + step.ms, 0);
  return (
    <details className="group mt-1.5">
      <summary className="text-muted-foreground hover:text-foreground flex cursor-pointer list-none items-center gap-1.5 font-mono text-[0.65rem] tracking-widest uppercase transition-colors">
        <span aria-hidden="true" className="inline-block transition-transform group-open:rotate-90">
          ›
        </span>
        {`${steps.length} ${steps.length === 1 ? copy.calls.one : copy.calls.many} · ${took(total)}`}
      </summary>
      <ul className="mt-1.5 space-y-1 pl-3.5">
        {steps.map((step) => (
          <li key={step.id} className="text-muted-foreground flex items-center gap-2 text-sm">
            <Mark state={step.state} />
            <span className="flex-1 truncate">{label(step.name)}</span>
            {step.ms > 0 && (
              <span className="font-mono text-[0.65rem] tabular-nums">{took(step.ms)}</span>
            )}
          </li>
        ))}
      </ul>
      {children}
    </details>
  );
}
