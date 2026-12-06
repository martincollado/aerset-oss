// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { internalPath } from './internal-path.ts';

// The payloads MEASURED in a real browser against production (issue #220, from
// the #160 sweep): the old validation `startsWith('/') && !startsWith('//')`
// let them through and they resolved to http://evil.com/.
test('rechaza lo que un navegador relee como absoluto', () => {
  for (const malo of [
    '/\\evil.com', // the browser reads \ as /
    '/\t/evil.com', // TAB stripped before parsing
    '/\n/evil.com', // LF likewise
    '/\r/evil.com',
    '//evil.com',
    'https://evil.com',
    'javascript:alert(1)',
    '\\\\evil.com',
  ]) {
    assert.equal(internalPath(malo, '/studio'), '/studio', `debía caer: ${JSON.stringify(malo)}`);
  }
});

test('deja pasar una ruta interna de verdad', () => {
  assert.equal(internalPath('/studio/rodajes/42', '/studio'), '/studio/rodajes/42');
  assert.equal(internalPath('/studio?plan=PRO', '/studio'), '/studio?plan=PRO');
  assert.equal(internalPath('/', '/x'), '/');
});

test('sin valor devuelve el destino por defecto', () => {
  assert.equal(internalPath(null, '/studio'), '/studio');
  assert.equal(internalPath(undefined, '/'), '/');
  assert.equal(internalPath('', '/studio'), '/studio');
});
