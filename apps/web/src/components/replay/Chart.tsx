// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';
import { useEffect, useMemo, useRef } from 'react';
import { hex, token } from '@/lib/css-colour';
import type { SeriesDef } from '@/lib/replay/charts';
import type { ReplayModel, SharedZoom } from '@/lib/replay/model';
import { chartIndexAt } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import { throttled } from '@/lib/replay/player';
import { tooltipPlacement, tooltipRow, tooltipStamp, tooltipValue } from '@/lib/replay/tooltip';

/**
 * ONE of the synchronised charts, drawn with uPlot.
 *
 * Which ones are on screen is the reader's own choice out of the ten panels of
 * `lib/replay/charts.ts` — five by default, remembered per viewer. This component
 * knows nothing about that: it is handed a title and a list of series and it
 * draws them.
 *
 * ## Why uPlot and not the chart library the panel already has
 *
 * `/analitica` draws with recharts, which is React: every point is a component
 * and every cursor move is a render. Here there are five charts of ~865 points
 * each and the cursor moves ten times a second, so that is 43.000 elements
 * reconciled per second. uPlot is a canvas and 45 KB, it draws the five in
 * about a millisecond, and it is MIT. It is the ONE new UI dependency this
 * screen adds, and the issue names it.
 *
 * ## The chart does not re-render, ever
 *
 * React mounts it once and after that nobody touches the tree: the cursor line
 * is moved with `setCursor`, the number in the header is written into a `span`
 * by hand, and the x range is written with `setScale`. A `useState` for the
 * cursor would put the whole screen through a render per frame, which is the
 * measurement written in `lib/replay/player.ts`.
 *
 * ## The feedback loop, and the flag that stops it
 *
 * uPlot's `setCursor` hook fires for a mouse move AND for our own programmatic
 * move, so hover → clock → cursor → hover is an infinite loop that shows up as
 * a chart that will not let go of the pointer. `applying` marks the moves that
 * come from us; the same trick guards the shared zoom.
 *
 * ## A null is a GAP and never a zero
 *
 * The columns arrive with their holes intact from `model.ts`, and `spanGaps` is
 * left at its default `false`: a battery current that dives to zero is a fault,
 * so joining across a hole would draw an incident that did not happen.
 *
 * ## THE REFERENCE LINE, and the two things it needed (issue #244)
 *
 * A chart can be handed a horizontal reference — the height limit our catalogue
 * says applied at that point — plus the stretches of the record that went above
 * it. It is drawn in the `draw` hook, over the series and inside the plot's own
 * clip, so nothing about the data path changes and no series is invented.
 *
 * Two things about it are not obvious and both were needed to make it visible:
 *
 * 1. **The y scale is WIDENED to contain it.** uPlot fits the axis to the data,
 *    so a 120 m limit over a flight that never passed 22 m lands outside the plot
 *    area and is clipped away — a reference line that is not there, with no error
 *    anywhere. When a reference is given, the range function opens the axis until
 *    the limit is inside it.
 * 2. **The stretches are bands and not a second series.** A series would need a
 *    column of nulls with holes in exactly the right places, would show up in the
 *    readout, and would be a measurement this screen made up. A band is paint.
 *
 * The reference says NOTHING about the flight: the sentence beside it names the
 * catalogue and the measurement, and the panel that composes it is the one that
 * owns that wording (#223).
 *
 * ## THE BOX AT THE POINTER, and the cursor it does NOT follow (issue #256)
 *
 * The owner asked to read the value «en el punto, como tooltip» and not only in
 * the line at the top right. That line stays: it is the ACCESSIBLE reading and
 * the one the replay's clock writes while a flight plays back. The box is the
 * pointer's, and the difference is the whole design:
 *
 * - the cursor moved by a mouse or a finger ON THIS CHART opens the box;
 * - the cursor that arrives from the clock or from another chart — the same
 *   `setCursor` call, marked by `applying` — does NOT. A box that popped open on
 *   five charts at once while the flight played would cover the five curves
 *   somebody is trying to watch, and the reading it shows is already in the
 *   header of each panel and in the analysis view's table.
 *
 * It is built with `document.createElement` and moved by writing `style.left`,
 * like everything else on this screen that moves per frame, and it is
 * `aria-hidden` with `pointer-events: none`: a duplicate of a reading that is
 * already in the accessibility tree, which must not steal the pointer it is
 * following. What it decides before painting — the side it jumps to, the text of
 * a row, the stamp — is `lib/replay/tooltip.ts`, where it can be tested.
 */

