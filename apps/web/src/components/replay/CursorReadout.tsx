// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { FlightAnalysisMessages } from '@/lib/i18n/messages';
import type { SeriesDef } from '@/lib/replay/charts';
import { chartIndexAt, clock, type ReplayModel, type SharedZoom } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import { throttled } from '@/lib/replay/player';

/**
 * EVERY SERIES AS A NUMBER, at the instant the cursor is on (issue #254).
 *
 * The graphs answer «what shape did this have»; this column answers «what did it
 * read at 6:38», which is the question somebody writing an occurrence report has
 * to answer in words. Each chart already prints its own readout in its caption,
 * and that is not the same thing: those are scattered across six captions in six
 * places, and this is one table that can be read down.
 *
 * ## The DELTA is against the START OF THE RANGE and not against take-off
 *
 * That is the whole reason it is worth drawing. «Battery 71 %» is a state;
 * «battery 71 %, −4 points since 6:12» is what a stretch DID, and the stretch is
 * the one the reader zoomed into. So the column follows the zoom: it is
 * recomputed when the range moves, and its header says which moment it is
 * counting from — a delta whose origin is not on screen is a number nobody can
 * check.
 *
 * A delta is only printed where BOTH ends are real. A hole at either end prints
 * the dash: subtracting from a hole is how a gap becomes a measurement.
 *
 * ## It does not re-render with the cursor
 *
 * Same trade as the rest of this screen and for the same measurement
 * (`lib/replay/player.ts`): the rows are built once per range and the numbers are
 * written into `<span>`s by hand at 10 Hz. React renders the table when the
 * reader changes which panels are open or moves the zoom — a handful of times a
 * minute — and never per frame.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  zoom: SharedZoom;
  /** The series of the panels on screen, flattened and de-duplicated by the
   *  caller: two panels can name the same column and a table that printed it
   *  twice would read as two measurements. */
  rows: SeriesDef[];
  copy: FlightAnalysisMessages;
  locale: NumberLocale;
  absent: string;
}

export default function CursorReadout({ model, player, zoom, rows, copy, locale, absent }: Props) {
  const [range, setRange] = useState<[number, number] | null>(zoom.value);
  const values = useRef<Record<string, HTMLSpanElement | null>>({});
  const deltas = useRef<Record<string, HTMLSpanElement | null>>({});
  const clockNode = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    setRange(zoom.value);
    return zoom.subscribe(setRange);
  }, [zoom]);

  /**
   * The DECIMATED index the deltas count from, and the moment it happened.
   *
   * Decimated because the readout reads `model.chart.series`, which is the only
   * table that carries every column — the model's typed arrays are the six the
   * map scrubs. `chartIndexAt` is a search and not arithmetic, for the reason
   * `model.ts` writes down: a log is not evenly spaced.
   */
  const origin = useMemo(() => {
    const tMs = range ? range[0] * 1000 : 0;
    return { index: chartIndexAt(model, tMs), tMs };
  }, [model, range]);

  useEffect(() => {
    const paint = (tMs: number) => {
      const at = chartIndexAt(model, tMs);
      if (clockNode.current) clockNode.current.textContent = clock(tMs);
      for (const row of rows) {
        const column = model.chart.series[row.key];
        const factor = row.factor ?? 1;
        const rawNow = column?.[at];
        const rawThen = column?.[origin.index];
        const now = typeof rawNow === 'number' ? rawNow * factor : rawNow;
        const then = typeof rawThen === 'number' ? rawThen * factor : rawThen;
        const decimals = row.decimals ?? 0;
        const unit = typeof now === 'number' ? (row.unit ?? '') : '';
        const value = values.current[row.key];
        if (value) {
          value.textContent = `${formatDecimals(now, decimals, absent, locale)}${unit}`;
        }
        const delta = deltas.current[row.key];
        if (delta) {
          // Both ends real, or nothing. See the header.
          if (typeof now === 'number' && typeof then === 'number') {
            const change = now - then;
            const sign = change > 0 ? '+' : '';
            delta.textContent = `${sign}${formatDecimals(change, decimals, absent, locale)}`;
          } else {
            delta.textContent = absent;
          }
        }
      }
    };
    // The same 10 Hz the map and the chart cursors run at (issue #243's budget).
    return player.subscribe(throttled(paint, 10));
  }, [model, player, rows, origin, locale, absent]);

  if (rows.length === 0) {
    return <p className="p-3 text-[11px] text-muted-foreground">{copy.readoutEmpty}</p>;
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-baseline justify-between gap-2 border-b border-border px-3 py-2">
        <h2 className="text-meta text-muted-foreground">{copy.readoutHeading}</h2>
        <span ref={clockNode} className="font-mono text-xs text-foreground">
          {clock(0)}
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <table className="w-full border-collapse text-[11px]">
          <caption className="sr-only">{copy.readoutHeading}</caption>
          <thead>
            <tr className="text-meta text-muted-foreground">
              <th scope="col" className="px-3 py-1 text-left font-normal">
                {copy.readoutSeries}
              </th>
              <th scope="col" className="px-2 py-1 text-right font-normal">
                {copy.readoutValue}
              </th>
              {/* The origin is in the header, not in a footnote: a delta whose
                  starting point is not on screen is a number nobody can check. */}
              <th scope="col" className="px-3 py-1 text-right font-normal">
                {copy.readoutDelta} {clock(origin.tMs)}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className="border-t border-border/60">
                <th scope="row" className="px-3 py-1 text-left font-normal text-muted-foreground">
                  {row.label}
                </th>
                <td className="px-2 py-1 text-right font-mono text-foreground">
                  <span
                    ref={(node) => {
                      values.current[row.key] = node;
                    }}
                  >
                    {absent}
                  </span>
                </td>
                <td className="px-3 py-1 text-right font-mono text-muted-foreground">
                  <span
                    ref={(node) => {
                      deltas.current[row.key] = node;
                    }}
                  >
                    {absent}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
