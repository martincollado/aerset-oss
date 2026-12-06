// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  ANALYSIS_DEFAULT_CHARTS,
  CHART_PIXELS,
  CHART_SIZES,
  defaultAnalysisView,
  readAnalysisView,
} from './analysis-view.ts';
import { CHART_IDS, DEFAULT_CHARTS } from './view.ts';

/**
 * The analysis screen's remembered view, tested where `readView` is and for the
 * same reason: it is the only thing between a browser's `localStorage` — which
 * holds whatever an older version of this screen wrote, plus whatever anybody
 * typed into a console — and a screen that opens with no graphs, at a height
 * that does not exist, or naming a panel deleted two waves ago. Every one of
 * those degrades SILENTLY.
 *
 * It takes the parsed value rather than the string exactly so this file needs no
 * `localStorage`: `node --test` has none, and a test that had to fake one would
 * be testing the fake.
 */

describe('the remembered analysis view', () => {
  test('nothing stored is the screen as it ships', () => {
    assert.deepEqual(readAnalysisView(null), defaultAnalysisView());
    assert.deepEqual(readAnalysisView(undefined), defaultAnalysisView());
    assert.deepEqual(readAnalysisView('not an object'), defaultAnalysisView());
    assert.deepEqual(readAnalysisView(42), defaultAnalysisView());
  });

  test('the six it opens with are six of the ten that exist', () => {
    for (const id of ANALYSIS_DEFAULT_CHARTS) {
      assert.ok(CHART_IDS.includes(id), `${id} is not one of the panels`);
    }
  });

  test('they are NOT the cockpit’s five, which is the whole point of a second document', () => {
    assert.notDeepEqual([...ANALYSIS_DEFAULT_CHARTS], [...DEFAULT_CHARTS]);
  });

  test('a panel that no longer exists is dropped and the order is the catalogue’s', () => {
    const view = readAnalysisView({ charts: ['gimbal', 'ghost', 'height'] });
    assert.deepEqual(view.charts, ['height', 'gimbal']);
  });

  test('a reader who closed every graph MEANT it', () => {
    assert.deepEqual(readAnalysisView({ charts: [] }).charts, []);
  });

  test('a duplicate cannot get in', () => {
    assert.deepEqual(readAnalysisView({ charts: ['speed', 'speed'] }).charts, ['speed']);
  });

  test('a size that does not exist falls back rather than reaching the pixels', () => {
    assert.equal(readAnalysisView({ size: 'enormous' }).size, defaultAnalysisView().size);
    assert.equal(readAnalysisView({ size: 42 }).size, defaultAnalysisView().size);
    assert.equal(readAnalysisView({ size: 'tall' }).size, 'tall');
  });

  test('the readout is remembered in BOTH directions', () => {
    assert.equal(readAnalysisView({ readout: false }).readout, false);
    assert.equal(readAnalysisView({ readout: true }).readout, true);
    // Not a boolean is not an answer, so it is the default and not `false`.
    assert.equal(readAnalysisView({ readout: 'no' }).readout, defaultAnalysisView().readout);
  });

  test('every size has a height, and they go up', () => {
    const heights = CHART_SIZES.map((size) => CHART_PIXELS[size]);
    for (const height of heights) assert.ok(height > 0);
    for (let i = 1; i < heights.length; i++) assert.ok(heights[i] > heights[i - 1]);
    // The whole errand of #254: the analysis view's normal graph is more than
    // twice the cockpit's 110 px. A regression here is the strip chart coming
    // back.
    assert.ok(CHART_PIXELS.normal >= 220, `normal is ${CHART_PIXELS.normal} px`);
  });
});
