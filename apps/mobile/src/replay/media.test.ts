// SPDX-License-Identifier: AGPL-3.0-or-later
import { readMedia, spanText, summaryText, videoTolerance } from './media';
import { REPLAY_CONTRACT, readReplay } from './telemetry';

/**
 * The photos and the videos the record MARKED, on the phone (2026-10-01).
 *
 * Same rules as the web's `lib/replay/media.ts` — one shot per `photo` event, a
 * clip per start…stop, an open clip runs to the last sample and is said, and the
 * events win over the header's figures — pinned here because the two clients
 * agree by quoting the API, not each other.
 */

const samples = {
  tMs: [0, 1000, 2000, 3000, 4000, 5000, 6000],
  lat: [0, 43.46, 43.461, 43.462, 43.463, 43.464, 43.465],
  lon: [0, -3.81, -3.811, -3.812, -3.813, -3.814, -3.815],
};

const words = {
  photoOne: '{n} foto',
  photoMany: '{n} fotos',
  videoOne: '{n} vídeo',
  videoMany: '{n} vídeos',
  none: 'Nada',
  hours: 'h',
  minutes: 'min',
  seconds: 's',
};

describe('readMedia', () => {
  test('a shot per photo, placed on the nearest sample; a (0, 0) is not a place', () => {
    const media = readMedia(
      [
        { tMs: 2100, kind: 'photo' },
        { tMs: 0, kind: 'photo' },
      ],
      samples,
      { photoCount: 2, videoSeconds: null },
    );
    expect(media.shots).toEqual([
      { n: 1, tMs: 0, lat: null, lon: null },
      { n: 2, tMs: 2100, lat: 43.461, lon: -3.811 },
    ]);
    expect(media.summary.photosDiffer).toBe(false);
  });

  test('a start with no stop ends with the record, and the points follow the track', () => {
    const media = readMedia([{ tMs: 3000, kind: 'video_start' }], samples, {
      photoCount: null,
      videoSeconds: null,
    });
    expect(media.clips).toHaveLength(1);
    expect(media.clips[0]).toMatchObject({ startMs: 3000, endMs: 6000, openEnd: true });
    expect(media.clips[0]?.points).toHaveLength(4);
    expect(media.summary.openEnds).toBe(1);
  });

  test('a stop with no start began with the record', () => {
    const media = readMedia([{ tMs: 2000, kind: 'video_stop' }], samples, {
      photoCount: null,
      videoSeconds: null,
    });
    expect(media.clips[0]).toMatchObject({ startMs: 0, endMs: 2000, openStart: true });
  });

  test('the header is checked, and the events win', () => {
    const media = readMedia(
      [
        { tMs: 1000, kind: 'video_start' },
        { tMs: 5000, kind: 'video_stop' },
        { tMs: 2000, kind: 'photo' },
      ],
      samples,
      { photoCount: 4, videoSeconds: 4 },
    );
    expect(media.summary.photos).toBe(1);
    expect(media.summary.photosDiffer).toBe(true);
    expect(media.summary.videoDiffers).toBe(false);
    const off = readMedia(
      [
        { tMs: 1000, kind: 'video_start' },
        { tMs: 5000, kind: 'video_stop' },
      ],
      samples,
      { photoCount: null, videoSeconds: 4 + videoTolerance(1) + 1 },
    );
    expect(off.summary.videoDiffers).toBe(true);
  });
});

describe('the words', () => {
  test('the sentence and the span', () => {
    const media = readMedia(
      [
        { tMs: 1000, kind: 'photo' },
        { tMs: 2000, kind: 'photo' },
        { tMs: 0, kind: 'video_start' },
        { tMs: 6000, kind: 'video_stop' },
      ],
      samples,
      { photoCount: null, videoSeconds: null },
    );
    expect(summaryText(media.summary, words)).toBe('2 fotos · 1 vídeo (6 s)');
    expect(spanText(260_000, words)).toBe('4 min 20 s');
    expect(
      summaryText(readMedia([], samples, { photoCount: null, videoSeconds: null }).summary, words),
    ).toBe('Nada');
  });
});

describe('readReplay carries it', () => {
  test('from the payload’s own columns', () => {
    const replay = readReplay({
      contract: REPLAY_CONTRACT,
      t_ms: samples.tMs,
      lat: samples.lat,
      lon: samples.lon,
      series: {},
      events: [{ t_ms: 3000, kind: 'photo', severity: 'info', code: 'photo', message: 'Foto' }],
      flight: { photo_count: 1, video_seconds: 0 },
    });
    expect(replay?.media.shots).toEqual([{ n: 1, tMs: 3000, lat: 43.462, lon: -3.812 }]);
    expect(replay?.media.summary.photosDiffer).toBe(false);
  });
});
