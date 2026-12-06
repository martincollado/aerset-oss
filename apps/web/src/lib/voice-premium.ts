// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the PREMIUM voice — ElevenLabs — as a `VoiceProvider`.
 *
 * It plugs into `live-voice.ts` beside the system voice and never replaces it:
 *
 *     createSpeaker(announcerFor(style), [premiumVoice({ fallback: systemVoice(), … }), systemVoice()])
 *
 * `speak(text, locale, alert)` sends the STRUCTURED alert — `{reason, facts, locale,
 * style}`, never the text — to `/studio/api/voz/frase`, because the API synthesises
 * only phrases its own announcer composes. The audio comes back as MP3 and plays.
 * **Anything else falls back to the system voice with the SAME text, at once**: no
 * structured alert (a phrase the client composed itself), a reason the server does
 * not say, no network, a 402 (plan or minutes), a 429, a 503 (no key, vendor down),
 * a slow answer (`FETCH_TIMEOUT_MS`), or audio the device will not play. The voice is
 * never what decides whether an alert reaches the pilot.
 *
 * A 402 also turns the premium voice OFF for the rest of the session (`onSpent`), so
 * the next alert does not wait for another refusal. Pure of the DOM through `deps`,
 * so `node --test` drives it with a fake fetch and a fake audio element.
 */

import type { EarconPlayer } from '../../../../packages/live-core/earcons.ts';
import type { AnnouncerLocale, AnnouncerStyle } from './live-announcer.ts';
import { normalise, REASONS } from './live-announcer.ts';

/** What this provider reads of an alert; `live-voice.ts::SpokenAlert` is one. */
export interface PremiumSpokenAlert {
  key: string;
  reason: string | null;
  /** The typed facts as served (`LiveAlertFacts`); sent to the API as they are. */
  facts: object;
  message: string;
}

/** Structurally `live-voice.ts::VoiceProvider`, generic on the alert it carries. */
export interface Voice<A extends PremiumSpokenAlert = PremiumSpokenAlert> {
  readonly id: string;
  available(): boolean;
  speak(text: string, locale: AnnouncerLocale, alert?: A, after?: Promise<void>): void;
  cancel(): void;
}

/** What `GET /v1/live/voice` answers (`routes/live_voice.py::VoiceStatusOut`). */
export interface VoiceStatus {
  premium: boolean;
  /** `not_configured` | `not_in_plan` | `quota_exhausted` | `declined` | null. */
  reason: string | null;
  plan: string;
  minutes_limit: number;
  minutes_used: number;
  seconds_remaining: number;
  alerts_model: string;
  answers_model: string;
  transcription_model: string;
  preferences: VoicePreferences;
  styles: string[];
  report_every_options: number[];
  /** The genders the pilot can choose (`m`, `f`); the voice behind each is ours. */
  genders: string[];
  reasons: string[];
  /** Every plan's monthly minutes, in the ladder's order (0 / 15 / 60 / 240). */
  plan_minutes: number[];
  /** `YYYY-MM-DD`: the first day of next month, when the minutes start again. */
  renews_on: string;
  /** «Preguntar» spends the ASSISTANT's quota: questions left (`null` = no ceiling). */
  assistant_left: number | null;
  assistant_upgradable: boolean;
}

export type VoiceGender = 'm' | 'f';

export interface VoicePreferences {
  style: AnnouncerStyle;
  report_every_min: number;
  premium: boolean;
  /** The gender of the voice: the pilot chooses this and the language, nothing else. */
  voice_gender: VoiceGender;
}

/** The answer of `POST /v1/live/voice/ask` (`AskOut`). */
export interface VoiceAnswer {
  question: string;
  answer: string;
  conversation_id: string;
  message_id: string;
  truncated: boolean;
  audio_b64: string | null;
  audio_mime: string | null;
  voice_reason: string | null;
  seconds_remaining: number;
}

/** The voice's three doors on the web's own origin (`pages/studio/api/voz*`). */
export const VOICE_STATUS_URL = '/studio/api/voz';
export const VOICE_PHRASE_URL = '/studio/api/voz/frase';
export const VOICE_ASK_URL = '/studio/api/voz/pregunta';
/** «Preguntar» told as it happens (`/v1/live/voice/ask/stream`, Server-Sent Events). */
export const VOICE_ASK_STREAM_URL = '/studio/api/voz/pregunta/stream';

/**
 * How long an alert may wait for the premium voice before the system voice says it.
 * Measured on 2026-10-01: a v4 synthesis of one phrase takes ~1,2 s end to end and a
 * cached one a few ms; three seconds is a vendor that is not answering.
 */
export const FETCH_TIMEOUT_MS = 3000;

export interface PlayableAudio {
  play(): Promise<void>;
  pause(): void;
  onended: (() => void) | null;
}

export interface PremiumDeps {
  fetch: typeof fetch;
  audio(blob: Blob): PlayableAudio;
  online(): boolean;
}

function browserDeps(): PremiumDeps {
  return {
    fetch: (...args) => fetch(...args),
    audio(blob) {
      const element = new Audio(URL.createObjectURL(blob));
      const playable: PlayableAudio = {
        play: () => element.play(),
        pause: () => element.pause(),
        onended: null,
      };
      element.onended = () => {
        URL.revokeObjectURL(element.src);
        playable.onended?.();
      };
      return playable;
    },
    online: () => typeof navigator === 'undefined' || navigator.onLine !== false,
  };
}

