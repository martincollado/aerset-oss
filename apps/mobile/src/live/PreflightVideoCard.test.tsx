// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { liveFixture, videoFixture } from './fixture';
import type { LiveChecklist, LiveChecklistItem } from './model';
import { PreflightVideoCard } from './PreflightVideoCard';
import type { PreflightVideo } from './preflight-video';

/**
 * «Vídeo del sitio» (#370) on the phone and the tablet: what the card says, and
 * what it never says on its own. Every sentence of the reading is the API's —
 * here the fixture's synthetic ones — so the assertions are on WHERE they land
 * (the disclaimer on the reading, a «Marcar» only for a line still to do, no
 * verdict) and on the device's own chrome.
 */

type Answer = { data?: unknown; error?: unknown; response: { status: number; ok?: boolean } };

const mockGets: { path: string; init: unknown }[] = [];
const mockPosts: { path: string; init: unknown }[] = [];
const mockSession = {
  copy: es,
  baseUrl: 'http://api.test',
  state: { status: 'linked', token: 'aea_x' },
  client: {
    GET: jest.fn(async (path: string, init: unknown): Promise<Answer> => {
      mockGets.push({ path, init });
      return mockList();
    }),
    POST: jest.fn(async (path: string, init: unknown): Promise<Answer> => {
      mockPosts.push({ path, init });
      return mockUpload();
    }),
    DELETE: jest.fn(async (): Promise<Answer> => ({ response: { status: 204, ok: true } })),
  },
};
let mockList: () => Answer = () => ({ data: [], response: { status: 200 } });
let mockUpload: () => Answer = () => ({ data: undefined, response: { status: 500 } });
const mockLibrary = jest.fn();

jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

/** The permission the recorder reads, and what its `recordAsync` resolves with. */
const mockCamera = {
  permission: { granted: true, canAskAgain: true },
  request: jest.fn(async () => ({ granted: false })),
  recorded: [] as unknown[],
  props: null as null | Record<string, unknown>,
};

jest.mock('expo-camera', () => {
  const React = require('react');
  return {
    CameraView: React.forwardRef((props: Record<string, unknown>, ref: unknown) => {
      mockCamera.props = props;
      React.useImperativeHandle(ref, () => ({
        recordAsync: async (options: unknown) => {
          mockCamera.recorded.push(options);
          return { uri: 'file:///recorded.mov' };
        },
        stopRecording: jest.fn(),
      }));
      React.useEffect(() => {
        (props.onCameraReady as () => void)?.();
      }, []);
      return null;
    }),
    useCameraPermissions: () => [mockCamera.permission, mockCamera.request],
  };
});

jest.mock('expo-image-picker', () => ({
  launchImageLibraryAsync: (...args: unknown[]) => mockLibrary(...args),
}));

jest.mock('expo-video-thumbnails', () => ({
  getThumbnailAsync: async (uri: string, { time }: { time: number }) => ({
    uri: `${uri}#${time}`,
    width: 1280,
    height: 720,
  }),
}));

jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: (uri: string) => {
      const context = {
        resize: () => context,
        renderAsync: async () => ({ saveAsync: async () => ({ uri: `${uri}.jpg` }) }),
      };
      return context;
    },
  },
}));

jest.mock('expo-file-system', () => ({
  Paths: { cache: 'file:///cache' },
  Directory: jest.fn().mockImplementation(() => ({ exists: true, create: jest.fn() })),
  File: Object.assign(
    jest.fn().mockImplementation(() => ({ size: 50_000, exists: false })),
    { downloadFileAsync: jest.fn(async () => ({ uri: 'file:///cache/frame.jpg' })) },
  ),
}));

/** The sample's «antes de despegar» checklist: 101 done, 103 still to do. */
function checklist(): LiveChecklist {
  const fixture = liveFixture('video-reading');
  if (!fixture) throw new Error('the video fixture must exist in development');
  return fixture.checklist;
}

function video(over: Partial<PreflightVideo> = {}): PreflightVideo {
  const base = videoFixture('video-analyzing')?.[0];
  if (!base) throw new Error('the analysing fixture must exist');
  return { ...base, ...over };
}

async function paint(props: Partial<Parameters<typeof PreflightVideoCard>[0]> = {}) {
  const onTick = jest.fn<void, [LiveChecklistItem]>();
  await render(
    <PreflightVideoCard
      shootId="shoot-1"
      sessionId="session-1"
      checklist={checklist()}
      onTick={onTick}
      compact={false}
      fixture={null}
      {...props}
    />,
  );
  return onTick;
}

const words = es.live.preflightVideo;

