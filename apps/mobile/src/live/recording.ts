// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  AudioModule,
  type RecordingOptions,
  RecordingPresets,
  requestRecordingPermissionsAsync,
} from 'expo-audio';
import { Platform } from 'react-native';
import { prepareAudioSession } from './voice';

/**
 * ONE take of the microphone, for the tower's push-to-talk (`useTower.ts`) and for
 * «Preguntar» with the premium voice (`ask.ts`). Both used to drive `expo-audio`'s
 * recorder by hand; this is the one place that does it, and it never waits for the
 * native side without a deadline.
 *
 * ## Why (build 6, 2026-10-02, measured with `sample`)
 *
 * Holding «Hablar» froze the app at «Grabando · quedan 17 s». Three layers, each
 * sampled on the simulator:
 *
 * 1. CoreAudio did not answer. `prepareToRecord` sat in `setBitRate` waiting for the
 *    audio queue's IO-node lock, held by AudioToolbox's own device runner, itself
 *    waiting on a mach message to the HAL server that never came back. Safari on the
 *    same simulator froze the same way at `getUserMedia` (its main thread stuck in
 *    `_sandbox_extension_issue` for the microphone), so the stall is the simulator's
 *    host audio, not this app. But a microphone that does not answer happens on a
 *    phone too (a Bluetooth route that will not switch, an interruption), and what
 *    the app does THEN is ours.
 * 2. The JS thread froze because releasing the button read `recorder.isRecording`,
 *    a SYNCHRONOUS native getter that takes `AVAudioRecorder`'s lock — the lock the
 *    stuck `prepareToRecord` held. The countdown stopped because nothing in JS ran
 *    again. This module never reads a native getter while a native call is in
 *    flight; it keeps its own state, and `uri` is read only after `stop()` resolved.
 * 3. Every Expo async function of every module runs on ONE serial queue
 *    (`expo.modules.AsyncFunctionQueue`), so the stuck prepare also blocked the
 *    secure store, the file system and `setAudioModeAsync`. The patch in
 *    `patches/expo-audio@58.0.10.patch` moves the recorder's prepare/record/stop to a
 *    queue of their own, and its `isRecording` no longer takes the lock unless a
 *    recording started.
 *
 * ## The rules
 *
 * - Every native call has a deadline (`MIC_TIMEOUT_MS`). Past it the take fails with
 *   `mic_unavailable`, said on screen, and the recorder is NOT touched again: the call
 *   is still running natively and anything that reaches the recorder would queue
 *   behind it. When that call finally settles, the recorder is released and the
 *   microphone is usable again (`busy()` says whether one is still out).
 * - A fresh recorder per take, released on every exit path.
 * - The audio session goes to «record» (`allowsRecording`) BEFORE prepare and back
 *   to playback after, whatever happened. The caller silences every voice first.
 */

/** How long a native step of the microphone may take before the take gives up. */
export const MIC_TIMEOUT_MS = 4_000;

/** Speech is mono and narrow: a third of the bytes of the stereo preset, same words. */
export const SPEECH_RECORDING: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  numberOfChannels: 1,
  bitRate: 64000,
  sampleRate: 22050,
};

export type MicFailure = 'no_microphone' | 'mic_unavailable';

/** The slice of `expo-audio`'s recorder this file uses — the tests replace it. */
export type NativeRecorder = {
  prepareToRecordAsync(): Promise<void>;
  /** A promise on iOS since the patch, `void` on Android. */
  record(): unknown;
  stop(): Promise<void>;
  readonly uri: string | null;
  release(): void;
};

export type MicrophoneDeps = {
  permission(): Promise<boolean>;
  /** The audio session: `true` = record and play, `false` = play only. */
  session(recording: boolean): Promise<void>;
  create(): NativeRecorder;
  timeoutMs?: number;
};

type Settled<T> = { done: true; value: T } | { done: false; timedOut: boolean };

/**
 * `p` within `ms`. On a timeout `p` keeps running — native work cannot be cancelled
 * — and `late` is told how it ended, so its owner can release what it still holds.
 */
export function within<T>(
  p: Promise<T>,
  ms: number,
  late?: (ok: boolean) => void,
): Promise<Settled<T>> {
  return new Promise((resolve) => {
    let over = false;
    const timer = setTimeout(() => {
      over = true;
      resolve({ done: false, timedOut: true });
    }, ms);
    p.then(
      (value) => {
        if (over) {
          late?.(true);
          return;
        }
        clearTimeout(timer);
        resolve({ done: true, value });
      },
      () => {
        if (over) {
          late?.(false);
          return;
        }
        clearTimeout(timer);
        resolve({ done: false, timedOut: false });
      },
    );
  });
}

function releaseQuietly(rec: NativeRecorder | null) {
  try {
    rec?.release();
  } catch {
    /* already released */
  }
}

export type Microphone = {
  /** Open the microphone and start recording; resolves once it IS recording, or why not. */
  start(): Promise<{ ok: true } | { ok: false; reason: MicFailure | 'cancelled' }>;
  /** Stop the take and hand over the file; a take that never started has none. */
  finish(): Promise<{ ok: true; uri: string } | { ok: false; reason: 'mic_unavailable' | 'none' }>;
  /** Drop the take (released finger off the button, screen closed). */
  cancel(): void;
  /** A native call of an earlier take is still out: the microphone is not usable yet. */
  busy(): boolean;
};