export interface PremiumOptions<A extends PremiumSpokenAlert> {
  /** The system voice: what speaks whenever this one cannot. */
  fallback: Voice<A>;
  /** The status the screen holds (`GET /studio/api/voz`), or null while unknown. */
  status(): VoiceStatus | null;
  /** The pilot's chosen style for this session. */
  style(): AnnouncerStyle;
  /** Called with the seconds left after each premium phrase. */
  onSpent?(secondsRemaining: number): void;
  /** Called once when the server says no for the rest of the session (402). */
  onClosed?(code: string | null): void;
  /**
   * Called after each premium attempt: `true` when the premium audio played, `false`
   * when it FAILED and the system voice said it instead (a 503, a timeout, no
   * network, audio that would not play). The indicator says «error» from it.
   */
  onOutcome?(played: boolean): void;
  /** The earcons: the answer of «Preguntar» rings `answer` before it is heard. */
  earcons?: EarconPlayer;
  deps?: PremiumDeps;
}

export interface PremiumVoice<A extends PremiumSpokenAlert = PremiumSpokenAlert> extends Voice<A> {
  /** Play an answer the API already synthesised (push-to-talk), or say it. */
  playAnswer(answer: VoiceAnswer, locale: AnnouncerLocale): void;
  isSpeaking(): boolean;
}

export function premiumVoice<A extends PremiumSpokenAlert = PremiumSpokenAlert>(
  options: PremiumOptions<A>,
): PremiumVoice<A> {
  const deps = options.deps ?? browserDeps();
  let closed = false;
  let current: PlayableAudio | null = null;
  let inflight: AbortController | null = null;
  let speaking = false;

  const stop = () => {
    inflight?.abort();
    inflight = null;
    current?.pause();
    current = null;
    speaking = false;
  };

  const say = (text: string, locale: AnnouncerLocale, alert?: A, after?: Promise<void>) => {
    speaking = false;
    options.fallback.speak(text, locale, alert, after);
  };
  /** The premium voice could not say it: the system voice does, and the indicator knows. */
  const failed = (text: string, locale: AnnouncerLocale, alert?: A, after?: Promise<void>) => {
    options.onOutcome?.(false);
    say(text, locale, alert, after);
  };

  const play = async (blob: Blob, text: string, locale: AnnouncerLocale, after?: Promise<void>) => {
    const audio = deps.audio(blob);
    current = audio;
    speaking = true;
    audio.onended = () => {
      if (current === audio) {
        current = null;
        speaking = false;
      }
    };
    // The earcon first, whatever voice speaks (`packages/live-core/earcons.ts`).
    if (after) await after;
    if (current !== audio) return; // cut while the earcon sounded
    try {
      await audio.play();
      options.onOutcome?.(true);
    } catch {
      // Autoplay refused or a codec the device lacks: the words still get said.
      if (current === audio) failed(text, locale);
    }
  };

  const voice: PremiumVoice<A> = {
    id: 'elevenlabs',
    available: () => !closed && Boolean(options.status()?.premium) && deps.online(),
    speak(text, locale, alert, after) {
      stop();
      const status = options.status();
      const reason = alert?.reason ?? null;
      if (!deps.online() && status?.premium && !closed) {
        failed(text, locale, alert, after);
        return;
      }
      if (
        closed ||
        !status?.premium ||
        !alert ||
        reason === null ||
        !REASONS.includes(reason) ||
        !status.reasons.includes(reason)
      ) {
        say(text, locale, alert, after);
        return;
      }
      const controller = new AbortController();
      inflight = controller;
      const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
      speaking = true;
      deps
        .fetch(VOICE_PHRASE_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            reason,
            facts: alert.facts,
            locale,
            style: options.style(),
            gender: status.preferences.voice_gender,
          }),
          signal: controller.signal,
        })
        .then(async (res) => {
          clearTimeout(timer);
          if (inflight !== controller) return; // cancelled or superseded
          inflight = null;
          if (res.status === 402) {
            closed = true;
            const problem = (await res.json().catch(() => null)) as { code?: string } | null;
            options.onClosed?.(problem?.code ?? null);
            say(text, locale, alert, after);
            return;
          }
          if (!res.ok) {
            failed(text, locale, alert, after);
            return;
          }
          const remaining = Number(res.headers.get('x-voice-remaining-s'));
          if (Number.isFinite(remaining)) options.onSpent?.(remaining);
          await play(await res.blob(), text, locale, after);
        })
        .catch(() => {
          clearTimeout(timer);
          if (inflight !== controller) return;
          inflight = null;
          failed(text, locale, alert, after);
        });
    },
    playAnswer(answer, locale) {
      stop();
      const after = options.earcons?.play('answer');
      // The system voice says what the premium one would: the same pronunciation
      // pass (`nótam`, `ka pe`) the announcer gives every alert.
      const said = normalise(answer.answer, locale);
      if (!answer.audio_b64) {
        say(said, locale, undefined, after);
        return;
      }
      const bytes = Uint8Array.from(atob(answer.audio_b64), (c) => c.charCodeAt(0));
      if (Number.isFinite(answer.seconds_remaining)) options.onSpent?.(answer.seconds_remaining);
      void play(
        new Blob([bytes], { type: answer.audio_mime ?? 'audio/mpeg' }),
        said,
        locale,
        after,
      );
    },
    isSpeaking: () => speaking,
    cancel() {
      stop();
      options.earcons?.stop();
      options.fallback.cancel();
    },
  };
  return voice;
}
