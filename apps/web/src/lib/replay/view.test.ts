// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  domainOf,
  FLIGHT_PALETTE,
  flightColor,
  trackColorExpression,
  trackRamp,
} from './colors.ts';
import type { ReplayModel } from './model.ts';
import {
  CHART_IDS,
  DEFAULT_CHARTS,
  defaultView,
  LAYER_IDS,
  LINE_PIXELS,
  LINE_WIDTHS,
  readView,
} from './view.ts';

/**
 * The two pure halves of the replay's VIEW, tested where they can be.
 *
 * `readView` is the one that earns a test: it is the only thing standing between
 * a browser's `localStorage` — which holds whatever an older version of this
 * screen wrote there, plus whatever anybody typed into a console — and a cockpit
 * that opens with no layers, a colouring that does not exist or a chart list
 * naming a panel that was deleted two waves ago. Every one of those degrades
 * SILENTLY, which is why it is checked here rather than reviewed.
 *
 * It takes the parsed value rather than the string exactly so that this file does
 * not need a `localStorage`: `node --test` has none, and a test that had to fake
 * one would be testing the fake.
 */

describe('the remembered view', () => {
  test('nothing stored is the screen as it ships', () => {
    assert.deepEqual(readView(null), defaultView());
    assert.deepEqual(readView(undefined), defaultView());
    assert.deepEqual(readView('not an object'), defaultView());
    assert.deepEqual(readView(42), defaultView());
  });

  test('the five default panels are five of the ten that exist', () => {
    for (const id of DEFAULT_CHARTS) {
      assert.ok(CHART_IDS.includes(id), `${id} is not one of the panels`);
    }
    assert.equal(new Set(DEFAULT_CHARTS).size, DEFAULT_CHARTS.length);
  });

  test('every layer and every width has a word and a number behind it', () => {
    const view = defaultView();
    for (const id of LAYER_IDS) assert.equal(typeof view.layers[id], 'boolean');
    for (const name of LINE_WIDTHS) {
      assert.ok(LINE_PIXELS[name].line > 0);
      // The casing has to be WIDER than the line or there is no casing at all,
      // which is the whole reason it exists.
      assert.ok(LINE_PIXELS[name].casing > LINE_PIXELS[name].line);
    }
  });

  test('a stored document is honoured field by field', () => {
    const view = readView({
      layers: { telemetry: false, simplified: true },
      orthophoto: false,
      relief: false,
      colorBy: 'speed',
      lineWidth: 'thick',
      charts: ['gimbal', 'height'],
    });
    assert.equal(view.layers.telemetry, false);
    assert.equal(view.layers.simplified, true);
    // Not mentioned, so it keeps the default rather than becoming `false`.
    assert.equal(view.layers.aircraft, true);
    assert.equal(view.orthophoto, false);
    assert.equal(view.colorBy, 'speed');
    assert.equal(view.lineWidth, 'thick');
    // Back in the CATALOGUE's order and not the order they were written in.
    assert.deepEqual(view.charts, ['height', 'gimbal']);
  });

  test('a value that no longer exists falls back and never lands in the view', () => {
    const view = readView({
      colorBy: 'temperature',
      lineWidth: 'hairline',
      layers: { telemetry: 'yes', invented: true },
      charts: ['height', 'a-panel-that-was-deleted', 17, 'height'],
    });
    // Compared against the DEFAULT and not against a literal: what this pins is
    // that an unknown value falls back, and wave 60 moved which value that is.
    assert.equal(view.colorBy, defaultView().colorBy);
    assert.equal(view.lineWidth, defaultView().lineWidth);
    // A string is not a boolean, so the switch keeps its default.
    assert.equal(view.layers.telemetry, true);
    assert.ok(!('invented' in view.layers));
    // The unknown panel is dropped, the number is dropped, and the duplicate
    // cannot survive a filter through `CHART_IDS`.
    assert.deepEqual(view.charts, ['height']);
  });

  test('a reader who closed every chart meant it', () => {
    assert.deepEqual(readView({ charts: [] }).charts, []);
  });
});

describe('the colours', () => {
  test('a colour is a HEX and is read case-insensitively', () => {
    // The API folds it (`_human_fields`), and so does this: two spellings of one
    // colour would stop the picker marking the swatch that is already chosen,
    // which reads as «the colour did not save».
    assert.equal(flightColor('#FF0000'), '#ff0000');
    assert.equal(flightColor('#4385e4'), '#4385e4');
    // Anything that is not a hex is «no colour», and the row simply carries no
    // mark. A three-digit form is refused too: the column's own CHECK is six, so
    // a value like that could never have come from it.
    assert.equal(flightColor('#f00'), null);
    assert.equal(flightColor('amber'), null);
    assert.equal(flightColor('#fff; background-image: url(x)'), null);
    assert.equal(flightColor(null), null);
    assert.equal(flightColor(undefined), null);
  });

  test('every offered colour is one the reader could have stored', () => {
    for (const choice of FLIGHT_PALETTE) {
      // Lower case and six digits, or the API would refuse the very value this
      // screen offers — and the picker would stop marking it as chosen.
      assert.equal(flightColor(choice.hex), choice.hex, `${choice.name} is not storable`);
      assert.ok(choice.name.length > 0);
    }
    assert.equal(new Set(FLIGHT_PALETTE.map((c) => c.hex)).size, FLIGHT_PALETTE.length);
  });

  test('the domain of a column ignores its holes and never answers NaN', () => {
    assert.deepEqual(domainOf(Float32Array.from([3, 1, 9, 4])), [1, 9]);
    // A hole is `NaN` and not a zero (`model.ts`), and `Math.min` over it would
    // answer `NaN` for the whole flight — which would paint the entire track in
    // the neutral grey with nothing saying why.
    assert.deepEqual(domainOf(Float32Array.from([Number.NaN, 5, Number.NaN, 2])), [2, 5]);
    assert.equal(domainOf(Float32Array.from([Number.NaN, Number.NaN])), null);
    assert.equal(domainOf(new Float32Array(0)), null);
    // A column that never moves is a real flight — a hover — and it has a domain.
    assert.deepEqual(domainOf(Float32Array.from([7, 7, 7])), [7, 7]);
  });
});

