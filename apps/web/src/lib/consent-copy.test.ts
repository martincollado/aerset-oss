// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { consentSentence } from './consent-copy.ts';

const copy = {
  analytics: 'A.',
  oneTapAlso: 'Also prompt.',
  oneTapOnly: 'Prompt.',
  promise: 'Promise.',
  details: 'Details in the ',
};

test('analytics and prompt: both are named, the prompt as an addition', () => {
  assert.equal(
    consentSentence(copy, { analytics: true, oneTap: true }),
    'A. Also prompt. Promise. Details in the ',
  );
});

test('analytics only: the prompt is not mentioned', () => {
  const text = consentSentence(copy, { analytics: true, oneTap: false });
  assert.equal(text, 'A. Promise. Details in the ');
  assert.ok(!text.includes('rompt'));
});

test('prompt only: analytics is not mentioned', () => {
  const text = consentSentence(copy, { analytics: false, oneTap: true });
  assert.equal(text, 'Prompt. Promise. Details in the ');
  assert.ok(!text.includes('A.'));
});
