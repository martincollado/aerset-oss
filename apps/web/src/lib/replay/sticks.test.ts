// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { describe, test } from 'node:test';
import {
  buildSticks,
  CENTRED_TRAVEL,
  COUNTS_CENTRE,
  COUNTS_TRAVEL,
  DEFAULT_STICK_MODE,
  hasSticks,
  normalise,
  readStickMode,
  STICK_CHANNELS,
  STICK_LAYOUTS,
  STICK_MODES,
  stickPoints,
  stickScale,
} from './sticks.ts';
import type { ReplayPayload } from './types.ts';

/**
 * THE SIGNS OF THE FOUR CHANNELS, PINNED AGAINST THE REAL RECORD.
 *
 * `sticks.ts` decides that up and right are positive on both squares. All four
 * channels are equally plausible upside down: an instrument drawn with the
 * elevator inverted looks perfectly normal, moves when the pilot moves, and says
 * the opposite of what happened. Nothing in a review catches that, and no test
 * that only asserts «it returns a number in [−1, 1]» catches it either.
 *
 * So the anti-vacuity test is the one below: it takes the reference record, the
 * anonymised Mini 3 Pro of 4.323 samples the screen was built against, and
 * crosses each normalised channel against WHAT THE AIRCRAFT THEN DID —
 * `velocityX`/`velocityY` rotated into the airframe by `yaw` for the two
 * horizontal ones, the derivative of `height` for the throttle, the derivative
 * of `yaw` for the rudder. If the record, the contract or the normalisation ever
 * flipped, these correlations go from about +0,6…+0,9 to about −0,6…−0,9 and
 * every one of the four assertions fails.
 *
 * Two details of that measurement are what make it bite rather than pass on
 * noise, and both were measured before they were written:
 *
 *  1. **only the samples where the pilot actually moved the stick count**. The
 *     four sit exactly at the centre for 83,7 % to 91,6 % of this flight — a
 *     drone hovers — and a correlation dominated by nine thousand zeros against
 *     a drifting hover measures the drift, not the stick.
 *  2. **the aircraft's answer is read half a second later**. A quadcopter has to
 *     tilt before it moves: at lag 0 the elevator scores 0,87 and at 0,5 s it
 *     scores 0,93. The lag is not tuned to make the number pretty, it is the
 *     physics, and the test asserts a floor far below both.
 *
 * The fixture is read from disk rather than imported, like `analysis.test.ts`,
 * so 1,6 MB cannot end up in a bundle by accident.
 */

const FIXTURE = new URL('../../fixtures/replay-sample.json', import.meta.url);

function reference(): ReplayPayload {
  return JSON.parse(readFileSync(FIXTURE, 'utf-8')) as ReplayPayload;
}

/** Half a second at the reference record's 10 Hz. See the header. */
const RESPONSE_LAG = 5;
/** How far the stick has to be off centre to count as «the pilot moved it». */
const DEFLECTED = 0.08;

function correlate(stick: Float32Array, answer: (number | null)[]): { r: number; n: number } {
  const a: number[] = [];
  const b: number[] = [];
  for (let i = 0; i + RESPONSE_LAG < stick.length; i++) {
    const x = stick[i];
    const y = answer[i + RESPONSE_LAG];
    if (Number.isNaN(x) || Math.abs(x) < DEFLECTED) continue;
    if (typeof y !== 'number' || !Number.isFinite(y)) continue;
    a.push(x);
    b.push(y);
  }
  if (a.length < 2) return { r: 0, n: a.length };
  const meanA = a.reduce((sum, v) => sum + v, 0) / a.length;
  const meanB = b.reduce((sum, v) => sum + v, 0) / b.length;
  let top = 0;
  let varA = 0;
  let varB = 0;
  for (let i = 0; i < a.length; i++) {
    const da = a[i] - meanA;
    const db = b[i] - meanB;
    top += da * db;
    varA += da * da;
    varB += db * db;
  }
  if (varA === 0 || varB === 0) return { r: 0, n: a.length };
  return { r: top / Math.sqrt(varA * varB), n: a.length };
}

/** The derivative of a column against the record's own clock. */
function rateOf(tMs: number[], column: (number | null)[], wrap = false): (number | null)[] {
  const out: (number | null)[] = [null];
  for (let i = 1; i < tMs.length; i++) {
    const seconds = (tMs[i] - tMs[i - 1]) / 1000;
    const now = column[i];
    const before = column[i - 1];
    if (seconds <= 0 || typeof now !== 'number' || typeof before !== 'number') {
      out.push(null);
      continue;
    }
    let change = now - before;
    // A heading that goes from 179° to −179° turned two degrees, not 358.
    if (wrap) {
      while (change > 180) change -= 360;
      while (change < -180) change += 360;
    }
    out.push(change / seconds);
  }
  return out;
}

/** The record's own speed, rotated into the airframe: along the nose, and to
 *  the right of it. That is the frame the sticks are in and the log is not. */