/**
 * A horizontal reference over one chart, and where the series crossed it (#244).
 *
 * The x values are SECONDS from take-off, which is the axis this chart draws in —
 * the caller converts, because the caller is the one holding the milliseconds.
 */
export interface ChartReference {
  /** In the unit of the left-hand axis. */
  value: number;
  /** `[from, to]` in seconds, one per stretch above the value. */
  spans: readonly [number, number][];
}

/**
 * ONE EVENT, painted across a chart as a vertical mark (issue #254).
 *
 * Paint and nothing else: the mark is drawn inside the canvas, `aria-hidden` by
 * construction because a canvas has no children, and it is NOT what somebody
 * clicks. The clickable, focusable, screen-readable copy of this same list is
 * `EventRuler`, which sits above the stack on the same x axis — one element per
 * event, in the accessibility tree, reachable with the keyboard. Making the
 * canvas itself clickable would have meant hit-testing pixels and inventing a
 * focus ring, for a control the platform already has.
 *
 * `tSec` and not milliseconds: this chart's x axis is seconds from take-off, and
 * the conversion belongs to whoever is holding the model.
 */
export interface ChartEventMark {
  tSec: number;
  severity: string;
}

/* `SeriesDef` and the ten panels that use it live in `lib/replay/charts.ts`: the
   picker, the preference and this component all read the same list, and a shape
   declared inside the component that draws it cannot be walked by the two that
   only choose. It is re-exported so a reader who reaches for it here still finds
   it. */
export type { SeriesDef } from '@/lib/replay/charts';

interface Props {
  title: string;
  model: ReplayModel;
  player: ReplayPlayer;
  zoom: SharedZoom;
  series: SeriesDef[];
  /** What to print when the log carried none of this chart's columns. */
  missingLabel: string;
  /** In what convention this reader writes numbers. The readout is a figure
   *  somebody reads, so it obeys the same rule as every other one in the studio
   *  (issue #178): the separator is the person's, never the runtime's. */
  locale: NumberLocale;
  /** What to print where a series has a hole. Never a zero. */
  absent: string;
  height?: number;
  /** A limit to draw across the plot, with the stretches that went above it.
   *  `null` — the normal case — draws nothing and leaves the axis alone. */
  reference?: ChartReference | null;
  /** One sentence under the plot. It is composed by whoever owns the wording and
   *  arrives finished: this component never writes a sentence about a flight. */
  note?: string | null;
  /** The events of the flight, painted as vertical marks. Empty — the cockpit's
   *  case — draws nothing and costs nothing. See `ChartEventMark`. */
  events?: readonly ChartEventMark[];
  /**
   * RESERVE BOTH AXES, so a stack of graphs shares one x geometry (#254).
   *
   * Off in the cockpit, where the charts are read one at a time and every pixel
   * of width is worth having. On in the analysis view, where the whole point is
   * reading six of them against each other: without it a panel with a right-hand
   * axis (battery, cells) has a plot area 38 px narrower than one without, so
   * the same second sits at a different x in each and the eye cannot follow a
   * vertical line down the stack. The reserved space is padding and not a second
   * empty axis — an axis with no series draws ticks for a scale nobody uses.
   */
  alignAxes?: boolean;
}

