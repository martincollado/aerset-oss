// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  MIC_TIMEOUT_MS,
  type MicrophoneDeps,
  microphone,
  type NativeRecorder,
  platformOptions,
  resetOutstanding,
  SPEECH_RECORDING,
  within,
} from './recording';

jest.mock('expo-audio', () => ({
  AudioModule: { AudioRecorder: jest.fn() },
  RecordingPresets: { HIGH_QUALITY: { extension: '.m4a', ios: { outputFormat: 'aac ' } } },
  requestRecordingPermissionsAsync: jest.fn(async () => ({ granted: true })),
}));

jest.mock('./voice', () => ({ prepareAudioSession: jest.fn(async () => undefined) }));

/**
 * The microphone never waits for the native side without a deadline, and never reads a
 * native getter while a native call is out — the two things build 6 got wrong: a
 * `prepareToRecord` that CoreAudio did not answer held `AVAudioRecorder`'s lock, and
 * releasing the button read `isRecording` synchronously on the JS thread, which froze
 * the app at «Grabando · quedan 17 s».
 */

const FAST = 40;

type Gate<T> = { promise: Promise<T>; open(value: T): void; fail(error: unknown): void };
function gate<T>(): Gate<T> {
  let open: (value: T) => void = () => undefined;
  let fail: (error: unknown) => void = () => undefined;
  const promise = new Promise<T>((resolve, reject) => {
    open = resolve;
    fail = reject;
  });
  return { promise, open, fail };
}

/** A recorder whose every native call the test controls, and that refuses to be peeked at. */
function fakeRecorder(options: {
  prepare?: Promise<void>;
  record?: () => unknown;
  stop?: Promise<void>;
  uri?: string;
}) {
  const calls: string[] = [];
  let stopped = false;
  const rec: NativeRecorder & { calls: string[] } = {
    calls,
    prepareToRecordAsync: () => {
      calls.push('prepare');
      return options.prepare ?? Promise.resolve();
    },
    record: () => {
      calls.push('record');
      return options.record ? options.record() : undefined;
    },
    stop: () => {
      calls.push('stop');
      const p = options.stop ?? Promise.resolve();
      return p.then(() => {
        stopped = true;
      });
    },
    get uri() {
      // Reading the file before `stop()` answered is exactly the build 6 freeze.
      if (!stopped) throw new Error('uri read while a native call may hold the lock');
      calls.push('uri');
      return options.uri ?? 'file:///take.m4a';
    },
    release: () => {
      calls.push('release');
    },
  };
  return rec;
}

function deps(rec: NativeRecorder, over: Partial<MicrophoneDeps> = {}) {
  const sessions: boolean[] = [];
  const d: MicrophoneDeps = {
    permission: async () => true,
    session: async (recording) => {
      sessions.push(recording);
    },
    create: () => rec,
    timeoutMs: FAST,
    ...over,
  };
  return { d, sessions };
}

beforeEach(() => resetOutstanding());

describe('a take', () => {
  it('records on a session switched to «record» BEFORE prepare, and goes back after', async () => {
    const rec = fakeRecorder({});
    const { d, sessions } = deps(rec);
    const mic = microphone(d);
    expect(await mic.start()).toEqual({ ok: true });
    expect(sessions).toEqual([true]);
    expect(rec.calls).toEqual(['prepare', 'record']);
    expect(await mic.finish()).toEqual({ ok: true, uri: 'file:///take.m4a' });
    expect(rec.calls).toEqual(['prepare', 'record', 'stop', 'uri', 'release']);
    expect(sessions).toEqual([true, false]);
  });

  it('a refused permission is said, and the session is not touched', async () => {
    const rec = fakeRecorder({});
    const { d, sessions } = deps(rec, { permission: async () => false });
    expect(await microphone(d).start()).toEqual({ ok: false, reason: 'no_microphone' });
    expect(sessions).toEqual([]);
    expect(rec.calls).toEqual([]);
  });
});

