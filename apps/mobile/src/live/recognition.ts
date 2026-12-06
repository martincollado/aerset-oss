// SPDX-License-Identifier: AGPL-3.0-or-later
import { voiceTag } from './core';

/**
 * The phone's own speech recogniser for «Preguntar» (#341): the twin of the web's
 * `browser` mode. A pilot without premium minutes still HOLDS TO TALK — the words are
 * recognised on the phone (`SFSpeechRecognizer` / Android's `SpeechRecognizer`) and
 * sent as a typed question, so the assistant's quota is the only thing it spends.
 *
 * `expo-speech-recognition` is loaded lazily and every call is guarded: a build
 * without the native module (an older dev client, a store binary from before this
 * module) answers «cannot recognise» and «Preguntar» falls back to the text field,
 * never a crash at the first hold.
 */

type RecognitionModule = typeof import('expo-speech-recognition').ExpoSpeechRecognitionModule;

let loaded: RecognitionModule | null | undefined;

function recogniser(): RecognitionModule | null {
  if (loaded !== undefined) return loaded;
  try {
    loaded = require('expo-speech-recognition').ExpoSpeechRecognitionModule as RecognitionModule;
  } catch {
    loaded = null;
  }
  return loaded;
}

/**
 * Whether this binary carries a recogniser — the twin of the web's
 * `'SpeechRecognition' in window`: the PRESENCE of the API, not the state of the
 * service. Whether the service answers right now (Siri off, no network for a
 * language without an on-device model, a simulator) is asked at the hold, and a «no»
 * there turns «Preguntar» to the text field for the rest of the session.
 */
export function canRecognise(): boolean {
  return recogniser() !== null;
}

/** How long to wait for the recogniser's last word after the finger comes up. */
const FINAL_RESULT_WAIT_MS = 2500;

export type Listening = {
  /** Finger up: the words heard, trimmed (empty when nothing was heard). */
  stop(): Promise<string>;
  /** Drop it: nothing is sent. */
  abort(): void;
};

export type ListenRefusal = { refused: 'no_microphone' | 'unavailable' | 'failed' };

/** Start listening in the screen's language; the permission is asked here, once. */
export async function startListening(locale: 'es' | 'en'): Promise<Listening | ListenRefusal> {
  const m = recogniser();
  if (!m) return { refused: 'unavailable' };
  let available = false;
  try {
    available = m.isRecognitionAvailable();
  } catch {
    available = false;
  }
  if (!available) return { refused: 'unavailable' };
  const permission = await m.requestPermissionsAsync().catch(() => null);
  if (!permission?.granted) return { refused: 'no_microphone' };

  let heard = '';
  let finish: () => void = () => undefined;
  const ended = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const subscriptions = [
    m.addListener('result', (event) => {
      const text = event.results[0]?.transcript;
      if (text) heard = text;
    }),
    m.addListener('error', () => finish()),
    m.addListener('end', () => finish()),
  ];
  const release = () => {
    for (const s of subscriptions) s.remove();
  };
  try {
    m.start({
      lang: voiceTag(locale),
      interimResults: true,
      continuous: true,
      addsPunctuation: true,
    });
  } catch {
    release();
    return { refused: 'failed' };
  }
  return {
    async stop() {
      try {
        m.stop();
      } catch {
        finish();
      }
      await Promise.race([ended, new Promise((r) => setTimeout(r, FINAL_RESULT_WAIT_MS))]);
      release();
      return heard.trim();
    },
    abort() {
      try {
        m.abort();
      } catch {
        /* nothing to stop */
      }
      release();
    },
  };
}
