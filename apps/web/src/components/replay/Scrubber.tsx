// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { ReplayModel } from '@/lib/replay/model';
import {
  RATES,
  type Rate,
  type ReplayPlayer,
  transportClock,
  transportState,
} from '@/lib/replay/player';

/**
 * The transport: the one control that moves everything else.
 *
 * ## There is a PLAY BUTTON, and it took a complaint to get one (#256)
 *
 * «¿En la reproducción no hay un botón de play, no? Es manual pasando el mando.»
 * There was one. It was a chip the size of «Un paso atrás», in a row of five
 * chips, between «Un paso atrás» and «Un paso adelante» — five equal things, so
 * the eye read five equal things and the owner drove the flight by dragging the
 * cursor. Everything on this bar now says what it is worth:
 *
 * - **one filled button with a triangle in it**, the only coloured control here,
 *   the only one with a word on it, first in the reading order;
 * - **the clock beside it**, `mm:ss / mm:ss` in tabular figures so the digits do
 *   not dance while it runs;
 * - **the speeds as their own group**, four chips that press;
 * - **the four fine steps demoted to icons** at the far end. They are exact and
 *   they are rarely the thing somebody wants first; the keyboard is faster for
 *   all four and the line below says so.
 *
 * ## It is a real `<input type="range">`, and that is a decision
 *
 * A `<div>` with a thumb drawn by hand is what most players ship and it costs
 * the keyboard, the screen reader and the pointer capture — three things the
 * platform already does. The range gives ← → stepping, Home/End and a proper
 * `aria-valuetext` for free, and the event ticks are painted BEHIND it rather
 * than inside, so they cost nothing but a `<span>` each.
 *
 * The step is the sample period, so an arrow key moves exactly one sample of
 * the log — the «paso a paso» of the issue, meant literally.
 *
 * ## One row on a desktop, three on a phone, ONE piece of markup
 *
 * The bar wraps and the pieces carry `order`: at 768 px and up it reads
 * button · clock · cursor · speeds · steps on a single line, and below that the
 * cursor takes a full line of its own and the transport sits under it. A second
 * copy of the slider for the narrow layout would be a second `<input>` with a
 * second thumb to keep in step, and the keyboard would have two places to land.
 *
 * ## It does not re-render while playing
 *
 * The value is written into the input by hand from the player's subscription.
 * A `useState` here would re-render this component sixty times a second, and
 * this component is the one holding the transport buttons — see
 * `lib/replay/player.ts` for the measurement. The ONE piece of state the
 * subscription does write is «has the cursor reached the last sample», and it
 * writes it only when the answer changes, which happens twice in a viewing.
 *
 * ## Space is global, the arrows are not, and the button is left alone
 *
 * Play/pause has to work wherever the eye is, so the space bar is caught on the
 * document; the arrows are left to the input when it has focus and only picked
 * up globally when it does not, or the two handlers would each move a step and
 * the cursor would jump two. The play button is the third case: a focused
 * `<button>` is activated by the space bar BY THE PLATFORM, so the global
 * handler steps aside for it — handling the key as well would play and pause in
 * the same keystroke.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  copy: ReplayMessages;
  /**
   * Whether something ELSE is already floating over the bottom-right corner.
   *
   * In the studio that something is the assistant's button — `fixed right-4
   * bottom-4 z-50`, measured at 134 px from the right edge — and this bar is the
   * last thing on the page, so whatever sits at the end of its row lands
   * underneath it. Measured before this prop existed: the four fine steps came
   * out of `document.elementFromPoint` as «Asistente», i.e. **four controls that
   * could not be clicked**, which is exactly what the old bar hid too (the clock
   * used to live there). So the row reserves that corner where it is taken.
   *
   * It is a property and not a rule of this component because the shared link
   * (`PublicReplay`) has no assistant and no floating anything: reserving there
   * would be dead space bought for nothing.
   */
  cornerReserved?: boolean;
  /**
   * Paint the record's photos (dots) and recording stretches (bands) along the
   * bar, behind the input like the event ticks (2026-10-01). Decoration for the
   * eye only: the keyboard and the screen reader reach the same marks through
   * `MediaRuler`, which is why these are `aria-hidden` and never a click target.
   */
  showMedia?: boolean;
}

const EDITABLE = new Set(['INPUT', 'TEXTAREA', 'SELECT']);

/** The colour a tick gets, by severity. Info is deliberately the quiet one.
 *  `warning` and never `warn`: the database admits `('info', 'warning',
 *  'serious')`, and the old `warn` key painted every warning grey like an info —
 *  the seam chapter 022 already wrote down for `EventList`. */
const TICK_TONE: Record<string, string> = {
  serious: 'bg-destructive',
  warning: 'bg-warn',
  info: 'bg-muted-foreground',
};

