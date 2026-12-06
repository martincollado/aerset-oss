// SPDX-License-Identifier: AGPL-3.0-or-later
import { createAudioPlayer, setAudioModeAsync } from 'expo-audio';
import { Directory, File, Paths } from 'expo-file-system';
import * as Speech from 'expo-speech';
import type { AersetClient } from '@/api/client';
import { speakPhrase } from './api';
import {
  type AnnouncerStyle,
  type EarconPlayer,
  normalise,
  REASONS,
  type SpokenAlert,
  type VoiceLocale,
  type VoiceProvider,
  voiceTag,
} from './core';
import { plainAnswer, type VoiceAnswer, type VoiceStatus } from './model';

/**
 * «Rodando» (#341): the two VOICES of the phone, behind the one `VoiceProvider`
 * shape the web uses (`packages/live-core/speaker.ts`).
 *
 * ## The audio session, decided once
 *
 * `playsInSilentMode` because a pilot's phone is on silent in the field and a
 * warning that the mute switch swallows is not a warning; `duckOthers` because the
 * pilot may have music or the controller's own audio, and a phrase lowers it rather
 * than stopping it; `shouldPlayInBackground` because a phrase that is already being
 * said when the phone locks finishes instead of being cut mid-word (it is what the
 * `audio` background mode in `app.json` is for — see the PR for App Review).
 *
 * What background audio does NOT buy, written so nobody reads it the other way:
 * iOS suspends an app that is not PLAYING, so with the phone in a pocket the polling
 * stops until something wakes it. A silent loop to keep it alive is exactly what
 * App Review 2.5.4 rejects, and a background fetch every ~15 min is useless for
 * traffic. The screen therefore keeps itself awake (`expo-keep-awake`) and says so.
 */
export async function prepareAudioSession(
  recording = false,
  options: { strict?: boolean } = {},
): Promise<void> {
  try {
    await setAudioModeAsync({
      playsInSilentMode: true,
      interruptionMode: 'duckOthers',
      allowsRecording: recording,
      shouldPlayInBackground: true,
      shouldRouteThroughEarpiece: false,
    });
  } catch (error) {
    // A session that could not be set still SPEAKS through the system's defaults; the
    // microphone (`recording.ts`) asks `strict` because it cannot record without it.
    if (options.strict) throw error;
  }
}

/**
 * The system voice: `expo-speech`, Spanish of Spain or British English, offline, free.
 * It waits for the earcon (`after`) like the premium one, and a phrase still waiting
 * is dropped when a newer one — or «silence» — comes first.
 */
export function systemVoice(): VoiceProvider & { isSpeaking(): boolean } {
  let speaking = false;
  let turn = 0;
  const say = (text: string, locale: VoiceLocale) => {
    speaking = true;
    Speech.speak(text, {
      language: voiceTag(locale),
      rate: 1,
      onDone: () => {
        speaking = false;
      },
      onStopped: () => {
        speaking = false;
      },
      onError: () => {
        speaking = false;
      },
    });
  };
  return {
    id: 'system',
    available: () => true,
    speak(text, locale, _alert, after) {
      turn += 1;
      const mine = turn;
      Speech.stop();
      if (!after) {
        say(text, locale);
        return;
      }
      speaking = true;
      void after.then(() => {
        if (mine === turn) say(text, locale);
      });
    },
    cancel() {
      turn += 1;
      speaking = false;
      Speech.stop();
    },
    isSpeaking: () => speaking,
  };
}

/**
 * The facts `/v1/live/voice/speak` is sent for one alert.
 *
 * A crew call (#372) carries `{crew_role, sector, text}` from the channel, and the
 * API's `VoiceFactsIn` is `extra="forbid"` with NO text field — on purpose: the
 * premium voice says only what the announcer composes from a TYPE and a ROLE, never
 * somebody's free text (abuse, cost, and the caller's name). So a crew call goes
 * out with its role and its sector and nothing else; `text: null` alone would be a
 * 422 and the call would fall to the system voice for the wrong reason. The custom
 * call (`crew.custom`) never reaches here: it is not one of `REASONS`, so
 * `premiumVoice` hands it to the system voice before asking.
 */
export function voiceFacts(reason: string, facts: object): object {
  if (!reason.startsWith('crew.')) return facts;
  const f = facts as { crew_role?: unknown; sector?: unknown };
  return {
    ...(typeof f.crew_role === 'string' ? { crew_role: f.crew_role } : {}),
    ...(typeof f.sector === 'string' ? { sector: f.sector } : {}),
  };
}

/** A phrase arriving later than this is said by the system voice instead. */
export const PHRASE_TIMEOUT_MS = 3000;

const CLIP_FOLDER = 'rodando-voice';

function clipFile(name: string): File {
  const folder = new Directory(Paths.cache, CLIP_FOLDER);
  if (!folder.exists) folder.create({ idempotent: true, intermediates: true });
  return new File(folder, name);
}

export type PremiumVoice = VoiceProvider & {
  /** An answer of «Preguntar»: its own mp3 when it came with one, the system voice if not. */
  playAnswer(answer: VoiceAnswer, locale: VoiceLocale): void;
  isSpeaking(): boolean;
};

