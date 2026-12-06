// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { sizedImage, sizedImageSet } from './cdn-image.ts';

/**
 * The covers of `/blog` used to come down as the ORIGINAL upload.
 *
 * Measured on 2026-09-14 (wave 84c): the page weighed 3.186.352 B because twelve
 * 1376x768 JPEGs arrived whole — eleven of them to be painted in a 140 px column.
 * The largest is 209.836 B; the same asset at `?w=280&auto=format` is 9.102 B.
 */
const ASSET =
  'https://cdn.sanity.io/images/1kvxl0ft/production/2303a0904edbaf2e43186eeeee63ad72dfe4edc3-1376x768.jpg';

test('a Sanity asset is asked for at the width it will be drawn at', () => {
  assert.equal(sizedImage(ASSET, 320), `${ASSET}?w=320&q=72&auto=format&fit=max`);
});

test('an asset that already carries a query keeps it', () => {
  assert.equal(
    sizedImage(`${ASSET}?rect=0,0,10,10`, 320),
    `${ASSET}?rect=0,0,10,10&w=320&q=72&auto=format&fit=max`,
  );
});

test('anything that is not the Sanity CDN comes back untouched', () => {
  // The empty string is what `toEntry` hands over when there is no CMS, and it is
  // why this is safe to call unconditionally at the point of use.
  assert.equal(sizedImage('', 320), '');
  assert.equal(sizedImage('/app/hoy.png', 320), '/app/hoy.png');
  assert.equal(sizedImage('https://example.com/a.jpg', 320), 'https://example.com/a.jpg');
  assert.equal(sizedImageSet('', [160, 320]), undefined);
});

test('the candidate list carries a width descriptor per candidate', () => {
  const set = sizedImageSet(ASSET, [160, 320]);
  assert.ok(set);
  const candidates = set.split(', ');
  assert.equal(candidates.length, 2);
  assert.ok(candidates[0].endsWith(' 160w'), set);
  assert.ok(candidates[1].endsWith(' 320w'), set);
  // `sizes` without `srcset` selects NOTHING — it only tells the browser how to
  // read candidates it does not have. That was the shape of the original bug.
  assert.ok(
    candidates.every((c) => c.includes('w=')),
    set,
  );
});
