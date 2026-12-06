// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { RATES, transportClock, transportState } from './player.ts';

/**
 * The transport's three decisions, asserted where no browser is needed: what the
 * big button is showing, what the clock beside it reads, and which speeds exist.
 *
 * The player class itself is NOT tested here on purpose: it lives on
 * `requestAnimationFrame` and `performance.now()`, and a fake for both would be
 * a test of the fake. What is worth writing down is the part that decides what
 * somebody sees, and that part is three pure functions.
 */

describe('the state of the one big button', () => {
  test('paused before the end invites a play', () => {
    assert.equal(transportState(false, false), 'paused');
  });

  test('running offers the pause', () => {
    assert.equal(transportState(true, false), 'playing');
  });

  test('stopped ON the last sample invites a play again, not a pause', () => {
    // The owner's complaint in #256 ends here: a finished flight whose button
    // still said «pausa» would be a control that does nothing.
    assert.equal(transportState(false, true), 'ended');
  });

  test('the last frame of a run is still a run', () => {
    // The player emits the final moment BEFORE it calls `onEnd`, so both flags
    // are true for one frame. Playing wins, or the button flickers.
    assert.equal(transportState(true, true), 'playing');
  });
});

describe('the clock beside the button', () => {
  test('reads mm:ss / mm:ss', () => {
    assert.equal(transportClock(0, 432_200), '00:00 / 07:12');
  });

  test('a flight that opens at the start says so', () => {
    assert.equal(transportClock(0, 0), '00:00 / 00:00');
  });

  test('an hour of flight does not roll the minutes over', () => {
    assert.equal(transportClock(3_600_000, 3_600_000), '60:00 / 60:00');
  });

  test('both halves are formatted by the same rule', () => {
    const [left, right] = transportClock(65_000, 65_000).split(' / ');
    assert.equal(left, right);
    assert.equal(left, '01:05');
  });
});

describe('the speeds the transport offers', () => {
  test('there are four of them and 2× is one', () => {
    // #256 added 2×: 1× to 4× was the whole ladder, and 4× finishes a
    // seven-minute flight in a hundred seconds.
    assert.deepEqual([...RATES], [1, 2, 4, 16]);
  });

  test('they go up and every one of them is real time or faster', () => {
    for (let i = 0; i < RATES.length; i++) {
      assert.ok(RATES[i] >= 1, `${RATES[i]} would run the flight slower than it happened`);
      if (i > 0) assert.ok(RATES[i] > RATES[i - 1], 'the chips are drawn in this order');
    }
  });
});
