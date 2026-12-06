// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { describe, test } from 'node:test';
import {
  clipAt,
  type MediaEvent,
  type MediaSummaryWords,
  readMedia,
  spanText,
  summaryText,
  videoTolerance,
} from './media.ts';
import { parseReplay } from './model.ts';
import type { ReplayPayload } from './types.ts';

/**
 * The photos and the videos the RECORD marked (`media.ts`).
 *
 * The rows are written by hand on purpose: the reference fixture carries an
 * older parser's shape (three `video_start` and no stop), which is one of the
 * cases below and not a flight to measure the ordinary one against.
 */

const nowhere = (t: number) => ({ index: Math.round(t / 100), lat: null, lon: null });

function ev(t_ms: number, kind: string): MediaEvent {
  return { t_ms, kind };
}

const ES: MediaSummaryWords = {
  photoOne: '{n} foto',
  photoMany: '{n} fotos',
  videoOne: '{n} vídeo',
  videoMany: '{n} vídeos',
  none: 'Sin fotos ni vídeos marcados',
  hours: 'h',
  minutes: 'min',
  seconds: 's',
};

describe('readMedia', () => {
  test('a shot per photo event, a clip per start…stop pair, in time order', () => {
    const media = readMedia(
      [
        ev(9_000, 'video_stop'),
        ev(1_000, 'photo'),
        ev(4_000, 'video_start'),
        ev(2_500, 'photo'),
        ev(500, 'flight_mode'),
      ],
      60_000,
      nowhere,
    );
    assert.deepEqual(
      media.shots.map((s) => [s.n, s.tMs]),
      [
        [1, 1_000],
        [2, 2_500],
      ],
    );
    assert.deepEqual(media.clips, [
      { n: 1, startMs: 4_000, endMs: 9_000, openEnd: false, openStart: false },
    ]);
    assert.equal(media.summary.videoMs, 5_000);
  });

  test('a start with no stop runs to the end of the record, and says so', () => {
    const media = readMedia([ev(30_000, 'video_start')], 90_000, nowhere);
    assert.deepEqual(media.clips, [
      { n: 1, startMs: 30_000, endMs: 90_000, openEnd: true, openStart: false },
    ]);
    assert.equal(media.summary.openEnds, 1);
  });

  test('a stop with no start began with the record', () => {
    const media = readMedia([ev(12_000, 'video_stop')], 90_000, nowhere);
    assert.deepEqual(media.clips, [
      { n: 1, startMs: 0, endMs: 12_000, openEnd: false, openStart: true },
    ]);
    assert.equal(media.summary.openStarts, 1);
  });

  test('a stop and a start in the same millisecond are two clips, never one of zero length', () => {
    const media = readMedia(
      [
        ev(20_000, 'video_start'),
        ev(10_000, 'video_start'),
        ev(20_000, 'video_stop'),
        ev(30_000, 'video_stop'),
      ],
      60_000,
      nowhere,
    );
    assert.deepEqual(
      media.clips.map((c) => [c.startMs, c.endMs]),
      [
        [10_000, 20_000],
        [20_000, 30_000],
      ],
    );
  });

  test('a repeated start while recording keeps the first one', () => {
    const media = readMedia(
      [ev(10_000, 'video_start'), ev(12_000, 'video_start'), ev(15_000, 'video_stop')],
      60_000,
      nowhere,
    );
    assert.deepEqual(
      media.clips.map((c) => [c.startMs, c.endMs]),
      [[10_000, 15_000]],
    );
  });

  test('the shot is placed through the locator — the cursor’s own sample', () => {
    const media = readMedia([ev(1_234, 'photo')], 10_000, (t) => ({
      index: 12,
      lat: 43 + t / 1e6,
      lon: -3,
    }));
    assert.deepEqual(media.shots[0], { n: 1, tMs: 1_234, index: 12, lat: 43.001234, lon: -3 });
  });
});

