// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PLOT_INSET } from '@/components/replay/Chart';
import type { FlightAnalysisMessages, ReplayMessages } from '@/lib/i18n/messages';
import { label } from '@/lib/replay/dji';
import { clock, type ReplayModel, type SharedZoom } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import type { ReplayEvent } from '@/lib/replay/types';

/**
 * THE EVENTS, ON THE SAME AXIS AS THE GRAPHS — and the half of them a keyboard
 * can reach (issue #254).
 *
 * `Chart` paints a vertical mark per event inside its canvas. That is what makes
 * a drop visible at the moment something was written down, and it is completely
 * invisible to a screen reader and unreachable by anything but a mouse: a canvas
 * has no children. This strip is the same list in the DOM — one real `<button>`
 * per event, at the same x, above the stack — so what the eye sees painted, the
 * keyboard and the assistive technology can also get to.
 *
 * ## It lines up with the plot area, and that is `PLOT_INSET`'s whole job
 *
 * The graphs reserve a fixed left axis and a fixed right air, so their plot areas
 * all begin and end at the same x. This strip inherits those two numbers from
 * `Chart` rather than repeating them: a ruler that placed 6:38 four pixels away
 * from the notch under it would be a screen disagreeing with itself about when
 * something happened, which is worse than not drawing the ruler.
 *
 * ## It follows the zoom
 *
 * Acotar a un tramo moves the graphs and has to move this too, or the marks stop
 * meaning anything. It subscribes to the same `SharedZoom` the charts write to —
 * as React state and not by hand, deliberately: the zoom changes when somebody
 * finishes a drag, a handful of times a minute, and this is chrome. The CURSOR is
 * the thing that moves ten times a second, and that is written into a `span` by
 * hand like everywhere else on this screen.
 *
 * ## The keyboard: one tab stop, arrows inside
 *
 * A flight with three hundred events would otherwise be three hundred tab stops
 * between the toolbar and the graphs. It is a `toolbar` with a roving
 * `tabIndex`: Tab enters and leaves, ← → walk the marks, Home and End go to the
 * ends. Those four keys are STOPPED here so the scrubber's own document-level
 * handler does not also nudge the cursor a sample — two handlers on one press is
 * how a cursor jumps twice.
 *
 * ## What it never says
 *
 * A severity decides a colour and nothing else (#223). `serious` is DJI's word
 * about its own warning, not a verdict about the flight, and the detail line
 * prints the app's own message exactly as it arrived — translating somebody
 * else's warning is rewriting the evidence.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  zoom: SharedZoom;
  copy: ReplayMessages;
  analysis: FlightAnalysisMessages;
  /**
   * The events to draw, when not all of the model's. The analysis passes the
   * record's events WITHOUT the photo and video marks (2026-10-01): those have a
   * ruler of their own just above (`MediaRuler`), and drawn twice they were 164
   * grey notches burying the mode changes this strip exists for.
   */
  events?: ReplayEvent[];
}

/** The three severities, in the tones the timeline and the scrubber already use. */
const TONE: Record<string, string> = {
  serious: 'bg-destructive',
  warning: 'bg-warn',
  info: 'bg-muted-foreground',
};

const TEXT_TONE: Record<string, string> = {
  serious: 'text-destructive',
  warning: 'text-warn',
  info: 'text-muted-foreground',
};