/* The six shapes of a transport, drawn here and not pulled from an icon set:
   they are a dozen bytes each, they have to inherit `currentColor` from a button
   whose colour changes with its state, and the pair play/pause has to be the
   same optical weight or the button jumps when it is pressed. */
const PLAY_PATH = 'M5 3l8 5-8 5z';
const PAUSE_PATH = 'M4.5 3h2.6v10H4.5zM8.9 3h2.6v10H8.9z';
const TO_START_PATH = 'M4 3h1.8v10H4zM13 3v10L6.8 8z';
const STEP_BACK_PATH = 'M10.4 3.4 6 8l4.4 4.6 1.3-1.3L8.6 8l3.1-3.3z';
const STEP_FORWARD_PATH = 'M5.6 3.4 10 8l-4.4 4.6-1.3-1.3L7.4 8 4.3 4.7z';
const TO_END_PATH = 'M12 3h-1.8v10H12zM3 3v10l6.2-5z';

/** One glyph. `aria-hidden` on purpose: every button that holds one carries its
 *  own name, and a second announcement of the same thing is noise. */
function Glyph({ path, className }: { path: string; className: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
      className={className}
    >
      <path d={path} />
    </svg>
  );
}

export default function Scrubber({
  model,
  player,
  copy,
  cornerReserved = false,
  showMedia = false,
}: Props) {
  const range = useRef<HTMLInputElement>(null);
  const label = useRef<HTMLSpanElement>(null);
  const playButton = useRef<HTMLButtonElement>(null);
  const [playing, setPlaying] = useState(false);
  /** Whether the cursor is sitting on the last sample. See the header: it is the
   *  only state the per-frame subscription is allowed to write. */
  const [ended, setEnded] = useState(false);
  const [rate, setRate] = useState<Rate>(1);
  const duration = model.durationMs;
  const step = Math.max(1, Math.round(1000 / model.sampleHz));

  useEffect(() => {
    let atEnd = false;
    const paint = (tMs: number) => {
      if (range.current && document.activeElement !== range.current) {
        range.current.value = String(tMs);
      }
      if (label.current) label.current.textContent = transportClock(tMs, duration);
      const done = tMs >= duration;
      if (done !== atEnd) {
        atEnd = done;
        setEnded(done);
      }
    };
    const unsubscribe = player.subscribe(paint);
    player.onEnd = () => setPlaying(false);
    return () => {
      unsubscribe();
      player.onEnd = null;
    };
  }, [player, duration]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target ? EDITABLE.has(target.tagName) : false;
      const onTheRange = target === range.current;

      if (event.code === 'Space' && (!typing || onTheRange)) {
        // See the header: the platform already activates a focused button with
        // this key, and doing it here too would toggle twice.
        if (target === playButton.current) return;
        event.preventDefault();
        player.toggle();
        setPlaying(player.playing);
        return;
      }
      if (typing) return;
      if (event.key === 'ArrowLeft') {
        event.preventDefault();
        player.nudge(-step);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        player.nudge(step);
      } else if (event.key === 'Home') {
        event.preventDefault();
        player.seek(0);
      } else if (event.key === 'End') {
        event.preventDefault();
        player.seek(duration);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [player, step, duration]);

  const toggle = () => {
    player.toggle();
    setPlaying(player.playing);
  };

  const pickRate = (value: Rate) => {
    player.setRate(value);
    setRate(value);
  };

  /** The marks, with their key and their position on the bar resolved once. */
  const ticks = useMemo(
    () =>
      model.events.map((event, at) => ({
        key: `${event.t_ms}-${event.kind}-${event.code ?? ''}-${at}`,
        tone: TICK_TONE[event.severity] ?? 'bg-muted-foreground',
        left: `${(event.t_ms / Math.max(1, model.durationMs)) * 100}%`,
      })),
    [model],
  );

  /** The photos and the clips, as positions on the bar. Empty unless asked. */
  const mediaMarks = useMemo(() => {
    if (!showMedia) return { dots: [], bands: [] };
    const span = Math.max(1, model.durationMs);
    return {
      dots: model.media.shots.map((shot) => ({
        key: `p-${shot.n}`,
        left: `${(shot.tMs / span) * 100}%`,
      })),
      bands: model.media.clips.map((clip) => ({
        key: `v-${clip.n}`,
        left: `${(clip.startMs / span) * 100}%`,
        width: `${((clip.endMs - clip.startMs) / span) * 100}%`,
      })),
    };
  }, [model, showMedia]);

  const state = transportState(playing, ended);
  const mainName = state === 'playing' ? copy.pause : state === 'ended' ? copy.restart : copy.play;
  const mainHint =
    state === 'playing' ? copy.pauseHint : state === 'ended' ? copy.restartHint : copy.playHint;

  /** One of the four fine steps: an icon, its name, its key and nothing else. */
  const stepButton = (path: string, name: string, hint: string, run: () => void) => (
    <button
      type="button"
      onClick={run}
      aria-label={name}
      title={hint}
      className="rounded-md border border-border p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
    >
      <Glyph path={path} className="size-3.5" />
    </button>
  );

  return (
    <div
      className={`flex flex-col gap-2 border-t border-border bg-card px-3 py-2 md:px-4 ${
        /* 10rem against the 134 px measured, so a longer label on that button —
           another language, another word — does not eat a control. Only from
           `md`: on a phone the fine steps are on a line of their own at the LEFT,
           clear of it, and reserving there would push the speeds off the row. */
        cornerReserved ? 'md:pr-40' : ''
      }`}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2 md:gap-x-3">
        {/* The cursor. A full line of its own below `md`, and the middle of the
            transport above it — see the header for why there is only one. */}
        <div className="relative order-1 h-6 w-full min-w-0 md:order-3 md:w-auto md:min-w-32 md:flex-1">
          {/* The marks. They sit behind the input, so they never eat a click. */}
          <div className="pointer-events-none absolute inset-x-0 top-1/2 h-4 -translate-y-1/2">
            {ticks.map((tick) => (
              <span
                key={tick.key}
                className={`absolute top-0 h-4 w-px ${tick.tone} opacity-70`}
                style={{ left: tick.left }}
              />
            ))}
          </div>
          {/* The photos above the track and the clips below it, by SHAPE: a dot
              and a band. Behind the input too, so they never take a click. */}
          {showMedia && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 top-1/2 h-6 -translate-y-1/2"
              data-scrubber-media
            >
              {mediaMarks.bands.map((band) => (
                <span
                  key={band.key}
                  className="absolute bottom-0 h-1.5 rounded-[1px] bg-info/50"
                  style={{ left: band.left, width: band.width, minWidth: 2 }}
                />
              ))}
              {mediaMarks.dots.map((dot) => (
                <span
                  key={dot.key}
                  className="absolute top-0 size-1.5 -translate-x-1/2 rounded-full bg-info"
                  style={{ left: dot.left }}
                />
              ))}
            </div>
          )}
          <input
            ref={range}
            type="range"
            min={0}
            max={model.durationMs}
            step={step}
            defaultValue={0}
            aria-label={copy.scrubberLabel}
            onInput={(e) => player.seek(Number((e.target as HTMLInputElement).value))}
            className="relative w-full accent-foreground"
          />
        </div>

        {/* THE BUTTON. `aria-pressed` says whether the flight is running, which
            is the fact a control that toggles has to publish; the name says what
            pressing it does next, which is what everybody reads. */}
        <button
          ref={playButton}
          type="button"
          onClick={toggle}
          aria-pressed={playing}
          aria-label={mainName}
          title={mainHint}
          className="order-2 flex shrink-0 items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground hover:opacity-90 md:order-1 md:px-4 md:text-sm"
        >
          <Glyph path={playing ? PAUSE_PATH : PLAY_PATH} className="size-3.5 md:size-4" />
          {mainName}
        </button>

        <div className="order-3 shrink-0 md:order-2">
          <span className="sr-only">{copy.clockLabel}</span>
          <span ref={label} className="font-mono text-xs tabular-nums text-foreground md:text-sm">
            {transportClock(0, duration)}
          </span>
        </div>

        {/* A `<fieldset>` and not a `role="group"`: the element the platform
            already has, with its label as a `<legend>` the eye does not need. */}
        <fieldset className="order-4 flex shrink-0 items-center gap-1 border-0 p-0">
          <legend className="sr-only">{copy.rateLabel}</legend>
          {RATES.map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={rate === value}
              onClick={() => pickRate(value)}
              className={`rounded-md border border-border px-1.5 py-1 font-mono text-[11px] md:px-2 ${
                rate === value
                  ? 'bg-accent text-accent-foreground'
                  : 'text-muted-foreground hover:bg-accent'
              }`}
            >
              {value}×
            </button>
          ))}
        </fieldset>

        {/* No `ml-auto`: the cursor is `flex-1`, so it already pushes these to the
            end of the line, and at the breakpoint itself — where the row wraps —
            an auto margin left them floating in the middle of their own line
            instead of under the rest. */}
        <div className="order-5 flex shrink-0 items-center gap-1">
          {stepButton(TO_START_PATH, copy.toStart, copy.toStartHint, () => player.seek(0))}
          {stepButton(STEP_BACK_PATH, copy.stepBack, copy.stepBackHint, () => player.nudge(-step))}
          {stepButton(STEP_FORWARD_PATH, copy.stepForward, copy.stepForwardHint, () =>
            player.nudge(step),
          )}
          {stepButton(TO_END_PATH, copy.toEnd, copy.toEndHint, () => player.seek(duration))}
        </div>
      </div>

      {/* The keyboard, only where there is one. On a phone this line is four
          shortcuts nobody can press, in the row that costs the map its height. */}
      <p className="hidden text-[11px] text-muted-foreground md:block">{copy.keysHint}</p>
    </div>
  );
}
