// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { CITATION_SOURCE, citationNumbers, isFollowable } from './citations.ts';

/** The shape the panel accepted before issue #163 — kept ONLY as the probe. */
const NARROW = /^\[\d+(?:\s*,\s*\d+)*\]$/;

test('the three forms MEASURED in a real answer', () => {
  // The first two already worked; the third is finding H2 of review #163,
  // written three times by the model in the same reply.
  assert.deepEqual(citationNumbers('[1]'), [1]);
  assert.deepEqual(citationNumbers('[2, 3]'), [2, 3]);
  assert.deepEqual(citationNumbers('[1 (AESA, Ed.02)]'), [1]);
});

test('the probe: the OLD recognition let it through', () => {
  // If this stopped failing, the test above would pass vacuously and measure
  // nothing. That is the lesson of #196.
  assert.ok(NARROW.test('[1]'), 'the narrow shape did read [1]');
  assert.ok(!NARROW.test('[1 (AESA, Ed.02)]'), 'the "before" no longer reproduces the bug');
});

test('the parenthesis does not change which source it points at', () => {
  // What is shown next to a citation comes from `corpus_documents`, not from
  // what the model thinks it read: the number resolves and its prose is cut.
  assert.deepEqual(citationNumbers('[1 (MITECO/IEPNB, 2024)]'), [1]);
  assert.deepEqual(citationNumbers('[2,3 (AESA)]'), [2, 3]);
  assert.deepEqual(citationNumbers('[ 4 ]'), [4]);
});

test('a free-text tail is NOT swallowed', () => {
  // Cutting what the model wrote is only acceptable where it duplicates data we
  // already hold. Arbitrary prose is not that, so it stays as text.
  for (const loose of [
    '[1 y el artículo 43 dice que sí]',
    '[1 AESA]',
    '[1 (AESA] ',
    '[1 (AESA (Ed.02))]',
    '[]',
    '[a]',
    '[1](https://ejemplo.es)',
    'texto [1] fin',
  ]) {
    assert.equal(citationNumbers(loose), null, `should not read as a citation: ${loose}`);
  }
});

test('CITATION_SOURCE finds the citation INSIDE a line', () => {
  // That is how the panel uses it: one alternative of the grammar it splits
  // each line with, so it has to match in the middle of the text.
  const inside = new RegExp(CITATION_SOURCE);
  assert.equal(inside.exec('según AESA [1 (AESA, Ed.02)] el plazo')?.[0], '[1 (AESA, Ed.02)]');
  assert.equal(inside.exec('sin cita ninguna'), null);
});

test('CITATION_SOURCE captures NOTHING, which is what lets it into a split', () => {
  // `String.split` with a regex emits EVERY captured group: a group in here
  // would inject phantom runs into the panel's node list.
  const groups = new RegExp(`(${CITATION_SOURCE})|`).exec('')?.length;
  assert.equal(groups, 2, 'CITATION_SOURCE has gained a capturing group of its own');
});

test('isFollowable accepts the two schemes a browser will navigate to', () => {
  assert.equal(isFollowable('https://www.boe.es/eli/es/rd/2024/06/04/517'), true);
  assert.equal(isFollowable('http://example.test/a.pdf'), true);
  assert.equal(isFollowable('HTTPS://EXAMPLE.TEST/a.pdf'), true);
});

test('isFollowable refuses the `file://` identity the corpus synthesises', () => {
  // `manifest.py::origin_url` builds this for every entry that ships as a PDF,
  // and it is the upsert key of `(source, url)` — not a location. 24 of the 26
  // local documents carry one, so this is the ordinary case and not the edge.
  assert.equal(isFollowable('file://aesa/formacion-a1-a3-ed12.pdf'), false);
  assert.equal(isFollowable('file://easa/easy-access.pdf#page=297-331'), false);
});

test('isFollowable refuses anything that is not an address, and never throws', () => {
  assert.equal(isFollowable(null), false);
  assert.equal(isFollowable(undefined), false);
  assert.equal(isFollowable(''), false);
  assert.equal(isFollowable('javascript:alert(1)'), false);
  assert.equal(isFollowable('/aesa/formacion.pdf'), false);
});