beforeEach(() => {
  mockGets.length = 0;
  mockPosts.length = 0;
  mockList = () => ({ data: [], response: { status: 200 } });
  mockUpload = () => ({ data: undefined, response: { status: 500 } });
  mockLibrary.mockReset();
  mockSession.copy = es;
  mockSession.client.DELETE.mockClear();
  mockCamera.permission = { granted: true, canAskAgain: true };
  mockCamera.recorded.length = 0;
  mockCamera.props = null;
});

describe('a reading', () => {
  it('carries the disclaimer, what was seen with its second, and no verdict', async () => {
    await paint({ fixture: videoFixture('video-reading') });
    expect(screen.getByTestId('preflight-disclaimer')).toBeTruthy();
    expect(screen.getByText(/no autoriza ningún vuelo/)).toBeTruthy();
    expect(screen.getByText(words.observationsTitle)).toBeTruthy();
    expect(screen.getByText('Cables')).toBeTruthy();
    expect(screen.getByText(/se ve un tendido eléctrico/)).toBeTruthy();
    expect(
      screen.getByText(
        'Al norte del punto de despegue, a media altura · segundo 9 · Confianza media',
      ),
    ).toBeTruthy();
    expect(screen.getByText(/una observación se ha omitido/)).toBeTruthy();
    expect(screen.getByText(/el vídeo se borra a los 7 días/)).toBeTruthy();
    // The four keyframes, each with its second.
    expect(screen.getByText('Segundo 3')).toBeTruthy();
    expect(screen.getByText('Segundo 21')).toBeTruthy();
    // Nothing anywhere pronounces the site fit to fly.
    expect(screen.queryByText(/\bseguro\b|sin obstáculos|\bapto\b|puedes despegar/i)).toBeNull();
    // A fixture calls nobody.
    expect(mockGets).toHaveLength(0);
  });

  it('offers «Marcar» only for the line still to do, and ticks it by the screen’s path', async () => {
    const onTick = await paint({ fixture: videoFixture('video-reading') });
    expect(
      screen.getByText('Puntos de la checklist que el vídeo puede ayudarte a revisar'),
    ).toBeTruthy();
    expect(screen.getByText('Zona despejada de personas ajenas')).toBeTruthy();
    const marks = screen.getAllByText(words.mark);
    expect(marks).toHaveLength(1);
    await fireEvent.press(marks[0] as never);
    expect(onTick).toHaveBeenCalledTimes(1);
    expect(onTick.mock.calls[0]?.[0]).toMatchObject({
      id: '00000000-0000-4000-8000-000000000103',
      state: 'TODO',
    });
  });

  it('says the server’s status while the worker reads, and its error when it failed', async () => {
    await paint({ fixture: videoFixture('video-analyzing') });
    expect(screen.getByText('Analizando el vídeo…')).toBeTruthy();
    await paint({ fixture: videoFixture('video-failed') });
    expect(screen.getByText(/no se ha podido leer\. Graba otro/)).toBeTruthy();
  });
});

describe('removing a clip', () => {
  it('asks first, and keeping it changes nothing', async () => {
    await paint({ fixture: videoFixture('video-reading') });
    await fireEvent.press(screen.getByText(words.remove));
    expect(screen.getByText(words.removeQuestion)).toBeTruthy();
    await fireEvent.press(screen.getByText(words.removeCancel));
    expect(screen.getByText(words.remove)).toBeTruthy();
    expect(screen.getByTestId('preflight-disclaimer')).toBeTruthy();
  });

  it('removes it through the API once confirmed', async () => {
    mockList = () => ({ data: [video({ status: 'done' })], response: { status: 200 } });
    await paint();
    await waitFor(() => expect(screen.getByText(words.remove)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.remove));
    await fireEvent.press(screen.getByText(words.removeConfirm));
    await waitFor(() => expect(screen.queryByText(words.remove)).toBeNull());
    expect(mockSession.client.DELETE).toHaveBeenCalledWith(
      '/v1/shoots/{shoot_id}/preflight-videos/{video_id}',
      { params: { path: { shoot_id: 'shoot-1', video_id: video().id } } },
    );
  });
});

describe('without a session', () => {
  it('says to start the shoot, offers no camera and asks the API nothing', async () => {
    await paint({ sessionId: null });
    expect(screen.getByText(words.needsSession)).toBeTruthy();
    expect(screen.queryByText(words.record)).toBeNull();
    expect(mockGets).toHaveLength(0);
  });
});