export default function EventRuler({
  model,
  player,
  zoom,
  copy,
  analysis,
  events = model.events,
}: Props) {
  const [range, setRange] = useState<[number, number] | null>(zoom.value);
  const [current, setCurrent] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const marks = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    setRange(zoom.value);
    return zoom.subscribe(setRange);
  }, [zoom]);

  /**
   * The stretch the graphs are showing, in MILLISECONDS.
   *
   * The zoom speaks in seconds because that is uPlot's x axis; the events speak
   * in milliseconds because that is what the record wrote. The conversion is
   * here, once, rather than at four call sites.
   */
  const [fromMs, toMs] = useMemo<[number, number]>(
    () => (range ? [range[0] * 1000, range[1] * 1000] : [0, model.durationMs]),
    [range, model.durationMs],
  );

  /** The events inside the stretch, with their position on it worked out once. */
  const visible = useMemo(() => {
    const span = Math.max(1, toMs - fromMs);
    return events
      .map((event, at) => ({ event, at }))
      .filter(({ event }) => event.t_ms >= fromMs && event.t_ms <= toMs)
      .map(({ event, at }) => ({
        event,
        at,
        key: `${event.t_ms}-${event.kind}-${event.code ?? ''}-${at}`,
        left: `${((event.t_ms - fromMs) / span) * 100}%`,
      }));
  }, [events, fromMs, toMs]);

  // A stretch with fewer events than the last one leaves the roving index past
  // the end, and a toolbar whose only tab stop does not exist is a toolbar the
  // keyboard cannot enter at all.
  useEffect(() => {
    setCurrent((was) => (was < visible.length ? was : 0));
  }, [visible.length]);

  const word = useCallback(
    (event: ReplayEvent): string => {
      if (event.kind === 'flight_mode') return label(copy.modes, event.code);
      if (event.kind === 'flight_action') return label(copy.actions, event.code);
      if (event.kind === 'rth') return label(copy.goHome, event.code);
      return event.code ?? '';
    },
    [copy],
  );

  const go = (index: number) => {
    const target = visible[index];
    if (!target) return;
    setCurrent(index);
    setOpen(index);
    player.seek(target.event.t_ms);
    marks.current[index]?.focus();
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    // See the header: the scrubber listens for these on the document.
    event.preventDefault();
    event.stopPropagation();
    if (visible.length === 0) return;
    if (event.key === 'ArrowLeft') go(Math.max(0, current - 1));
    else if (event.key === 'ArrowRight') go(Math.min(visible.length - 1, current + 1));
    else if (event.key === 'Home') go(0);
    else go(visible.length - 1);
  };

  const chosen = open !== null ? visible[open] : undefined;

  return (
    <section className="shrink-0 border-b border-border bg-card px-3 py-2 md:px-4">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-meta text-muted-foreground">{analysis.rulerHeading}</h2>
        <p className="text-[11px] text-muted-foreground">{analysis.rulerHint}</p>
      </div>

      {/* The strip itself, inset to the graphs' plot area. `relative` and marks
          positioned by percentage: the same arithmetic uPlot does, on the same
          two numbers. */}
      <div
        className="relative mt-1 h-7"
        style={{ marginLeft: PLOT_INSET.left, marginRight: PLOT_INSET.right }}
      >
        <div aria-hidden="true" className="absolute inset-x-0 top-3 h-px bg-border" />
        {visible.length === 0 ? (
          <p className="absolute inset-0 flex items-center text-[11px] text-muted-foreground">
            {events.length === 0 ? copy.eventsEmpty : analysis.rulerEmptyRange}
          </p>
        ) : (
          /* A `role="toolbar"` on a `div` and not a semantic element: this is a
             row of buttons with ONE tab stop and arrow keys inside, and the
             platform has no element for that. */
          <div
            role="toolbar"
            aria-label={analysis.rulerHeading}
            aria-orientation="horizontal"
            onKeyDown={onKeyDown}
            className="absolute inset-0"
          >
            {visible.map((mark, index) => (
              <button
                key={mark.key}
                type="button"
                ref={(node) => {
                  marks.current[index] = node;
                }}
                tabIndex={index === current ? 0 : -1}
                aria-pressed={open === index}
                /* The whole sentence, because a screen reader gets no colour and
                   no position: when it happened, what kind it was, what the
                   record called it and how serious the record itself said it
                   was. */
                aria-label={`${clock(mark.event.t_ms)} · ${
                  copy.kinds[mark.event.kind] ?? mark.event.kind
                }${word(mark.event) ? ` · ${word(mark.event)}` : ''} · ${
                  copy.severities[mark.event.severity] ?? mark.event.severity
                }`}
                onClick={() => go(index)}
                className="absolute top-0 flex h-7 w-4 -translate-x-1/2 items-start justify-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-foreground"
                style={{ left: mark.left }}
              >
                <span
                  aria-hidden="true"
                  className={`h-6 w-0.5 rounded-full ${
                    TONE[mark.event.severity] ?? 'bg-muted-foreground'
                  } ${open === index ? '' : 'opacity-70'}`}
                />
              </button>
            ))}
          </div>
        )}
      </div>

      {chosen && (
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2 text-[11px]">
          <span className="font-mono text-muted-foreground">{clock(chosen.event.t_ms)}</span>
          <span className={TEXT_TONE[chosen.event.severity] ?? 'text-muted-foreground'}>
            {copy.kinds[chosen.event.kind] ?? chosen.event.kind}
          </span>
          {word(chosen.event) && <span className="text-foreground">{word(chosen.event)}</span>}
          {/* The app's own text, in whatever language the pilot's phone was in. */}
          {chosen.event.message && (
            <span className="text-muted-foreground">{chosen.event.message}</span>
          )}
        </p>
      )}
    </section>
  );
}