function bodyFrame(payload: ReplayPayload): {
  forward: (number | null)[];
  right: (number | null)[];
} {
  const north = payload.series?.velocityX ?? [];
  const east = payload.series?.velocityY ?? [];
  const yaw = payload.series?.yaw ?? [];
  const forward: (number | null)[] = [];
  const right: (number | null)[] = [];
  for (let i = 0; i < payload.t_ms.length; i++) {
    const n = north[i];
    const e = east[i];
    const heading = yaw[i];
    if (typeof n !== 'number' || typeof e !== 'number' || typeof heading !== 'number') {
      forward.push(null);
      right.push(null);
      continue;
    }
    const a = (heading * Math.PI) / 180;
    forward.push(n * Math.cos(a) + e * Math.sin(a));
    right.push(-n * Math.sin(a) + e * Math.cos(a));
  }
  return { forward, right };
}

describe('the record really does put up and right above the centre', () => {
  const payload = reference();
  const table = buildSticks(payload.series, payload.t_ms.length);
  const { forward, right } = bodyFrame(payload);
  const climb = rateOf(payload.t_ms, payload.series?.height ?? []);
  const turn = rateOf(payload.t_ms, payload.series?.yaw ?? [], true);

  /** Far below every measured value (+0,63 is the weakest of the four) and far
   *  above zero, so a flipped sign is a failure and noise is not a pass. */
  const FLOOR = 0.4;
  /** A correlation over a handful of samples is not a measurement. */
  const ENOUGH = 100;

  const cases: [string, keyof typeof table.channels, (number | null)[]][] = [
    ['the elevator pushed forward flies the aircraft along its own nose', 'rcElevator', forward],
    ['the aileron pushed right flies the aircraft to its own right', 'rcAileron', right],
    ['the throttle pushed up makes the height go up', 'rcThrottle', climb],
    ['the rudder pushed right makes the heading grow', 'rcRudder', turn],
  ];

  for (const [what, channel, answer] of cases) {
    test(what, () => {
      const column = table.channels[channel];
      assert.ok(column, `the reference record carries ${channel}`);
      const { r, n } = correlate(column, answer);
      assert.ok(
        n >= ENOUGH,
        `only ${n} samples had ${channel} off centre — the measurement is not one`,
      );
      assert.ok(
        r > FLOOR,
        `${channel} against what the aircraft did came back at ${r.toFixed(3)}: ` +
          'a negative number here means the channel is upside down',
      );
    });
  }
});

describe('the two shapes of the wire are told apart and both are read', () => {
  test('the fixture is in the centred form, and it is not counts', () => {
    const payload = reference();
    const table = buildSticks(payload.series, payload.t_ms.length);
    for (const channel of STICK_CHANNELS) {
      assert.equal(table.scales[channel], 'centred', `${channel} of the fixture`);
    }
    assert.ok(table.present);
  });

  test('the counts the API serves come back over the same [−1, 1]', () => {
    // What `djilog._SERIES` stores: 364…1684 with 1024 at the centre.
    const counts = [364, COUNTS_CENTRE, 1684, null];
    assert.equal(stickScale(counts), 'counts');
    assert.equal(normalise(364, 'counts'), -1);
    // A count below the transmitter's floor is the link not being up yet, not a
    // thumb in the corner: the real record's first sample reads 0.
    assert.equal(normalise(0, 'counts'), null);
    assert.equal(normalise(363, 'counts'), null);
    assert.equal(normalise(COUNTS_CENTRE, 'counts'), 0);
    assert.equal(normalise(1684, 'counts'), 1);
    assert.equal(normalise(null, 'counts'), null);
  });

  test('the centred form the fixture carries lands on the same three numbers', () => {
    assert.equal(stickScale([-CENTRED_TRAVEL, 0, CENTRED_TRAVEL]), 'centred');
    assert.equal(normalise(-CENTRED_TRAVEL, 'centred'), -1);
    assert.equal(normalise(0, 'centred'), 0);
    assert.equal(normalise(CENTRED_TRAVEL, 'centred'), 1);
    // The two shapes describe the same stick, so the same physical position has
    // to normalise to the same number whichever way it travelled.
    const halfway = COUNTS_CENTRE + COUNTS_TRAVEL / 2;
    assert.equal(
      normalise(halfway, 'counts'),
      normalise(((halfway - COUNTS_CENTRE) / COUNTS_CENTRE) * 100, 'centred'),
    );
  });

  test('a stick trimmed past its own end stop stays inside the square', () => {
    assert.equal(normalise(2000, 'counts'), 1);
    assert.equal(normalise(-999, 'centred'), -1);
  });
});