describe('polling', () => {
  afterEach(() => jest.useRealTimers());

  it('re-reads every four seconds while a clip is being read, and stops after', async () => {
    jest.useFakeTimers();
    let reads = 0;
    mockList = () => {
      reads += 1;
      const status = reads < 3 ? 'running' : 'done';
      return { data: [video({ status, status_label: status })], response: { status: 200 } };
    };
    await paint();
    await waitFor(() => expect(screen.getByText('running')).toBeTruthy());
    await act(async () => {
      jest.advanceTimersByTime(4000);
    });
    await act(async () => {
      jest.advanceTimersByTime(4000);
    });
    await waitFor(() => expect(screen.getByText('done')).toBeTruthy());
    const settled = mockGets.length;
    await act(async () => {
      jest.advanceTimersByTime(12_000);
    });
    expect(mockGets.length).toBe(settled);
  });
});

describe('the library', () => {
  it('refuses a clip past 30 s on the phone and uploads nothing', async () => {
    mockLibrary.mockResolvedValue({
      canceled: false,
      assets: [{ uri: 'file:///long.mov', duration: 45_000, fileSize: 1000 }],
    });
    await paint();
    await waitFor(() => expect(screen.getByText(words.pick)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.pick));
    await waitFor(() => expect(screen.getByText(words.tooLong)).toBeTruthy());
    expect(mockPosts).toHaveLength(0);
  });

  it('uploads a clip that fits with its four keyframes, then shows the server’s status', async () => {
    mockLibrary.mockResolvedValue({
      canceled: false,
      assets: [
        {
          uri: 'file:///site.mov',
          duration: 20_000,
          fileSize: 9_000_000,
          mimeType: 'video/quicktime',
        },
      ],
    });
    mockUpload = () => ({
      data: video({ status: 'queued', status_label: 'Subido · en cola para analizar' }),
      response: { status: 201 },
    });
    await paint();
    await waitFor(() => expect(screen.getByText(words.pick)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.pick));
    await waitFor(() => expect(screen.getByText('Subido · en cola para analizar')).toBeTruthy());
    expect(mockPosts).toHaveLength(1);
    expect(mockPosts[0]?.path).toBe('/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos');
  });

  it('says a lost signal in the device’s words and offers to retry', async () => {
    mockLibrary.mockResolvedValue({
      canceled: false,
      assets: [{ uri: 'file:///site.mp4', duration: 10_000 }],
    });
    mockSession.client.POST.mockImplementationOnce(async () => {
      throw new TypeError('Network request failed');
    });
    await paint();
    await waitFor(() => expect(screen.getByText(words.pick)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.pick));
    await waitFor(() => expect(screen.getByText(words.offline)).toBeTruthy());
    expect(screen.getByText(words.retry)).toBeTruthy();
  });
});

describe('the recorder', () => {
  it('records muted 720p for at most 30 s with its countdown, then uploads the clip', async () => {
    mockUpload = () => ({
      data: video({ status: 'queued', status_label: 'Subido · en cola para analizar' }),
      response: { status: 201 },
    });
    await paint();
    await waitFor(() => expect(screen.getByText(words.record)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.record));
    expect(screen.getByText(words.recorderHint)).toBeTruthy();
    expect(screen.getByText('Quedan 30 s')).toBeTruthy();
    expect(mockCamera.props).toMatchObject({ mode: 'video', mute: true, videoQuality: '720p' });
    await fireEvent.press(screen.getByText(words.recordStart));
    await waitFor(() => expect(screen.getByText('Subido · en cola para analizar')).toBeTruthy());
    expect(mockCamera.recorded[0]).toMatchObject({ maxDuration: 30 });
    expect(mockPosts).toHaveLength(1);
  });

  it('says the camera is refused and points at the library, never a dead camera', async () => {
    mockCamera.permission = { granted: false, canAskAgain: false };
    await paint();
    await waitFor(() => expect(screen.getByText(words.record)).toBeTruthy());
    await fireEvent.press(screen.getByText(words.record));
    await waitFor(() => expect(screen.getByText(words.cameraDenied)).toBeTruthy());
    expect(screen.queryByText(words.recordStart)).toBeNull();
    expect(screen.getByText(words.pick)).toBeTruthy();
  });
});

describe('the tablet’s command post', () => {
  it('is one summary row that opens the whole card in a sheet', async () => {
    await paint({ compact: true, fixture: videoFixture('video-reading') });
    expect(screen.getByTestId('preflight-video-summary')).toBeTruthy();
    expect(screen.getByText('Lectura del vídeo')).toBeTruthy();
    expect(screen.queryByTestId('preflight-disclaimer')).toBeNull();
    await fireEvent.press(screen.getByText(words.open));
    expect(screen.getByTestId('preflight-disclaimer')).toBeTruthy();
    expect(screen.getByText(words.close)).toBeTruthy();
  });
});

it('speaks English chrome when the phone does', async () => {
  mockSession.copy = en;
  await paint({ sessionId: null });
  expect(screen.getByText(en.live.preflightVideo.needsSession)).toBeTruthy();
});
