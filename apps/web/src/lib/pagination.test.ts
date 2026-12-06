// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  CATALOGUE_PAGE_SIZE,
  hrefForPage,
  offsetOf,
  PAGE_PARAM,
  pageCount,
  pageWindow,
  parsePage,
} from './pagination.ts';

/** The studio's pager by address (issue #298), run with `cd apps/web && pnpm test`. */

test('an address the pager could not have written reads as page 1', () => {
  for (const raw of [
    null,
    undefined,
    '',
    ' ',
    '0',
    '-2',
    'abc',
    '2.5',
    '1e3',
    '0x10',
    '99999999999999999999',
  ]) {
    assert.equal(parsePage(raw), 1, `«${raw}»`);
  }
  assert.equal(parsePage('3'), 3);
  assert.equal(parsePage(' 12 '), 12);
});

test('the count of pages is never zero and rounds up', () => {
  assert.equal(pageCount(0, 24), 1);
  assert.equal(pageCount(24, 24), 1);
  assert.equal(pageCount(25, 24), 2);
  assert.equal(pageCount(71, 24), 3);
  assert.throws(() => pageCount(10, 0), RangeError);
});

test('the offset of a page', () => {
  assert.equal(offsetOf(1, 24), 0);
  assert.equal(offsetOf(3, 24), 48);
  assert.equal(offsetOf(0, 24), 0);
});

test('the catalogue page ends on a full row at 1, 2, 3 and 4 columns', () => {
  for (const columns of [1, 2, 3, 4]) assert.equal(CATALOGUE_PAGE_SIZE % columns, 0);
});

test('the window shows both ends, the current page and its neighbours', () => {
  assert.deepEqual(pageWindow(1, 1), [1]);
  assert.deepEqual(pageWindow(1, 3), [1, 2, 3]);
  assert.deepEqual(pageWindow(1, 10), [1, 2, 'gap', 10]);
  assert.deepEqual(pageWindow(5, 10), [1, 'gap', 4, 5, 6, 'gap', 10]);
  assert.deepEqual(pageWindow(10, 10), [1, 'gap', 9, 10]);
});

test('a gap never hides a single page', () => {
  // «1 … 3» saves nothing over «1 2 3».
  assert.deepEqual(pageWindow(4, 10), [1, 2, 3, 4, 5, 'gap', 10]);
  assert.deepEqual(pageWindow(3, 5), [1, 2, 3, 4, 5]);
});

test('the window clamps a page outside the range', () => {
  assert.deepEqual(pageWindow(99, 8), [1, 'gap', 7, 8]);
  assert.deepEqual(pageWindow(0, 8), [1, 2, 'gap', 8]);
  // With four pages no gap can hide two numbers, so all four are shown.
  assert.deepEqual(pageWindow(99, 4), [1, 2, 3, 4]);
});

test('a page link keeps every filter and drops the confirmation', () => {
  const href = hrefForPage('/studio/catalogo', '?q=mini&marca=DJI&tipo=baterias&ok=saved', 2);
  const url = new URL(href, 'https://x.test');
  assert.equal(url.pathname, '/studio/catalogo');
  assert.equal(url.searchParams.get('q'), 'mini');
  assert.equal(url.searchParams.get('marca'), 'DJI');
  assert.equal(url.searchParams.get('tipo'), 'baterias');
  assert.equal(url.searchParams.get(PAGE_PARAM), '2');
  assert.equal(url.searchParams.get('ok'), null);
});

test('page 1 has one address: the parameter is dropped', () => {
  assert.equal(hrefForPage('/studio/catalogo', '?pagina=3', 1), '/studio/catalogo');
  assert.equal(hrefForPage('/studio/catalogo', '?q=air&pagina=3', 1), '/studio/catalogo?q=air');
  assert.equal(hrefForPage('/studio/catalogo', new URLSearchParams(), 1), '/studio/catalogo');
});

test('a value with characters that need escaping survives the round trip', () => {
  const href = hrefForPage('/studio/catalogo', new URLSearchParams({ q: 'mochila 100% & co' }), 2);
  assert.equal(new URL(href, 'https://x.test').searchParams.get('q'), 'mochila 100% & co');
});