/** The colours of the frame, resolved once per chart against the live tokens. */
function frameColours() {
  const background = token('--card');
  return {
    grid: hex(token('--border'), background),
    axis: hex(token('--muted-foreground'), background),
    cursor: hex(token('--foreground'), background),
    /* The same tone the map paints a UAS zone in (`FlightMap`), because a limit
       usually IS that zone's ceiling and one fact painted two ways across a
       screen is two facts as far as the reader is concerned. */
    reference: hex(token('--destructive'), background),
    /* The three severities, in the same three tones the timeline and the
       scrubber already paint them in. A mark that meant `serious` in one place
       and something else two centimetres away would be a fourth vocabulary on
       one screen. */
    serious: hex(token('--destructive'), background),
    warning: hex(token('--warn'), background),
    info: hex(token('--muted-foreground'), background),
  };
}

/** How opaque an event mark is. Low on purpose: the mark says «look here», and a
 *  line as strong as the series would be a second measurement. */
const MARK_ALPHA = '99';

/** How much room a y axis takes, and how much air is left at the right edge.
 *  They are the numbers the options below are written with. */
const AXIS_WIDTH = 38;
const AIR = 8;

/**
 * THE PLOT AREA'S INSETS when `alignAxes` is on, in CSS pixels.
 *
 * Exported because something ELSE has to line up with it: `EventRuler` draws the
 * same events as this canvas does, above the stack, in the DOM. A ruler that
 * placed 6:38 four pixels away from the notch the graph under it draws would be
 * a screen that quietly disagrees with itself about when something happened.
 */
export const PLOT_INSET = { left: AXIS_WIDTH, right: AXIS_WIDTH + AIR } as const;

