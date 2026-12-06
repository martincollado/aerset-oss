// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, renderHook, waitFor } from '@testing-library/react-native';
import type { AersetClient } from '@/api/client';
import type { SocketTowerPush, TowerChannel, TowerMessage } from './model';
import type { Microphone } from './recording';
import type { PollerDeps } from './tower';
import { pollCursor, useTower } from './useTower';

/**
 * The tower's BEHAVIOUR (#372) with the wire replaced: what the first read brings is
 * history (shown, never played, never buzzed); what arrives LIVE from somebody else
 * buzzes when it is a call and plays when it is a note — one at a time, and never
 * over the voice that is speaking or while muted; my own sends join the log; and the
 * unread count is what arrived since the person last looked.
 *
 * Since ADR-059 the news comes from the live socket (`fromSocket`) and, only while the
 * socket is down, from the fallback poller (`runTowerPoller`, replaced here).
 */

const mockPlayers: Array<{ uri: string; play: jest.Mock; finish(): void }> = [];

jest.mock('expo-audio', () => ({
  createAudioPlayer: (uri: string) => {
    let listener: ((s: { didJustFinish: boolean }) => void) | null = null;
    const player = {
      uri,
      play: jest.fn(),
      pause: jest.fn(),
      remove: jest.fn(),
      addListener: (_: string, cb: (s: { didJustFinish: boolean }) => void) => {
        listener = cb;
        return { remove: () => undefined };
      },
      finish: () => listener?.({ didJustFinish: true }),
    };
    mockPlayers.push(player);
    return player;
  },
  setAudioModeAsync: jest.fn(async () => undefined),
  requestRecordingPermissionsAsync: jest.fn(async () => ({ granted: true })),
  useAudioRecorder: () => ({
    prepareToRecordAsync: jest.fn(async () => undefined),
    record: jest.fn(),
    stop: jest.fn(async () => undefined),
    isRecording: false,
    uri: 'file:///note.m4a',
  }),
  RecordingPresets: { HIGH_QUALITY: {} },
}));

jest.mock('expo-file-system', () => ({
  Directory: jest.fn(),
  File: jest.fn(),
  Paths: { cache: '/cache' },
}));

const mockChannel: { deps: PollerDeps | null; stopped: number } = { deps: null, stopped: 0 };

jest.mock('./tower', () => {
  const actual = jest.requireActual('./tower');
  return {
    ...actual,
    // The real pauses grow to 30 s; here a retry waits a few milliseconds.
    backoffMs: () => 5,
    fallbackPauseMs: () => 5,
    readChannel: jest.fn(),
    markPresence: jest.fn(async () => true),
    sendTowerMessage: jest.fn(),
    shareAnswer: jest.fn(),
    uploadVoiceNote: jest.fn(),
    noteFile: jest.fn(async (_c: unknown, _s: string, _x: string, m: { id: string }) => ({
      ok: true,
      uri: `file:///${m.id}.m4a`,
    })),
    runTowerPoller: jest.fn((deps: PollerDeps) => {
      mockChannel.deps = deps;
      return {
        stop: () => {
          mockChannel.stopped += 1;
        },
      };
    }),
  };
});

const tower = jest.requireMock('./tower') as {
  readChannel: jest.Mock;
  markPresence: jest.Mock;
  sendTowerMessage: jest.Mock;
  shareAnswer: jest.Mock;
  uploadVoiceNote: jest.Mock;
};

const MSG = (id: string, over: Partial<TowerMessage> = {}): TowerMessage => ({
  id,
  session_id: 's-1',
  kind: 'text',
  created_at: `2026-10-01T17:00:0${id.slice(-1)}Z`,
  by_me: false,
  sender_name: 'Lucía',
  crew_role: 'observer',
  audio_available: false,
  text: 'hola',
  ...over,
});

function channel(messages: TowerMessage[], over: Partial<TowerChannel> = {}) {
  return {
    ok: true,
    data: {
      session_id: 's-1',
      open: true,
      messages,
      presence: [
        { user_name: 'Martín', crew_role: 'pilot', me: true, since: '2026-10-01T16:00:00Z' },
      ],
      transcribes: false,
      transcription_reason: 'not_in_plan',
      alert_types: [],
      sectors: [],
      max_text_chars: 500,
      max_custom_alert_chars: 80,
      max_voice_note_ms: 20000,
      voice_note_retention_days: 30,
      window_s: 25,
      heartbeat_s: 10,
      presence_ttl_s: 45,
      ...over,
    },
  };
}

