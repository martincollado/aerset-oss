// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * LA ARITMÉTICA de la actividad del asistente. Sin React y SIN NINGÚN IMPORT.
 *
 * Está separada de `activity.tsx` por la razón de `packages/numbers`: un fichero
 * que no importa nada se ejecuta con `node --test` sin empaquetador, y esto es
 * lo único de la actividad que se puede equivocar EN SILENCIO — un paso que se
 * funde con otro, un cronómetro que se lee mal. Lo demás es marcado, y el
 * marcado se mira.
 *
 * `activity.tsx` lo reexporta, así que quien pinta importa de un solo sitio.
 */

/** Un paso: una consulta del agente, como la cuenta el evento `call`. */
export type Step = {
  /** El id de la llamada. Es la clave: un turno puede consultar lo mismo dos veces. */
  id: string;
  /** El nombre de la herramienta, tal cual lo manda el agente. */
  name: string;
  state: 'running' | 'done' | 'failed';
  /** Milisegundos, cuando terminó. `0` mientras corre. */
  ms: number;
};

export type ActivityCopy = {
  /** Lo que se lee mientras no hay ninguna consulta todavía. */
  thinking: string;
  /** El rótulo del bloque cuando ya hay consultas en marcha. */
  working: string;
  /**
   * El nombre de una consulta, en singular y en plural, para el plegado de
   * después («3 consultas · 4,1 s»).
   *
   * **DOS CADENAS Y NUNCA UNA FUNCIÓN, y eso es una medida.** La primera versión
   * era `summary: (calls, seconds) => string`, y en el estudio ese catálogo VIAJA
   * COMO PROPIEDAD de una isla de Astro — o sea que se serializa a JSON, y una
   * función no sobrevive. Medido en el navegador el 2026-09-17: `copy.summary is
   * not a function` al hidratar, **la isla entera deja de montar y el lanzador
   * del asistente desaparece de la pantalla**, sin nada que lo explique salvo una
   * línea en la consola. En el panel no fallaba, porque allí la copia se declara
   * dentro del módulo de la isla y nunca cruza esa frontera — dos superficies, y
   * solo una lo enseña.
   *
   * El plural sigue siendo del CATÁLOGO, que es lo que la función compraba: la
   * gramática de un idioma no se decide en el componente.
   */
  calls: { one: string; many: string };
  /** El nombre accesible del rotor, para quien no lo ve girar. */
  busyLabel: string;
  /** Lo que se dice de una consulta que no se pudo hacer. */
  failed: string;
};

/**
 * Segundos ENTEROS por debajo del minuto, y minutos por encima.
 *
 * **Sin decimal, y es una decisión del dueño del 2026-09-18** («no hace falta
 * que el cronómetro sea tan preciso, queda mal; 1,5 s no se entiende, que sean
 * unidades enteras»). La primera versión llevaba una décima por debajo de diez
 * segundos, y lo que compraba —ver que algo se mueve— ya lo dice el rotor: la
 * décima solo añadía un dígito que cambia diez veces por segundo delante de
 * quien está esperando. Una regla para todo el rango en vez de dos, que es de
 * paso lo que hace que el mismo turno no se lea de dos maneras según cuánto
 * haya tardado.
 *
 * `Math.round` y no `Math.floor`, que es lo que la rama de diez segundos para
 * arriba ya hacía: truncar deja «0 s» durante un segundo entero al empezar, y
 * un cronómetro parado en cero al lado de un rotor girando se lee como que no
 * ha arrancado.
 *
 * Y sigue escrito A MANO. El argumento ya no es la coma decimal —no queda
 * ninguna— sino el de siempre: `toLocaleString` decide el formato con la
 * versión del runtime, así que el mismo turno se leería distinto en dos pods
 * (la regla de `@numbers`).
 */
export function elapsed(ms: number): string {
  if (ms >= 60_000) {
    const minutes = Math.floor(ms / 60_000);
    const seconds = Math.floor((ms % 60_000) / 1000);
    return `${minutes}m ${String(seconds).padStart(2, '0')}s`;
  }
  return `${Math.round(ms / 1000)} s`;
}

/** Lo que tardó UNA consulta.
 *
 * Milisegundos por debajo del segundo, y esa rama vale MÁS desde que el
 * cronómetro cuenta en enteros: sin ella una consulta de 400 ms se leería
 * «0 s», o sea una consulta que sí ocurrió contada como que no ocurrió. */
export function took(ms: number): string {
  return ms < 1000 ? `${ms} ms` : elapsed(ms);
}


/**
 * Los pasos de un turno, aplicando un evento `call` sobre lo que ya había.
 *
 * Por `id` y NUNCA por nombre: un turno puede consultar la misma herramienta
 * tres veces —1,63 búsquedas de corpus por turno, medido en #145— y casar por
 * nombre las funde en una fila que parpadea.
 *
 * Pura a propósito: es la única lógica de este fichero que se puede equivocar en
 * silencio, así que vive sin React delante y `activity.test.ts` la ejercita con
 * `node --test`.
 */
export function applyCall(
  steps: Step[],
  call: { id?: string; name?: string; state?: string; ms?: number },
): Step[] {
  const name = call.name ?? '';
  if (!name) return steps;
  // Un agente anterior a la oleada 93 no manda `id` ni `state`: su `call` es una
  // consulta que YA terminó. Se admite en vez de descartarse — un cliente nuevo
  // contra un agente viejo tiene que seguir enseñando lo que miró.
  const id = call.id || `${name}-${steps.length}`;
  const state: Step['state'] =
    call.state === 'running' || call.state === 'failed' || call.state === 'done'
      ? call.state
      : 'done';
  const ms = typeof call.ms === 'number' && call.ms > 0 ? call.ms : 0;
  const at = steps.findIndex((step) => step.id === id);
  if (at === -1) return [...steps, { id, name, state, ms }];
  const next = steps.slice();
  // El `ms` que llega a cero no borra el que ya había: el cierre de una llamada
  // trae su duración y una reapertura no debería poder quitarla.
  // Read off `steps` with the index `findIndex` just proved: typed as such so a
  // stricter compiler (the phone's `noUncheckedIndexedAccess`) reads it too.
  const prev = steps[at] as Step;
  next[at] = { ...prev, state, ms: ms || prev.ms };
  return next;
}
