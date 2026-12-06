// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): how an alert becomes SOUND — three stages, each pluggable.
 *
 *     the queue (alerts.ts)  →  an ANNOUNCER  →  a VOICE
 *       decides WHEN to say it   decides WHAT    decides HOW it sounds
 *
 * - The QUEUE listens: it knows what is present, what was said and when a key may
 *   be said again. It knows nothing about words.
 * - The ANNOUNCER composes the phrase from the STRUCTURED alert (`reason`, `facts`),
 *   in the pilot's style (`announcer.ts`), and falls back to the API's own sentence
 *   for a reason it does not know.
 * - The VOICE speaks: the system one (the browser's `speechSynthesis`, the phone's
 *   `expo-speech`) or the premium one (ElevenLabs through the API), which falls
 *   back to the system voice the moment it cannot speak — no network in a valley is
 *   exactly when an alert matters.
 *
 * This module is the joint, and it is PURE: no DOM, no native module. Each client
 * brings its own voices; the web's live in `apps/web/src/lib/live-voice.ts` and the
 * phone's in `apps/mobile/src/live/voice.ts`. Whatever the stage, a voice NEVER says
 * what the screen does not: no «puedes volar», no «despejado» (#223).
 */

import type { VoiceIntent } from './announcer.ts';
import type { EarconPlayer } from './earcons.ts';

export type VoiceLocale = 'es' | 'en';

/** What an announcer and a voice may read of an alert: the structure, never only words. */
export interface SpokenAlert {
  key: string;
  type: string;
  severity: string;
  /** The API's reason key (`live.traffic.approaching`…); `null` for an alert with none. */
  reason: string | null;
  /** The facts the sentence was composed from (distance, sector, altitude…). */
  facts: object;
  /** The API's own sentence, in the reader's language. */
  message: string;
}

/** The structured part of any alert, whatever its client type. */
export function spoken(alert: SpokenAlert): SpokenAlert {
  return {
    key: alert.key,
    type: alert.type,
    severity: alert.severity,
    reason: alert.reason,
    facts: alert.facts,
    message: alert.message,
  };
}

/** Composes the phrase to say. Pure: same alert, same words. */
export interface Announcer {
  readonly id: string;
  compose(alert: SpokenAlert, locale: VoiceLocale): string;
  /** How it SOUNDS (`voice_intents.py`): its earcon. Absent = information. */
  intent?(alert: SpokenAlert): VoiceIntent;
}

/** The plainest announcer: the API's sentence, exactly what the card prints. */
export const messageAnnouncer: Announcer = {
  id: 'message',
  compose: (alert) => alert.message,
};

export interface VoiceProvider {
  /** `system`, `elevenlabs`… */
  readonly id: string;
  /** Whether it can speak right now (API present, network for a remote one…). */
  available(): boolean;
  /**
   * Say one phrase. Cuts whatever was being said: the newest alert commands. The
   * structured alert travels too, for a provider that sends the facts instead of
   * the text (the premium voice) — the system one ignores it. `after` is the
   * earcon: nothing may be HEARD before it resolves (the premium voice fetches its
   * audio meanwhile), and a provider that falls back hands the SAME promise on, so
   * the earcon sounds once.
   */
  speak(text: string, locale: VoiceLocale, alert?: SpokenAlert, after?: Promise<void>): void;
  /** Stop at once (the «silence» button). */
  cancel(): void;
}

/** The BCP-47 tag a phrase is spoken in: Spain's Spanish, and British English. */
export function voiceTag(locale: VoiceLocale): string {
  return locale === 'en' ? 'en-GB' : 'es-ES';
}

/** The first provider that can speak now, in order of preference; the system voice last. */
export function pickVoice(providers: readonly VoiceProvider[]): VoiceProvider | null {
  return providers.find((p) => p.available()) ?? null;
}

/** An announcer, a list of voices and the earcons, joined: what the screen calls. */
export interface Speaker {
  /** Whether ANY voice can speak (the screen says so when none can). */
  canSpeak(): boolean;
  say(alert: SpokenAlert, locale: VoiceLocale): void;
  /** A phrase the client composed itself, past the announcer. */
  sayText(text: string, locale: VoiceLocale, intent?: VoiceIntent): void;
  cancel(): void;
}

export function createSpeaker(
  announcer: Announcer,
  voices: readonly VoiceProvider[],
  earcons?: EarconPlayer,
): Speaker {
  const chime = (intent: VoiceIntent) => (earcons ? earcons.play(intent) : Promise.resolve());
  return {
    canSpeak: () => pickVoice(voices) !== null,
    say(alert, locale) {
      const structured = spoken(alert);
      const voice = pickVoice(voices);
      if (!voice) return;
      for (const v of voices) v.cancel();
      const after = chime(announcer.intent?.(structured) ?? 'info');
      voice.speak(announcer.compose(structured, locale), locale, structured, after);
    },
    sayText(text, locale, intent = 'info') {
      const voice = pickVoice(voices);
      if (!voice) return;
      for (const v of voices) v.cancel();
      voice.speak(text, locale, undefined, chime(intent));
    },
    cancel() {
      earcons?.stop();
      for (const v of voices) v.cancel();
    },
  };
}
