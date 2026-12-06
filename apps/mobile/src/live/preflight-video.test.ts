// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import type { LiveChecklist } from './model';
import {
  extractKeyframes,
  FRAME_MAX_BYTES,
  fitWithin,
  isWorking,
  keyframeMoments,
  libraryRefusal,
  listPreflightVideos,
  loadThumbnailer,
  MAX_DURATION_MS,
  MAX_SECONDS,
  MAX_VIDEO_BYTES,
  markableItem,
  newestFirst,
  type PreflightVideo,
  recordedDuration,
  removePreflightVideo,
  secondsLeft,
  shouldPoll,
  uploadPreflightVideo,
  videoPart,
  wholeSecond,
} from './preflight-video';

/**
 * The site video before take-off (#370), the half with no pixel in it: the
 * keyframe moments, the polling decision, the frontiers decided on the phone, the
 * multipart body and the two answers of a DELETE.
 */

/** The bytes the fake file system reports for a written keyframe, by its uri. */
const mockSizes: Record<string, number> = {};
const mockResizes: { uri: string; size: unknown }[] = [];
const mockSaves: { uri: string; compress: unknown }[] = [];

jest.mock('expo-file-system', () => ({
  Paths: { cache: 'file:///cache' },
  Directory: jest.fn().mockImplementation(() => ({ exists: true, create: jest.fn() })),
  File: Object.assign(
    jest.fn().mockImplementation((uri: string) => ({ size: mockSizes[uri] ?? 1000 })),
    { downloadFileAsync: jest.fn() },
  ),
}));

jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: (uri: string) => {
      const context = {
        resize: (size: unknown) => {
          mockResizes.push({ uri, size });
          return context;
        },
        renderAsync: async () => ({
          saveAsync: async ({ compress }: { compress: number }) => {
            mockSaves.push({ uri, compress });
            return { uri: `${uri}@${compress}.jpg` };
          },
        }),
      };
      return context;
    },
  },
}));

beforeEach(() => {
  for (const key of Object.keys(mockSizes)) delete mockSizes[key];
  mockResizes.length = 0;
  mockSaves.length = 0;
});

describe('the keyframe moments', () => {
  it('are the centres of four equal quarters of the clip', () => {
    expect(keyframeMoments(30_000)).toEqual([3750, 11250, 18750, 26250]);
    expect(keyframeMoments(8_000)).toEqual([1000, 3000, 5000, 7000]);
  });

  it('stay inside a very short clip and never ask for a negative time', () => {
    expect(keyframeMoments(2)).toEqual([0, 1, 1, 1]);
    for (const t of keyframeMoments(1)) expect(t).toBe(0);
  });

  it('ask for nothing when the duration is unknown or zero', () => {
    expect(keyframeMoments(0)).toEqual([]);
    expect(keyframeMoments(Number.NaN)).toEqual([]);
    expect(keyframeMoments(-5)).toEqual([]);
  });
});

describe('polling', () => {
  const video = (status: string) => ({ status }) as Pick<PreflightVideo, 'status'>;

  it('keeps going while ANY clip is queued or being read', () => {
    expect(shouldPoll([video('done'), video('queued')])).toBe(true);
    expect(shouldPoll([video('running')])).toBe(true);
    expect(isWorking(video('queued'))).toBe(true);
  });

  it('stops when every clip is read or failed, and with none at all', () => {
    expect(shouldPoll([video('done'), video('failed')])).toBe(false);
    expect(shouldPoll([])).toBe(false);
  });
});

describe('the recorder’s numbers', () => {
  it('counts down whole seconds from thirty and never below zero', () => {
    expect(MAX_SECONDS).toBe(30);
    expect(secondsLeft(0)).toBe(30);
    expect(secondsLeft(999)).toBe(30);
    expect(secondsLeft(1000)).toBe(29);
    expect(secondsLeft(45_000)).toBe(0);
  });

  it('sends a recorded duration between 1 ms and the recorder’s own ceiling', () => {
    expect(recordedDuration(0)).toBe(1);
    expect(recordedDuration(12_345.6)).toBe(12_346);
    // The clock includes the camera's start-up: never past the 30 s it enforced.
    expect(recordedDuration(30_420)).toBe(30_000);
    expect(recordedDuration(30_000)).toBeLessThanOrEqual(MAX_DURATION_MS);
  });

  it('reads a moment as the whole second a person reads', () => {
    expect(wholeSecond(3750)).toBe(4);
    expect(wholeSecond(0)).toBe(0);
  });
});

describe('shrinking a keyframe', () => {
  it('fits the longest side to 960 px and leaves a small one untouched', () => {
    expect(fitWithin(1920, 1080)).toEqual({ width: 960, height: 540 });
    expect(fitWithin(1080, 1920)).toEqual({ width: 540, height: 960 });
    expect(fitWithin(800, 600)).toBeNull();
    expect(fitWithin(0, 600)).toBeNull();
  });
});

