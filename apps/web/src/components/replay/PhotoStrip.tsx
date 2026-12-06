// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef } from 'react';
import type { ReplayPhotoMessages } from '@/lib/i18n/messages';
import { clock } from '@/lib/replay/model';
import { liveMarkAt, type PhotoMark } from '@/lib/replay/photos';
import type { ReplayPlayer } from '@/lib/replay/player';

/**
 * The photos of a flight as a row of thumbnails, under the cursor (issue #246).
 *
 * ## Under the cursor and not inside the event list, and the gap was measured
 *
 * The brief offered both. Measured at 1440×900 with the aside open, the event
 * list is a 380 px column whose rows are already three lines tall (the clock,
 * the kind, the app's own sentence) plus the «write a report» button under each
 * one; a 64 px thumbnail on the left of that row makes it four, and the panel
 * shows five events instead of eight on the screen where somebody is reading
 * what happened. At 375 px the same list is a tab, so the photos would be behind
 * a tab that is about something else.
 *
 * What the strip costs is MEASURED and it is why the row is as tight as it is.
 * At 1440x900 with the aside open, the map canvas is 268 px; the first version of
 * this component — 40 px thumbnails with the clock on a line of its own — was
 * 80 px tall and took the map down to **188 px**, a 30 % cut on the one pane the
 * marks live in. Overlaying the clock on the picture and dropping the row to
 * 36 px thumbnails brings the band to **55 px** and the map back to **213 px**.
 * At 375 the cost is **zero**, measured: the narrow column scrolls and the map is
 * pinned at `45vh`, so the strip takes its height from the scroll and not from
 * the flight.
 *
 * And **it only exists on a flight that has photos** — which is almost none of
 * them: the owner's Mini 3 Pro embeds no JPEGs at all (measured in phase 2 of
 * #243), so on every flight imported so far this component renders nothing and
 * the cockpit is exactly as tall as it was. That is what settled it: the cost is
 * paid only by the screens the feature is for.
 *
 * ## Clicking does BOTH things
 *
 * It takes the clock to the moment and it opens the viewer, and that is one
 * gesture and not two on purpose: somebody clicking a photograph wants to see
 * the photograph, and when they close it the flight is already sitting at the
 * second it was taken, with the map showing where. A photo the record could not
 * place in time skips the first half and still opens.
 *
 * ## The highlight is written by hand
 *
 * Which thumbnail is «now» changes ten times a second while the flight plays.
 * As React state that is a re-render of the strip per tick; here it is two
 * `classList` calls on two nodes, which is the trade `EventList` and `FlightMap`
 * already make on this screen.
 */

interface Props {
  copy: ReplayPhotoMessages;
  marks: PhotoMark[];
  player: ReplayPlayer;
  /** Open the viewer on this photo. The clock is moved by this component. */
  onOpen: (at: number) => void;
}

/** What the thumbnail of the moment gets. Same accent the map's live mark uses. */
const ACTIVE = ['ring-2', 'ring-primary'];

export default function PhotoStrip({ copy, marks, player, onOpen }: Props) {
  const cells = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    let current = -1;
    const paint = (tMs: number) => {
      const next = liveMarkAt(marks, tMs);
      if (next === current) return;
      cells.current[current]?.classList.remove(...ACTIVE);
      cells.current[next]?.classList.add(...ACTIVE);
      current = next;
    };
    return player.subscribe(paint);
  }, [marks, player]);

  // A flight with no photos has no strip at all. See the header: that is the
  // normal case, and a permanent empty box under the cursor would be a line on
  // every cockpit for a fact nobody is looking for.
  if (marks.length === 0) return null;

  return (
    <section className="flex shrink-0 items-center gap-3 border-t border-border bg-card px-3 py-1.5 md:px-4">
      <div className="hidden min-w-0 shrink-0 flex-col sm:flex">
        <h2 className="text-meta text-muted-foreground">{copy.stripHeading}</h2>
        <p className="truncate text-[11px] text-muted-foreground">{copy.stripHint}</p>
      </div>
      <ol className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto">
        {marks.map((mark, at) => {
          const moment = mark.tMs === null ? null : clock(mark.tMs);
          return (
            <li key={mark.id} className="shrink-0">
              <button
                type="button"
                ref={(node) => {
                  cells.current[at] = node;
                }}
                onClick={() => {
                  if (mark.tMs !== null) player.seek(mark.tMs);
                  onOpen(at);
                }}
                title={`${copy.open} · ${moment ?? copy.noMoment}`}
                className="relative block rounded-md border border-border p-0.5 hover:bg-accent"
              >
                {/* `loading="lazy"` and a fixed box: the bytes come from a route
                    with `no-store`, so every one of these is a real request, and
                    a strip on a phone is scrolled sideways rather than seen at
                    once. */}
                <img
                  src={mark.url}
                  alt={moment === null ? copy.altNoMoment : `${copy.altBefore}${moment}`}
                  loading="lazy"
                  className="h-9 w-14 rounded-sm bg-muted object-cover"
                />
                {/* The clock rides ON the picture and not under it. Measured: a
                    line of its own is 16 px of every cockpit that has photos,
                    which is 16 px off the map. */}
                <span className="absolute inset-x-0.5 bottom-0.5 rounded-b-sm bg-background/75 text-center font-mono text-[10px] leading-[13px] tabular-nums text-foreground">
                  {moment ?? '—'}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
