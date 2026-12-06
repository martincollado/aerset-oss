// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { glueUnits, plainSpokenText, speakable } from './spoken-text.ts';

// The SAME cases the Python twin is pinned by (`test_spoken_answer.py`): one file, two
// readers, so the card and the server cannot disagree about what Markdown becomes.
const golden = JSON.parse(
  readFileSync(
    new URL(
      '../../../../packages/shared-domain/tests/fixtures/spoken_answer_golden.json',
      import.meta.url,
    ),
    'utf-8',
  ),
) as {
  plain: { in: string; out: string }[];
  speakable: { locale: string; in: string; out: string }[];
};

test('the golden cases are not empty', () => {
  assert.ok(golden.plain.length > 10);
  assert.ok(golden.speakable.length > 10);
});

test('plainSpokenText says what the Python twin says', () => {
  for (const c of golden.plain) assert.equal(plainSpokenText(c.in), c.out, c.in);
});

test('speakable says what the Python twin says', () => {
  for (const c of golden.speakable) assert.equal(speakable(c.in, c.locale), c.out, c.in);
});

test('the owner capture loses every asterisk and keeps every figure', () => {
  const capture =
    'No, no hay viento fuerte hoy. El viento máximo previsto para todo el día es de **1,97 m/s** con rachas máximas de **3,8 m/s**, muy por debajo del límite de tu aeronave (**10,7 m/s**).';
  const plain = plainSpokenText(capture);
  assert.ok(!plain.includes('*'));
  for (const figure of ['1,97', '3,8', '10,7']) assert.ok(plain.includes(figure));
  assert.equal(plainSpokenText(plain), plain);
  assert.ok(speakable(plain, 'es').includes('1,97 metros por segundo'));
});

test('a figure and its unit are glued for the card, and nothing else moves', () => {
  assert.equal(glueUnits('rachas de 3,8 m/s y 120 m'), 'rachas de 3,8\u00a0m/s y 120\u00a0m');
  assert.equal(glueUnits('unos 2 metros por segundo'), 'unos 2 metros por segundo');
  assert.equal(glueUnits('a las 17:00 mira'), 'a las 17:00 mira');
});
