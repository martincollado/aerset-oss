// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useRef, useState } from 'react';
import type { AersetClient } from '@/api/client';
import { askQuestionStreamed } from './api';
import { type AskMode, type AskProgress, applyAskEvent, askMode, startProgress } from './core';
import type { VoiceAnswer, VoiceStatus } from './model';
import { canRecognise, type Listening, startListening } from './recognition';
import { type Microphone, phoneMicrophone, SPEECH_RECORDING } from './recording';
import { prepareAudioSession } from './voice';

/**
 * «Preguntar» on the phone (#341). Three ways to ask, one rule each, decided by the
 * SAME function the web uses (`askMode` in `packages/live-core/voice-ui.ts`):
 *
 * - **premium**: hold to talk, the API transcribes (`scribe_v2`) and answers with its
 *   own voice. Needs premium minutes left and the microphone.
 * - **browser** (the phone's own recogniser, `recognition.ts`): hold to talk, the
 *   words are recognised ON THE PHONE and sent as a typed question, so a pilot
 *   without premium minutes still asks by voice with the same gesture.
 * - **text**: a field, only when the phone cannot recognise speech (no service, an
 *   older binary without the module). The keyboard's dictation key still works there.
 * - **no_quota**: the assistant's monthly questions are spent; the panel says so and
 *   where to go, and «Preguntar» is never hidden.
 *
 * The microphone refused ONCE turns the session to text: asking again on every hold
 * is how a permission prompt becomes a wall.
 */

/** A hold shorter than this is a tap, not a question. */
export const SHORTEST_QUESTION_MS = 700;

/** Speech is mono and narrow (`recording.ts`): the same preset as the tower's notes. */
export const QUESTION_RECORDING = SPEECH_RECORDING;

export type AskPhase =
  | { kind: 'idle' }
  | { kind: 'listening'; since: number }
  /**
   * `progress`: what is being done NOW, told by `/v1/live/voice/ask/stream` as it
   * happens (the transcription, each consultation of the assistant, the answer's
   * text, the voice being made). Painted, never spoken. `null` until it starts.
   */
  | { kind: 'thinking'; progress: AskProgress | null }
  | { kind: 'typing' }
  | { kind: 'answer'; answer: VoiceAnswer; interrupted: string | null }
  | {
      kind: 'error';
      reason: 'no_microphone' | 'mic_unavailable' | 'nothing_heard' | 'failed' | 'offline';
      detail: string | null;
    }
  | { kind: 'no_quota' };

export type Ask = {
  phase: AskPhase;
  mode: AskMode;
  /** Hold started (premium) — or the button was tapped (text / no quota). */
  begin(): void;
  /** Hold released: send what was recorded. */
  release(): void;
  submit(question: string): void;
  close(): void;
  /** A critical alert cut the answer: say which, and stop the voice. */
  interrupt(type: string): void;
  replay(): void;
};

