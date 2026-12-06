// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { aircraftFromCatalogue, catalogueRowFor, modelKey } from './models.ts';

const row = (over: Record<string, unknown> = {}) =>
  ({
    id: 'id-1',
    brand: 'DJI',
    model: 'Mini 3 Pro',
    has_model: true,
    model_author: 'wishmaster88',
    model_licence: 'CC BY 4.0',
    model_source_url: 'https://sketchfab.com/3d-models/x',
    model_yaw_deg: 90,
    ...over,
  }) as never;

test('a ready row becomes a viewer model with its credit and the proxy address', () => {
  const a = aircraftFromCatalogue(row());
  assert.ok(a);
  assert.equal(a.url, '/api/catalogo/id-1/modelo');
  assert.equal(a.title, 'DJI Mini 3 Pro');
  assert.equal(a.credit?.licenceUrl, 'https://creativecommons.org/licenses/by/4.0/');
  assert.ok(Math.abs(a.yawOffset - Math.PI / 2) < 1e-12);
});

test('no model is NO viewer; own work is a viewer with NO credit', () => {
  assert.equal(aircraftFromCatalogue(row({ has_model: false })), null);
  const own = aircraftFromCatalogue(
    row({ model_author: null, model_licence: null, model_source_url: null }),
  );
  assert.ok(own);
  assert.equal(own.credit, null);
});

test('an unknown licence label links to the work, which states it', () => {
  const a = aircraftFromCatalogue(row({ model_licence: 'Royalty free' }));
  assert.equal(a?.credit?.licenceUrl, 'https://sketchfab.com/3d-models/x');
});

test('a credit with an author and nothing else still names the author', () => {
  const a = aircraftFromCatalogue(row({ model_licence: null, model_source_url: null }));
  assert.equal(a?.credit?.author, 'wishmaster88');
  assert.equal(a?.credit?.licence, '');
  assert.equal(a?.credit?.sourceUrl, '');
});

test('a flight names its aircraft with or without the brand and both find the row', () => {
  const rows = [row(), row({ id: 'id-2', brand: 'Autel', model: 'EVO II' })];
  assert.equal(catalogueRowFor('DJI Mini 3 Pro', rows)?.id, 'id-1');
  assert.equal(catalogueRowFor('Mini 3 Pro', rows)?.id, 'id-1');
  assert.equal(catalogueRowFor('  mini  3  pro ', rows)?.id, 'id-1');
  assert.equal(catalogueRowFor('Mavic 3', rows), null);
  assert.equal(catalogueRowFor(null, rows), null);
});

test('the key folds case and whitespace and nothing else', () => {
  assert.equal(modelKey('DJI', ' Mini   3 Pro'), 'dji mini 3 pro');
});
