// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, voice intents): the EARCON before each phrase — one short sound
 * per intent (`aerset_domain/voice_intents.py`), so a pilot can tell a traffic
 * warning from a periodic report before the first word, and without looking.
 *
 * It plays before the voice WHICHEVER voice speaks — the premium one or the system
 * one — and the voice waits for it: `play(intent)` resolves when the earcon has ended
 * and its gap (`INTENT_SOUNDS[intent].gap_ms`) has passed. Every way it can fail
 * resolves AT ONCE: a file that does not load, a device that refuses to play, a muted
 * screen. An earcon never holds a warning back.
 *
 * «Silenciar» is respected here: while `muted()` says so, nothing sounds. (The screen
 * already keeps a muted voice from speaking an ALERT; what reaches this muted is the
 * pilot ASKING — an answer, «Probar la voz» — and then the voice speaks without the
 * chime.)
 *
 * Pure: the sound itself comes from each client (`apps/web/src/lib/earcons.ts` with
 * an `<audio>` element, `apps/mobile/src/live/earcons.ts` with `expo-audio`), and the
 * files are the same bytes in both (`scripts/gen_earcons.py`).
 */

import { INTENT_SOUNDS, type VoiceIntent } from './announcer.ts';

export interface EarconPlayer {
  /** Resolves when the earcon ended and its gap passed — at once if it cannot sound. */
  play(intent: VoiceIntent): Promise<void>;
  /** Cut the earcon that is sounding (the newest phrase commands, or «silence»). */
  stop(): void;
}

export interface EarconDeps {
  /** Play the file of that NAME; resolves when it ENDED, rejects when it cannot play. */
  sound(name: string): Promise<void>;
  /** Stop whatever earcon is sounding. */
  halt(): void;
  muted(): boolean;
  wait(ms: number): Promise<void>;
}

/** The earcon's file name and the silence after it, for an intent. */
export function earconOf(intent: VoiceIntent): { name: string; gapMs: number } {
  const sound = INTENT_SOUNDS[intent] ?? INTENT_SOUNDS.info;
  return { name: sound.earcon, gapMs: sound.gap_ms };
}

/** No earcon at all: what a client without one (or a test) plugs in. */
export const silentEarcons: EarconPlayer = {
  play: () => Promise.resolve(),
  stop: () => undefined,
};

export function earconPlayer(deps: EarconDeps): EarconPlayer {
  let turn = 0;
  return {
    async play(intent) {
      if (deps.muted()) return;
      deps.halt();
      turn += 1;
      const mine = turn;
      const { name, gapMs } = earconOf(intent);
      try {
        await deps.sound(name);
      } catch {
        return; // a sound that cannot play holds nothing back
      }
      if (mine !== turn) return; // cut by a newer phrase or by «silence»
      await deps.wait(gapMs);
    },
    stop() {
      turn += 1;
      deps.halt();
    },
  };
}
