// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  clusterByPixels,
  liveMarkAt,
  locatedMarks,
  type PhotoMark,
  photoPulses,
  resolvePhotos,
} from './photos.ts';
import type { ReplayPhoto } from './types.ts';

/**
 * The two questions #246 asks that a browser cannot answer: which marks share a
 * pin, and which one is being taken right now.
 *
 * Both are pure and both are the ones that break silently. A clustering that
 * loses a photo loses it with no error; a «live» mark that only looks forwards
 * lights up while playing and never while scrubbing back, which is exactly the
 * kind of thing nobody notices until somebody is looking for the moment of a
 * shot.
 *
 * The fixture the rest of `lib/replay` measures against carries NO photos —
 * measured in phase 2 (#243): the owner's Mini 3 Pro does not embed them. So the
 * rows here are written by hand and say so.
 */

function photo(over: Partial<ReplayPhoto> = {}): ReplayPhoto {
  return { id: 'a', t_ms: null, url: '/v1/flights/f/photos/a', lat: null, lon: null, ...over };
}

function mark(over: Partial<PhotoMark> = {}): PhotoMark {
  return { id: 'a', url: 'u', tMs: null, lat: null, lon: null, slot: 1, ...over };
}

describe('the moment a photo was taken, when the row has none', () => {
  test('a run of true frames is ONE pulse and not six', () => {
    // The shutter is reported for as long as the aircraft says so. Counting the
    // frames would report a burst where the pilot pressed once.
    const flags = [false, true, true, true, false, false];
    assert.deepEqual(photoPulses(flags, [0, 100, 200, 300, 400, 500]), [100]);
  });

  test('two shutters with the flag falling between them are two pulses', () => {
    const flags = [false, true, false, true, false];
    assert.deepEqual(photoPulses(flags, [0, 100, 200, 300, 400]), [100, 300]);
  });

  test('a HOLE in the middle of a shutter does not split it in two', () => {
    // A dropped sample is «we do not know», not «the shutter closed». Reading it
    // as a false would end the pulse and open a second one on the next frame:
    // one photo counted twice, with nothing going red.
    const flags = [false, true, null, true, false];
    assert.deepEqual(photoPulses(flags, [0, 100, 200, 300, 400]), [100]);
  });

  test('a log that never carried the column yields nothing at all', () => {
    assert.deepEqual(photoPulses(undefined, [0, 100]), []);
  });

  test('the rows take the pulses IN ORDER, and a row with its own clock keeps it', () => {
    const rows = [photo({ id: 'a' }), photo({ id: 'b', t_ms: 9_000 }), photo({ id: 'c' })];
    const marks = resolvePhotos(rows, [1_000, 2_000, 3_000]);
    assert.deepEqual(
      marks.map((m) => [m.id, m.tMs]),
      [
        ['a', 1_000],
        ['b', 9_000],
        ['c', 2_000],
      ],
    );
  });

  test('a row past the last pulse keeps NO moment rather than borrowing one', () => {
    const marks = resolvePhotos([photo({ id: 'a' }), photo({ id: 'b' })], [1_000]);
    assert.deepEqual(
      marks.map((m) => m.tMs),
      [1_000, null],
    );
  });

  test('the slot counts from one, which is what the viewer prints', () => {
    const marks = resolvePhotos([photo({ id: 'a' }), photo({ id: 'b' })], []);
    assert.deepEqual(
      marks.map((m) => m.slot),
      [1, 2],
    );
  });
});

describe('which marks share one pin', () => {
  test('two points further apart than the radius stay two marks', () => {
    const groups = clusterByPixels(
      [
        { x: 0, y: 0 },
        { x: 40, y: 0 },
      ],
      10,
    );
    assert.deepEqual(groups, [[0], [1]]);
  });

  test('two points inside the radius become one', () => {
    const groups = clusterByPixels(
      [
        { x: 100, y: 100 },
        { x: 106, y: 102 },
      ],
      10,
    );
    assert.deepEqual(groups, [[0, 1]]);
  });

  test('a CHAIN is one pin even where its ends are far apart', () => {
    // A—B and B—C are each under the radius and A—C is not. They are still one
    // pin on screen, because B is under both of them.
    const groups = clusterByPixels(
      [
        { x: 0, y: 0 },
        { x: 9, y: 0 },
        { x: 18, y: 0 },
      ],
      10,
    );
    assert.deepEqual(groups, [[0, 1, 2]]);
  });

  test('every point comes back exactly once', () => {
    const points = [
      { x: 0, y: 0 },
      { x: 3, y: 3 },
      { x: 200, y: 200 },
      { x: 204, y: 199 },
      { x: 500, y: 12 },
    ];
    const groups = clusterByPixels(points, 10);
    const seen = groups.flat().sort((a, b) => a - b);
    assert.deepEqual(seen, [0, 1, 2, 3, 4]);
  });

  test('the group keeps the LOWEST index first, so the pin does not move on a zoom', () => {
    const groups = clusterByPixels(
      [
        { x: 50, y: 50 },
        { x: 0, y: 0 },
        { x: 52, y: 51 },
      ],
      10,
    );
    assert.deepEqual(groups, [[0, 2], [1]]);
  });

  test('no points is no groups, and not one empty group', () => {
    assert.deepEqual(clusterByPixels([], 10), []);
  });
});

describe('the mark that is being taken right now', () => {
  const marks = [
    mark({ id: 'a', tMs: 10_000, slot: 1 }),
    mark({ id: 'b', tMs: 20_000, slot: 2 }),
    mark({ id: 'c', tMs: null, slot: 3 }),
  ];

  test('inside the window it names the mark', () => {
    assert.equal(liveMarkAt(marks, 10_200, 700), 0);
  });

  test('the window looks BACKWARDS as well, or a scrub never lights anything', () => {
    assert.equal(liveMarkAt(marks, 9_500, 700), 0);
  });

  test('outside the window nothing is live', () => {
    assert.equal(liveMarkAt(marks, 15_000, 700), -1);
  });

  test('between two marks it takes the NEAREST and not the last one passed', () => {
    const pair = [mark({ id: 'a', tMs: 10_000 }), mark({ id: 'b', tMs: 10_400 })];
    assert.equal(liveMarkAt(pair, 10_350, 700), 1);
  });

  test('a mark with no moment is never live', () => {
    // It is still drawn and still listed: the picture is real even when the
    // second it was taken at is not.
    assert.equal(liveMarkAt([marks[2]], 0, 700), -1);
    assert.equal(liveMarkAt([marks[2]], 500_000, 700), -1);
  });
});

describe('which marks the map can draw at all', () => {
  test('only the ones the record placed', () => {
    const all = [
      mark({ id: 'a', lat: 43.1, lon: -3.1 }),
      mark({ id: 'b' }),
      mark({ id: 'c', lat: 43.2, lon: -3.2 }),
    ];
    assert.deepEqual(
      locatedMarks(all).map((m) => m.id),
      ['a', 'c'],
    );
  });
});
