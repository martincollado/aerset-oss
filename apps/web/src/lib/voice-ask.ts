// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): «Preguntar» — hold the button, speak, let go.
 *
 * Two ways to turn speech into a question, and the button works with both:
 *
 * - **premium** (the plan has minutes): the browser RECORDS (`MediaRecorder`, Opus in
 *   WebM on Chrome/Firefox, AAC in MP4 on Safari) and the API transcribes it with
 *   ElevenLabs `scribe_v2`;
 * - **system** (any plan): the browser's own `SpeechRecognition` transcribes on the
 *   device and the TEXT is sent. Where the browser has none, the button says so.
 *
 * Either way the question goes to `/studio/api/voz/pregunta`, which asks the studio's
 * assistant with the live context of the shoot (the assistant's quota applies) and
 * answers in text — and in voice when the plan allows. Nothing is wake-worded and
 * nothing listens unless the button is held.
 */

import { type AskStreamEvent, parseAskFrames } from './live-ask-progress.ts';
import { VOICE_ASK_STREAM_URL, VOICE_ASK_URL, type VoiceAnswer } from './voice-premium.ts';

/** The longest question, THE SAME as `routes/live_voice.py::MAX_QUESTION_MS`. */
export const MAX_QUESTION_MS = 30_000;

export interface Recording {
  blob: Blob;
  mime: string;
  durationMs: number;
}

export interface Recorder {
  stop(): Promise<Recording | null>;
  cancel(): void;
}

/**
 * Start recording now; `null` when the device has no microphone or said no.
 * `onLevel` receives the microphone's level (0–1) about fifteen times a second, for
 * the bars of the button; nothing of the audio leaves the device until `stop`.
 */
/** A question's containers: what every browser records. */
export const QUESTION_TYPES = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'] as const;
/** A tower note's: MP4/AAC first, which an iPhone plays; WebM only where nothing else is. */
export const NOTE_TYPES = [
  'audio/mp4;codecs=mp4a.40.2',
  'audio/mp4',
  'audio/webm;codecs=opus',
  'audio/webm',
] as const;

export async function startRecording(
  onLevel?: (level: number) => void,
  /** The ceiling: a question's 30 s by default, a tower note's 20 s (#372). */
  maxMs: number = MAX_QUESTION_MS,
  /** The containers to try, in order. A question is transcribed and thrown away, so
   *  any will do; a tower NOTE is played on other people's phones, and iOS does not
   *  play WebM — so a note asks for MP4 first (`NOTE_TYPES`). */
  types: readonly string[] = QUESTION_TYPES,
): Promise<Recorder | null> {
  if (
    typeof navigator === 'undefined' ||
    !navigator.mediaDevices ||
    typeof MediaRecorder === 'undefined'
  ) {
    return null;
  }
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    return null;
  }
  const mime = types.find((m) => MediaRecorder.isTypeSupported(m));
  const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks: Blob[] = [];
  const started = performance.now();
  recorder.ondataavailable = (e) => {
    if (e.data.size) chunks.push(e.data);
  };
  recorder.start();
  const meter = onLevel ? levelMeter(stream, onLevel) : null;
  const release = () => {
    meter?.();
    for (const track of stream.getTracks()) track.stop();
  };
  const ceiling = setTimeout(() => {
    if (recorder.state === 'recording') recorder.stop();
  }, maxMs);
  return {
    stop: () =>
      new Promise((resolve) => {
        clearTimeout(ceiling);
        const done = () => {
          release();
          const type = recorder.mimeType || mime || 'audio/webm';
          const blob = new Blob(chunks, { type });
          resolve(
            blob.size
              ? { blob, mime: type, durationMs: Math.round(performance.now() - started) }
              : null,
          );
        };
        if (recorder.state === 'inactive') done();
        else {
          recorder.onstop = done;
          recorder.stop();
        }
      }),
    cancel() {
      clearTimeout(ceiling);
      if (recorder.state !== 'inactive') recorder.stop();
      release();
    },
  };
}