const client = {} as AersetClient;

/** Every hook a test mounts is unmounted after it: the note queue runs on an interval. */
const mounted: Array<() => unknown> = [];
afterEach(async () => {
  jest.useRealTimers();
  for (const unmount of mounted.splice(0)) {
    await act(async () => {
      await unmount();
    });
  }
});

async function mount(
  over: {
    muted?: boolean;
    busy?: () => boolean;
    microphone?: Microphone;
    stopVoice?: () => void;
    socketLive?: boolean;
  } = {},
) {
  const onCall = jest.fn();
  const onEnded = jest.fn();
  const props = {
    muted: over.muted ?? false,
    socketLive: over.socketLive ?? false,
    sessionId: 's-1',
  };
  const hook = await renderHook(
    ({
      muted,
      socketLive,
      sessionId,
    }: {
      muted: boolean;
      socketLive: boolean;
      sessionId: string | null;
    }) =>
      useTower({
        client,
        shootId: 'sh-1',
        sessionId,
        muted,
        voiceBusy: over.busy ?? (() => false),
        onCall,
        onEnded,
        microphone: over.microphone,
        stopVoice: over.stopVoice,
        socketLive,
      }),
    { initialProps: props },
  );
  let gone = false;
  mounted.push(() => (gone ? undefined : hook.unmount()));
  const unmount = () => {
    gone = true;
    return hook.unmount();
  };
  if (!props.socketLive) await waitFor(() => expect(mockChannel.deps).not.toBeNull());
  return { ...hook, unmount, onCall, onEnded };
}

const PUSH = (over: Partial<SocketTowerPush> = {}): SocketTowerPush => ({
  type: 'tower',
  session_id: 's-1',
  open: true,
  live: true,
  messages: [],
  transcripts: [],
  presence: [{ user_name: 'Martín', crew_role: 'pilot', me: true, since: '2026-10-01T16:00:00Z' }],
  transcribes: null,
  transcription_reason: null,
  ...over,
});

beforeEach(() => {
  mockChannel.deps = null;
  mockChannel.stopped = 0;
  mockPlayers.length = 0;
  tower.readChannel.mockReset();
  tower.markPresence.mockClear();
  tower.sendTowerMessage.mockReset();
  tower.shareAnswer.mockReset();
  tower.uploadVoiceNote.mockReset();
});

