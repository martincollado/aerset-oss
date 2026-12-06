// SPDX-License-Identifier: AGPL-3.0-or-later
import { type AudioPlayer, createAudioPlayer } from 'expo-audio';
import { type EarconPlayer, earconPlayer } from './core';

/**
 * «Rodando» (#341, voice intents): the EARCONS on the phone — the same six files the
 * web plays (`assets/earcons/<intent>.mp3`, written by `scripts/gen_earcons.py`), each
 * loaded once with `expo-audio`. The rules — when it sounds, its gap, «Silenciar», and
 * that a sound which cannot play holds no warning back — are
 * `packages/live-core/earcons.ts`. The audio session (`prepareAudioSession`) is the
 * voice's, so an earcon also plays with the switch on silent and ducks the music.
 */
const FILES: Record<string, number> = {
  critical: require('../../assets/earcons/critical.mp3'),
  caution: require('../../assets/earcons/caution.mp3'),
  info: require('../../assets/earcons/info.mp3'),
  report: require('../../assets/earcons/report.mp3'),
  answer: require('../../assets/earcons/answer.mp3'),
  data: require('../../assets/earcons/data.mp3'),
};

/** The longest earcon is under a second; past this it is not coming. */
const EARCON_CEILING_MS = 2000;

export function phoneEarcons(muted: () => boolean): EarconPlayer {
  const players = new Map<string, AudioPlayer>();
  let settle: (() => void) | null = null;
  let current: AudioPlayer | null = null;
  const playerFor = (name: string): AudioPlayer | null => {
    const source = FILES[name];
    if (source === undefined) return null;
    let p = players.get(name);
    if (!p) {
      p = createAudioPlayer(source);
      players.set(name, p);
    }
    return p;
  };
  return earconPlayer({
    muted,
    wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    halt() {
      try {
        current?.pause();
      } catch {
        /* already released */
      }
      current = null;
      settle?.();
      settle = null;
    },
    sound(name) {
      const p = playerFor(name);
      if (!p) return Promise.reject(new Error('no earcon'));
      current = p;
      return new Promise<void>((resolve) => {
        let done = false;
        const finish = () => {
          if (done) return;
          done = true;
          sub.remove();
          clearTimeout(ceiling);
          if (settle === finish) settle = null;
          resolve();
        };
        const sub = p.addListener('playbackStatusUpdate', (status) => {
          if (status.didJustFinish) finish();
        });
        // A sound that never reports its end must not hold the warning.
        const ceiling = setTimeout(finish, EARCON_CEILING_MS);
        settle = finish;
        try {
          void p.seekTo(0);
          p.play();
        } catch {
          finish();
        }
      });
    },
  });
}
