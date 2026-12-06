// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  keepCurrentOption,
  keepIfBlank,
  validationIssues,
  validationSentence,
} from './validation-issues.ts';

const COPY = {
  fields: { project_id: 'Elige un proyecto.', location_id: 'Elige una localización.' },
  generic: 'Hay un dato que no es válido.',
};

// The body production answered with on 2026-10-02, trimmed to what matters.
const MOVE_422 = [
  {
    type: 'uuid_parsing',
    loc: ['body', 'project_id'],
    msg: 'Input should be a valid UUID, invalid length: expected length 32 for simple format, found 0',
  },
  {
    type: 'uuid_parsing',
    loc: ['body', 'location_id'],
    msg: 'Input should be a valid UUID, invalid length: expected length 32 for simple format, found 0',
  },
];

test('the production 422 reads as what to do, field by field, and never as Pydantic', () => {
  const issues = validationIssues(MOVE_422);
  assert.deepEqual(issues, [
    { field: 'project_id', type: 'uuid_parsing' },
    { field: 'location_id', type: 'uuid_parsing' },
  ]);
  const sentence = validationSentence(issues ?? [], COPY);
  assert.equal(sentence, 'Elige un proyecto. Elige una localización.');
  assert.doesNotMatch(sentence, /Input should|UUID|simple format/);
});

test('a field nobody wrote a sentence for gets the generic one, once', () => {
  const issues = validationIssues([
    { type: 'missing', loc: ['body', 'weird'], msg: 'Field required' },
    { type: 'missing', loc: ['body', 'other'], msg: 'Field required' },
    { type: 'uuid_parsing', loc: ['body', 'project_id'], msg: 'x' },
  ]);
  assert.equal(
    validationSentence(issues ?? [], COPY),
    'Elige un proyecto. Hay un dato que no es válido.',
  );
});

test('the same field twice is said once', () => {
  const issues = validationIssues([
    { type: 'uuid_parsing', loc: ['body', 'project_id'], msg: 'x' },
    { type: 'missing', loc: ['body', 'project_id'], msg: 'y' },
  ]);
  assert.equal(validationSentence(issues ?? [], COPY), 'Elige un proyecto.');
});

test('nested locations name their last field; a body-level error names none', () => {
  assert.deepEqual(
    validationIssues([{ type: 't', loc: ['body', 'items', 0, 'location_id'], msg: '' }]),
    [{ field: 'location_id', type: 't' }],
  );
  const whole = validationIssues([
    { type: 'json_invalid', loc: ['body'], msg: 'JSON decode error' },
  ]);
  assert.deepEqual(whole, [{ field: '', type: 'json_invalid' }]);
  assert.equal(validationSentence(whole ?? [], COPY), 'Hay un dato que no es válido.');
});

test('a product refusal (a string) and junk are not validation issues', () => {
  assert.equal(validationIssues('No puedes mover un rodaje cerrado.'), null);
  assert.equal(validationIssues([]), null);
  assert.equal(validationIssues(['x']), null);
  assert.equal(validationIssues(undefined), null);
});

test('an inherited name is not a field sentence', () => {
  const issues = validationIssues([{ type: 't', loc: ['body', 'toString'], msg: '' }]);
  assert.equal(validationSentence(issues ?? [], COPY), 'Hay un dato que no es válido.');
});

test('an empty field in an update keeps the stored value', () => {
  assert.equal(keepIfBlank('', 'stored'), 'stored');
  assert.equal(keepIfBlank('   ', 'stored'), 'stored');
  assert.equal(keepIfBlank(' typed ', 'stored'), 'typed');
});

test('the stored reference is always an option, first, when the list lacks it', () => {
  const list = [['a', 'A'] as const];
  assert.deepEqual(keepCurrentOption(list, 'a', 'Current'), [['a', 'A']]);
  assert.deepEqual(keepCurrentOption([], 'z', 'Current'), [['z', 'Current']]);
  assert.deepEqual(keepCurrentOption(list, 'z', 'Current'), [
    ['z', 'Current'],
    ['a', 'A'],
  ]);
  assert.deepEqual(keepCurrentOption(list, null, 'Current'), [['a', 'A']]);
});
