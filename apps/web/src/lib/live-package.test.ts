// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { type LivePackage, PACKAGE_VERSION, pack, unpack } from './live-package.ts';

const base: LivePackage = {
  version: PACKAGE_VERSION,
  shootId: 's-1',
  savedAt: 1_700_000_000_000,
  live: null,
  checklist: null,
  zones: [],
  session: null,
  pending: [
    {
      session: 'x',
      event: {
        kind: 'checklist',
        occurred_at: '2026-10-01T15:00:00Z',
        checklist_item_id: 'i',
        state: 'DONE',
      },
    },
  ],
};

test('a package round-trips with its time and its pending marks', () => {
  const { text, bytes } = pack(base);
  assert.ok(bytes > 0);
  const back = unpack(text, 's-1');
  assert.equal(back?.savedAt, base.savedAt);
  assert.equal(back?.pending.length, 1);
});

test('another shoot, another version or garbage is not painted', () => {
  const { text } = pack(base);
  assert.equal(unpack(text, 's-2'), null);
  assert.equal(unpack(JSON.stringify({ ...base, version: 99 }), 's-1'), null);
  assert.equal(unpack('{not json', 's-1'), null);
  assert.equal(unpack(null, 's-1'), null);
});
