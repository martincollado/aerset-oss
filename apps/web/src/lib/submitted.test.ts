// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { fieldChecked, fieldCheckedIn, fieldValue, submittedValues } from './submitted.ts';

/** The shape of a row being edited, as the studio's screens hand it over. */
const row = {
  name: 'Faro del Caballo',
  lat: 43.4623,
  ctr_floor_m: 1184,
  notes: null as string | null,
  in_ctr: true,
  near_aerodrome: false,
};

function fd(pairs: [string, string][]): FormData {
  const f = new FormData();
  for (const [k, v] of pairs) f.append(k, v);
  return f;
}

test('el envío se lee tal como llegó, sin parsear ni recortar', () => {
  const s = submittedValues(
    fd([
      ['lat', '999'],
      ['ctr_floor_m', '1.184'],
      ['name', '  con espacios  '],
      ['notes', ''],
    ]),
  );
  assert.equal(s.lat, '999');
  assert.equal(s.ctr_floor_m, '1.184');
  assert.equal(s.name, '  con espacios  ');
  assert.equal(s.notes, '');
});

test('un fichero no vuelve, y el resto del formulario sí', () => {
  const f = fd([['title', 'Seguro RC']]);
  f.append('file', new File(['x'], 'seguro.pdf', { type: 'application/pdf' }));
  const s = submittedValues(f);
  assert.equal(s.title, 'Seguro RC');
  assert.equal(Object.hasOwn(s, 'file'), false);
});

test('un nombre repetido vuelve como LISTA, y no se pierde ninguno', () => {
  const s = submittedValues(
    fd([
      ['equipment_ids', 'a'],
      ['equipment_ids', 'b'],
      ['equipment_ids', 'c'],
    ]),
  );
  assert.deepEqual(s.equipment_ids, ['a', 'b', 'c']);
  // Un campo de un solo valor nunca llega así; si llegara, se contesta el
  // primero y jamás un vacío.
  assert.equal(fieldValue(s, null, 'equipment_ids'), 'a');
});

test('un grupo de casillas vuelve con las MISMAS marcadas', () => {
  const s = submittedValues(
    fd([
      ['equipment_ids', 'a'],
      ['equipment_ids', 'c'],
    ]),
  );
  assert.equal(fieldCheckedIn(s, 'equipment_ids', 'a'), true);
  assert.equal(fieldCheckedIn(s, 'equipment_ids', 'b', true), false, 'desmarcada sigue desmarcada');
  assert.equal(fieldCheckedIn(s, 'equipment_ids', 'c'), true);
});

test('un grupo con UNA sola marcada no es una cadena que se lea mal', () => {
  const s = submittedValues(fd([['equipment_ids', 'b']]));
  assert.equal(fieldCheckedIn(s, 'equipment_ids', 'b'), true);
  assert.equal(fieldCheckedIn(s, 'equipment_ids', 'a', true), false);
});

test('un grupo VACIADO del todo vuelve vacío, no repuesto', () => {
  // Ninguna casilla marcada = el nombre no viaja. Con envío, eso ES la
  // respuesta: reponerlas desde lo guardado devolvería el equipo que alguien
  // acababa de quitar del rodaje.
  const s = submittedValues(fd([['intent', 'equipment']]));
  for (const v of ['a', 'b', 'c']) {
    assert.equal(fieldCheckedIn(s, 'equipment_ids', v, true), false, v);
  }
});

test('sin envío el grupo lo decide lo guardado', () => {
  assert.equal(fieldCheckedIn(null, 'equipment_ids', 'a', true), true);
  assert.equal(fieldCheckedIn(null, 'equipment_ids', 'a', false), false);
});

test('lo tecleado gana a la fila en edición', () => {
  const s = submittedValues(fd([['name', 'Faro de Cabo Mayor']]));
  assert.equal(fieldValue(s, row, 'name'), 'Faro de Cabo Mayor');
});

test('sin envío manda la fila en edición', () => {
  assert.equal(fieldValue(null, row, 'name'), 'Faro del Caballo');
});

test('sin envío y sin fila queda el vacío, o el repliegue que se pase', () => {
  assert.equal(fieldValue(null, null, 'name'), '');
  assert.equal(fieldValue(null, null, 'name', '—'), '—');
  assert.equal(fieldValue(null, row, 'notes', 'x'), 'x', 'un null de la fila no es un valor');
});

test('un campo VACIADO a propósito se queda vacío', () => {
  // Lo caro de la prioridad: `''` es falso y con `||` volvería el valor
  // guardado, o sea que borrar un campo y recibir un error lo repondría.
  const s = submittedValues(fd([['name', '']]));
  assert.equal(fieldValue(s, row, 'name'), '');
});

test('un campo que no iba en el formulario que falló cae a la fila', () => {
  const s = submittedValues(fd([['intent', 'delete']]));
  assert.equal(fieldValue(s, row, 'name'), 'Faro del Caballo');
});

test('un valor inválido vuelve tal cual para corregirlo', () => {
  const s = submittedValues(fd([['lat', '999']]));
  assert.equal(fieldValue(s, row, 'lat'), '999');
});

test('la fila se pinta con String(), y el número con convención se pasa aparte', () => {
  assert.equal(fieldValue(null, row, 'lat'), '43.4623');
  // Un `1.184` a la española no sale de `String(1184)`: quien lo pinta pasa
  // `null` como fila y su forma ya pintada como repliegue.
  assert.equal(fieldValue(null, null, 'ctr_floor_m', '1.184'), '1.184');
  const s = submittedValues(fd([['ctr_floor_m', '1.184']]));
  assert.equal(fieldValue(s, null, 'ctr_floor_m', '999'), '1.184');
});

test('un select se decide con el mismo valor', () => {
  const s = submittedValues(fd([['environment', 'COASTAL']]));
  assert.equal(fieldValue(s, { environment: 'URBAN' }, 'environment') === 'COASTAL', true);
  assert.equal(fieldValue(null, { environment: 'URBAN' }, 'environment') === 'URBAN', true);
});

test('una casilla marcada vuelve marcada', () => {
  const s = submittedValues(fd([['near_aerodrome', 'on']]));
  assert.equal(fieldChecked(s, row, 'near_aerodrome'), true);
});

test('una casilla DESMARCADA no se vuelve a marcar sola', () => {
  // `in_ctr` vale `true` en la fila y no viaja en el envío: quien la desmarcó
  // tiene que encontrarla desmarcada, o el formulario reenviaría lo que quitó.
  const s = submittedValues(fd([['name', 'x']]));
  assert.equal(fieldChecked(s, row, 'in_ctr'), false);
});

test('sin envío la casilla la decide la fila, y luego el repliegue', () => {
  assert.equal(fieldChecked(null, row, 'in_ctr'), true);
  assert.equal(fieldChecked(null, row, 'near_aerodrome'), false);
  assert.equal(fieldChecked(null, null, 'in_ctr'), false);
  assert.equal(fieldChecked(null, null, 'in_ctr', true), true);
});

test('una clave del prototipo no cuenta como enviada ni como guardada', () => {
  const s = submittedValues(fd([['name', 'x']]));
  for (const key of ['toString', 'constructor', 'hasOwnProperty', '__proto__']) {
    assert.equal(fieldValue(s, row, key, '—'), '—', key);
    assert.equal(fieldChecked(s, row, key), false, key);
    assert.equal(fieldChecked(null, row, key), false, key);
  }
});
