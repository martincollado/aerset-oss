// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the state of «Preguntar», shared by the button and the
 * answer panel (`AskButton.tsx`, `AnswerPanel.tsx`), which the screen mounts in two
 * places (tablet voice bar, phone action bar) over ONE question.
 *
 * Hold → listening; release → thinking; the answer is printed and read aloud with
 * «Parar»; sliding off the button cancels; pressing again during an answer cuts it
 * and starts another question. How it listens is `voice-ui.ts::askMode` — premium
 * minutes record for `scribe_v2`, otherwise the browser's recogniser, otherwise a
 * text field, and an assistant quota at 0 explains and links to the plans.
 *
 * A critical alert cuts an answer (`interrupt`): the panel keeps the answer as
 * «interrumpida por un aviso» with «Repetir la respuesta». Nothing here decides
 * which alerts are critical: the screen does (`RodandoScreen.tsx`).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import { type AskProgress, applyAskEvent, startProgress } from '@/lib/live-ask-progress';
import { plainSpokenText, speakable } from '@/lib/spoken-text';
import {
  askStreamed,
  browserTranscriber,
  canRecognise,
  type Recorder,
  startRecording,
  type Transcriber,
} from '@/lib/voice-ask';
import type { PremiumVoice, VoiceAnswer, VoiceStatus } from '@/lib/voice-premium';
import { type AskMode, askMode } from '@/lib/voice-ui';

export type AskPhase =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'answering'
  | 'answered'
  | 'interrupted'
  | 'typing'
  | 'no_quota'
  | 'error';

export interface AskFixture {
  phase: AskPhase;
  heard?: string;
  answer?: Partial<VoiceAnswer>;
  interruptedBy?: { type: string; at: number };
  level?: number;
  /** `?voz=trabajando`: what the card paints while the answer is being made. */
  progress?: AskProgress;
}

export interface VoiceAsk {
  phase: AskPhase;
  mode: AskMode;
  /** Microphone level, 0–1, while recording; `null` when not measured. */
  level: number | null;
  /** What was heard (live, from the browser) or the question as sent. */
  heard: string;
  /**
   * While `thinking`: what is being done NOW — the transcription, each of the
   * assistant's consultations, the answer's text, the voice being made — told by
   * `/v1/live/voice/ask/stream` as it happens. Painted, never spoken.
   */
  progress: AskProgress | null;
  answer: VoiceAnswer | null;
  problem: string | null;
  interruptedBy: { type: string; at: number } | null;
  noQuota: { detail: string | null; upgradable: boolean } | null;
  press(): void;
  release(): void;
  slideOut(): void;
  cancel(): void;
  stop(): void;
  close(): void;
  repeat(): void;
  submit(text: string): void;
  interrupt(alertType: string): void;
}

interface Options {
  shootId: string;
  sessionId: string | null;
  locale: 'es' | 'en';
  voice: Pick<PremiumVoice, 'playAnswer' | 'cancel' | 'isSpeaking'> | null;
  status: VoiceStatus | null;
  online: boolean;
  copy: LiveVoiceMessages;
  /** True while a question is held, thought about or read aloud. */
  onBusy(busy: boolean): void;
  /** After an answer: the counters (minutes, questions left) moved. */
  onSpent(): void;
  fixture?: AskFixture | null;
}

function abilities() {
  const record =
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined';
  return { record, recognise: canRecognise() };
}

function speechBusy(): boolean {
  return typeof speechSynthesis !== 'undefined' && speechSynthesis.speaking;
}

