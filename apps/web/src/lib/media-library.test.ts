// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { chunks, contentTypeOf, formatDuration, kindOf, nextByte } from './media-library.ts';

test('the type to announce: the browser first, the extension when it is silent', () => {
  assert.equal(contentTypeOf('a.jpg', 'image/jpeg'), 'image/jpeg');
  assert.equal(contentTypeOf('IMG_0001.HEIC', ''), 'image/heic');
  assert.equal(contentTypeOf('DJI_0001.DNG', ''), 'image/x-adobe-dng');
  assert.equal(contentTypeOf('DJI_0001.MOV', ''), 'video/quicktime');
  assert.equal(contentTypeOf('notes.pdf', 'application/pdf'), null);
  assert.equal(kindOf('video/mp4'), 'video');
  assert.equal(kindOf('image/webp'), 'photo');
  assert.equal(kindOf('application/pdf'), null);
});

test('chunks are multiples of 256 KiB but the last, and cover the file exactly', () => {
  const total = 10 * 1024 * 1024 + 123;
  const parts = chunks(total, 4 * 1024 * 1024);
  assert.equal(parts[0][0], 0);
  assert.equal(parts.at(-1)?.[1], total);
  for (const [a, b] of parts.slice(0, -1)) assert.equal((b - a) % (256 * 1024), 0);
  for (let i = 1; i < parts.length; i++) assert.equal(parts[i][0], parts[i - 1][1]);
  // A chunk smaller than GCS's minimum is raised to it.
  assert.equal(chunks(1024 * 1024, 1000)[0][1], 256 * 1024);
});

test('where a resumable session says it is', () => {
  assert.equal(nextByte('bytes=0-262143'), 262144);
  assert.equal(nextByte(null), 0);
  assert.equal(nextByte(''), 0);
});

test('a duration as a clock', () => {
  assert.equal(formatDuration(183_400), '3:03');
  assert.equal(formatDuration(3_720_000), '1:02:00');
  assert.equal(formatDuration(null), null);
});
