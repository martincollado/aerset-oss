// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { addonCents, euros, readBlocks, tierRanges } from './storage-addon.ts';

const TIERS = [
  { up_to: 3, unit_cents: 200 },
  { up_to: 19, unit_cents: 175 },
  { up_to: null, unit_cents: 125 },
];

test('volume pricing puts every pack at the tier of the total', () => {
  assert.equal(addonCents(0, TIERS), 0);
  assert.equal(addonCents(1, TIERS), 200);
  assert.equal(addonCents(3, TIERS), 600);
  // 200 GB = 4 packs = 7 €, the owner's figure.
  assert.equal(addonCents(4, TIERS), 700);
  // 1 TB = 20 packs = 25 €.
  assert.equal(addonCents(20, TIERS), 2500);
  assert.equal(addonCents(80, TIERS), 10000);
});

test('a tier list with a ceiling and nothing above prices nothing past it', () => {
  assert.equal(addonCents(5, [{ up_to: 3, unit_cents: 200 }]), null);
});

test('the ranges read 1–3, 4–19, 20+', () => {
  assert.deepEqual(tierRanges(TIERS), [
    { from: 1, to: 3, unitCents: 200 },
    { from: 4, to: 19, unitCents: 175 },
    { from: 20, to: null, unitCents: 125 },
  ]);
});

test('euros are written from whole cents in each language', () => {
  assert.equal(euros(175, 'es'), '1,75 €');
  assert.equal(euros(2500, 'en'), '€25.00');
  assert.equal(euros(5, 'es'), '0,05 €');
});

test('the field reads a whole number in range or nothing', () => {
  assert.equal(readBlocks(' 4 ', 80), 4);
  assert.equal(readBlocks('0', 80), 0);
  assert.equal(readBlocks('81', 80), null);
  assert.equal(readBlocks('2,5', 80), null);
  assert.equal(readBlocks('', 80), null);
  assert.equal(readBlocks('-1', 80), null);
});
