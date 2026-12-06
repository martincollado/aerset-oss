// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { Equipment, EquipmentCategory, EquipmentModel } from './api.ts';
import { matches, ownedByModel, shelfFor, slugFor, suggestComponents } from './catalogue.ts';

/**
 * The studio catalogue's logic (issue #276), run with `cd apps/web && pnpm test`.
 *
 * The rows below are the production catalogue's own names (measured 2026-09-23),
 * because the whole of `suggestComponents` is a claim about THOSE names: «Air 3»
 * is a prefix of «Air 3S», and DJI writes its batteries «Batería de Vuelo
 * Inteligente <aircraft>».
 */

function row(brand: string, model: string, category: EquipmentCategory): EquipmentModel {
  return { id: `${brand}-${model}`, brand, model, category } as EquipmentModel;
}

const CATALOGUE = [
  row('DJI', 'Air 3', 'DRONE_STAB'),
  row('DJI', 'Air 3S', 'DRONE_STAB'),
  row('DJI', 'Mini 4 Pro', 'DRONE_STAB'),
  row('DJI', 'Batería de Vuelo Inteligente Air 3', 'BATTERY'),
  row('DJI', 'Batería de Vuelo Inteligente Air 3S', 'BATTERY'),
  row('DJI', 'Batería de Vuelo Inteligente Mini 4 Pro', 'BATTERY'),
  row('DJI', 'Juego de filtros ND Mini 4 Pro (ND16/64/256)', 'FILTER'),
  row('DJI', 'RC 2', 'REMOTE'),
  row('DJI', 'RS 4', 'GIMBAL'),
  row('DJI', 'Osmo Pocket 3', 'CAMERA'),
  row('Lowepro', 'DroneGuard CS 400', 'ACCESSORY'),
];

test('a component that names the aircraft comes first, and «Air 3» is not «Air 3S»', () => {
  const air3 = CATALOGUE[0] as EquipmentModel;
  const names = suggestComponents(air3, CATALOGUE).map((m) => m.model);
  assert.equal(names[0], 'Batería de Vuelo Inteligente Air 3');
  // A battery is cut for ONE airframe: the 3S one is not offered at all.
  assert.ok(!names.includes('Batería de Vuelo Inteligente Air 3S'));
});

test('named components of every shelf lead, then same-brand kit that hangs off an aircraft', () => {
  const mini = CATALOGUE[2] as EquipmentModel;
  const names = suggestComponents(mini, CATALOGUE).map((m) => m.model);
  assert.deepEqual(names.slice(0, 2), [
    'Batería de Vuelo Inteligente Mini 4 Pro',
    'Juego de filtros ND Mini 4 Pro (ND16/64/256)',
  ]);
  assert.ok(names.includes('RC 2'), 'a same-brand remote is a fair suggestion');
});

test('ground kit and other brands are never suggested only for sharing a label', () => {
  const mini = CATALOGUE[2] as EquipmentModel;
  const names = suggestComponents(mini, CATALOGUE).map((m) => m.model);
  assert.ok(!names.includes('RS 4'), 'a gimbal is not a component of a drone');
  assert.ok(
    !names.includes('Batería de Vuelo Inteligente Air 3'),
    'another airframe’s battery is noise',
  );
  assert.ok(!names.includes('Osmo Pocket 3'));
  assert.ok(
    !names.includes('DroneGuard CS 400'),
    'another brand needs its name to name the aircraft',
  );
  assert.ok(!names.some((n) => n === 'Air 3' || n === 'Air 3S'), 'aircraft are not components');
});

test('a search matches every word in any order, without accents', () => {
  const battery = CATALOGUE[5] as EquipmentModel;
  assert.ok(matches(battery, 'mini 4 bateria'));
  assert.ok(matches(battery, 'DJI  Mini'));
  assert.ok(!matches(battery, 'mini 5'));
  assert.ok(matches(battery, '   '), 'an empty search shows everything');
});

test('owned units are counted by the catalogue row they came from', () => {
  const owned = ownedByModel([
    { catalog_model_id: 'a' },
    { catalog_model_id: 'a' },
    { catalog_model_id: null },
    { catalog_model_id: 'b' },
  ] as Equipment[]);
  assert.equal(owned.get('a'), 2);
  assert.equal(owned.get('b'), 1);
  assert.equal(owned.size, 2);
});

test('a shelf slug round-trips, and an unknown one means «everything»', () => {
  assert.equal(shelfFor('baterias'), 'BATTERY');
  assert.equal(slugFor('BATTERY'), 'baterias');
  assert.equal(shelfFor('nope'), null);
  assert.equal(shelfFor(null), null);
});