/**
 * The premium voice: the API's own announcer phrase in ElevenLabs, played from a
 * file in the cache. Every way it can fail ends in the SYSTEM voice saying the same
 * words — no premium, no line, a reason the API does not speak, a 3 s timeout, a
 * 402 (which also closes premium for the session) or a clip that will not play. A
 * warning is never lost because the nicer voice was unavailable.
 */
export function premiumVoice(options: {
  client: AersetClient;
  fallback: VoiceProvider & { isSpeaking(): boolean };
  status(): VoiceStatus | null;
  style(): AnnouncerStyle;
  online(): boolean;
  onSpent?(secondsRemaining: number): void;
  onClosed?(): void;
  /** `true` when the premium audio played, `false` when it FAILED and the system voice said it. */
  onOutcome?(played: boolean): void;
  /** The answer of «Preguntar» rings its `answer` earcon before it is heard. */
  earcons?: EarconPlayer;
}): PremiumVoice {
  let closed = false;
  let player: ReturnType<typeof createAudioPlayer> | null = null;
  let inflight: AbortController | null = null;
  let playing = false;
  /** Moves with every phrase and every stop: an earcon's wait that is overtaken plays nothing. */
  let played = 0;

  const stop = () => {
    played += 1;
    inflight?.abort();
    inflight = null;
    if (player) {
      try {
        player.pause();
        player.remove();
      } catch {
        /* already gone */
      }
    }
    player = null;
    playing = false;
  };

  const say = (text: string, locale: VoiceLocale, alert?: SpokenAlert, after?: Promise<void>) => {
    playing = false;
    options.fallback.speak(text, locale, alert, after);
  };
  /** The premium voice could not say it: the system voice does, and the indicator knows. */
  const failed = (
    text: string,
    locale: VoiceLocale,
    alert?: SpokenAlert,
    after?: Promise<void>,
  ) => {
    options.onOutcome?.(false);
    say(text, locale, alert, after);
  };

  const play = async (file: File, text: string, locale: VoiceLocale, after?: Promise<void>) => {
    // The earcon first, whatever voice speaks (`packages/live-core/earcons.ts`).
    playing = true;
    const turn = ++played;
    if (after) await after;
    if (turn !== played) return; // cut while the earcon sounded
    try {
      const p = createAudioPlayer(file.uri);
      player = p;
      playing = true;
      p.addListener('playbackStatusUpdate', (status) => {
        if (!status.didJustFinish || player !== p) return;
        playing = false;
        player = null;
        p.remove();
        try {
          file.delete();
        } catch {
          /* the cache folder is the OS's to clear */
        }
      });
      p.play();
      options.onOutcome?.(true);
    } catch {
      failed(text, locale);
    }
  };

  return {
    id: 'elevenlabs',
    available: () => !closed && Boolean(options.status()?.premium) && options.online(),
    isSpeaking: () => playing || options.fallback.isSpeaking(),
    speak(text, locale, alert, after) {
      stop();
      options.fallback.cancel();
      const status = options.status();
      const reason = alert?.reason ?? null;
      if (!options.online() && status?.premium && !closed) {
        failed(text, locale, alert, after);
        return;
      }
      if (
        closed ||
        !status?.premium ||
        !status.preferences.premium ||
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
      const timer = setTimeout(() => controller.abort(), PHRASE_TIMEOUT_MS);
      playing = true;
      void speakPhrase(
        options.client,
        {
          reason,
          facts: voiceFacts(reason, alert.facts),
          locale,
          style: options.style(),
          gender: status.preferences.voice_gender === 'f' ? 'f' : 'm',
        },
        controller.signal,
      ).then((r) => {
        clearTimeout(timer);
        if (inflight !== controller) return; // cancelled or superseded
        inflight = null;
        if (!r.ok) {
          if (r.status === 402) {
            closed = true;
            options.onClosed?.();
            say(text, locale, alert, after);
            return;
          }
          failed(text, locale, alert, after);
          return;
        }
        if (r.remaining !== null) options.onSpent?.(r.remaining);
        try {
          const file = clipFile(`phrase-${Date.now()}.mp3`);
          file.write(new Uint8Array(r.audio));
          void play(file, text, locale, after);
        } catch {
          failed(text, locale, alert, after);
        }
      });
    },
    playAnswer(answer, locale) {
      stop();
      options.fallback.cancel();
      const after = options.earcons?.play('answer');
      // The system voice says what the premium one would: the announcer's
      // pronunciation pass (`nótam`, `ka pe`) on the plain answer.
      const text = normalise(plainAnswer(answer.answer), locale);
      if (!answer.audio_b64) {
        say(text, locale, undefined, after);
        return;
      }
      try {
        const file = clipFile(`answer-${answer.message_id}.mp3`);
        file.write(answer.audio_b64, { encoding: 'base64' });
        void play(file, text, locale, after);
      } catch {
        failed(text, locale, undefined, after);
      }
    },
    cancel() {
      stop();
      options.earcons?.stop();
      options.fallback.cancel();
    },
  };
}
