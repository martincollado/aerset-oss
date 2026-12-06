// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  canAddAnother,
  canMark,
  FRAME_MAX_PX,
  frameSize,
  frameSrc,
  keepPolling,
  keyframeMoments,
  MAX_DURATION_MS,
  MAX_RECORD_MS,
  type PreflightProposal,
  type PreflightVideo,
  percentOf,
  pickRecordingType,
  RECORD_BITS_PER_SECOND,
  RECORD_HEIGHT,
  RECORD_WIDTH,
  secondsLeft,
  uploadName,
  videoClient,
  wholeSeconds,
} from './preflight-video.ts';

const S = '019f0000-0000-7000-8000-000000000001';
const V = '019f0000-0000-7000-8000-000000000002';
const F = '019f0000-0000-7000-8000-000000000003';

function video(status: PreflightVideo['status']): PreflightVideo {
  return {
    id: V,
    session_id: S,
    shoot_id: S,
    flight_id: null,
    status,
    status_label: status,
    error: null,
    error_code: null,
    created_at: '2026-10-01T15:00:00Z',
    by_me: true,
    duration_ms: 24_000,
    video_bytes: 1,
    video_available: true,
    video_expires_at: '2026-10-31T15:00:00Z',
    video_deleted_at: null,
    retention_note: '',
    frames: [],
    reading: null,
  };
}

test('the keyframes sit in the middle of each quarter of the clip', () => {
  assert.deepEqual(keyframeMoments(24_000), [3_000, 9_000, 15_000, 21_000]);
  assert.deepEqual(keyframeMoments(30_000), [3_750, 11_250, 18_750, 26_250]);
});

test('a short clip still gives distinct moments inside it, and a broken one gives none', () => {
  const tiny = keyframeMoments(3);
  assert.deepEqual(tiny, [0, 1, 2]);
  assert.ok(tiny.every((t) => t >= 0 && t < 3));
  assert.deepEqual(keyframeMoments(0), []);
  assert.deepEqual(keyframeMoments(Number.NaN), []);
  assert.deepEqual(keyframeMoments(Number.POSITIVE_INFINITY), []);
  assert.equal(keyframeMoments(31_000, 9).length, 4, 'never more than the server takes');
});

test('a frame is drawn at no more than 960 px a side and never enlarged', () => {
  assert.deepEqual(frameSize(1280, 720), { width: 960, height: 540 });
  assert.deepEqual(frameSize(720, 1280), { width: 540, height: 960 });
  assert.deepEqual(frameSize(640, 360), { width: 640, height: 360 });
  assert.equal(frameSize(0, 720), null);
  assert.equal(FRAME_MAX_PX, 960);
});

test('a frame path goes through the browser door, and nothing else does', () => {
  assert.equal(
    frameSrc(`/v1/shoots/${S}/preflight-videos/${V}/frames/${F}`),
    `/studio/api/rodando-video?shoot=${S}&video=${V}&frame=${F}`,
  );
  assert.equal(frameSrc('data:image/jpeg;base64,AAAA'), 'data:image/jpeg;base64,AAAA');
  assert.equal(frameSrc(`/v1/shoots/${S}/preflight-videos/${V}/frames/x`), null);
  assert.equal(frameSrc(`https://evil.example/v1/shoots/${S}/x`), null);
  assert.equal(frameSrc(`/v1/shoots/${S}/../tenant/preflight-videos/${V}/frames/${F}`), null);
});

test('the list is asked again only while a reading is on its way', () => {
  assert.equal(keepPolling(null), false);
  assert.equal(keepPolling([]), false);
  assert.equal(keepPolling([video('queued')]), true);
  assert.equal(keepPolling([video('done'), video('running')]), true);
  assert.equal(keepPolling([video('done'), video('failed')]), false);
});

test('three takes per session', () => {
  assert.equal(canAddAnother(null), true);
  assert.equal(canAddAnother([video('done'), video('done')]), true);
  assert.equal(canAddAnother([video('done'), video('done'), video('failed')]), false);
});

test('the recorder prefers MP4, then WebM, and survives a browser that throws', () => {
  assert.equal(
    pickRecordingType(() => true),
    'video/mp4;codecs=avc1',
  );
  assert.equal(
    pickRecordingType((t) => t.startsWith('video/webm')),
    'video/webm;codecs=vp9',
  );
  assert.equal(
    pickRecordingType(() => {
      throw new Error('nope');
    }),
    undefined,
  );
  assert.equal(uploadName('video/mp4;codecs=avc1'), 'entorno.mp4');
  assert.equal(uploadName('video/quicktime'), 'entorno.mov');
  assert.equal(uploadName('video/webm;codecs=vp8'), 'entorno.webm');
});

test('the recording numbers are the measured ones', () => {
  assert.equal(RECORD_WIDTH, 1280);
  assert.equal(RECORD_HEIGHT, 720);
  assert.equal(RECORD_BITS_PER_SECOND, 2_500_000);
  assert.equal(MAX_RECORD_MS, 30_000);
  assert.ok(MAX_DURATION_MS > MAX_RECORD_MS, 'the server allows the encoder its slack');
  // Thirty seconds at the recorder's bitrate is far under the server's 48 MiB.
  assert.ok((RECORD_BITS_PER_SECOND / 8) * 30 < 48 * 1024 * 1024);
});

test('the countdown reads 30 … 1 and the progress is a whole percentage', () => {
  assert.equal(secondsLeft(0), 30);
  assert.equal(secondsLeft(29_001), 1);
  assert.equal(secondsLeft(30_000), 0);
  assert.equal(secondsLeft(-5), 30);
  assert.equal(percentOf(42, 100), 42);
  assert.equal(percentOf(5, 3), 100);
  assert.equal(percentOf(1, 0), null);
  assert.equal(wholeSeconds(400), 1);
  assert.equal(wholeSeconds(24_400), 24);
  assert.equal(wholeSeconds(0), 0);
});

test('a proposal is offered only while its line is open, and the local tick wins', () => {
  const p: PreflightProposal = {
    ref: 'r',
    checklist_item_id: F,
    label: 'l',
    state: 'TODO',
    reason: 'x',
  };
  assert.equal(
    canMark(p, () => undefined),
    true,
  );
  assert.equal(
    canMark({ ...p, state: 'DONE' }, () => undefined),
    false,
  );
  assert.equal(
    canMark(p, () => true),
    false,
    'ticked on this screen after the reading',
  );
  assert.equal(
    canMark({ ...p, checklist_item_id: null }, () => false),
    false,
  );
});

test('the client speaks only to its own door', () => {
  const c = videoClient(S);
  assert.equal(c.uploadUrl(V), `/studio/api/rodando-video?shoot=${S}&session=${V}`);
});
