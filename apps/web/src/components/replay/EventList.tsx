// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useMemo, useRef } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import { label } from '@/lib/replay/dji';
import { clock, type ReplayModel } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';

/**
 * The timeline, in words.
 *
 * It is the half of this screen that answers «what happened», where the map
 * answers «where» and the charts answer «how much». Everything in it is
 * clickable, because the reason somebody reads an event is to go and look at it.
 *
 * ## The codes become words HERE and the words come from the catalogue
 *
 * `flight_mode`, `flight_action` and `go_home` carry DJI's own identifiers. The
 * list of them lives once, in `lib/replay/dji.ts`; the words live in
 * `i18n/{es,en}.ts` and arrive as a property, never imported — an island that
 * imports the catalogue drags both languages of every page into the browser
 * bundle, which is measured and written down in `messages.ts`. A code the table
 * has never met is printed raw rather than dropped: firmware ships faster than
 * anybody transcribes enums, and a gap in a timeline is invisible.
 *
 * `event.message` is the app's OWN text, in whatever language the pilot's phone
 * was in, and it is printed exactly as it arrives. Translating somebody else's
 * warning is rewriting the evidence.
 *
 * ## The highlight is written by hand
 *
 * Which row is current changes ten times a second. As React state that is a
 * re-render of the whole list per tick; here it is two `classList` calls on two
 * nodes. Same trade as everywhere else on this screen.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  copy: ReplayMessages;
  /**
   * The row's id, from the address — the same one `FlightIdentity` writes to.
   * The report form needs it to link the flight it came from.
   */
  flightId: string;
  /**
   * THE HOOK INTO THE REPORTS (#239's F1, over #249): the two words the button
   * under a row needs.
   *
   * They arrive as a property and come from the OCCURRENCE block of the
   * catalogue, not from this screen's: they are that screen's vocabulary and
   * this timeline only borrows it, so the sentence is written once and corrected
   * once.
   */
  occurrence: { action: string; hint: string };
}

const SEVERITY_TONE: Record<string, string> = {
  serious: 'text-destructive',
  warning: 'text-warn',
  info: 'text-muted-foreground',
};

const ACTIVE = ['bg-accent', 'text-accent-foreground'];

export default function EventList({ model, player, copy, flightId, occurrence }: Props) {
  const rows = useRef<(HTMLLIElement | null)[]>([]);
  const list = useRef<HTMLOListElement>(null);

  useEffect(() => {
    let current = -1;
    const paint = (tMs: number) => {
      // The last event at or before the cursor. Linear because the list is
      // eleven rows on the reference flight and a few dozen at worst.
      let next = -1;
      for (let i = 0; i < model.events.length; i++) {
        if (model.events[i].t_ms <= tMs) next = i;
        else break;
      }
      if (next === current) return;
      rows.current[current]?.classList.remove(...ACTIVE);
      rows.current[next]?.classList.add(...ACTIVE);
      current = next;
    };
    return player.subscribe(paint);
  }, [model, player]);

  /**
   * The rows, with their key and their POSITION resolved once.
   *
   * The list is built from a frozen array and never reorders, so the index would
   * be a perfectly good key — and it is still not used as one, because a key that
   * is an index is the shape that breaks the day somebody adds a filter. The
   * position travels as a field instead of as the callback's second argument,
   * which is also what keeps the imperative highlight addressing the right node.
   */
  const rowsToDraw = useMemo(
    () =>
      model.events.map((event, at) => ({
        event,
        at,
        key: `${event.t_ms}-${event.kind}-${event.code ?? ''}-${at}`,
      })),
    [model],
  );

  if (model.events.length === 0) {
    return (
      <div className="p-4">
        <h2 className="text-meta text-muted-foreground">{copy.eventsHeading}</h2>
        <p className="mt-2 text-xs text-muted-foreground">{copy.eventsEmpty}</p>
      </div>
    );
  }

  const wordFor = (kind: string, code: string | null): string => {
    if (kind === 'flight_mode') return label(copy.modes, code);
    if (kind === 'flight_action') return label(copy.actions, code);
    if (kind === 'rth') return label(copy.goHome, code);
    return code ?? '';
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 px-4 pt-3">
        <h2 className="text-meta text-muted-foreground">{copy.eventsHeading}</h2>
        <p className="mt-1 text-[11px] text-muted-foreground">{copy.eventsHint}</p>
      </div>
      <ol ref={list} className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {rowsToDraw.map(({ event, at, key }) => {
          const word = wordFor(event.kind, event.code);
          return (
            <li
              key={key}
              ref={(node) => {
                rows.current[at] = node;
              }}
              className="rounded-md"
            >
              <button
                type="button"
                onClick={() => player.seek(event.t_ms)}
                className="flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left hover:bg-accent/60"
              >
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                  {clock(event.t_ms)}
                </span>
                <span className="min-w-0 flex-1">
                  <span
                    className={`text-meta ${SEVERITY_TONE[event.severity] ?? 'text-muted-foreground'}`}
                  >
                    {copy.kinds[event.kind] ?? event.kind}
                  </span>
                  {word && <span className="block truncate text-xs text-foreground">{word}</span>}
                  {event.message && (
                    <span className="block text-xs text-muted-foreground">{event.message}</span>
                  )}
                </span>
              </button>
              {/* THE WAY OUT OF A BAD MOMENT (#239's F1 over #249).
                  A real `<form method="POST">` and not a `fetch`: the browser
                  holds no API token, the create screen is what asks the API for
                  the facts of this instant, and a POST is what keeps that ask
                  off every reload of a page. It carries the moment and the
                  event's own kind and code — never a narrative, which is written
                  by whoever was there. */}
              <form
                method="POST"
                action="/studio/incidencias/nuevo"
                className="px-2 pb-1.5"
                title={occurrence.hint}
              >
                <input type="hidden" name="intent" value="draft" />
                <input type="hidden" name="flight_id" value={flightId} />
                <input type="hidden" name="t_ms" value={String(event.t_ms)} />
                <input type="hidden" name="kind" value={event.kind} />
                <input type="hidden" name="code" value={event.code ?? ''} />
                <button
                  type="submit"
                  className="rounded-md border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
                >
                  {occurrence.action}
                </button>
              </form>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
