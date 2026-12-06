// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The clock every piece of the screen obeys, and the reason it is NOT React
 * state.
 *
 * Dragging the cursor moves the aircraft, five chart cursors, the highlighted
 * event and four live figures. As `useState` that is a re-render of the whole
 * screen per frame; measured on the reference flight it turned a 60 fps drag
 * into a visibly stepped one, because React's work is proportional to the tree
 * and the tree is the whole page. The player is a plain observable instead:
 * every consumer subscribes once and writes into its own DOM node, its own
 * MapLibre source or its own uPlot cursor. React renders the CHROME — the
 * buttons, the tabs, the event list — and never the frame.
 *
 * That is the same trade `SpotsMap` already makes with markers, and it is the
 * only one on the screen: everything that is not per-frame stays ordinary React.
 *
 * ## Playback is driven by the WALL CLOCK, not by frame count
 *
 * `requestAnimationFrame` does not promise 60 Hz — a background tab gets one
 * frame a second, a 120 Hz laptop gets twice as many. Advancing a fixed step per
 * frame would make the replay run at a speed that depends on the monitor. The
 * loop reads `performance.now()` and advances by the elapsed time, so 4× is four
 * times real time on every machine, and a tab that comes back from the
 * background does not fast-forward through the landing: the jump is clamped.
 */

import { clock } from './model.ts';

export type PlayerListener = (tMs: number) => void;

/**
 * The speeds the screen offers. Written down here so the button row and the
 * keyboard cannot disagree about what exists.
 *
 * **2× joined them for #256.** The three were 1, 4 and 16 — a ladder that jumps
 * straight from real time to «four minutes a minute», and the reference flight
 * is seven minutes long: at 4× a seven-minute flight is over in a hundred
 * seconds, which is fast for reading a manoeuvre and slow for skipping a
 * transit. 2× is the step somebody watching a landing actually wants, and it
 * costs the clock nothing: the loop advances by elapsed wall time times the
 * rate, so any positive number is as correct as any other.
 */
export const RATES = [1, 2, 4, 16] as const;
export type Rate = (typeof RATES)[number];

/**
 * What the ONE big button is showing, out of the two flags that decide it.
 *
 * A pure function and not an expression inside the JSX because it is the whole
 * of the owner's complaint in #256 — «¿no hay un botón de play?» — and the third
 * state is the one every player gets wrong: at the last sample the button has to
 * go back to inviting a play, not sit on a pause nobody can press. Here it can
 * be asserted in a test that needs no DOM.
 */
export type TransportState = 'playing' | 'paused' | 'ended';

export function transportState(playing: boolean, atEnd: boolean): TransportState {
  // Playing wins over the end: the last frame emits before `onEnd` lands, and a
  // button that flickers «volver a empezar» mid-flight is worse than one tenth
  // of a second of «pausa» at the end.
  if (playing) return 'playing';
  return atEnd ? 'ended' : 'paused';
}

/** The reading beside the button: where the cursor is, and how long the flight
 *  is. Both halves in ONE string so they can never be formatted apart. */
export function transportClock(tMs: number, durationMs: number): string {
  return `${clock(tMs)} / ${clock(durationMs)}`;
}

export class ReplayPlayer {
  private listeners = new Set<PlayerListener>();
  private raf = 0;
  private last = 0;
  private t = 0;

  playing = false;
  rate: Rate = 1;

  /** The length of the flight, in milliseconds.
   *
   *  Written out as a field and assigned by hand rather than as a `readonly`
   *  constructor parameter: `node --test` strips types without compiling them,
   *  and a parameter property is the one TypeScript form it refuses outright —
   *  so that shorthand would make this module, and everything that imports it,
   *  impossible to test. */
  readonly durationMs: number;

  constructor(durationMs: number) {
    this.durationMs = durationMs;
  }

  get time(): number {
    return this.t;
  }

  subscribe(fn: PlayerListener): () => void {
    this.listeners.add(fn);
    fn(this.t);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private emit(): void {
    for (const fn of this.listeners) fn(this.t);
  }

  seek(tMs: number): void {
    const next = Math.min(this.durationMs, Math.max(0, tMs));
    if (next === this.t) return;
    this.t = next;
    this.emit();
  }

  /** Moves by a delta, which is what the arrow keys and the wheel do. */
  nudge(deltaMs: number): void {
    this.seek(this.t + deltaMs);
  }

  play(): void {
    if (this.playing) return;
    // Playing from the end restarts: pressing space on a finished replay meaning
    // «again» is what everybody does, and the alternative is a button that looks
    // broken.
    if (this.t >= this.durationMs) this.t = 0;
    this.playing = true;
    this.last = performance.now();
    this.tick();
  }

  pause(): void {
    this.playing = false;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
  }

  toggle(): void {
    if (this.playing) this.pause();
    else this.play();
  }

  setRate(rate: Rate): void {
    this.rate = rate;
    // The reference moment moves with the rate, or the elapsed time since the
    // last frame would be replayed at the NEW speed.
    this.last = performance.now();
  }

  private tick = (): void => {
    if (!this.playing) return;
    const now = performance.now();
    // A tab that was in the background hands back a gap of seconds. Clamped to
    // 200 ms so coming back does not skip the landing.
    const elapsed = Math.min(200, now - this.last);
    this.last = now;
    const next = this.t + elapsed * this.rate;
    if (next >= this.durationMs) {
      this.t = this.durationMs;
      this.playing = false;
      this.raf = 0;
      this.emit();
      this.onEnd?.();
      return;
    }
    this.t = next;
    this.emit();
    this.raf = requestAnimationFrame(this.tick);
  };

  /** Called when playback reaches the end, so the play button can go back to
   *  saying «play» without polling. */
  onEnd: (() => void) | null = null;

  destroy(): void {
    this.pause();
    this.listeners.clear();
  }
}

/**
 * A subscriber that is not allowed to run more often than `hz`.
 *
 * The map and the chart cursors are on this at 10 Hz — the rate issue #243 sets
 * — while the scrubber's own thumb is not, because moving a `translateX` is
 * cheaper than deciding whether to move it. The LAST value always arrives: a
 * throttle that drops the final frame leaves the aircraft one tenth of a second
 * behind where the cursor says it is, and that shows.
 */
export function throttled(fn: PlayerListener, hz = 10): PlayerListener & { flush: () => void } {
  const period = 1000 / hz;
  let last = 0;
  let pending: number | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const run = (t: number) => {
    last = performance.now();
    pending = null;
    fn(t);
  };

  const out = ((t: number) => {
    const now = performance.now();
    if (now - last >= period) {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      run(t);
      return;
    }
    pending = t;
    if (!timer) {
      timer = setTimeout(
        () => {
          timer = null;
          if (pending !== null) run(pending);
        },
        Math.max(0, period - (now - last)),
      );
    }
  }) as PlayerListener & { flush: () => void };

  out.flush = () => {
    if (pending !== null) run(pending);
  };
  return out;
}