describe('the tower', () => {
  it('reads the history first: shown, counted as seen, never buzzed or played', async () => {
    tower.readChannel.mockResolvedValue(
      channel([
        MSG('m1'),
        MSG('m2', { kind: 'alert', alert_type: 'stop', reason: 'crew.stop' }),
        MSG('m3', { kind: 'voice', audio_available: true, audio_ms: 3000 }),
      ]),
    );
    const { result, onCall } = await mount();
    await waitFor(() => expect(result.current.messages).toHaveLength(3));
    expect(result.current.transcriptionReason).toBe('not_in_plan');
    expect(result.current.unread).toBe(0);
    expect(result.current.arrivedAt).toEqual({});
    expect(onCall).not.toHaveBeenCalled();
    expect(mockPlayers).toHaveLength(0);
  });

  it('a LIVE call from somebody else buzzes and is remembered as arrived; my own is not', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const { result, onCall } = await mount();
    await act(async () => {
      mockChannel.deps?.onMessages([
        MSG('m4', { kind: 'alert', alert_type: 'land', reason: 'crew.land' }),
        MSG('m5', { kind: 'alert', alert_type: 'stop', by_me: true }),
      ]);
    });
    expect(onCall).toHaveBeenCalledTimes(1);
    expect(onCall.mock.calls[0]?.[0].id).toBe('m4');
    expect(Object.keys(result.current.arrivedAt)).toEqual(['m4']);
    // A message read twice (a poll and a push) is ONE message.
    await act(async () => {
      mockChannel.deps?.onMessages([MSG('m4', { kind: 'alert' })]);
    });
    expect(result.current.messages.map((m) => m.id)).toEqual(['m4', 'm5']);
    expect(onCall).toHaveBeenCalledTimes(1);
    expect(result.current.unread).toBe(1);
    await act(async () => result.current.markSeen());
    expect(result.current.unread).toBe(0);
  });

  it('plays a live note by itself, one at a time, waiting for the voice and never muted', async () => {
    // The queue looks for a gap on an interval: the clock is the test's.
    jest.useFakeTimers();
    tower.readChannel.mockResolvedValue(channel([]));
    let speaking = true;
    const { result, rerender } = await mount({ busy: () => speaking, muted: true });
    await act(async () => {
      mockChannel.deps?.onMessages([
        MSG('m6', { kind: 'voice', audio_available: true, audio_ms: 4000 }),
        MSG('m7', { kind: 'voice', audio_available: true, audio_ms: 2000 }),
      ]);
    });
    const tick = () => act(async () => jest.advanceTimersByTimeAsync(800));
    // Muted: nothing plays.
    await tick();
    expect(mockPlayers).toHaveLength(0);
    // Unmuted but the voice is speaking: still nothing.
    await rerender({ muted: false, socketLive: false, sessionId: 's-1' });
    await tick();
    expect(mockPlayers).toHaveLength(0);
    // The voice finishes: the first note plays, and only the first.
    speaking = false;
    await tick();
    expect(mockPlayers).toHaveLength(1);
    expect(mockPlayers[0]?.uri).toBe('file:///m6.m4a');
    expect(result.current.playing).toBe('m6');
    await tick();
    expect(mockPlayers).toHaveLength(1);
    // It ends: the next one.
    await act(async () => mockPlayers[0]?.finish());
    await tick();
    expect(mockPlayers).toHaveLength(2);
    expect(mockPlayers[1]?.uri).toBe('file:///m7.m4a');
  });

  it('a transcript updates its note in place; an ended session closes the channel', async () => {
    tower.readChannel.mockResolvedValue(
      channel([MSG('m8', { kind: 'voice', transcript_status: 'pending', audio_available: true })]),
    );
    const { result, onEnded } = await mount();
    await waitFor(() => expect(result.current.messages).toHaveLength(1));
    await act(async () => {
      result.current.fromSocket(
        PUSH({ transcripts: [{ id: 'm8', transcript_status: 'done', transcript: 'para ya' }] }),
      );
    });
    expect(result.current.messages[0]?.transcript).toBe('para ya');
    expect(result.current.connection).toBe('live');
    await act(async () => {
      mockChannel.deps?.onEnded();
    });
    expect(onEnded).toHaveBeenCalled();
  });

  it('what I send joins the log; a refusal comes back with its sentence', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    tower.sendTowerMessage.mockResolvedValueOnce({ ok: true, data: MSG('m9', { by_me: true }) });
    const { result } = await mount();
    let outcome: unknown;
    await act(async () => {
      outcome = await result.current.send({ kind: 'text', text: 'voy' });
    });
    expect(outcome).toEqual({ ok: true });
    expect(result.current.messages.map((m) => m.id)).toEqual(['m9']);
    expect(result.current.unread).toBe(0);
    tower.sendTowerMessage.mockResolvedValueOnce({
      ok: false,
      status: null,
      detail: null,
      code: null,
    });
    await act(async () => {
      outcome = await result.current.send({ kind: 'text', text: 'otra' });
    });
    expect(outcome).toEqual({ ok: false, reason: 'offline', detail: null });
  });

  it('a shared answer joins the log by its id, and is never buzzed nor played', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const shared = MSG('m8', {
      kind: 'ask',
      by_me: true,
      answer_message_id: 'turn-1',
      question: '¿Viento a 120 m?',
      answer: 'Unos 9 m/s del noroeste según Open-Meteo.',
    });
    tower.shareAnswer.mockResolvedValueOnce({ ok: true, data: shared });
    const { result, onCall } = await mount();
    let outcome: unknown;
    await act(async () => {
      outcome = await result.current.share('turn-1');
    });
    expect(outcome).toEqual({ ok: true });
    // The phone sends the answer's ID — never words for the assistant to have said.
    expect(tower.shareAnswer).toHaveBeenCalledWith(client, 'sh-1', 's-1', 'turn-1');
    expect(result.current.messages.map((m) => m.id)).toEqual(['m8']);
    expect(onCall).not.toHaveBeenCalled();
    expect(mockPlayers).toHaveLength(0);
    // A colleague's share arriving live is news, still never a call.
    await act(async () => {
      result.current.fromSocket(
        PUSH({ messages: [MSG('m9', { kind: 'ask', answer_message_id: 'turn-2' })] }),
      );
    });
    expect(onCall).not.toHaveBeenCalled();
    expect(result.current.unread).toBe(1);
    tower.shareAnswer.mockResolvedValueOnce({
      ok: false,
      status: 429,
      detail: 'Demasiadas respuestas compartidas seguidas.',
      code: null,
    });
    await act(async () => {
      outcome = await result.current.share('turn-3');
    });
    expect(outcome).toEqual({
      ok: false,
      reason: 'refused',
      detail: 'Demasiadas respuestas compartidas seguidas.',
    });
  });

  it('leaving marks the person as left and stops the fallback', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const { unmount } = await mount();
    await act(async () => {
      await unmount();
    });
    expect(mockChannel.stopped).toBe(1);
    expect(tower.markPresence).toHaveBeenCalledWith(client, 'sh-1', 's-1', 'left');
  });

  it('a closed session never opens a channel', async () => {
    tower.readChannel.mockResolvedValue(channel([], { open: false }));
    const onEnded = jest.fn();
    const { result, unmount } = await renderHook(() =>
      useTower({
        client,
        shootId: 'sh-1',
        sessionId: 's-1',
        muted: false,
        voiceBusy: () => false,
        onEnded,
      }),
    );
    mounted.push(unmount);
    await waitFor(() => expect(onEnded).toHaveBeenCalled());
    expect(mockChannel.deps).toBeNull();
    expect(result.current.connection).toBe('off');
  });
});

