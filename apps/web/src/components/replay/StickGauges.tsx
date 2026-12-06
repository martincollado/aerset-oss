// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { type RefObject, useEffect, useRef } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import { indexAt, type ReplayModel } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import { throttled } from '@/lib/replay/player';
import {
  STICK_LAYOUTS,
  STICK_MODES,
  type StickChannel,
  type StickMode,
  type StickPoint,
  type StickTable,
  stickPoints,
} from '@/lib/replay/sticks';

/**
 * TWO VIRTUAL STICKS, moving with the clock (issue #256).
 *
 * The owner's sentence is the whole brief: «que en el reproductor del vuelo se
 * reproduzca la posición de los sticks del mando». The four channels were
 * already on screen as a chart, and a chart answers «what shape did the aileron
 * have»; this answers «what was the pilot DOING at 6:38», which is the question
 * somebody writing an occurrence report has to put into words. Nobody reads a
 * gesture off four overlaid lines — they read it off two squares.
 *
 * ## It does not re-render with the cursor, and here that is not a preference
 *
 * Same trade as the rest of these screens and for the same measurement
 * (`lib/replay/player.ts`): the SVG is built once and the tick moves a
 * `transform` on twelve nodes and writes four `<span>`s by hand. As React state
 * this would be a re-render of the tree ten times a second, on the screen whose
 * whole point is that the map and six charts stay smooth while it happens.
 *
 * Measured on the analysis screen with both gauges mounted and the cursor
 * walking the reference record: **p50 0,022 ms, p95 0,077 ms, worst 0,090 ms per
 * tick**, against the 0,2 ms budget. It is timed in batches of 400 renders and
 * divided, and that is not a convenience: Chrome clamps `performance.now()` to
 * 100 µs here, so a single tick can only ever come back as 0 or 0,1 ms — i.e.
 * the naive measurement cannot tell «free» from «at the limit».
 *
 * ## Why the trail, and why it is FIVE points
 *
 * A dot at 10 Hz reads as a dot. Half a second of history is what turns it into
 * a gesture — «he pulled back and held it» against «he tapped it» — and half a
 * second at the screen's 10 Hz is exactly five ticks. It is drawn as five
 * circles of fixed opacity in age order rather than as a polyline, because a
 * polyline cannot fade along its length without a gradient, and five
 * `transform` writes cost less than building one.
 *
 * ## NO DATA IS NOT A DOT IN THE MIDDLE
 *
 * The single most important thing in this file. The sticks of a hovering drone
 * sit EXACTLY at the centre for 84–92 % of the reference flight, one channel to
 * the next, so a log with no stick columns drawn as a centred dot is
 * indistinguishable from a real, correct and extremely common reading — and it
 * would be read as «the pilot never touched anything», which is a statement
 * about a flight that nobody measured. The instrument says it in words instead,
 * and a single axis that is missing prints the dash beside a stick that is not
 * drawn at all.
 *
 * ## The screen reader is told at 1 Hz and not at 10
 *
 * `aria-label` on a `role="img"` is a live region in practice: rewriting it ten
 * times a second is a screen reader that never finishes a sentence. It is
 * rewritten at most once a second, which is the rate at which a person can
 * actually take a number in.
 */

/** How many past positions the trail keeps. Five ticks ≈ 0,5 s at 10 Hz. */
const TRAIL = 5;

/**
 * The trail's five slots, oldest first, each with the opacity it always has.
 *
 * A named slot and not an index: slot order IS age order and never rotates, so
 * the identity of a node is which age it draws — which is also why they are
 * written down rather than mapped over an index.
 */
const TRAIL_SLOTS: readonly { id: string; opacity: number }[] = [
  { id: 'age-4', opacity: 0.08 },
  { id: 'age-3', opacity: 0.14 },
  { id: 'age-2', opacity: 0.22 },
  { id: 'age-1', opacity: 0.32 },
  { id: 'age-0', opacity: 0.46 },
];

/** The SVG's own units: the gate runs −100…100. */
const HALF = 100;
/** The knob's radius. */
const HEAD = 14;
/**
 * How far the KNOB's CENTRE travels, which is not how far the stick travels.
 *
 * A real gimbal moves a knob inside a gate, so at full deflection the knob is
 * tangent to the edge and not half outside it. Drawing the centre at ±100 is
 * arithmetically right and reads as a bug — measured by looking at it, with the
 * elevator at +100 % and the aileron at +91 %: the dot sat over the top-right
 * corner with most of itself outside the square.
 */