/**
 * The colouring by a value, pinned at the two places where getting it wrong is
 * a lie rather than a crash (#254).
 *
 * A `ReplayModel` is a big object and `trackRamp` reads exactly one field of it,
 * so what is built below is a column and a cast — building a whole model would
 * be testing the builder.
 */

function columnOf(values: number[]): ReplayModel {
  const speed = Float32Array.from(values);
  return { speed, height: speed } as unknown as ReplayModel;
}

const RAMP: [string, string, string] = ['#111111', '#222222', '#333333'];

describe('a value with no reading is drawn in the neutral, never at the low end', () => {
  const expression = trackColorExpression('speed', [0, 3, 6], RAMP, '#999999');

  test('the shape is a case on HAS and not a bare interpolate', () => {
    // `interpolate` over an absent property reads `null`, which MapLibre
    // refuses; coalescing it to the low stop would paint «we do not know» as
    // «the slowest part of the flight», which is a different fact.
    assert.equal(expression[0], 'case');
    assert.deepEqual(expression[1], ['has', 'speed']);
    assert.equal(expression[3], '#999999');
  });

  test('the three stops travel in the column’s OWN unit', () => {
    // The legend prints km/h; the expression is compared against what the wire
    // carries, which is m/s. Scaling this too would paint the whole flight at
    // the low end and nothing would report it.
    assert.deepEqual(expression[2], [
      'interpolate',
      ['linear'],
      ['get', 'speed'],
      0,
      RAMP[0],
      3,
      RAMP[1],
      6,
      RAMP[2],
    ]);
  });

  test('the mode names the property, so a second mode is a second reading', () => {
    const byHeight = trackColorExpression('height', [0, 11, 22], RAMP, '#999999');
    assert.deepEqual(byHeight[1], ['has', 'height']);
  });
});

describe('the legend prints the unit a READER uses', () => {
  test('speed comes out in km/h, which is what the flight header says', () => {
    // The reference flight's maximum is 6,34 m/s and its header prints
    // «22,8 km/h». Two different maxima for one flight is the bug.
    const resolved = trackRamp(columnOf([0, 3.17, 6.34]), 'speed', RAMP);
    assert.ok(resolved);
    assert.equal(resolved.legend.unit, ' km/h');
    assert.ok(Math.abs(resolved.legend.high - 22.824) < 1e-3, `got ${resolved.legend.high}`);
    assert.ok(Math.abs(resolved.legend.mid - 11.412) < 1e-3, `got ${resolved.legend.mid}`);
    assert.equal(resolved.legend.low, 0);
    assert.equal(resolved.legend.decimals, 1);
    // …and the ramp MapLibre is handed stays in metres per second.
    assert.ok(Math.abs(resolved.ramp.stops[2] - 6.34) < 1e-6);
  });

  test('height comes out in metres, unscaled, and above the take-off point', () => {
    const resolved = trackRamp(columnOf([0, 11, 22.1]), 'height', RAMP);
    assert.ok(resolved);
    assert.equal(resolved.legend.unit, ' m');
    assert.equal(resolved.legend.decimals, 0);
    assert.ok(Math.abs(resolved.legend.high - 22.1) < 1e-6);
    assert.ok(Math.abs(resolved.legend.mid - 11.05) < 1e-6);
    assert.deepEqual(resolved.ramp.stops, resolved.ramp.stops.map(Number));
  });

  test('the middle point is between the two ends, whatever the unit', () => {
    for (const mode of ['speed', 'height'] as const) {
      const resolved = trackRamp(columnOf([2, 9]), mode, RAMP);
      assert.ok(resolved);
      const { low, mid, high } = resolved.legend;
      assert.ok(low < mid && mid < high, `${mode}: ${low} ${mid} ${high}`);
    }
  });

  test('a flight that never moved widens its span instead of throwing', () => {
    // MapLibre's `interpolate` refuses stops that are not strictly ascending.
    const resolved = trackRamp(columnOf([4, 4, 4]), 'speed', RAMP);
    assert.ok(resolved);
    assert.ok(resolved.ramp.stops[0] < resolved.ramp.stops[1]);
    assert.ok(resolved.ramp.stops[1] < resolved.ramp.stops[2]);
  });

  test('a column the log did not carry has no legend at all', () => {
    // `null` is what makes the panel say so in words and fall back to start→end.
    assert.equal(trackRamp(columnOf([Number.NaN, Number.NaN]), 'speed', RAMP), null);
    assert.equal(trackRamp(columnOf([1, 2]), 'time', RAMP), null);
  });
});

describe('the screen opens on a colouring that shows something', () => {
  test('the default is height and not the flown/pending split', () => {
    // The reader lands with the whole flight flown, so start→end is ONE colour;
    // and of the two that carry a value, speed is one flat colour for five
    // sixths of a real flight. The measurement is in `view.ts`.
    assert.equal(defaultView().colorBy, 'height');
  });

  test('the curtain ships OFF and the drop lines ship ON', () => {
    const view = defaultView();
    assert.equal(view.layers.curtain, false);
    assert.equal(view.layers.drops, true);
  });
});
