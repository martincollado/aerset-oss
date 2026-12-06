// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): how an alert becomes SOUND — three stages, each pluggable.
 *
 *     the queue (lib/live-alerts.ts)  →  an ANNOUNCER  →  a VOICE
 *       decides WHEN to say it           decides WHAT       decides HOW it sounds
 *
 * - The QUEUE listens: it knows what is present, what was said and when a key may
 *   be said again. It knows nothing about words.
 * - The ANNOUNCER composes the phrase from the STRUCTURED alert (`key`, `type`,
 *   `reason`, `facts`, `severity`). Wave C ships one: it reads the sentence the API
 *   composed (`message`), so the voice and the card say the same words. A future
 *   announcer with a natural or an aeronautical style («tráfico, doce en punto,
 *   tres kilómetros…») composes from `reason` + `facts` instead — the owner's
 *   decision on the voice's design plugs in HERE without touching the screen.
 * - The VOICE speaks. Wave C ships the SYSTEM voice for every plan
 *   (`speechSynthesis`, `es-ES` / `en-GB`, no network, no cost). Wave D brings a
 *   premium one (ElevenLabs) as a second `VoiceProvider`; it receives the
 *   structured alert as well as the text, and falls back to the system voice the
 *   moment it cannot speak (no network in a valley is exactly when an alert matters).
 *
 * Whatever the stage, a voice NEVER says what the screen does not: no «puedes
 * volar», no «despejado» (#223).
 */

import {
  type VoiceLocale,
  type VoiceProvider,
  voiceTag,
} from '../../../../packages/live-core/speaker.ts';

// The joint itself — the interfaces, `createSpeaker`, `pickVoice` — lives in
// `packages/live-core/speaker.ts`, shared with the phone (#341, the iPad); what
// stays here is the one voice only a browser has.
export {
  type Announcer,
  createSpeaker,
  messageAnnouncer,
  pickVoice,
  type Speaker,
  type SpokenAlert,
  spoken,
  type VoiceLocale,
  type VoiceProvider,
  voiceTag,
} from '../../../../packages/live-core/speaker.ts';

/** The browser's own voice. Present in every current browser; absent means silent, said on screen. */
export function systemVoice(): VoiceProvider {
  const synth = typeof window !== 'undefined' ? window.speechSynthesis : undefined;
  // Each `speak` and `cancel` moves the turn: a phrase still waiting for its earcon
  // (`after`) is not said once a newer one, or «silence», has come.
  let turn = 0;
  const say = (text: string, locale: VoiceLocale) => {
    if (!synth || typeof SpeechSynthesisUtterance === 'undefined') return;
    synth.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    const tag = voiceTag(locale);
    utterance.lang = tag;
    // A voice of the right language if the system has one; otherwise the
    // browser picks by `lang`, which is still the right language on most systems.
    const voice = synth.getVoices().find((v) => v.lang === tag || v.lang.startsWith(`${locale}-`));
    if (voice) utterance.voice = voice;
    synth.speak(utterance);
  };
  return {
    id: 'system',
    available: () => Boolean(synth && typeof SpeechSynthesisUtterance !== 'undefined'),
    speak(text, locale, _alert, after) {
      turn += 1;
      const mine = turn;
      synth?.cancel();
      if (!after) {
        say(text, locale);
        return;
      }
      void after.then(() => {
        if (mine === turn) say(text, locale);
      });
    },
    cancel() {
      turn += 1;
      synth?.cancel();
    },
  };
}