describe('the live socket (ADR-059)', () => {
  it('while it is connected nothing is read or polled: the pushes are the log', async () => {
    const { result, onCall } = await mount({ socketLive: true });
    expect(tower.readChannel).not.toHaveBeenCalled();
    expect(mockChannel.deps).toBeNull();
    // The hello's page is HISTORY: shown, never buzzed.
    await act(async () => {
      result.current.fromSocket(
        PUSH({
          live: false,
          messages: [MSG('m1', { kind: 'alert', alert_type: 'stop', reason: 'crew.stop' })],
          transcribes: true,
          transcription_reason: null,
        }),
      );
    });
    expect(result.current.messages.map((m) => m.id)).toEqual(['m1']);
    expect(onCall).not.toHaveBeenCalled();
    expect(result.current.unread).toBe(0);
    expect(result.current.transcribes).toBe(true);
    expect(result.current.connection).toBe('live');
    // News arrives live: it buzzes.
    await act(async () => {
      result.current.fromSocket(
        PUSH({ messages: [MSG('m2', { kind: 'alert', alert_type: 'land', reason: 'crew.land' })] }),
      );
    });
    expect(onCall).toHaveBeenCalledTimes(1);
    expect(result.current.unread).toBe(1);
  });

  it('a push for a session the screen has not switched to waits for it', async () => {
    const hook = await mount({ socketLive: true });
    await act(async () => {
      hook.result.current.fromSocket(
        PUSH({ session_id: 's-2', live: false, messages: [MSG('n1')] }),
      );
    });
    expect(hook.result.current.messages).toEqual([]);
    await hook.rerender({ muted: false, socketLive: true, sessionId: 's-2' });
    await waitFor(() => expect(hook.result.current.messages.map((m) => m.id)).toEqual(['n1']));
  });

  it('the socket dropping starts the fallback; it coming back stops it', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const hook = await mount({ socketLive: true });
    expect(mockChannel.deps).toBeNull();
    await hook.rerender({ muted: false, socketLive: false, sessionId: 's-1' });
    await waitFor(() => expect(mockChannel.deps).not.toBeNull());
    await hook.rerender({ muted: false, socketLive: true, sessionId: 's-1' });
    expect(mockChannel.stopped).toBe(1);
  });
});

describe('the first read, when the API is not there yet', () => {
  it('a 404 during a deploy is retried by itself, and the history stays history (build 6)', async () => {
    tower.readChannel
      .mockResolvedValueOnce({ ok: false, status: 404, detail: null, code: null })
      .mockResolvedValueOnce({ ok: false, status: null, detail: null, code: null })
      .mockResolvedValue(
        channel([MSG('m1', { kind: 'alert', alert_type: 'stop', reason: 'crew.stop' })]),
      );
    const { result, onCall } = await mount();
    expect(tower.readChannel).toHaveBeenCalledTimes(3);
    expect(result.current.messages).toHaveLength(1);
    // What was there before the screen could read it is history: no buzz, nothing unread.
    expect(onCall).not.toHaveBeenCalled();
    expect(result.current.unread).toBe(0);
  });

  it('a refusal that asking again cannot change stops at once, and says «off»', async () => {
    tower.readChannel.mockResolvedValue({
      ok: false,
      status: 403,
      detail: null,
      code: 'live.not_enabled',
    });
    const { result, unmount } = await renderHook(() =>
      useTower({
        client,
        shootId: 'sh-1',
        sessionId: 's-1',
        muted: false,
        voiceBusy: () => false,
      }),
    );
    mounted.push(unmount);
    await waitFor(() => expect(result.current.connection).toBe('off'));
    expect(tower.readChannel).toHaveBeenCalledTimes(1);
    expect(mockChannel.deps).toBeNull();
  });
});