/** Native calls still out, for the whole app: the stall is the device's, not one screen's. */
const outstanding = { calls: 0 };

/** For the tests only. */
export function resetOutstanding() {
  outstanding.calls = 0;
}

export function microphone(deps: MicrophoneDeps): Microphone {
  const ms = deps.timeoutMs ?? MIC_TIMEOUT_MS;
  let take: { rec: NativeRecorder; recording: boolean } | null = null;
  let generation = 0;

  const restore = async () => {
    await within(deps.session(false), ms);
  };

  /**
   * A native call missed its deadline: the recorder stays untouched until the call
   * settles, then it is released and the session goes back to playback.
   */
  const strand = (rec: NativeRecorder) => (_ok: boolean) => {
    outstanding.calls = Math.max(0, outstanding.calls - 1);
    releaseQuietly(rec);
    void restore();
  };

  const start: Microphone['start'] = async () => {
    if (outstanding.calls > 0) return { ok: false, reason: 'mic_unavailable' };
    generation += 1;
    const mine = generation;
    take = null;
    const allowed = await deps.permission().catch(() => false);
    if (!allowed) return { ok: false, reason: 'no_microphone' };
    if (mine !== generation) return { ok: false, reason: 'cancelled' };

    const mode = await within(deps.session(true), ms);
    if (!mode.done) {
      // A refused mode goes back to playback; one that never answered is not asked again.
      if (!mode.timedOut) await restore();
      return { ok: false, reason: 'mic_unavailable' };
    }
    let rec: NativeRecorder;
    try {
      rec = deps.create();
    } catch {
      await restore();
      return { ok: false, reason: 'mic_unavailable' };
    }
    const mineTake = { rec, recording: false };
    take = mineTake;

    const late = strand(rec);
    const prepared = await within(rec.prepareToRecordAsync(), ms, late);
    if (!prepared.done) {
      if (take === mineTake) take = null;
      if (prepared.timedOut) {
        outstanding.calls += 1;
        return { ok: false, reason: 'mic_unavailable' };
      }
      releaseQuietly(rec);
      await restore();
      return { ok: false, reason: 'mic_unavailable' };
    }
    if (mine !== generation || take !== mineTake) {
      // The finger came up while the microphone was opening: nothing to record.
      releaseQuietly(rec);
      await restore();
      return { ok: false, reason: 'cancelled' };
    }

    const recording = await within(
      Promise.resolve().then(() => rec.record()),
      ms,
      late,
    );
    if (!recording.done) {
      if (take === mineTake) take = null;
      if (recording.timedOut) {
        outstanding.calls += 1;
        return { ok: false, reason: 'mic_unavailable' };
      }
      releaseQuietly(rec);
      await restore();
      return { ok: false, reason: 'mic_unavailable' };
    }
    if (mine !== generation || take !== mineTake) {
      void within(rec.stop(), ms).then(() => releaseQuietly(rec));
      await restore();
      return { ok: false, reason: 'cancelled' };
    }
    mineTake.recording = true;
    return { ok: true };
  };

  const finish: Microphone['finish'] = async () => {
    generation += 1;
    const t = take;
    take = null;
    // Still opening: `start` sees the new generation and cleans up after itself.
    if (!t?.recording) return { ok: false, reason: 'none' };
    const stopped = await within(t.rec.stop(), ms, strand(t.rec));
    if (!stopped.done) {
      if (stopped.timedOut) {
        outstanding.calls += 1;
        return { ok: false, reason: 'mic_unavailable' };
      }
      releaseQuietly(t.rec);
      await restore();
      return { ok: false, reason: 'mic_unavailable' };
    }
    // `stop()` resolved: the recorder holds no lock now, its `uri` is safe to read.
    let uri: string | null = null;
    try {
      uri = t.rec.uri;
    } catch {
      uri = null;
    }
    releaseQuietly(t.rec);
    await restore();
    return uri ? { ok: true, uri } : { ok: false, reason: 'mic_unavailable' };
  };

  return {
    start,
    finish,
    cancel() {
      void finish();
    },
    busy: () => outstanding.calls > 0,
  };
}

/** The app's microphone: `expo-audio`, the speech preset, the voice's audio session. */
export function phoneMicrophone(options: RecordingOptions = SPEECH_RECORDING): Microphone {
  return microphone({
    permission: async () => (await requestRecordingPermissionsAsync()).granted,
    session: (recording) => prepareAudioSession(recording, { strict: true }),
    create: () =>
      new AudioModule.AudioRecorder(platformOptions(options) as never) as unknown as NativeRecorder,
  });
}

/** `expo-audio`'s `createRecordingOptions` (not exported): the platform's half folded in. */
export function platformOptions(options: RecordingOptions): Record<string, unknown> {
  const { ios, android, web: _web, ...common } = options;
  return {
    ...common,
    isMeteringEnabled: options.isMeteringEnabled ?? false,
    ...(Platform.OS === 'ios' ? ios : Platform.OS === 'android' ? android : {}),
  };
}
