// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * La aritmética de la actividad, ejercitada sin navegador.
 *
 * Corre con `node --test` desde `apps/web` (`pnpm test`) y desde el panel, por
 * lo mismo que `packages/numbers/numbers.test.ts`: `activity-core.ts` no importa
 * nada, así que no hace falta empaquetador. El marcado de `activity.tsx` no se
 * prueba aquí — se mira, y eso está dicho en su cabecera.
 */

import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type Step, applyCall, elapsed, took } from './activity-core.ts';

// ---------------------------------------------------------------------------
// applyCall — la única lógica que puede equivocarse EN SILENCIO
// ---------------------------------------------------------------------------

test('una llamada que empieza aparece como en marcha', () => {
  const steps = applyCall([], { id: 'a', name: 'platform_overview', state: 'running', ms: 0 });
  assert.deepEqual(steps, [
    { id: 'a', name: 'platform_overview', state: 'running', ms: 0 },
  ] satisfies Step[]);
});

test('la misma llamada al cerrarse ACTUALIZA su fila y no añade otra', () => {
  let steps = applyCall([], { id: 'a', name: 'platform_overview', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: 'a', name: 'platform_overview', state: 'done', ms: 1234 });
  assert.equal(steps.length, 1);
  assert.equal(steps[0].state, 'done');
  assert.equal(steps[0].ms, 1234);
});

test('DOS llamadas a la MISMA herramienta son dos filas', () => {
  // El caso medido: el modelo refina su consulta y busca el corpus varias veces
  // en un turno (1,63 de media, #145). Casando por nombre serían una fila que
  // parpadea, que es exactamente lo que este `id` existe para impedir.
  let steps = applyCall([], { id: '0-0', name: 'search_regulation', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: '0-0', name: 'search_regulation', state: 'done', ms: 300 });
  steps = applyCall(steps, { id: '1-0', name: 'search_regulation', state: 'running', ms: 0 });
  assert.equal(steps.length, 2);
  assert.deepEqual(
    steps.map((s) => s.state),
    ['done', 'running'],
  );
});

test('el orden es el de llegada y no cambia al cerrarse la primera', () => {
  let steps = applyCall([], { id: 'a', name: 'uno', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: 'b', name: 'dos', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: 'a', name: 'uno', state: 'done', ms: 10 });
  assert.deepEqual(
    steps.map((s) => s.name),
    ['uno', 'dos'],
  );
});

test('una llamada que falla se queda marcada como fallida', () => {
  let steps = applyCall([], { id: 'a', name: 'contact_inbox', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: 'a', name: 'contact_inbox', state: 'failed', ms: 42 });
  assert.equal(steps[0].state, 'failed');
});

test('un `ms` a cero NO borra la duración que ya había', () => {
  let steps = applyCall([], { id: 'a', name: 'uno', state: 'running', ms: 0 });
  steps = applyCall(steps, { id: 'a', name: 'uno', state: 'done', ms: 900 });
  steps = applyCall(steps, { id: 'a', name: 'uno', state: 'running', ms: 0 });
  assert.equal(steps[0].ms, 900);
});

test('un agente ANTERIOR a esto —sin `id` y sin `state`— sigue contando', () => {
  // Compatibilidad hacia atrás, y no es teórica: el motor en proceso y el
  // servicio se despliegan por separado, así que durante un rato el cliente
  // nuevo habla con el agente viejo. Un `call` sin estado es una consulta que
  // ya terminó, y perderla dejaría la lista vacía sobre un turno que sí miró.
  let steps = applyCall([], { name: 'platform_overview' });
  steps = applyCall(steps, { name: 'platform_usage' });
  assert.equal(steps.length, 2);
  assert.deepEqual(
    steps.map((s) => s.state),
    ['done', 'done'],
  );
});

test('un `call` sin nombre no ensucia la lista', () => {
  assert.deepEqual(applyCall([], { id: 'a', state: 'running' }), []);
});

test('no muta la lista que recibe', () => {
  const before: Step[] = [{ id: 'a', name: 'uno', state: 'running', ms: 0 }];
  const after = applyCall(before, { id: 'a', name: 'uno', state: 'done', ms: 5 });
  assert.equal(before[0].state, 'running', 'la lista original se ha modificado');
  assert.notEqual(before, after);
});

// ---------------------------------------------------------------------------
// El cronómetro
// ---------------------------------------------------------------------------

test('el cronómetro cuenta en segundos ENTEROS en todo el rango', () => {
  // Decisión del dueño, 2026-09-18: «1,5 s no se entiende, que sean unidades
  // enteras». Una regla para todo el rango y no dos.
  assert.equal(elapsed(0), '0 s');
  assert.equal(elapsed(1500), '2 s');
  assert.equal(elapsed(9900), '10 s');
  assert.equal(elapsed(10_000), '10 s');
  assert.equal(elapsed(42_400), '42 s');
});

test('redondea y no trunca, o el primer segundo se lee como un reloj parado', () => {
  // `Math.floor` dejaría «0 s» durante un segundo entero al lado de un rotor
  // girando. A partir de medio segundo ya cuenta.
  assert.equal(elapsed(400), '0 s');
  assert.equal(elapsed(600), '1 s');
  assert.equal(elapsed(1400), '1 s');
});

test('no queda NINGÚN separador decimal, ni coma ni punto', () => {
  // La regla de «a mano y nunca `toLocaleString`» sigue en pie por el formato
  // entero, pero ya no hay decimal que defender: si vuelve uno, vuelve también
  // la pregunta de qué separador lleva, y eso se decide aquí y no en un runtime.
  for (const ms of [0, 400, 1500, 9900, 42_400]) {
    assert.ok(!elapsed(ms).includes(','), `${ms} lleva coma`);
    assert.ok(!elapsed(ms).includes('.'), `${ms} lleva punto`);
  }
});

test('por encima del minuto se lee en minutos y segundos', () => {
  assert.equal(elapsed(60_000), '1m 00s');
  assert.equal(elapsed(95_000), '1m 35s');
  assert.equal(elapsed(3_600_000), '60m 00s');
});

test('una consulta de menos de un segundo se dice en milisegundos', () => {
  // Un «0,0 s» al lado de una consulta que SÍ ocurrió se lee como que no ocurrió.
  assert.equal(took(0), '0 ms');
  assert.equal(took(120), '120 ms');
  assert.equal(took(999), '999 ms');
  assert.equal(took(1000), '1 s');
});
