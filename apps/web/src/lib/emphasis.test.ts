// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { boldSegments } from './emphasis.ts';

test('a sentence with no asterisks comes back whole and plain', () => {
  assert.deepEqual(boldSegments('Volar en entorno urbano exige registro.'), [
    { text: 'Volar en entorno urbano exige registro.', bold: false },
  ]);
});

test('the shape the catalogue really writes', () => {
  // Verbatim from `URBAN_CLASS_MARKING`, which is the rule that made this
  // visible: the screen printed the four asterisks.
  assert.deepEqual(boldSegments('El dron consta **sin marcado de clase** hoy.'), [
    { text: 'El dron consta ', bold: false },
    { text: 'sin marcado de clase', bold: true },
    { text: ' hoy.', bold: false },
  ]);
});

test('several pairs in one paragraph', () => {
  assert.deepEqual(boldSegments('**A** y **B**'), [
    { text: 'A', bold: true },
    { text: ' y ', bold: false },
    { text: 'B', bold: true },
  ]);
});

test('an UNCLOSED pair stays as the text it was typed as', () => {
  // Half a sentence turning bold because two characters are missing is a worse
  // answer than the asterisks somebody can see and fix.
  assert.deepEqual(boldSegments('esto **no cierra nunca'), [
    { text: 'esto **no cierra nunca', bold: false },
  ]);
  assert.deepEqual(boldSegments('cierra **una** y deja **abierta'), [
    { text: 'cierra ', bold: false },
    { text: 'una', bold: true },
    { text: ' y deja **abierta', bold: false },
  ]);
});

test('an EMPTY pair paints no node at all', () => {
  assert.deepEqual(boldSegments('antes ****después'), [
    { text: 'antes ', bold: false },
    { text: 'después', bold: false },
  ]);
});

test('the empty string and a bare pair produce nothing to paint', () => {
  assert.deepEqual(boldSegments(''), []);
  assert.deepEqual(boldSegments('****'), []);
});

test('what it returns is TEXT and never markup', () => {
  // The caller builds nodes, so the renderer escapes. Part of what travels here
  // is a rule a tenant typed into their own catalogue.
  const out = boldSegments('un **<script>alert(1)</script>** dentro');
  assert.deepEqual(
    out.map((s) => s.text),
    ['un ', '<script>alert(1)</script>', ' dentro'],
  );
  assert.equal(out[1].bold, true);
});
