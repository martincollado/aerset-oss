// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  DISTANCE_TO_WIDTH,
  groupBySide,
  LABEL_FORMATS,
  MIN_MODULE_MM,
  planLabel,
  QUIET_ZONE_MODULES,
  TEXT_BAND_MM,
} from './label-size.ts';

/** The payload a label carries on production: 32 bytes, version 3 at level M. */
const PRO = 'https://app.aerset.com/q/7K2P9QX';

describe('the size of a label', () => {
  it('reads the module count from the encoder: 32 bytes are 29 x 29 at level M', () => {
    const plan = planLabel(PRO, 'DRONE_STAB');
    assert.equal(plan.level, 'M');
    assert.equal(plan.version, 3);
    assert.equal(plan.modules, 29);
  });

  it('an aircraft (~25 cm) gets 35 mm: a 25 mm symbol + quiet zone + band', () => {
    const plan = planLabel(PRO, 'DRONE_STAB');
    assert.equal(plan.format.sideMm, 35);
    assert.equal(plan.driver, 'distance');
    assert.deepEqual(plan.warnings, []);
    assert.ok(plan.symbolMm >= 25, `symbol ${plan.symbolMm}`);
    assert.ok(plan.readsUpToMm >= plan.distanceMm);
  });

  it('a battery or a remote (~15 cm) gets 25 mm', () => {
    for (const category of ['BATTERY', 'REMOTE']) {
      const plan = planLabel(PRO, category);
      assert.equal(plan.format.sideMm, 25, category);
      assert.deepEqual(plan.warnings, []);
    }
  });

  it('a case (~50 cm) gets the largest format and SAYS it falls short', () => {
    const plan = planLabel(PRO, 'ACCESSORY');
    assert.equal(plan.format.sideMm, LABEL_FORMATS.at(-1)?.sideMm);
    assert.deepEqual(plan.warnings, ['short_of_distance']);
    assert.ok(plan.readsUpToMm < plan.distanceMm);
    assert.ok(plan.readsUpToMm > 300, `reads ${plan.readsUpToMm}`);
  });

  it('fills the label: symbol, quiet zone and band add up to its side', () => {
    for (const category of ['DRONE_STAB', 'BATTERY', 'ACCESSORY']) {
      const plan = planLabel(PRO, category);
      assert.ok(Math.abs(plan.footprintMm + TEXT_BAND_MM - plan.format.sideMm) < 0.02);
      assert.ok(
        Math.abs(plan.footprintMm - plan.moduleMm * (plan.modules + 2 * QUIET_ZONE_MODULES)) < 0.05,
      );
      assert.ok(plan.moduleMm >= MIN_MODULE_MM);
      assert.ok(Math.abs(plan.readsUpToMm - plan.symbolMm * DISTANCE_TO_WIDTH) <= 1);
    }
  });

  it('a longer payload means more modules and, at the same label, smaller ones', () => {
    const long = 'https://app.aerset.com/studio/equipo?pieza=019f8ec6-5398-7000-8000-0000000000ab';
    const plan = planLabel(long, 'BATTERY');
    assert.equal(plan.version, 5);
    assert.equal(plan.modules, 37);
    // 37 modules x 0,5 mm is the floor here, not the distance: the MODULE drives it.
    assert.equal(plan.driver, 'module');
    assert.ok(plan.format.sideMm >= 25);
  });

  it('an override to a smaller format is honoured and its cost is said', () => {
    const plan = planLabel(PRO, 'DRONE_STAB', 20);
    assert.equal(plan.format.sideMm, 20);
    assert.equal(plan.auto.sideMm, 35);
    assert.equal(plan.overridden, true);
    assert.ok(plan.warnings.includes('short_of_distance'));
    assert.ok(plan.warnings.includes('module_below_min'));
  });

  it('an override that is not one of our formats is ignored', () => {
    const plan = planLabel(PRO, 'DRONE_STAB', 33);
    assert.equal(plan.format.sideMm, 35);
    assert.equal(plan.overridden, false);
    assert.equal(planLabel(PRO, 'DRONE_STAB', 35).overridden, false);
  });

  it('a category it does not know is read like an aircraft', () => {
    assert.equal(planLabel(PRO, 'SOMETHING_NEW').format.sideMm, 35);
  });

  it('groups the sheet by printed side, smallest first', () => {
    const items = ['ACCESSORY', 'BATTERY', 'DRONE_STAB', 'REMOTE'].map((c) => ({
      c,
      plan: planLabel(PRO, c),
    }));
    const groups = groupBySide(items);
    assert.deepEqual(
      groups.map(([side, list]) => [side, list.map((i) => i.c)]),
      [
        [25, ['BATTERY', 'REMOTE']],
        [35, ['DRONE_STAB']],
        [50, ['ACCESSORY']],
      ],
    );
  });

  it('offers formats smallest first, square and in whole millimetres', () => {
    const sides = LABEL_FORMATS.map((f) => f.sideMm);
    assert.deepEqual(
      sides,
      [...sides].sort((a, b) => a - b),
    );
    assert.ok(sides.every((s) => Number.isInteger(s)));
  });
});