export function useAsk(options: {
  client: AersetClient;
  shootId: string;
  sessionId: string | null;
  status: VoiceStatus | null;
  online: boolean;
  playAnswer(answer: VoiceAnswer): void;
  stopVoice(): void;
  onBusy(busy: boolean): void;
  onSpent(): void;
  locale: 'es' | 'en';
  initial?: AskPhase | null;
  /** The tests' microphone; the app's is `phoneMicrophone()`. */
  microphone?: Microphone;
}): Ask {
  const micRef = useRef<Microphone | null>(null);
  const mic = useCallback((): Microphone => {
    micRef.current ??= opts.current.microphone ?? phoneMicrophone();
    return micRef.current;
  }, []);
  const [phase, setPhase] = useState<AskPhase>(options.initial ?? { kind: 'idle' });
  const [micRefused, setMicRefused] = useState(false);
  // The microphone did not answer once: typed questions until the app is opened again,
  // because the recogniser opens the same input and would hang the same way.
  const [micStuck, setMicStuck] = useState(false);
  const conversation = useRef<string | null>(null);
  const started = useRef<number | null>(null);
  /** The microphone answered and is recording (premium); `false` while it opens. */
  const recording = useRef(false);
  const listening = useRef<Listening | null>(null);
  const [recognises] = useState(canRecognise);
  // The recogniser said «not now» once: the text field for the rest of the session.
  const [recogniserDown, setRecogniserDown] = useState(false);
  const opts = useRef(options);
  opts.current = options;

  const status = options.status
    ? { ...options.status, reason: options.status.reason ?? null }
    : null;
  const mode = askMode(status, {
    record: !micStuck,
    recognise: recognises && !recogniserDown && !micStuck,
    micRefused,
  });

  const busy = useCallback((on: boolean) => opts.current.onBusy(on), []);

  const send = useCallback(
    async (input: {
      audio: { uri: string; durationMs: number } | null;
      question: string | null;
    }) => {
      const o = opts.current;
      if (!o.online) {
        setPhase({ kind: 'error', reason: 'offline', detail: null });
        busy(false);
        return;
      }
      setPhase({ kind: 'thinking', progress: startProgress(Date.now(), input.audio !== null) });
      busy(true);
      const r = await askQuestionStreamed(
        o.client,
        {
          shootId: o.shootId,
          sessionId: o.sessionId,
          conversationId: conversation.current,
          ...input,
        },
        (event) =>
          setPhase((p) =>
            p.kind === 'thinking' && p.progress
              ? { kind: 'thinking', progress: applyAskEvent(p.progress, event) }
              : p,
          ),
      );
      if (!r.ok) {
        if (r.status === 402) setPhase({ kind: 'no_quota' });
        else if (r.status === null) setPhase({ kind: 'error', reason: 'offline', detail: null });
        else setPhase({ kind: 'error', reason: 'failed', detail: r.detail });
        busy(false);
        return;
      }
      conversation.current = r.data.conversation_id;
      setPhase({ kind: 'answer', answer: r.data, interrupted: null });
      o.playAnswer(r.data);
      o.onSpent();
      busy(false);
    },
    [busy],
  );

  const begin = useCallback(() => {
    if (mode === 'no_quota') {
      setPhase({ kind: 'no_quota' });
      return;
    }
    if (mode === 'browser') {
      opts.current.stopVoice();
      busy(true);
      started.current = Date.now();
      setPhase({ kind: 'listening', since: Date.now() });
      void (async () => {
        const heard = await startListening(opts.current.locale);
        if ('refused' in heard) {
          if (heard.refused === 'unavailable') {
            setRecogniserDown(true);
            started.current = null;
            setPhase({ kind: 'typing' });
            busy(false);
            return;
          }
          if (heard.refused === 'no_microphone') setMicRefused(true);
          started.current = null;
          setPhase({ kind: 'error', reason: heard.refused, detail: null });
          busy(false);
          return;
        }
        // The finger came up while the recogniser was starting: a tap, not a question.
        if (started.current === null) {
          heard.abort();
          return;
        }
        listening.current = heard;
      })();
      return;
    }
    if (mode !== 'premium') {
      opts.current.stopVoice();
      setPhase({ kind: 'typing' });
      return;
    }
    opts.current.stopVoice();
    busy(true);
    const since = Date.now();
    started.current = since;
    recording.current = false;
    setPhase({ kind: 'listening', since });
    void (async () => {
      const r = await mic().start();
      if (!r.ok) {
        if (r.reason === 'cancelled') return; // a tap: `release` already said so
        if (r.reason === 'no_microphone') setMicRefused(true);
        else setMicStuck(true);
        if (started.current === since) started.current = null;
        setPhase({ kind: 'error', reason: r.reason, detail: null });
        busy(false);
        return;
      }
      // The finger came up while the microphone was opening: a tap, not a question.
      if (started.current !== since) {
        mic().cancel();
        return;
      }
      recording.current = true;
    })();
  }, [busy, mic, mode]);

  const release = useCallback(() => {
    const since = started.current;
    if (since === null) return;
    started.current = null;
    if (mode === 'browser') {
      const heard = listening.current;
      listening.current = null;
      void (async () => {
        const held = Date.now() - since;
        const question = heard ? await heard.stop() : '';
        await prepareAudioSession(false);
        if (held < SHORTEST_QUESTION_MS || !question) {
          setPhase({ kind: 'error', reason: 'nothing_heard', detail: null });
          busy(false);
          return;
        }
        await send({ audio: null, question });
      })();
      return;
    }
    const wasRecording = recording.current;
    recording.current = false;
    void (async () => {
      const held = Date.now() - since;
      // No native getter (`isRecording`, `uri`) while a native call may be out: the
      // microphone keeps its own state and hands the file over once `stop()` answered.
      const r = await mic().finish();
      if (!wasRecording) {
        // Still opening: the start sees the cancelled take; a microphone that does not
        // answer says so itself, so only a plain tap is «nothing heard».
        setPhase((p) =>
          p.kind === 'error' ? p : { kind: 'error', reason: 'nothing_heard', detail: null },
        );
        busy(false);
        return;
      }
      if (!r.ok && r.reason === 'mic_unavailable') {
        setMicStuck(true);
        setPhase({ kind: 'error', reason: 'mic_unavailable', detail: null });
        busy(false);
        return;
      }
      if (held < SHORTEST_QUESTION_MS || !r.ok) {
        setPhase({ kind: 'error', reason: 'nothing_heard', detail: null });
        busy(false);
        return;
      }
      await send({ audio: { uri: r.uri, durationMs: held }, question: null });
    })();
  }, [busy, mic, mode, send]);

  return {
    phase,
    mode,
    begin,
    release,
    submit: (question) => {
      const text = question.trim();
      if (text) void send({ audio: null, question: text });
    },
    close: () => {
      opts.current.stopVoice();
      setPhase({ kind: 'idle' });
      busy(false);
    },
    interrupt: (type) => {
      setPhase((p) => (p.kind === 'answer' ? { ...p, interrupted: type } : p));
    },
    replay: () => {
      if (phase.kind !== 'answer') return;
      setPhase({ ...phase, interrupted: null });
      opts.current.playAnswer(phase.answer);
    },
  };
}
