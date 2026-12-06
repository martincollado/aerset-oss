// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { formatBytes, isByteCounter } from './media-bytes.ts';

test('decimal units, one decimal at most, in each language', () => {
  assert.equal(formatBytes(1_500_000_000, 'es'), '1,5 GB');
  assert.equal(formatBytes(1_500_000_000, 'en'), '1.5 GB');
  assert.equal(formatBytes(25_000_000_000, 'es'), '25 GB');
  assert.equal(formatBytes(500_000_000, 'es'), '500 MB');
  assert.equal(formatBytes(999, 'es'), '999 B');
  assert.equal(formatBytes(0, 'es'), '0 B');
});

test('the counter painted is the API figure, so it matches the 402 wording', () => {
  // The same rounding as `aerset_domain.media.human_bytes`.
  assert.equal(formatBytes(24_950_000_000, 'es'), '25 GB');
  assert.equal(formatBytes(24_940_000_000, 'es'), '24,9 GB');
});

test('which counters are bytes', () => {
  assert.equal(isByteCounter('media_storage_bytes'), true);
  assert.equal(isByteCounter('media_download_bytes_per_month'), true);
  assert.equal(isByteCounter('agent_queries_per_month'), false);
  assert.equal(isByteCounter('clients'), false);
});