export function useVoiceAsk(o: Options): VoiceAsk {
  const fx = o.fixture ?? null;
  const [phase, setPhase] = useState<AskPhase>(fx?.phase ?? 'idle');
  const [level, setLevel] = useState<number | null>(fx?.level ?? null);
  const [heard, setHeard] = useState(fx?.heard ?? '');
  const [progress, setProgress] = useState<AskProgress | null>(fx?.progress ?? null);
  const [answer, setAnswer] = useState<VoiceAnswer | null>(
    fx?.answer ? forTheCard({ ...EMPTY_ANSWER, ...fx.answer } as VoiceAnswer) : null,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [interruptedBy, setInterruptedBy] = useState(fx?.interruptedBy ?? null);
  const [noQuota, setNoQuota] = useState<VoiceAsk['noQuota']>(null);
  const [micRefused, setMicRefused] = useState(false);
  const [can, setCan] = useState({ record: false, recognise: false });
  useEffect(() => setCan(abilities()), []);

  const mode = askMode(o.status, { ...can, micRefused });
  const opts = useRef(o);
  opts.current = o;
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const recorder = useRef<Recorder | null>(null);
  const transcriber = useRef<Transcriber | null>(null);
  const starting = useRef<Promise<void> | null>(null);
  const released = useRef(false);
  const inflight = useRef<AbortController | null>(null);
  const conversation = useRef<string | null>(null);

  // Busy while held, thought about or read aloud: the screen holds the non-critical
  // alerts meanwhile and says the most urgent one after.
  const busy = phase === 'listening' || phase === 'thinking' || phase === 'answering';
  useEffect(() => {
    if (!fx) opts.current.onBusy(busy);
  }, [busy, fx]);

  // An answer read aloud ends by itself: watch the two voices go quiet.
  useEffect(() => {
    if (phase !== 'answering' || fx) return;
    let quiet = 0;
    const started = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - started < 700) return;
      const speaking = Boolean(opts.current.voice?.isSpeaking()) || speechBusy();
      quiet = speaking ? 0 : quiet + 1;
      if (quiet >= 2) setPhase((p) => (p === 'answering' ? 'answered' : p));
    }, 300);
    return () => clearInterval(timer);
  }, [phase, fx]);

  const fail = useCallback((message: string) => {
    setProblem(message);
    setPhase('error');
  }, []);

  const send = useCallback(
    async (input: { recording?: Awaited<ReturnType<Recorder['stop']>>; question?: string }) => {
      const { copy, shootId, sessionId, locale } = opts.current;
      setPhase('thinking');
      const controller = new AbortController();
      inflight.current = controller;
      setProgress(startProgress(Date.now(), Boolean(input.recording)));
      const result = await askStreamed(
        {
          shootId,
          sessionId,
          conversationId: conversation.current,
          recording: input.recording ?? null,
          question: input.question ?? null,
          signal: controller.signal,
        },
        (event) => {
          if (inflight.current !== controller) return;
          if (event.type === 'heard' && event.question) setHeard(event.question);
          setProgress((p) => (p ? applyAskEvent(p, event) : p));
        },
      );
      if (inflight.current !== controller) return; // cancelled or superseded
      inflight.current = null;
      setProgress(null);
      if (!result.ok) {
        if (result.cancelled) {
          setPhase('idle');
          return;
        }
        if (result.status === 402 && !result.code?.startsWith('voice.')) {
          setNoQuota({ detail: result.detail, upgradable: result.upgradable !== false });
          setPhase('no_quota');
          opts.current.onSpent();
          return;
        }
        if (result.status === 402) opts.current.onSpent(); // the minutes ran out: browser next time
        if (result.code === 'voice.nothing_heard') return fail(copy.panel.nothingHeard);
        return fail(
          result.detail ?? (result.status === 0 ? copy.panel.offline : copy.panel.failed),
        );
      }
      conversation.current = result.answer.conversation_id;
      const plain = forTheCard(result.answer);
      setHeard(plain.question);
      setAnswer(plain);
      setInterruptedBy(null);
      setPhase('answering');
      opts.current.voice?.playAnswer(forTheVoice(plain, locale), locale);
      opts.current.onSpent();
    },
    [fail],
  );

  const press = useCallback(() => {
    if (fx) return;
    const { copy, locale, online, voice } = opts.current;
    const now = phaseRef.current;
    if (now === 'thinking' || now === 'listening') return;
    // Pressing during an answer cuts it and starts another question.
    if (now === 'answering' || now === 'interrupted') voice?.cancel();
    setProblem(null);
    if (mode === 'no_quota') {
      setNoQuota(
        (q) => q ?? { detail: null, upgradable: opts.current.status?.assistant_upgradable ?? true },
      );
      setPhase('no_quota');
      return;
    }
    if (mode === 'text') {
      setPhase('typing');
      return;
    }
    if (!online) return fail(copy.panel.offline);
    released.current = false;
    setHeard('');
    setLevel(null);
    setPhase('listening');
    if (mode === 'premium') {
      starting.current = (async () => {
        const r = await startRecording((l) => setLevel(l));
        if (!r) {
          setMicRefused(true);
          setProblem(copy.panel.noMicrophone);
          setPhase('typing');
          return;
        }
        recorder.current = r;
      })();
      return;
    }
    const t = browserTranscriber(locale, (words) => setHeard(words));
    if (!t) {
      setPhase('typing');
      return;
    }
    transcriber.current = t;
  }, [fail, fx, mode]);

  const release = useCallback(() => {
    if (fx || phaseRef.current !== 'listening' || released.current) return;
    released.current = true;
    void (async () => {
      await starting.current;
      starting.current = null;
      if (phaseRef.current !== 'listening') return;
      const r = recorder.current;
      const t = transcriber.current;
      recorder.current = null;
      transcriber.current = null;
      setLevel(null);
      if (r) {
        setPhase('thinking');
        const recording = await r.stop();
        if (!recording) return fail(opts.current.copy.panel.nothingHeard);
        return send({ recording });
      }
      if (t) {
        setPhase('thinking');
        const words = (await t.stop()).trim();
        if (!words) return fail(opts.current.copy.panel.nothingHeard);
        setHeard(words);
        return send({ question: words });
      }
      setPhase('idle');
    })();
  }, [fail, fx, send]);

  const slideOut = useCallback(() => {
    if (phaseRef.current !== 'listening') return;
    released.current = true;
    void starting.current?.then(() => recorder.current?.cancel());
    recorder.current?.cancel();
    transcriber.current?.cancel();
    recorder.current = null;
    transcriber.current = null;
    setLevel(null);
    setHeard('');
    setPhase('idle');
  }, []);

  const cancel = useCallback(() => {
    inflight.current?.abort();
    inflight.current = null;
    setPhase('idle');
  }, []);

  const stop = useCallback(() => {
    opts.current.voice?.cancel();
    setPhase('answered');
  }, []);

  const close = useCallback(() => {
    if (phaseRef.current === 'answering') opts.current.voice?.cancel();
    setProblem(null);
    setPhase('idle');
  }, []);

  const repeat = useCallback(() => {
    if (!answer) return;
    setInterruptedBy(null);
    setPhase('answering');
    opts.current.voice?.playAnswer(forTheVoice(answer, opts.current.locale), opts.current.locale);
  }, [answer]);

  const submit = useCallback(
    (text: string) => {
      const q = text.trim();
      if (!q) return;
      if (!opts.current.online) return fail(opts.current.copy.panel.offline);
      setHeard(q);
      void send({ question: q });
    },
    [fail, send],
  );

  const interrupt = useCallback((alertType: string) => {
    if (phaseRef.current !== 'answering') return;
    // Cut the answer here; the screen says the alert right after.
    opts.current.voice?.cancel();
    setInterruptedBy({ type: alertType, at: Date.now() });
    setPhase('interrupted');
  }, []);

  return useMemo(
    () => ({
      phase,
      mode,
      level,
      heard,
      progress,
      answer,
      problem,
      interruptedBy,
      noQuota,
      press,
      release,
      slideOut,
      cancel,
      stop,
      close,
      repeat,
      submit,
      interrupt,
    }),
    [
      phase,
      mode,
      level,
      heard,
      progress,
      answer,
      problem,
      interruptedBy,
      noQuota,
      press,
      release,
      slideOut,
      cancel,
      stop,
      close,
      repeat,
      submit,
      interrupt,
    ],
  );
}

/**
 * The answer as the CARD shows it: plain text (#341). The API already serves it so;
 * this is the browser's half of the defence, for a server older than that fix.
 */
function forTheCard(answer: VoiceAnswer): VoiceAnswer {
  return { ...answer, answer: plainSpokenText(answer.answer) };
}

/** …and as the system VOICE reads it: the units spelled out («metros por segundo»). */
function forTheVoice(answer: VoiceAnswer, locale: 'es' | 'en'): VoiceAnswer {
  return { ...answer, answer: speakable(answer.answer, locale) };
}

const EMPTY_ANSWER: VoiceAnswer = {
  question: '',
  answer: '',
  conversation_id: '',
  message_id: '',
  truncated: false,
  audio_b64: null,
  audio_mime: null,
  voice_reason: null,
  seconds_remaining: 0,
};
