// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  type CardFile,
  calibrate,
  LONE_VOTE_MS,
  nominalStart,
  place,
  type RecordMarks,
  signedSpan,
} from './match.ts';

/**
 * Matching the card to the record (`match.ts`): the offset is MEASURED from the
 * record's own marks, the stray file cannot move it, a single vote is believed
 * only near the annotated start, and a file outside the record is another
 * flight's.
 */

// The record: annotated 18:33, take-off at 18:33:40 on the camera's clock.
const NOMINAL = nominalStart('2026-09-30', '18:33') as number;
const TAKEOFF = NOMINAL + 40_000;
const marks: RecordMarks = {
  photos: [15_000, 22_000, 118_000, 125_000, 131_000],
  clips: [
    { startMs: 30_000, endMs: 110_000 },
    { startMs: 140_000, endMs: 230_000 },
    { startMs: 300_000, endMs: 432_200, openEnd: true },
  ],
  durationMs: 432_200,
  nominalMs: NOMINAL,
};

const photo = (key: string, tRecord: number, skew = 0): CardFile => ({
  key,
  kind: 'photo',
  cameraMs: TAKEOFF + tRecord + skew,
  durationMs: null,
});
const video = (key: string, tRecord: number, durationMs: number, zone = 0): CardFile => ({
  key,
  kind: 'video',
  cameraMs: TAKEOFF + tRecord + zone,
  durationMs,
});

describe('calibrate', () => {
  test('the photos find the offset, and it is shown against the annotated start', () => {
    const files = [photo('a', 15_000, 300), photo('b', 22_000, -400), photo('c', 118_000, 200)];
    const cal = calibrate(files, marks);
    assert.equal(cal.method, 'marks');
    assert.equal(cal.photo?.paired, 3);
    assert.equal(cal.photo?.offsetMs, TAKEOFF + 200);
    assert.equal(cal.adjustMs, 40_200);
  });

  test('a file from another flight does not move the median', () => {
    const files = [
      photo('a', 15_000),
      photo('b', 22_000),
      photo('c', 125_000),
      photo('stray', 3 * 3_600_000),
    ];
    const cal = calibrate(files, marks);
    assert.equal(cal.photo?.offsetMs, TAKEOFF);
    const placed = place(files, marks, cal);
    assert.deepEqual(
      placed.map((p) => [p.key, p.status, p.tMs]),
      [
        ['a', 'ok', 15_000],
        ['b', 'ok', 22_000],
        ['c', 'ok', 125_000],
        ['stray', 'outside', null],
      ],
    );
  });

  test('videos are matched on their START and their LENGTH', () => {
    const files = [video('v1', 30_000, 80_000), video('v2', 140_000, 90_000)];
    const cal = calibrate(files, marks);
    assert.equal(cal.video?.paired, 2);
    assert.equal(cal.video?.offsetMs, TAKEOFF);
    // A clip of the wrong length is not a vote for that mark.
    const wrong = calibrate([video('v1', 30_000, 20_000)], { ...marks, nominalMs: null });
    assert.equal(wrong.video, null);
  });

  test('videos in UTC and photos in local time: each keeps its own offset, and it is said', () => {
    const files = [
      photo('a', 15_000),
      photo('b', 22_000),
      video('v1', 30_000, 80_000, -2 * 3_600_000),
      video('v2', 140_000, 90_000, -2 * 3_600_000),
    ];
    const cal = calibrate(files, marks);
    assert.equal(cal.videoZoneMs, -2 * 3_600_000);
    const placed = place(files, marks, cal);
    assert.deepEqual(
      placed.map((p) => p.tMs),
      [15_000, 22_000, 30_000, 140_000],
    );
  });

  test('ONE vote is believed only near the annotated start', () => {
    const near = calibrate([photo('a', 15_000)], marks);
    assert.equal(near.photo?.paired, 1);
    // The flight before, the same afternoon: one photo, one mark, and they «agree».
    const before = calibrate(
      [{ ...photo('a', 0), cameraMs: TAKEOFF - LONE_VOTE_MS - 600_000 }],
      marks,
    );
    assert.equal(before.photo, null);
    assert.equal(before.method, 'annotated');
    assert.equal(
      place([{ ...photo('a', 0), cameraMs: TAKEOFF - LONE_VOTE_MS - 600_000 }], marks, before)[0]
        .status,
      'outside',
    );
  });

  test('no marks at all: the annotated start, said, and a manual correction on top', () => {
    const bare: RecordMarks = { ...marks, photos: [], clips: [] };
    const files = [photo('a', 100_000)];
    const cal = calibrate(files, bare);
    assert.equal(cal.method, 'annotated');
    assert.equal(cal.adjustMs, null);
    assert.equal(place(files, bare, cal)[0].tMs, 140_000);
    assert.equal(place(files, bare, cal, -40_000)[0].tMs, 100_000);
  });

  test('a file with no time is undated, and nothing at all to go by is undated too', () => {
    const undated: CardFile = { key: 'x', kind: 'photo', cameraMs: null, durationMs: null };
    const cal = calibrate([undated], { ...marks, nominalMs: null, photos: [] });
    assert.equal(cal.method, 'none');
    assert.equal(place([undated, photo('a', 1)], marks, cal)[0].status, 'undated');
    assert.equal(place([undated, photo('a', 1)], marks, cal)[1].status, 'undated');
  });

  test('a video that started before take-off and runs into the flight is the flight’s', () => {
    const cal = calibrate([photo('a', 15_000), photo('b', 22_000)], marks);
    const placed = place([video('v', -50_000, 70_000)], marks, cal);
    assert.equal(placed[0].status, 'ok');
    assert.equal(placed[0].tMs, 0);
  });
});

describe('the words', () => {
  const units = { hours: 'h', minutes: 'min', seconds: 's' };
  test('signed, to the second', () => {
    assert.equal(signedSpan(3_000, units), '+3 s');
    assert.equal(signedSpan(-72_000, units), '−1 min 12 s');
    assert.equal(signedSpan(7_200_000, units), '+2 h');
    assert.equal(signedSpan(0, units), '+0 s');
  });
  test('the annotated start, with or without seconds', () => {
    assert.equal(nominalStart('2026-09-30', '18:33:12'), Date.UTC(2026, 8, 30, 18, 33, 12));
    assert.equal(nominalStart(null, '18:33'), null);
  });
});