/** RMS of the time-domain signal, polled on animation frames; returns the stop. */
function levelMeter(stream: MediaStream, onLevel: (level: number) => void): () => void {
  const Context =
    (globalThis as unknown as { AudioContext?: typeof AudioContext }).AudioContext ??
    (globalThis as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Context) return () => {};
  let context: AudioContext;
  try {
    context = new Context();
  } catch {
    return () => {};
  }
  const analyser = context.createAnalyser();
  analyser.fftSize = 512;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Uint8Array(analyser.fftSize);
  let frame = 0;
  let last = 0;
  const read = (at: number) => {
    frame = requestAnimationFrame(read);
    if (at - last < 66) return;
    last = at;
    analyser.getByteTimeDomainData(samples);
    let sum = 0;
    for (const v of samples) sum += ((v - 128) / 128) ** 2;
    // Speech sits around 0,05–0,3 RMS; scaled so a normal voice fills most bars.
    onLevel(Math.min(1, Math.sqrt(sum / samples.length) * 4));
  };
  frame = requestAnimationFrame(read);
  return () => {
    cancelAnimationFrame(frame);
    void context.close().catch(() => {});
  };
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

function recognitionClass(): (new () => SpeechRecognitionLike) | null {
  const scope = globalThis as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null;
}

/** Whether this browser can transcribe speech by itself (Chrome, Safari, Edge). */
export function canRecognise(): boolean {
  return recognitionClass() !== null;
}

export interface Transcriber {
  stop(): Promise<string>;
  cancel(): void;
}

/**
 * The browser's own recogniser, or null where there is none. `onHeard` gets the
 * words so far while the button is held (what the panel prints as «escuchando»).
 */
export function browserTranscriber(
  locale: 'es' | 'en',
  onHeard?: (words: string) => void,
): Transcriber | null {
  const Recognition = recognitionClass();
  if (!Recognition) return null;
  const recognition = new Recognition();
  recognition.lang = locale === 'en' ? 'en-GB' : 'es-ES';
  recognition.interimResults = true;
  recognition.continuous = true;
  let heard = '';
  recognition.onresult = (e) => {
    heard = Array.from(e.results)
      .map((r) => r[0]?.transcript ?? '')
      .join(' ')
      .replace(/\s+/g, ' ')
      .trim();
    onHeard?.(heard);
  };
  try {
    recognition.start();
  } catch {
    return null;
  }
  return {
    stop: () =>
      new Promise((resolve) => {
        recognition.onend = () => resolve(heard);
        recognition.onerror = () => resolve(heard);
        recognition.stop();
      }),
    cancel() {
      recognition.onresult = null;
      recognition.abort();
    },
  };
}

export type AskResult =
  | { ok: true; answer: VoiceAnswer }
  | {
      ok: false;
      status: number;
      code: string | null;
      detail: string | null;
      /** On a 402: whether a plan above lifts the ceiling (`QuotaExceeded.upgradable`). */
      upgradable: boolean | null;
      /** The request was cancelled from the panel: say nothing. */
      cancelled?: boolean;
    };

export interface AskInput {
  shootId: string;
  sessionId?: string | null;
  conversationId?: string | null;
  recording?: Recording | null;
  question?: string | null;
  signal?: AbortSignal;
}

function formOf(input: AskInput): FormData {
  const form = new FormData();
  form.set('shoot_id', input.shootId);
  if (input.sessionId) form.set('session_id', input.sessionId);
  if (input.conversationId) form.set('conversation_id', input.conversationId);
  if (input.recording) {
    const ext = input.recording.mime.includes('mp4') ? 'm4a' : 'webm';
    form.set('audio', input.recording.blob, `pregunta.${ext}`);
    form.set('duration_ms', String(input.recording.durationMs));
  } else if (input.question) {
    form.set('question', input.question);
  }
  return form;
}

/** A refusal that came back as an HTTP status, before any answer was made. */
async function refused(res: Response): Promise<AskResult> {
  const problem = (await res.json().catch(() => null)) as {
    code?: string;
    detail?: unknown;
    upgradable?: boolean;
  } | null;
  return {
    ok: false,
    status: res.status,
    code: problem?.code ?? null,
    // A sentence or nothing: FastAPI's 422 puts a LIST here (2026-10-02 sweep).
    detail: typeof problem?.detail === 'string' ? problem.detail : null,
    upgradable: typeof problem?.upgradable === 'boolean' ? problem.upgradable : null,
  };
}

function noLine(input: AskInput): AskResult {
  return {
    ok: false,
    status: 0,
    code: null,
    detail: null,
    upgradable: null,
    cancelled: input.signal?.aborted === true,
  };
}

/** Send one question. Never throws: a failure is a result the button can say. */
export async function ask(input: AskInput, doFetch: typeof fetch = fetch): Promise<AskResult> {
  try {
    const res = await doFetch(VOICE_ASK_URL, {
      method: 'POST',
      body: formOf(input),
      signal: input.signal,
    });
    if (res.ok) return { ok: true, answer: (await res.json()) as VoiceAnswer };
    return await refused(res);
  } catch {
    return noLine(input);
  }
}

/**
 * The same question, told AS IT HAPPENS (`/v1/live/voice/ask/stream`): every frame
 * but the last goes to `onStep` — the transcription, each of the assistant's
 * consultations, the answer's text, the voice being made — so the card says what
 * is happening instead of a dead «pensando» (the owner, 2026-10-01). The result is
 * the SAME `AskResult` as `ask`, so the button reads both with one set of rules.
 *
 * An API that does not have the stream yet (404/405: the web rolled out first) is
 * asked the old way, once, with the same form. A stream that dies with the 200 on
 * the wire is a failure said in words — never a retry: the question may already
 * have been transcribed and nothing of it was kept.
 */
export async function askStreamed(
  input: AskInput,
  onStep: (event: AskStreamEvent) => void,
  doFetch: typeof fetch = fetch,
): Promise<AskResult> {
  let res: Response;
  try {
    res = await doFetch(VOICE_ASK_STREAM_URL, {
      method: 'POST',
      body: formOf(input),
      signal: input.signal,
    });
  } catch {
    return noLine(input);
  }
  if (res.status === 404 || res.status === 405) return ask(input, doFetch);
  if (!res.ok || !res.body) return refused(res);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { events, rest } = parseAskFrames(buffer);
      buffer = rest;
      for (const event of events) {
        if (event.type === 'done') return { ok: true, answer: event.result };
        if (event.type === 'error') {
          return {
            ok: false,
            status: event.status,
            code: event.code,
            detail: event.message || null,
            upgradable: null,
          };
        }
        onStep(event);
      }
    }
  } catch {
    return noLine(input);
  }
  // The stream ended without its last word: a failure, said with the panel's words.
  return { ok: false, status: 502, code: null, detail: null, upgradable: null };
}