const TRAVEL = HALF - HEAD;

/**
 * The drawn size of one square, and the small one is a MEASUREMENT.
 *
 * Beside the live figures the instrument competes with the map for the same
 * pixels: measured at 1440×900, the cockpit's figures bar is 56 px tall and the
 * map pane is what absorbs whatever it grows by. At 132 px with the numbers
 * underneath the bar went to 156 and the map lost 100 px, which on a pane that
 * is already about 300 px tall is a third of the flight. At 64 px with the
 * numbers BESIDE the squares the bar lands at 98 and the map loses 42.
 */
const SIZE_PX: Record<'small' | 'large', number> = { small: 64, large: 132 };

/**
 * A word per channel, taken from the SAME keys the «Mandos» chart prints.
 *
 * A reader map and not a lookup, for the reason `LayerPanel` writes down: a key
 * could name something in `ReplayMessages` that is not a string at all, and the
 * lookup would paper over it with the empty string.
 */
const CHANNEL_LABEL: Record<StickChannel, (copy: ReplayMessages) => string> = {
  rcAileron: (copy) => copy.seriesAileron,
  rcElevator: (copy) => copy.seriesElevator,
  rcThrottle: (copy) => copy.seriesThrottle,
  rcRudder: (copy) => copy.seriesRudder,
};

const MODE_LABEL: Record<StickMode, (copy: ReplayMessages) => string> = {
  mode1: (copy) => copy.sticks.modes.mode1,
  mode2: (copy) => copy.sticks.modes.mode2,
  mode3: (copy) => copy.sticks.modes.mode3,
};

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  /** The four channels, normalised once per flight. See `lib/replay/sticks.ts`. */
  sticks: StickTable;
  copy: ReplayMessages;
  locale: NumberLocale;
  absent: string;
  mode: StickMode;
  /** Remembered by the caller, which is the only writer of its view document. */
  onModeChange: (mode: StickMode) => void;
  /** `large` on the analysis screen, `small` beside the live figures. */
  size: 'small' | 'large';
}

/** The nodes one square writes into, held together so the tick can walk them. */
interface Gauge {
  svg: SVGSVGElement | null;
  head: SVGCircleElement | null;
  trail: (SVGCircleElement | null)[];
  x: HTMLSpanElement | null;
  y: HTMLSpanElement | null;
}

function emptyGauge(): Gauge {
  return { svg: null, head: null, trail: new Array(TRAIL).fill(null), x: null, y: null };
}

/**
 * A percentage with its sign, or the dash.
 *
 * Rounded BEFORE the sign is decided so that −0,4 % comes out «0 %» and not
 * «−0 %», which reads as a measurement of nothing.
 */
function percent(unit: number | null, absent: string, locale: NumberLocale): string {
  if (unit === null) return absent;
  const rounded = Math.round(unit * 100);
  const sign = rounded > 0 ? '+' : '';
  return `${sign}${formatDecimals(rounded, 0, absent, locale)} %`;
}

