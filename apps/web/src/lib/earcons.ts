// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, voice intents): the EARCONS in the browser — an `<audio>` element
 * per intent, loaded once from `public/audio/earcons/<name>.mp3` (the same bytes the
 * app carries, `scripts/gen_earcons.py`). The rules — when it sounds, the gap after
 * it, «Silenciar», that a failure holds nothing back — are `packages/live-core/earcons.ts`.
 */
import { type EarconPlayer, earconPlayer } from '../../../../packages/live-core/earcons.ts';

export {
  type EarconPlayer,
  earconOf,
  earconPlayer,
  silentEarcons,
} from '../../../../packages/live-core/earcons.ts';

/** Where the browser finds an earcon. */
export const earconUrl = (name: string) => `/audio/earcons/${name}.mp3`;

/** The browser's earcons. Without `Audio` (a server render, a test) they are silent. */
export function browserEarcons(muted: () => boolean): EarconPlayer {
  const loaded = new Map<string, HTMLAudioElement>();
  let current: HTMLAudioElement | null = null;
  let settle: (() => void) | null = null;
  const element = (name: string): HTMLAudioElement | null => {
    if (typeof Audio === 'undefined') return null;
    let audio = loaded.get(name);
    if (!audio) {
      audio = new Audio(earconUrl(name));
      audio.preload = 'auto';
      loaded.set(name, audio);
    }
    return audio;
  };
  return earconPlayer({
    muted,
    wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    halt() {
      current?.pause();
      current = null;
      settle?.();
      settle = null;
    },
    sound(name) {
      const audio = element(name);
      if (!audio) return Promise.reject(new Error('no audio'));
      current = audio;
      audio.currentTime = 0;
      return new Promise<void>((resolve, reject) => {
        const done = () => {
          audio.removeEventListener('ended', done);
          audio.removeEventListener('error', failed);
          if (settle === done) settle = null;
          resolve();
        };
        const failed = () => {
          audio.removeEventListener('ended', done);
          audio.removeEventListener('error', failed);
          if (settle === done) settle = null;
          reject(new Error('earcon'));
        };
        settle = done;
        audio.addEventListener('ended', done);
        audio.addEventListener('error', failed);
        audio.play().catch(failed);
      });
    },
  });
}
