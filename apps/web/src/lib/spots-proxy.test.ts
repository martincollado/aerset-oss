// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { FORWARDED_PARAMS, panelUpstream, spotsUpstream } from './spots-proxy.ts';

test('a viewport goes to the list, and format=map to the compact route', () => {
  const box = new URLSearchParams({ north: '44', south: '43', east: '-3', west: '-4' });
  assert.equal(spotsUpstream(box), '/v1/public/spots?north=44&south=43&east=-3&west=-4');
  box.set('format', 'map');
  assert.equal(spotsUpstream(box), '/v1/public/spots/map?north=44&south=43&east=-3&west=-4');
});

test('only the known parameters travel, so nobody mints cache keys or routes', () => {
  const asked = new URLSearchParams({
    north: '44',
    difficulty: 'libre',
    format: 'objects',
    near: '1,2',
    locale: 'en',
    'x-evil': '1',
  });
  assert.equal(spotsUpstream(asked), '/v1/public/spots?north=44&difficulty=libre');
  assert.deepEqual(FORWARDED_PARAMS, [
    'north',
    'south',
    'east',
    'west',
    'difficulty',
    'drone_type',
  ]);
});

test('a card is asked by a slug that is a slug, and nothing else', () => {
  assert.equal(
    panelUpstream('costa-quebrada-urro-del-manzano-2', 'es'),
    '/v1/public/spots/costa-quebrada-urro-del-manzano-2/panel?locale=es',
  );
  // With the person's token on the studio door, a slash or a query in the
  // "slug" would be a request to ANOTHER route of the API in their name.
  for (const bad of [undefined, '', '../spots/blocks', 'a/b', 'a?b=1', 'Mayus', 'a%2Fb']) {
    assert.equal(panelUpstream(bad, 'es'), null, String(bad));
  }
});