export default function Chart({
  title,
  model,
  player,
  zoom,
  series,
  missingLabel,
  locale,
  absent,
  height = 130,
  reference = null,
  note = null,
  events = [],
  alignAxes = false,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLSpanElement>(null);
  /* Where the tooltip and its dots live: a layer over the canvas, so nothing
     that moves with the pointer is inside the box uPlot owns. */
  const layer = useRef<HTMLDivElement>(null);
  // Memoised because it is an effect dependency: a fresh array on every render
  // would tear the plot down and build it again, which loses the zoom.
  const present = useMemo(
    () => series.filter((s) => model.chart.series[s.key] !== undefined),
    [series, model],
  );

  useEffect(() => {
    const host = box.current;
    const overlay = layer.current;
    if (!host || !overlay || present.length === 0) return;

    const background = token('--card');
    const colours = frameColours();
    const xs = model.chart.tSec;
    const data: (number | null)[][] = [
      xs,
      ...present.map((s) => {
        const column = model.chart.series[s.key] ?? [];
        const factor = s.factor;
        return factor === undefined ? column : column.map((v) => (v === null ? null : v * factor));
      }),
    ];

    /* The axis and the tooltip write a moment with the SAME function
       (`tooltipStamp`), and that is the reason it moved out of this file: two
       spellings of 6:39 four pixels apart is a screen disagreeing with itself. */

    /** How a value becomes text here: the reader's decimals, the reader's
     *  absent glyph, the reader's separator. Bound once and handed to the
     *  tooltip, which knows nothing about locales. */
    const format = (value: number | null | undefined, decimals: number) =>
      formatDecimals(value, decimals, absent, locale);

    let applying = false;
    let plot: uPlot | null = null;

    // Declared BEFORE the plot on purpose: `new uPlot()` fires `setScale` while
    // it builds, so a `const apply` written after the constructor is still in
    // its temporal dead zone when the hook reaches for it — a ReferenceError
    // during construction, i.e. no chart and no clue why.
    const apply = (range: [number, number] | null) => {
      const u = plot;
      if (!u) return;
      applying = true;
      u.setScale(
        'x',
        range ? { min: range[0], max: range[1] } : { min: xs[0], max: xs[xs.length - 1] },
      );
      applying = false;
    };

    // --- THE BOX AT THE POINTER (#256) --------------------------------------
    // Built once, by hand, and moved by writing two styles. See the header for
    // why it is not React and why the clock's cursor never opens it.
    const tip = document.createElement('div');
    tip.setAttribute('aria-hidden', 'true');
    tip.hidden = true;
    /* `max-width` of the plot itself: in the cockpit this box lives in a 360 px
       column, and a row of four series with long labels would otherwise stick
       out over the panel's border. */
    tip.className =
      'pointer-events-none absolute z-10 max-w-full min-w-[6.5rem] rounded-md bg-popover px-2 py-1.5 font-mono text-[10px] leading-tight text-popover-foreground shadow-md ring-1 ring-foreground/10';
    overlay.appendChild(tip);

    const stampCell = document.createElement('div');
    stampCell.className = 'mb-1 text-muted-foreground';
    tip.appendChild(stampCell);

    /* One line per series — label on the left with its colour, figure on the
       right — plus the dot that marks the point on the curve. The labels never
       change, so only the figures are written per move. */
    const valueCells: HTMLSpanElement[] = [];
    const dots: HTMLDivElement[] = [];
    for (const s of present) {
      const tone = hex(token(s.color), background);

      const row = document.createElement('div');
      row.className = 'flex items-center gap-3 whitespace-nowrap';
      const name = document.createElement('span');
      name.className = 'flex items-center gap-1.5 text-muted-foreground';
      const swatch = document.createElement('span');
      swatch.className = 'size-1.5 shrink-0 rounded-full';
      swatch.style.background = tone;
      const label = document.createElement('span');
      label.textContent = s.label;
      name.append(swatch, label);
      const value = document.createElement('span');
      value.className = 'ml-auto tabular-nums';
      row.append(name, value);
      tip.appendChild(row);
      valueCells.push(value);

      const dot = document.createElement('div');
      dot.className =
        'pointer-events-none absolute size-[7px] -translate-x-1/2 -translate-y-1/2 rounded-full border border-card';
      dot.style.background = tone;
      dot.hidden = true;
      overlay.appendChild(dot);
      dots.push(dot);
    }

    /* Whether the pointer is on THIS chart. It is the flag that separates the
       two sources of cursor: `applying` catches our own programmatic moves, this
       one catches a `setCursor` arriving with no pointer over the plot at all. */
    let pointerInside = false;
    const pointer = { top: 0 };

    const hideTip = () => {
      tip.hidden = true;
      for (const dot of dots) dot.hidden = true;
    };

    const showTip = (idx: number) => {
      const u = plot;
      // Also the guard for the throttle's trailing call: it can land after the
      // pointer left, or after the effect tore the plot down.
      if (!u || !pointerInside) return;
      const ratio = devicePixelRatio || 1;
      // `bbox` is in canvas pixels, which on a retina screen are twice the CSS
      // ones this layer is positioned in.
      const area = {
        left: u.bbox.left / ratio,
        top: u.bbox.top / ratio,
        width: u.bbox.width / ratio,
        height: u.bbox.height / ratio,
      };
      const x = u.valToPos(xs[idx], 'x');

      stampCell.textContent = tooltipStamp(xs[idx]);
      present.forEach((s, i) => {
        const raw = model.chart.series[s.key]?.[idx];
        valueCells[i].textContent = tooltipRow(s, raw, format).value;
        const dot = dots[i];
        const value = tooltipValue(s, raw);
        if (value === null) {
          // A hole is a hole: the row prints the absent glyph and there is no
          // point on the curve to mark, because there is no curve there.
          dot.hidden = true;
          return;
        }
        const y = u.valToPos(value, s.scale ?? 'y');
        // Outside the current zoom's y range there is nothing drawn to sit on.
        if (y < 0 || y > area.height) {
          dot.hidden = true;
          return;
        }
        dot.style.left = `${area.left + x}px`;
        dot.style.top = `${area.top + y}px`;
        dot.hidden = false;
      });

      // Shown BEFORE it is measured: a hidden element has no size, and a box
      // measured as zero wide never flips away from the right-hand edge.
      tip.hidden = false;
      const at = tooltipPlacement(
        { left: area.left + x, top: area.top + pointer.top },
        { width: tip.offsetWidth, height: tip.offsetHeight },
        area,
      );
      tip.style.left = `${at.left}px`;
      tip.style.top = `${at.top}px`;
    };

    /* The same throttle the clock uses, at 30 Hz rather than 10: the clock's
       readout is a figure being watched, this one is a box a hand is dragging,
       and 100 ms of lag under a moving pointer is felt as the box lagging
       behind. It costs one layout read per call and nothing else — the rows are
       already built. */
    const showThrottled = throttled(showTip, 30);

    const hasSecondAxis = present.some((s) => s.scale === 'y2');
    const options: uPlot.Options = {
      width: host.clientWidth || 320,
      height,
      // The right-hand air is what makes a STACK line up: with a second axis the
      // axis itself provides the width, without one the padding does. See
      // `alignAxes` and `PLOT_INSET`.
      padding: [8, alignAxes && !hasSecondAxis ? PLOT_INSET.right : AIR, 0, 0],
      legend: { show: false },
      cursor: {
        // Every chart is driven by the clock, so uPlot's own `sync` is not
        // used: two mechanisms moving the same cursor is how they disagree.
        x: true,
        y: false,
        drag: { x: true, y: false, uni: 10 },
        points: { show: false },
      },
      scales: {
        x: { time: false },
        // WIDENED to contain the reference, or uPlot fits the axis to the data
        // and clips the line away. See the header. `min`/`max` arrive `null` for
        // a column of nothing but holes, which is why they are coalesced.
        ...(reference
          ? {
              y: {
                range: (_u: uPlot, min: number, max: number): [number, number] => {
                  const low = Math.min(
                    Number.isFinite(min) ? min : reference.value,
                    reference.value,
                  );
                  const high = Math.max(
                    Number.isFinite(max) ? max : reference.value,
                    reference.value,
                  );
                  const pad = (high - low) * 0.08 || 1;
                  return [low - pad, high + pad];
                },
              },
            }
          : {}),
      },
      axes: [
        {
          stroke: colours.axis,
          grid: { stroke: colours.grid, width: 1 },
          ticks: { stroke: colours.grid, width: 1 },
          font: '10px var(--font-mono, monospace)',
          size: 28,
          values: (_u, splits) => splits.map(tooltipStamp),
        },
        {
          stroke: colours.axis,
          grid: { stroke: colours.grid, width: 1 },
          ticks: { show: false },
          font: '10px var(--font-mono, monospace)',
          size: AXIS_WIDTH,
        },
        ...(hasSecondAxis
          ? [
              {
                scale: 'y2',
                side: 1 as const,
                stroke: colours.axis,
                grid: { show: false },
                ticks: { show: false },
                font: '10px var(--font-mono, monospace)',
                size: AXIS_WIDTH,
              },
            ]
          : []),
      ],
      series: [
        {},
        ...present.map((s) => ({
          label: s.label,
          scale: s.scale ?? 'y',
          stroke: hex(token(s.color), background),
          width: 1.5,
          points: { show: false },
        })),
      ],
      hooks: {
        /* Over the series and inside the plot's clip: a band that spilled over the
           axes would read as part of the frame. `valToPos(…, true)` is asked for
           CANVAS pixels — the same figures `ctx` works in, which on a retina
           screen are twice the CSS ones. */
        draw: [
          /* THE EVENT MARKS (#254), painted before the reference so that a limit
             stays the loudest thing on the plot. Same clip and same canvas-pixel
             convention as the band below: `valToPos(…, true)` asks for the
             figures `ctx` works in, which on a retina screen are twice the CSS
             ones. A mark outside the current zoom is skipped rather than clipped
             — clipping is free, but the loop is not, and a flight with three
             hundred events is drawn on every scroll. */
          (u: uPlot) => {
            if (events.length === 0) return;
            const { ctx } = u;
            const { left, top, width: boxWidth, height: boxHeight } = u.bbox;
            const min = u.scales.x.min ?? Number.NEGATIVE_INFINITY;
            const max = u.scales.x.max ?? Number.POSITIVE_INFINITY;
            ctx.save();
            ctx.beginPath();
            ctx.rect(left, top, boxWidth, boxHeight);
            ctx.clip();
            ctx.lineWidth = 1;
            for (const mark of events) {
              if (mark.tSec < min || mark.tSec > max) continue;
              const tone =
                mark.severity === 'serious'
                  ? colours.serious
                  : mark.severity === 'warning'
                    ? colours.warning
                    : colours.info;
              ctx.strokeStyle = `${tone}${MARK_ALPHA}`;
              const x = Math.round(u.valToPos(mark.tSec, 'x', true)) + 0.5;
              ctx.beginPath();
              ctx.moveTo(x, top);
              ctx.lineTo(x, top + boxHeight);
              ctx.stroke();
            }
            ctx.restore();
          },
          (u: uPlot) => {
            if (!reference) return;
            const { ctx } = u;
            const { left, top, width: boxWidth, height: boxHeight } = u.bbox;
            ctx.save();
            ctx.beginPath();
            ctx.rect(left, top, boxWidth, boxHeight);
            ctx.clip();

            ctx.fillStyle = `${colours.reference}22`;
            for (const [from, to] of reference.spans) {
              const x0 = u.valToPos(from, 'x', true);
              const x1 = u.valToPos(to, 'x', true);
              // At least one pixel: a stretch of a single sample is a real
              // stretch, and a zero-width rectangle paints nothing.
              ctx.fillRect(x0, top, Math.max(1, x1 - x0), boxHeight);
            }

            ctx.strokeStyle = colours.reference;
            ctx.lineWidth = 1.5;
            ctx.setLineDash([6, 4]);
            const y = u.valToPos(reference.value, 'y', true);
            ctx.beginPath();
            ctx.moveTo(left, y);
            ctx.lineTo(left + boxWidth, y);
            ctx.stroke();
            ctx.restore();
          },
        ],
        setCursor: [
          (u) => {
            if (applying) return;
            // uPlot fires this hook once on mount with no pointer over the plot
            // (traced in wave 62c: every screen opened at 00:01 instead of
            // 00:00). Only a pointer on THIS plot may move the shared clock.
            if (!pointerInside) return;
            const idx = u.cursor.idx;
            if (idx == null) return;
            // Hovering a chart moves the WHOLE screen, which is the point of the
            // shared cursor: the index is decimated, so it is taken back to the
            // real sample before it becomes a moment.
            player.seek(model.tMs[model.chart.source[idx]]);
            // Reaching here means the move came from a pointer on this plot —
            // `applying` already turned away the clock's and every other
            // chart's. `cursor.top` is the mouse's y even with `cursor.y` off:
            // it is what the box is centred on.
            pointer.top = u.cursor.top ?? 0;
            showThrottled(idx);
          },
        ],
        setScale: [
          (u, key) => {
            if (key !== 'x' || applying) return;
            const { min, max } = u.scales.x;
            if (min == null || max == null) return;
            const whole = min <= xs[0] && max >= xs[xs.length - 1];
            zoom.set(whole ? null : [min, max], apply);
          },
        ],
      },
    };

    plot = new uPlot(options, data as uPlot.AlignedData, host);

    // The pointer entering and leaving THIS plot, which is what opens and closes
    // the box. uPlot's `over` and not the host: the host includes the axes, and
    // a box that stayed open over the tick labels would be pointing at nothing.
    const over = plot.over;
    const onEnter = () => {
      pointerInside = true;
    };
    const onLeave = () => {
      pointerInside = false;
      hideTip();
    };
    over.addEventListener('mouseenter', onEnter);
    over.addEventListener('mouseleave', onLeave);

    /**
     * READING WITH A FINGER, and where it stops.
     *
     * A touch produces no `mousemove`, so the box would simply not exist on a
     * phone — the failure mode this screen keeps having. The finger is read
     * straight off the event instead, and it moves the shared cursor for the
     * same reason the mouse does: the line and the box have to point at the same
     * second.
     *
     * It stops the moment the gesture becomes a ZOOM (below): during a drag to
     * select a stretch, the box would sit on top of the selection being drawn.
     */
    const readTouch = (touch: Touch) => {
      const u = plot;
      if (!u) return;
      const rect = u.over.getBoundingClientRect();
      const left = touch.clientX - rect.left;
      pointer.top = touch.clientY - rect.top;
      const idx = u.posToIdx(left);
      player.seek(model.tMs[model.chart.source[idx]]);
      showThrottled(idx);
    };

    /**
     * ZOOMING WITH A FINGER (#254).
     *
     * uPlot's own drag-to-zoom is bound to `mousedown`/`mousemove`, and a touch
     * DRAG never produces those: a browser synthesises a click after a tap and
     * nothing at all after a swipe. So on a phone the zoom simply did not exist,
     * silently, which is the failure this screen keeps having.
     *
     * The rules are what stop it fighting the page:
     *
     * - one finger only — two is a pinch, and the browser's own;
     * - the gesture has to be HORIZONTAL by a clear margin before it is claimed.
     *   Until then the touch is left alone, so a vertical swipe over a graph
     *   scrolls the stack instead of selecting a stretch nobody wanted;
     * - `passive: false` on the move listener, because `preventDefault` on a
     *   passive listener does nothing at all and does not say so.
     *
     * The selection is drawn with uPlot's OWN `setSelect`, not with a div of our
     * own: it is already positioned against the plot area, already themed, and
     * already what the mouse drag paints — two selections that looked different
     * on one screen would be two mechanisms to recognise.
     */
    const CLAIM_PX = 12;
    let touchFrom: number | null = null;
    let claimed = false;

    const localX = (touch: Touch) => touch.clientX - host.getBoundingClientRect().left;

    const onTouchStart = (event: TouchEvent) => {
      if (event.touches.length !== 1) {
        touchFrom = null;
        claimed = false;
        pointerInside = false;
        hideTip();
        return;
      }
      touchFrom = localX(event.touches[0]);
      claimed = false;
      pointerInside = true;
      readTouch(event.touches[0]);
    };

    const onTouchMove = (event: TouchEvent) => {
      const u = plot;
      if (!u || touchFrom === null || event.touches.length !== 1) return;
      const touch = event.touches[0];
      const x = localX(touch);
      const dx = x - touchFrom;
      if (!claimed) {
        // Not a zoom yet: the finger is reading values, so the box follows it.
        if (Math.abs(dx) < CLAIM_PX) {
          readTouch(touch);
          return;
        }
        claimed = true;
        pointerInside = false;
        hideTip();
      }
      event.preventDefault();
      const left = Math.min(touchFrom, x);
      u.setSelect(
        { left, width: Math.abs(dx), top: 0, height: u.bbox.height / devicePixelRatio },
        false,
      );
    };

    const onTouchEnd = () => {
      const u = plot;
      pointerInside = false;
      hideTip();
      if (!u || touchFrom === null) {
        touchFrom = null;
        return;
      }
      const selection = u.select;
      touchFrom = null;
      if (!claimed || selection.width < CLAIM_PX) {
        claimed = false;
        return;
      }
      claimed = false;
      const from = u.posToVal(selection.left, 'x');
      const to = u.posToVal(selection.left + selection.width, 'x');
      u.setSelect({ left: 0, width: 0, top: 0, height: 0 }, false);
      if (Number.isFinite(from) && Number.isFinite(to) && to > from) {
        zoom.set([from, to]);
        apply([from, to]);
      }
    };

    host.addEventListener('touchstart', onTouchStart, { passive: true });
    host.addEventListener('touchmove', onTouchMove, { passive: false });
    host.addEventListener('touchend', onTouchEnd);
    host.addEventListener('touchcancel', onTouchEnd);

    // --- What the clock writes into this chart ------------------------------
    const paint = (tMs: number) => {
      const u = plot;
      if (!u) return;
      const idx = chartIndexAt(model, tMs);
      applying = true;
      u.setCursor({ left: u.valToPos(xs[idx], 'x'), top: -10 }, false);
      applying = false;
      if (readout.current) {
        readout.current.textContent = present
          .map((s) => {
            const raw = model.chart.series[s.key]?.[idx];
            const v = typeof raw === 'number' && s.factor !== undefined ? raw * s.factor : raw;
            const shown = formatDecimals(v, s.decimals ?? 0, absent, locale);
            return `${s.label} ${shown}${typeof v === 'number' ? (s.unit ?? '') : ''}`;
          })
          .join(' · ');
      }
    };
    const onTick = throttled(paint, 10);
    const unsubscribe = player.subscribe(onTick);

    // --- What another chart's zoom writes into this one ---------------------
    const unzoom = zoom.subscribe(apply);
    if (zoom.value) apply(zoom.value);

    // uPlot needs a pixel width, and this box is inside a panel that becomes a
    // tab on a phone: an observer is the only thing that sees both the window
    // resizing and the tab being shown.
    const observer = new ResizeObserver(() => {
      const width = host.clientWidth;
      if (width > 0 && plot) plot.setSize({ width, height });
    });
    observer.observe(host);

    return () => {
      observer.disconnect();
      over.removeEventListener('mouseenter', onEnter);
      over.removeEventListener('mouseleave', onLeave);
      // The layer is React's and survives this effect, so what was put into it
      // by hand has to be taken out by hand: a rebuild (a new reference, a new
      // height) would otherwise leave a dead box and its dots on top of the new
      // plot, pointing at a cursor that no longer exists.
      pointerInside = false;
      tip.remove();
      for (const dot of dots) dot.remove();
      host.removeEventListener('touchstart', onTouchStart);
      host.removeEventListener('touchmove', onTouchMove);
      host.removeEventListener('touchend', onTouchEnd);
      host.removeEventListener('touchcancel', onTouchEnd);
      unzoom();
      unsubscribe();
      plot?.destroy();
      plot = null;
    };
    // The model, the player and the zoom are created once per flight and never
    // replaced, so this effect runs once. Listing them keeps that a fact rather
    // than a habit. `reference` DOES change — it arrives with the crossing, and a
    // recompute can move it — and the plot is rebuilt for it on purpose: the y
    // range is decided at construction, so a `redraw` alone would draw the line
    // outside a scale that no longer contains it.
  }, [model, player, zoom, present, height, locale, absent, reference, events, alignAxes]);

  return (
    <figure className="flex min-w-0 flex-col rounded-lg border border-border bg-card">
      {/* Wraps instead of cutting: the readout IS the number at the cursor, and a
          «…» on a phone hid the second half of it (the ADR-058 sweep, 2026-10-01). */}
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-2 px-3 pt-2">
        <span className="text-meta text-muted-foreground">{title}</span>
        <span ref={readout} className="min-w-0 font-mono text-[11px] text-foreground" />
      </figcaption>
      {present.length === 0 ? (
        <p className="px-3 py-6 text-center text-xs text-muted-foreground">{missingLabel}</p>
      ) : (
        /* `touchAction: 'pan-y'` and not the default `auto`, and it is what makes
           the touch zoom REACH this component at all: with `auto` the compositor
           owns the gesture and decides on the first move whether it is a scroll,
           so a horizontal drag arrives late, non-cancelable, or as a
           `touchcancel`. `pan-y` reserves the vertical pan for the page — the
           stack still scrolls under the finger — and hands the horizontal one to
           the listeners above. */
        <div className="relative w-full">
          <div ref={box} className="w-full" style={{ height, touchAction: 'pan-y' }} />
          {/* The pointer's box and its dots are written into here (#256). It is
              `aria-hidden` because everything in it is a second copy of the
              readout in the caption, which IS in the accessibility tree, and
              `pointer-events-none` so the box never steals the pointer it is
              following — a tooltip under the cursor that swallows the mouse
              makes the cursor flicker as it opens and closes itself. */}
          <div
            ref={layer}
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 overflow-hidden"
          />
        </div>
      )}
      {note && <p className="px-3 pt-1 pb-2 text-[11px] text-muted-foreground">{note}</p>}
    </figure>
  );
}