describe('the summary against the header', () => {
  test('agreeing figures are not a disagreement', () => {
    const media = readMedia(
      [ev(1_000, 'photo'), ev(2_000, 'photo'), ev(10_000, 'video_start'), ev(70_000, 'video_stop')],
      90_000,
      nowhere,
      { photo_count: 2, video_seconds: 60 },
    );
    assert.equal(media.summary.photosDiffer, false);
    assert.equal(media.summary.videoDiffers, false);
  });

  test('the frames’ seconds may lag a clip by one sample each, and no more', () => {
    // Three clips of 20 s: the header sums the intervals BETWEEN recording frames.
    const events = [0, 1, 2].flatMap((k) => [
      ev(10_000 + k * 30_000, 'video_start'),
      ev(30_000 + k * 30_000, 'video_stop'),
    ]);
    const within = readMedia(events, 120_000, nowhere, { video_seconds: 60 - videoTolerance(3) });
    assert.equal(within.summary.videoDiffers, false);
    const beyond = readMedia(events, 120_000, nowhere, {
      video_seconds: 60 - videoTolerance(3) - 1,
    });
    assert.equal(beyond.summary.videoDiffers, true);
  });

  test('a photo count the events do not reach is SAID, and the events are what is drawn', () => {
    const media = readMedia([ev(1_000, 'photo')], 10_000, nowhere, { photo_count: 3 });
    assert.equal(media.summary.photos, 1);
    assert.equal(media.summary.declaredPhotos, 3);
    assert.equal(media.summary.photosDiffer, true);
  });

  test('a row with no header figures is not a disagreement', () => {
    const media = readMedia([ev(1_000, 'photo')], 10_000, nowhere, {
      photo_count: null,
      video_seconds: null,
    });
    assert.equal(media.summary.photosDiffer, false);
    assert.equal(media.summary.videoDiffers, false);
  });
});

describe('the words', () => {
  test('«12 fotos · 3 vídeos (4 min 20 s)»', () => {
    const events: MediaEvent[] = [];
    for (let k = 0; k < 12; k++) events.push(ev(1_000 + k * 1_000, 'photo'));
    // 100 s + 100 s + 60 s = 260 s.
    events.push(ev(20_000, 'video_start'), ev(120_000, 'video_stop'));
    events.push(ev(130_000, 'video_start'), ev(230_000, 'video_stop'));
    events.push(ev(240_000, 'video_start'), ev(300_000, 'video_stop'));
    const { summary } = readMedia(events, 400_000, nowhere);
    assert.equal(summaryText(summary, ES), '12 fotos · 3 vídeos (4 min 20 s)');
  });

  test('the singular, an empty half dropped, and nothing at all', () => {
    const one = readMedia([ev(1_000, 'photo')], 10_000, nowhere).summary;
    assert.equal(summaryText(one, ES), '1 foto');
    const clip = readMedia([ev(0, 'video_start'), ev(45_000, 'video_stop')], 60_000, nowhere);
    assert.equal(summaryText(clip.summary, ES), '1 vídeo (45 s)');
    assert.equal(summaryText(readMedia([], 10_000, nowhere).summary, ES), ES.none);
  });

  test('the count goes through the caller’s number format', () => {
    const events = Array.from({ length: 1_200 }, (_, k) => ev(k * 10, 'photo'));
    const { summary } = readMedia(events, 20_000, nowhere);
    assert.equal(
      summaryText(summary, ES, (n) => n.toLocaleString('es-ES', { useGrouping: 'always' })),
      '1.200 fotos',
    );
  });

  test('spanText rounds to the second and names the units it uses', () => {
    assert.equal(spanText(44_600, ES), '45 s');
    assert.equal(spanText(60_000, ES), '1 min');
    assert.equal(spanText(3_725_000, ES), '1 h 2 min');
    assert.equal(spanText(3_600_000, ES), '1 h');
  });
});

describe('clipAt', () => {
  test('inside, on the edges, and outside', () => {
    const { clips } = readMedia(
      [ev(10_000, 'video_start'), ev(20_000, 'video_stop')],
      60_000,
      nowhere,
    );
    assert.equal(clipAt(clips, 10_000), 0);
    assert.equal(clipAt(clips, 20_000), 0);
    assert.equal(clipAt(clips, 25_000), -1);
  });
});

describe('the model carries it', () => {
  test('the reference fixture: three starts, no stop — ONE open clip, said', () => {
    const payload = JSON.parse(
      readFileSync(new URL('../../fixtures/replay-sample.json', import.meta.url), 'utf-8'),
    ) as ReplayPayload;
    const model = parseReplay(payload);
    assert.equal(model.media.clips.length, 1);
    assert.equal(model.media.clips[0].openEnd, true);
    assert.equal(model.media.clips[0].endMs, model.durationMs);
    // Its sample is the cursor's own.
    const placed = parseReplay({
      ...payload,
      events: [{ t_ms: 60_000, kind: 'photo', severity: 'info', code: 'photo', message: null }],
    });
    const shot = placed.media.shots[0];
    assert.equal(placed.tMs[shot.index], 60_000);
    assert.equal(shot.lat, placed.lat[shot.index]);
  });
});