export default function StickGauges({
  model,
  player,
  sticks,
  copy,
  locale,
  absent,
  mode,
  onModeChange,
  size,
}: Props) {
  const left = useRef<Gauge>(emptyGauge());
  const right = useRef<Gauge>(emptyGauge());
  /** The last `TRAIL` positions of each square, oldest first, as `[x, y, …]` in
   *  SVG units. A plain array of five pairs: shifting five entries costs
   *  nothing and keeps slot order equal to age order. */
  const history = useRef<{ left: number[][]; right: number[][] }>({ left: [], right: [] });

  useEffect(() => {
    const layout = STICK_LAYOUTS[mode];
    const word = (channel: StickChannel) => CHANNEL_LABEL[channel](copy);

    /** Written by hand at 10 Hz; the sentence is rebuilt at most once a second. */
    let spokenAt = 0;

    const move = (gauge: Gauge, past: number[][], point: StickPoint) => {
      // Both axes or nothing: a square with one real axis drawn at the centre of
      // the other would put a dot where nothing was measured. The numbers below
      // still print the axis that IS there.
      const drawn = point.x !== null && point.y !== null;
      if (drawn) {
        past.push([(point.x as number) * TRAVEL, -(point.y as number) * TRAVEL]);
      } else {
        past.length = 0;
      }
      while (past.length > TRAIL) past.shift();

      const head = gauge.head;
      if (head) {
        if (drawn) {
          const [hx, hy] = past[past.length - 1];
          head.setAttribute('transform', `translate(${hx} ${hy})`);
          head.setAttribute('opacity', '1');
        } else {
          head.setAttribute('opacity', '0');
        }
      }
      // The oldest sample sits in slot 0, so the fade is fixed per slot and the
      // trail is shorter than five while the history is still filling.
      const offset = TRAIL - past.length;
      for (let slot = 0; slot < TRAIL; slot++) {
        const node = gauge.trail[slot];
        if (!node) continue;
        const at = slot - offset;
        // The last one is the head's own position and is not drawn twice.
        if (at < 0 || at >= past.length - 1) {
          node.setAttribute('opacity', '0');
          continue;
        }
        const [tx, ty] = past[at];
        node.setAttribute('transform', `translate(${tx} ${ty})`);
        node.setAttribute('opacity', String(TRAIL_SLOTS[slot].opacity));
      }
    };

    const write = (gauge: Gauge, point: StickPoint) => {
      if (gauge.x) gauge.x.textContent = percent(point.x, absent, locale);
      if (gauge.y) gauge.y.textContent = percent(point.y, absent, locale);
    };

    const speak = (
      gauge: Gauge,
      name: string,
      axes: { x: StickChannel; y: StickChannel },
      point: StickPoint,
    ) => {
      if (!gauge.svg) return;
      gauge.svg.setAttribute(
        'aria-label',
        `${name}: ${word(axes.y)} ${percent(point.y, absent, locale)}, ` +
          `${word(axes.x)} ${percent(point.x, absent, locale)}`,
      );
    };

    const paint = (tMs: number) => {
      const at = indexAt(model, tMs);
      const point = stickPoints(sticks, at, mode);
      move(left.current, history.current.left, point.left);
      move(right.current, history.current.right, point.right);
      write(left.current, point.left);
      write(right.current, point.right);

      const now = performance.now();
      if (now - spokenAt >= 1000) {
        spokenAt = now;
        speak(left.current, copy.sticks.leftLabel, layout.left, point.left);
        speak(right.current, copy.sticks.rightLabel, layout.right, point.right);
      }
    };

    // The 10 Hz of issue #243's budget, the same the map and the chart cursors
    // run at. Seeking clears the trail, or a jump would be drawn as a gesture.
    history.current.left.length = 0;
    history.current.right.length = 0;
    return player.subscribe(throttled(paint, 10));
  }, [model, player, sticks, mode, copy, locale, absent]);

  const px = SIZE_PX[size];
  const small = size === 'small';

  const chip = (on: boolean) =>
    `shrink-0 rounded-md border border-border px-1.5 py-0.5 text-[10px] ${
      on ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
    }`;

  const modePicker = (
    /* A `<fieldset>` and not a `role="group"`, like the size picker of the
       analysis toolbar: the element the platform already has, with its label as
       a `<legend>` the eye does not need. */
    <fieldset className="flex min-w-0 flex-wrap items-center gap-1 border-0 p-0">
      <legend className="sr-only">{copy.sticks.modeLabel}</legend>
      {STICK_MODES.map((name) => (
        <button
          key={name}
          type="button"
          aria-pressed={mode === name}
          onClick={() => onModeChange(name)}
          className={chip(mode === name)}
        >
          {MODE_LABEL[name](copy)}
        </button>
      ))}
    </fieldset>
  );

  if (!sticks.present) {
    return (
      <div className="flex min-w-0 flex-col gap-1">
        <span className="text-meta text-muted-foreground">{copy.sticks.heading}</span>
        {/* In words, and never a centred dot. See the header. */}
        <p className="max-w-[24ch] text-[11px] text-muted-foreground">{copy.sticks.missing}</p>
      </div>
    );
  }

  /**
   * The two numbers of one square, wherever the layout puts them.
   *
   * A function of its own and not part of the square, because the two sizes put
   * them in different places — UNDER the square where there is a column to draw
   * in, BESIDE it where the height is what costs. Whoever renders them owns the
   * refs, so exactly one of the two calls happens per gauge.
   */
  const values = (gauge: RefObject<Gauge>, axes: { x: StickChannel; y: StickChannel }) => (
    <span className="flex min-w-0 flex-col gap-px">
      {/* Vertical above horizontal, which is the order the square is read in.
          The channel word carries the label, so the two numbers can never be
          told apart only by position. */}
      <span className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[10px] text-muted-foreground">
          {CHANNEL_LABEL[axes.y](copy)}
        </span>
        <span
          ref={(node) => {
            gauge.current.y = node;
          }}
          className="shrink-0 font-mono text-[11px] text-foreground"
        >
          {absent}
        </span>
      </span>
      <span className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[10px] text-muted-foreground">
          {CHANNEL_LABEL[axes.x](copy)}
        </span>
        <span
          ref={(node) => {
            gauge.current.x = node;
          }}
          className="shrink-0 font-mono text-[11px] text-foreground"
        >
          {absent}
        </span>
      </span>
    </span>
  );

  const square = (
    gauge: RefObject<Gauge>,
    name: string,
    axes: { x: StickChannel; y: StickChannel },
  ) => (
    <figure className="flex min-w-0 flex-col gap-1">
      <svg
        ref={(node) => {
          gauge.current.svg = node;
        }}
        viewBox={`${-HALF - 2} ${-HALF - 2} ${(HALF + 2) * 2} ${(HALF + 2) * 2}`}
        width={px}
        height={px}
        role="img"
        aria-label={name}
        className="shrink-0 text-foreground"
      >
        {/* The gimbal is square-limited and the circle is the guide the eye
            reads a diagonal against, so both are drawn. */}
        <rect
          x={-HALF}
          y={-HALF}
          width={HALF * 2}
          height={HALF * 2}
          rx={14}
          fill="none"
          stroke="currentColor"
          strokeOpacity="0.3"
          strokeWidth="2"
        />
        <circle r={HALF} fill="none" stroke="currentColor" strokeOpacity="0.16" strokeWidth="1.5" />
        <line
          x1={-HALF}
          y1="0"
          x2={HALF}
          y2="0"
          stroke="currentColor"
          strokeOpacity="0.16"
          strokeWidth="1.5"
        />
        <line
          x1="0"
          y1={-HALF}
          x2="0"
          y2={HALF}
          stroke="currentColor"
          strokeOpacity="0.16"
          strokeWidth="1.5"
        />
        <circle r="4" fill="currentColor" fillOpacity="0.28" />

        {TRAIL_SLOTS.map((entry, slot) => (
          <circle
            key={entry.id}
            ref={(node) => {
              gauge.current.trail[slot] = node;
            }}
            r="8"
            fill="currentColor"
            opacity="0"
          />
        ))}
        <circle
          ref={(node) => {
            gauge.current.head = node;
          }}
          r={HEAD}
          fill="currentColor"
          opacity="0"
        />
      </svg>
      {!small && <figcaption className="w-[9.5rem]">{values(gauge, axes)}</figcaption>}
    </figure>
  );

  const layout = STICK_LAYOUTS[mode];

  if (small) {
    /* ONE ROW, and the numbers go BESIDE the squares rather than under them.
       See `SIZE_PX`: on this screen the instrument's height comes straight out
       of the map, and the bar it lives in wraps by itself on a phone, so it can
       be wide and must not be tall. The heading sits above the squares in the
       same `text-meta` the four live figures use, so it reads as one more of
       them. */
    return (
      <div className="flex min-w-0 flex-wrap items-end gap-x-4 gap-y-2">
        {/* The heading is IN the row and not above it: stacked it would add its
            own 20 px to a block whose height comes out of the map. */}
        <span className="text-meta pb-1 text-muted-foreground">{copy.sticks.heading}</span>
        {square(left, copy.sticks.leftLabel, layout.left)}
        {square(right, copy.sticks.rightLabel, layout.right)}
        <div className="w-[8.5rem] shrink-0">{values(left, layout.left)}</div>
        <div className="w-[9.5rem] shrink-0">{values(right, layout.right)}</div>
        {modePicker}
      </div>
    );
  }

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="text-meta text-muted-foreground">{copy.sticks.heading}</span>
        {modePicker}
      </div>
      <div className="flex min-w-0 items-start gap-5">
        {square(left, copy.sticks.leftLabel, layout.left)}
        {square(right, copy.sticks.rightLabel, layout.right)}
      </div>
      {/* Only where there is room for it: the sentence explains why the reader
          is being asked at all, and beside the live figures it would be two
          lines of prose taking height the map needs. */}
      <p className="max-w-[38ch] text-[11px] text-muted-foreground">{copy.sticks.modeNote}</p>
    </div>
  );
}