/** A microphone whose answers the test decides, one take at a time. */
function scriptedMicrophone() {
  let resolveStart: (r: Awaited<ReturnType<Microphone['start']>>) => void = () => undefined;
  const mic = {
    start: jest.fn(
      () =>
        new Promise<Awaited<ReturnType<Microphone['start']>>>((r) => {
          resolveStart = r;
        }),
    ),
    finish: jest.fn<ReturnType<Microphone['finish']>, []>(async () => ({
      ok: false,
      reason: 'none',
    })),
    cancel: jest.fn(),
    busy: () => false,
  };
  return { mic, answerStart: (r: Awaited<ReturnType<Microphone['start']>>) => resolveStart(r) };
}

describe('push-to-talk', () => {
  it('silences every voice first and never counts down before the microphone records', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const { mic, answerStart } = scriptedMicrophone();
    const stopVoice = jest.fn();
    const { result } = await mount({ microphone: mic, stopVoice });
    await act(async () => result.current.beginTalk());
    expect(stopVoice).toHaveBeenCalledTimes(1);
    expect(result.current.talk).toMatchObject({ kind: 'recording', ready: false });
    await act(async () => answerStart({ ok: true }));
    expect(result.current.talk).toMatchObject({ kind: 'recording', ready: true });
  });

  it('a microphone that does not answer is an error on screen, not a frozen «Recording»', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const { mic, answerStart } = scriptedMicrophone();
    const { result } = await mount({ microphone: mic });
    await act(async () => result.current.beginTalk());
    await act(async () => answerStart({ ok: false, reason: 'mic_unavailable' }));
    expect(result.current.talk).toEqual({
      kind: 'error',
      reason: 'mic_unavailable',
      detail: null,
    });
    // And the button works again: a new hold asks the microphone again.
    await act(async () => result.current.clearTalkError());
    await act(async () => result.current.beginTalk());
    expect(mic.start).toHaveBeenCalledTimes(2);
  });

  it('released while the microphone is still opening: «too short», unless it is stuck', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    const { mic, answerStart } = scriptedMicrophone();
    const { result } = await mount({ microphone: mic });
    await act(async () => result.current.beginTalk());
    await act(async () => result.current.endTalk());
    expect(result.current.talk).toMatchObject({ kind: 'error', reason: 'too_short' });
    await act(async () => answerStart({ ok: false, reason: 'mic_unavailable' }));
    expect(result.current.talk).toMatchObject({ kind: 'error', reason: 'mic_unavailable' });
    expect(tower.uploadVoiceNote).not.toHaveBeenCalled();
  });

  it('a held note is sent with the file the microphone handed over', async () => {
    tower.readChannel.mockResolvedValue(channel([]));
    tower.uploadVoiceNote.mockResolvedValue({ ok: true, data: MSG('v1', { kind: 'voice' }) });
    const { mic, answerStart } = scriptedMicrophone();
    mic.finish.mockResolvedValue({ ok: true, uri: 'file:///take.m4a' });
    const { result } = await mount({ microphone: mic });
    const clock = jest.spyOn(Date, 'now');
    try {
      clock.mockReturnValue(1_000_000);
      await act(async () => result.current.beginTalk());
      await act(async () => answerStart({ ok: true }));
      clock.mockReturnValue(1_002_500);
      await act(async () => result.current.endTalk());
    } finally {
      clock.mockRestore();
    }
    expect(tower.uploadVoiceNote).toHaveBeenCalledWith(client, 'sh-1', 's-1', {
      uri: 'file:///take.m4a',
      durationMs: 2500,
    });
    expect(result.current.talk).toEqual({ kind: 'idle' });
  });
});

describe('where a poll reads from', () => {
  it('just before the oldest note still transcribing, else the newest id', () => {
    const now = Date.parse('2026-10-01T17:00:30Z');
    const log = [MSG('m1'), MSG('m2', { kind: 'voice', transcript_status: 'pending' }), MSG('m3')];
    expect(pollCursor(log, now)).toBe('m1');
    expect(pollCursor([MSG('m1'), MSG('m3')], now)).toBe('m3');
    expect(
      pollCursor([MSG('m2', { kind: 'voice', transcript_status: 'pending' })], now),
    ).toBeNull();
  });
});