describe('absent is absent and is never a dot in the middle', () => {
  test('a column that is not there, and one that is there and empty', () => {
    assert.equal(stickScale(undefined), null);
    assert.equal(stickScale([]), null);
    assert.equal(stickScale([null, null]), null);
    assert.equal(stickScale([Number.NaN]), null);
  });

  test('a record with no stick columns builds a table that says so', () => {
    const table = buildSticks({ height: [1, 2, 3] }, 3);
    assert.equal(table.present, false);
    for (const channel of STICK_CHANNELS) assert.equal(table.channels[channel], null);
    const { left, right } = stickPoints(table, 1, 'mode2');
    // `null` and not 0: the sticks of the reference flight sit EXACTLY at the
    // centre for 84–92 % of it, so a zero here is indistinguishable from a real
    // reading and would be read as «the pilot never touched anything».
    assert.deepEqual(left, { x: null, y: null });
    assert.deepEqual(right, { x: null, y: null });
  });

  test('one channel missing does not take the other three with it', () => {
    const table = buildSticks({ rcAileron: [1024], rcElevator: [1684], rcThrottle: [364] }, 1);
    assert.equal(table.present, true);
    const { left, right } = stickPoints(table, 0, 'mode2');
    assert.equal(left.y, -1, 'the throttle is on the left thumb in mode 2');
    assert.equal(left.x, null, 'and its rudder is not in this record');
    assert.deepEqual(right, { x: 0, y: 1 });
  });

  test('a hole inside a column is a hole and not a centre', () => {
    const table = buildSticks({ rcThrottle: [1684, null, 364] }, 3);
    const column = table.channels.rcThrottle;
    assert.ok(column);
    assert.ok(Number.isNaN(column[1]));
    assert.equal(stickPoints(table, 1, 'mode2').left.y, null);
  });

  test('an index off the end of the record reads as no data', () => {
    const table = buildSticks({ rcThrottle: [1024] }, 1);
    assert.equal(stickPoints(table, 7, 'mode2').left.y, null);
    assert.equal(stickPoints(table, -1, 'mode2').left.y, null);
  });

  test('availability is decided on the decimated table the map panel holds', () => {
    assert.equal(hasSticks(undefined), false);
    assert.equal(hasSticks({ height: [] }), false);
    assert.equal(hasSticks({ rcRudder: [] }), true);
  });
});

describe('the layout is the reader’s and the three modes really differ', () => {
  test('mode 2 is the default, which is what every DJI ships set to', () => {
    assert.equal(DEFAULT_STICK_MODE, 'mode2');
    assert.deepEqual(STICK_LAYOUTS.mode2.left, { x: 'rcRudder', y: 'rcThrottle' });
    assert.deepEqual(STICK_LAYOUTS.mode2.right, { x: 'rcAileron', y: 'rcElevator' });
  });

  test('mode 1 swaps the two VERTICAL channels and nothing else', () => {
    assert.equal(STICK_LAYOUTS.mode1.left.y, STICK_LAYOUTS.mode2.right.y);
    assert.equal(STICK_LAYOUTS.mode1.right.y, STICK_LAYOUTS.mode2.left.y);
    assert.equal(STICK_LAYOUTS.mode1.left.x, STICK_LAYOUTS.mode2.left.x);
    assert.equal(STICK_LAYOUTS.mode1.right.x, STICK_LAYOUTS.mode2.right.x);
  });

  test('mode 3 swaps the two HORIZONTAL channels and nothing else', () => {
    assert.equal(STICK_LAYOUTS.mode3.left.x, STICK_LAYOUTS.mode2.right.x);
    assert.equal(STICK_LAYOUTS.mode3.right.x, STICK_LAYOUTS.mode2.left.x);
    assert.equal(STICK_LAYOUTS.mode3.left.y, STICK_LAYOUTS.mode2.left.y);
    assert.equal(STICK_LAYOUTS.mode3.right.y, STICK_LAYOUTS.mode2.right.y);
  });

  test('every mode wires all four channels once', () => {
    for (const mode of STICK_MODES) {
      const layout = STICK_LAYOUTS[mode];
      const wired = [layout.left.x, layout.left.y, layout.right.x, layout.right.y];
      assert.deepEqual([...wired].sort(), [...STICK_CHANNELS].sort(), mode);
    }
  });

  test('a remembered mode from another version falls back to the default', () => {
    assert.equal(readStickMode('mode1'), 'mode1');
    assert.equal(readStickMode('mode4'), DEFAULT_STICK_MODE);
    assert.equal(readStickMode(undefined), DEFAULT_STICK_MODE);
    assert.equal(readStickMode(2), DEFAULT_STICK_MODE);
  });

  test('the same sample reads differently under the three modes', () => {
    const table = buildSticks(
      { rcAileron: [1684], rcElevator: [364], rcThrottle: [1684], rcRudder: [364] },
      1,
    );
    assert.deepEqual(stickPoints(table, 0, 'mode2'), {
      left: { x: -1, y: 1 },
      right: { x: 1, y: -1 },
    });
    assert.deepEqual(stickPoints(table, 0, 'mode1'), {
      left: { x: -1, y: -1 },
      right: { x: 1, y: 1 },
    });
    assert.deepEqual(stickPoints(table, 0, 'mode3'), {
      left: { x: 1, y: 1 },
      right: { x: -1, y: -1 },
    });
  });
});