describe('a microphone that does not answer (build 6)', () => {
  it('a prepare that never returns is «mic_unavailable» after the deadline, not a hang', async () => {
    const prepare = gate<void>();
    const rec = fakeRecorder({ prepare: prepare.promise });
    const { d, sessions } = deps(rec);
    const mic = microphone(d);
    const started = Date.now();
    expect(await mic.start()).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(Date.now() - started).toBeLessThan(FAST * 10);
    // The recorder is NOT touched again: no stop, no uri, no release while it is out.
    expect(rec.calls).toEqual(['prepare']);
    expect(mic.busy()).toBe(true);
    // Another take while the stuck call is out says so at once, without asking again.
    expect(await mic.start()).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(rec.calls).toEqual(['prepare']);
    // When CoreAudio finally answers, the recorder is released and the session restored.
    prepare.open();
    await new Promise((r) => setTimeout(r, 0));
    await new Promise((r) => setTimeout(r, 0));
    expect(rec.calls).toEqual(['prepare', 'release']);
    expect(sessions.at(-1)).toBe(false);
    expect(mic.busy()).toBe(false);
  });

  it('a record() that blocks is the same: an error, and nothing else reaches the recorder', async () => {
    const started = gate<void>();
    const rec = fakeRecorder({ record: () => started.promise });
    const { d } = deps(rec);
    const mic = microphone(d);
    expect(await mic.start()).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(await mic.finish()).toEqual({ ok: false, reason: 'none' });
    expect(rec.calls).toEqual(['prepare', 'record']);
    started.open();
  });

  it('a stop that never returns gives no file — and the file is never peeked at', async () => {
    const stop = gate<void>();
    const rec = fakeRecorder({ stop: stop.promise });
    const { d } = deps(rec);
    const mic = microphone(d);
    expect(await mic.start()).toEqual({ ok: true });
    expect(await mic.finish()).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(rec.calls).toEqual(['prepare', 'record', 'stop']);
    expect(mic.busy()).toBe(true);
    stop.open();
  });

  it('a prepare that FAILS releases the recorder and restores the session at once', async () => {
    const prepare = gate<void>();
    const rec = fakeRecorder({ prepare: prepare.promise });
    const { d, sessions } = deps(rec);
    const mic = microphone(d);
    const take = mic.start();
    prepare.fail(new Error('Failed to prepare recorder'));
    expect(await take).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(rec.calls).toEqual(['prepare', 'release']);
    expect(sessions).toEqual([true, false]);
    expect(mic.busy()).toBe(false);
  });

  it('an audio mode that is refused is an error, and nothing is created', async () => {
    const rec = fakeRecorder({});
    const create = jest.fn(() => rec);
    const { d } = deps(rec, {
      create,
      session: async (recording) => {
        if (recording) throw new Error('session refused');
      },
    });
    expect(await microphone(d).start()).toEqual({ ok: false, reason: 'mic_unavailable' });
    expect(create).not.toHaveBeenCalled();
  });
});

describe('a finger lifted while the microphone opens', () => {
  it('cancels the take: no record(), the recorder released, the session back', async () => {
    const prepare = gate<void>();
    const rec = fakeRecorder({ prepare: prepare.promise });
    const { d, sessions } = deps(rec, { timeoutMs: 1_000 });
    const mic = microphone(d);
    const take = mic.start();
    await new Promise((r) => setTimeout(r, 0));
    expect(await mic.finish()).toEqual({ ok: false, reason: 'none' });
    prepare.open();
    expect(await take).toEqual({ ok: false, reason: 'cancelled' });
    expect(rec.calls).toEqual(['prepare', 'release']);
    expect(sessions).toEqual([true, false]);
  });
});

describe('the pieces', () => {
  it('within: the value in time, «timed out» past it, and a late answer is still told', async () => {
    expect(await within(Promise.resolve(3), FAST)).toEqual({ done: true, value: 3 });
    expect(await within(Promise.reject(new Error('x')), FAST)).toEqual({
      done: false,
      timedOut: false,
    });
    const late = gate<number>();
    const told = jest.fn();
    expect(await within(late.promise, 5, told)).toEqual({ done: false, timedOut: true });
    late.open(1);
    await new Promise((r) => setTimeout(r, 0));
    expect(told).toHaveBeenCalledWith(true);
  });

  it('the deadline is a few seconds, not a few hundred milliseconds', () => {
    // A Bluetooth route switching to its microphone takes a second or two on a phone.
    expect(MIC_TIMEOUT_MS).toBeGreaterThanOrEqual(3_000);
  });

  it('folds the platform half of the options in, like expo-audio does', () => {
    const folded = platformOptions(SPEECH_RECORDING);
    expect(folded).toMatchObject({
      numberOfChannels: 1,
      sampleRate: 22050,
      bitRate: 64000,
      isMeteringEnabled: false,
    });
    expect(folded).not.toHaveProperty('ios');
    expect(folded).not.toHaveProperty('android');
  });
});
