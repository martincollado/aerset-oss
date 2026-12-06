// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { tooltipPlacement, tooltipRow, tooltipStamp } from './tooltip.ts';

/**
 * THE THREE PURE HALVES of the chart tooltip (#256), tested where they can be.
 *
 * The tooltip itself is a `div` moved by hand inside a uPlot canvas, and `node
 * --test` has neither. What it CAN check is everything the box decides before it
 * is painted, which is also everything that can be quietly wrong:
 *
 * - the side it jumps to, because a box that stays on the right at the right
 *   edge is a box drawn outside the plot, i.e. a reading nobody can see;
 * - the text of a row, because `factor` and `unit` are two different things —
 *   3,6 turns m/s into km/h and « km/h» is what gets printed — and a row that
 *   printed the record's value with the display's unit is a WRONG figure, not an
 *   ugly one;
 * - `mm:ss`, because it is the stamp the x axis already draws and the two have
 *   to agree about when something happened.
 *
 * The formatter is injected rather than imported: `@numbers` is a TypeScript
 * path alias and `node --test` does not resolve those, so a module that reached
 * for it directly could not be tested here at all. The stub below writes the
 * Spanish comma so the assertions read like the screen does.
 */

/** What `formatDecimals` does, in the two lines this file needs. */
const format = (value: number | null | undefined, decimals: number) =>
  typeof value === 'number' && Number.isFinite(value)
    ? value.toFixed(decimals).replace('.', ',')
    : '—';

describe('the stamp of the moment', () => {
  test('is minutes and seconds from take-off', () => {
    assert.equal(tooltipStamp(0), '0:00');
    assert.equal(tooltipStamp(9), '0:09');
    assert.equal(tooltipStamp(65.4), '1:05');
    assert.equal(tooltipStamp(398.6), '6:39');
  });

  test('never goes below zero', () => {
    // The x scale can be dragged a hair past the take-off, and a tooltip that
    // said «-1:-3» would be a clock that runs backwards.
    assert.equal(tooltipStamp(-4), '0:00');
  });
});

describe('the row of a series', () => {
  test('applies the display factor and prints the unit', () => {
    const row = tooltipRow(
      { label: 'Velocidad', decimals: 1, unit: ' km/h', factor: 3.6 },
      6,
      format,
    );
    assert.deepEqual(row, { label: 'Velocidad', value: '21,6 km/h' });
  });

  test('a series without a factor is printed as it was recorded', () => {
    assert.deepEqual(tooltipRow({ label: 'Altura', unit: ' m' }, 22.7, format), {
      label: 'Altura',
      value: '23 m',
    });
  });

  test('a hole prints the absent glyph and NO unit', () => {
    // «— m» would read as a measurement of zero metres with a typo in it.
    assert.deepEqual(tooltipRow({ label: 'Altura', unit: ' m' }, null, format), {
      label: 'Altura',
      value: '—',
    });
    assert.deepEqual(tooltipRow({ label: 'Altura', unit: ' m' }, undefined, format), {
      label: 'Altura',
      value: '—',
    });
  });

  test('a hole is a hole even where a factor would have been applied', () => {
    assert.deepEqual(tooltipRow({ label: 'Velocidad', factor: 3.6, unit: ' km/h' }, null, format), {
      label: 'Velocidad',
      value: '—',
    });
  });
});

describe('where the box goes', () => {
  const area = { left: 40, top: 8, width: 300, height: 100 };
  const box = { width: 120, height: 40 };

  test('to the right of the cursor while there is room', () => {
    const at = tooltipPlacement({ left: 100, top: 50 }, box, area, 12);
    assert.equal(at.side, 'right');
    assert.equal(at.left, 112);
  });

  test('jumps to the other side near the right edge', () => {
    // 300 + 12 + 120 = 432 > 340, the right edge of the plot.
    const at = tooltipPlacement({ left: 300, top: 50 }, box, area, 12);
    assert.equal(at.side, 'left');
    assert.equal(at.left, 168);
  });

  test('is centred on the pointer and stays inside the plot', () => {
    assert.equal(tooltipPlacement({ left: 100, top: 50 }, box, area, 12).top, 30);
    // Against the top edge and against the bottom one, clamped both times.
    assert.equal(tooltipPlacement({ left: 100, top: 10 }, box, area, 12).top, 8);
    assert.equal(tooltipPlacement({ left: 100, top: 106 }, box, area, 12).top, 68);
  });

  test('a box taller than the plot starts at the top of it', () => {
    // The cockpit's charts are 110 px tall and a four-series box is close to
    // that: the alternative is a box hanging under the graph.
    const tall = { width: 120, height: 140 };
    assert.equal(tooltipPlacement({ left: 100, top: 50 }, tall, area, 12).top, 8);
  });

  test('a box wider than the plot is pinned to its left edge', () => {
    const wide = { width: 400, height: 40 };
    const at = tooltipPlacement({ left: 100, top: 50 }, wide, area, 12);
    assert.equal(at.left, 40);
  });

  test('clamps into the plot when neither side has room', () => {
    // A cursor near the right edge with a box that does not fit to its left
    // either: it is pushed inside the plot rather than half-drawn outside it.
    const at = tooltipPlacement({ left: 335, top: 50 }, { width: 290, height: 40 }, area, 12);
    assert.equal(at.side, 'left');
    assert.equal(at.left, 40);
  });
});
