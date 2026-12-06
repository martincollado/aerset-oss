// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { addressedForShare, addressedForStudio, studioMediaCollection } from './addresses.ts';
import type { ReplayPayload } from './types.ts';

/**
 * The API's `/v1/…` paths never reach the island (`addresses.ts`): the browser
 * cannot fetch them, the site's own doors can.
 */

const payload = {
  contract: 'replay.v1',
  photos: [{ id: 'p1', t_ms: null, url: '/v1/flights/f1/photos/p1', lat: null, lon: null }],
  media: [
    {
      id: 'm1',
      kind: 'photo',
      filename: 'DJI_0001.JPG',
      t_ms: 1000,
      duration_ms: null,
      lat: null,
      lon: null,
      position_source: null,
      captured_local: null,
      clock_offset_ms: null,
      thumb_url: '/v1/flights/f1/media/m1/thumb',
    },
    {
      id: 'm2',
      kind: 'video',
      filename: 'DJI_0002.MP4',
      t_ms: 2000,
      duration_ms: 5000,
      lat: null,
      lon: null,
      position_source: null,
      captured_local: null,
      clock_offset_ms: null,
      thumb_url: null,
    },
  ],
} as unknown as ReplayPayload;

describe('addresses', () => {
  test('the studio: session doors, and a missing thumbnail stays missing', () => {
    const out = addressedForStudio(payload, 'f1');
    assert.equal(out.photos[0].url, '/studio/vuelos/f1/fotos/p1');
    assert.equal(out.media?.[0].thumb_url, '/studio/vuelos/f1/medios/m1');
    assert.equal(out.media?.[1].thumb_url, null);
    assert.ok(!JSON.stringify(out).includes('/v1/'));
    // The input is not touched: the page may still log or reuse it.
    assert.equal(payload.photos[0].url, '/v1/flights/f1/photos/p1');
  });

  test('a shared link: the token’s doors, encoded', () => {
    const out = addressedForShare(payload, 'a/b');
    assert.equal(out.photos[0].url, '/p/vuelo/a%2Fb/fotos/p1');
    assert.equal(out.media?.[0].thumb_url, '/p/vuelo/a%2Fb/medios/m1');
  });

  test('an older payload with no media gets an empty list', () => {
    const { media: _gone, ...older } = payload;
    assert.deepEqual(addressedForStudio(older as ReplayPayload, 'f1').media, []);
    assert.equal(studioMediaCollection('f1'), '/studio/vuelos/f1/medios');
  });
});