describe('the video part', () => {
  it('names the container the camera or the library handed over', () => {
    expect(videoPart('file:///x/clip.mov', null)).toEqual({
      name: 'site.mov',
      type: 'video/quicktime',
    });
    expect(videoPart('file:///x/clip.mp4', null)).toEqual({ name: 'site.mp4', type: 'video/mp4' });
    expect(videoPart('ph://asset', 'video/quicktime').type).toBe('video/quicktime');
    expect(videoPart('file:///x/clip.webm', null).type).toBe('video/webm');
    // Unknown: mp4, the container both platforms record.
    expect(videoPart('content://media/123', null).type).toBe('video/mp4');
  });
});

describe('a clip from the library', () => {
  it('is refused on the phone past the API’s ceilings, never after the upload', () => {
    expect(libraryRefusal({ duration: 31_501, fileSize: 1000 })).toBe('tooLong');
    expect(libraryRefusal({ duration: 20_000, fileSize: MAX_VIDEO_BYTES + 1 })).toBe('tooBig');
    expect(libraryRefusal({ duration: null })).toBe('noDuration');
    expect(libraryRefusal({ duration: 0 })).toBe('noDuration');
  });

  it('goes when it fits, with or without a size the platform measured', () => {
    expect(libraryRefusal({ duration: MAX_DURATION_MS, fileSize: MAX_VIDEO_BYTES })).toBeNull();
    expect(libraryRefusal({ duration: 12_000 })).toBeNull();
  });
});

describe('the line a proposal would tick', () => {
  const checklist = {
    phases: [
      {
        phase: 'before_takeoff',
        items: [
          { id: 'done-1', label: 'Zona despejada', state: 'DONE' },
          { id: 'todo-1', label: 'Punto de despegue', state: 'TODO' },
        ],
      },
    ],
  } as unknown as LiveChecklist;

  it('is the screen’s own item while it is still to do', () => {
    expect(markableItem({ checklist_item_id: 'todo-1' }, checklist)?.label).toBe(
      'Punto de despegue',
    );
  });

  it('is nothing when done, unknown, unbacked or with no checklist', () => {
    expect(markableItem({ checklist_item_id: 'done-1' }, checklist)).toBeNull();
    expect(markableItem({ checklist_item_id: 'gone' }, checklist)).toBeNull();
    expect(markableItem({ checklist_item_id: null }, checklist)).toBeNull();
    expect(markableItem({ checklist_item_id: 'todo-1' }, null)).toBeNull();
  });
});

it('puts the newest clip first', () => {
  const a = { id: 'a', created_at: '2026-10-01T10:00:00Z' } as PreflightVideo;
  const b = { id: 'b', created_at: '2026-10-01T11:00:00Z' } as PreflightVideo;
  expect(newestFirst([a, b]).map((v) => v.id)).toEqual(['b', 'a']);
});

describe('the keyframes', () => {
  it('are four shrunk JPEGs at the four moments', async () => {
    const thumbnailer = jest.fn(async (uri: string, { time }: { time: number }) => ({
      uri: `${uri}#${time}`,
      width: 1920,
      height: 1080,
    }));
    const frames = await extractKeyframes('file:///clip.mov', 20_000, thumbnailer);
    expect(thumbnailer.mock.calls.map(([, o]) => o.time)).toEqual([2500, 7500, 12500, 17500]);
    expect(frames.map((f) => f.tMs)).toEqual([2500, 7500, 12500, 17500]);
    expect(mockResizes[0]?.size).toEqual({ width: 960, height: 540 });
    expect(mockSaves.every((s) => s.compress === 0.7)).toBe(true);
  });

  it('try a lighter pass over the cap and drop a frame that will not fit', async () => {
    const thumbnailer = async () => ({ uri: 'file:///t', width: 640, height: 360 });
    mockSizes['file:///t@0.7.jpg'] = FRAME_MAX_BYTES + 1;
    mockSizes['file:///t@0.5.jpg'] = FRAME_MAX_BYTES + 1;
    expect(await extractKeyframes('file:///clip.mov', 8_000, thumbnailer)).toEqual([]);
    mockSizes['file:///t@0.5.jpg'] = 90_000;
    const frames = await extractKeyframes('file:///clip.mov', 8_000, thumbnailer);
    expect(frames).toHaveLength(4);
    expect(frames[0]?.uri).toBe('file:///t@0.5.jpg');
  });

  it('lose one moment, never the others, when the decoder cannot seek to it', async () => {
    let call = 0;
    const thumbnailer = async () => {
      call += 1;
      if (call === 2) throw new Error('cannot seek');
      return { uri: `file:///t${call}`, width: 640, height: 360 };
    };
    expect(await extractKeyframes('file:///clip.mov', 8_000, thumbnailer)).toHaveLength(3);
  });

  it('are none, and the clip travels alone, without the native module', async () => {
    expect(await extractKeyframes('file:///clip.mov', 8_000, null)).toEqual([]);
  });
});

describe('the thumbnailer on an older binary', () => {
  afterEach(() => jest.dontMock('expo-video-thumbnails'));

  it('is the module when the binary carries it', () => {
    jest.isolateModules(() => {
      jest.doMock('expo-video-thumbnails', () => ({ getThumbnailAsync: jest.fn() }));
      const { loadThumbnailer: load } = require('./preflight-video');
      expect(typeof load()).toBe('function');
    });
  });

  it('is null, never a crash, when the native half is missing', () => {
    jest.isolateModules(() => {
      jest.doMock('expo-video-thumbnails', () => {
        throw new Error("Cannot find native module 'ExpoVideoThumbnails'");
      });
      const { loadThumbnailer: load } = require('./preflight-video');
      expect(load()).toBeNull();
    });
  });

  it('exists as a function in this module', () => {
    expect(typeof loadThumbnailer).toBe('function');
  });
});

describe('the calls', () => {
  const appended: [string, unknown][] = [];
  beforeEach(() => {
    appended.length = 0;
    jest.spyOn(FormData.prototype, 'append').mockImplementation(function (
      this: FormData,
      name: string,
      value: unknown,
    ) {
      appended.push([name, value]);
    } as typeof FormData.prototype.append);
  });
  afterEach(() => jest.restoreAllMocks());

  it('upload the clip, its duration and each frame with its moment, in order', async () => {
    const POST = jest.fn(async () => ({ data: { id: 'v1' }, response: { status: 201 } }));
    const client = { POST } as unknown as AersetClient;
    const r = await uploadPreflightVideo(client, {
      shootId: 's1',
      sessionId: 'ss1',
      clip: { uri: 'file:///clip.mov', mimeType: null, durationMs: 24_000.4 },
      frames: [
        { uri: 'file:///f1.jpg', tMs: 3000 },
        { uri: 'file:///f2.jpg', tMs: 9000 },
      ],
    });
    expect(r).toEqual({ ok: true, data: { id: 'v1' } });
    const [path, init] = POST.mock.calls[0] as unknown as [
      string,
      { params: unknown; fetch: unknown; bodySerializer: (b: unknown) => unknown; body: unknown },
    ];
    expect(path).toBe('/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos');
    expect(init.params).toEqual({ path: { shoot_id: 's1', session_id: 'ss1' } });
    expect(typeof init.fetch).toBe('function');
    expect(init.bodySerializer(init.body)).toBe(init.body);
    expect(appended.map(([name]) => name)).toEqual([
      'video',
      'duration_ms',
      'frames',
      'frame_t_ms',
      'frames',
      'frame_t_ms',
    ]);
    expect(appended[0]?.[1]).toEqual({
      uri: 'file:///clip.mov',
      name: 'site.mov',
      type: 'video/quicktime',
    });
    expect(appended[1]?.[1]).toBe('24000');
    expect(appended[3]?.[1]).toBe('3000');
    expect(appended[4]?.[1]).toEqual({
      uri: 'file:///f2.jpg',
      name: 'frame-2.jpg',
      type: 'image/jpeg',
    });
  });

  it('bring back the API’s sentence on a refusal and «no line» on a transport failure', async () => {
    const refused = {
      POST: async () => ({
        error: { detail: 'La sesión ya ha terminado.', code: 'shoot_session.already_ended' },
        response: { status: 409 },
      }),
    } as unknown as AersetClient;
    const clip = { uri: 'file:///c.mp4', mimeType: 'video/mp4', durationMs: 5000 };
    expect(
      await uploadPreflightVideo(refused, { shootId: 's', sessionId: 'x', clip, frames: [] }),
    ).toEqual({
      ok: false,
      status: 409,
      detail: 'La sesión ya ha terminado.',
      code: 'shoot_session.already_ended',
    });
    const offline = {
      POST: async () => {
        throw new TypeError('Network request failed');
      },
    } as unknown as AersetClient;
    const r = await uploadPreflightVideo(offline, {
      shootId: 's',
      sessionId: 'x',
      clip,
      frames: [],
    });
    expect(r).toEqual({ ok: false, status: null, detail: null, code: null });
  });

  it('list the session’s clips', async () => {
    const GET = jest.fn(async () => ({ data: [], response: { status: 200 } }));
    const r = await listPreflightVideos({ GET } as unknown as AersetClient, 's1', 'ss1');
    expect(r).toEqual({ ok: true, data: [] });
    expect(GET).toHaveBeenCalledWith(
      '/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos',
      { params: { path: { shoot_id: 's1', session_id: 'ss1' } } },
    );
  });

  it('read a 204 as removed, although the body is empty', async () => {
    const DELETE = jest.fn(async () => ({ data: undefined, response: { ok: true, status: 204 } }));
    const r = await removePreflightVideo({ DELETE } as unknown as AersetClient, 's1', 'v1');
    expect(r).toEqual({ ok: true, data: null });
    expect(DELETE).toHaveBeenCalledWith('/v1/shoots/{shoot_id}/preflight-videos/{video_id}', {
      params: { path: { shoot_id: 's1', video_id: 'v1' } },
    });
    const gone = {
      DELETE: async () => ({
        error: { detail: 'No encontramos ese vídeo.' },
        response: { ok: false, status: 404 },
      }),
    } as unknown as AersetClient;
    expect(await removePreflightVideo(gone, 's1', 'v1')).toEqual({
      ok: false,
      status: 404,
      detail: 'No encontramos ese vídeo.',
      code: null,
    });
  });
});
