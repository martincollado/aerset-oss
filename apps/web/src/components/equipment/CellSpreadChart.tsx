// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useMemo, useRef } from 'react';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';
import { hex, token } from '@/lib/maplibre-comun';

/**
 * HOW THE SPREAD BETWEEN A BATTERY'S CELLS IS MOVING (issue #245, phase 4).
 *
 * One point per flight, in date order, with the API's threshold drawn across it.
 * uPlot, which the replay screen already carries: **no new dependency**, which is
 * this wave's constraint.
 *
 * ## Why this series and not the capacity one
 *
 * Capacity fades slowly and evenly and its number is already on the card above
 * («capacidad plena vs. diseñada»). A cell going out of line does not fade — it
 * is the shape of a pack that is about to stop being one — so the SPREAD is what
 * a trend is worth drawing for. The chart shows a measurement and says nothing
 * about whether the pack should be flown: that is a call for whoever holds it, and
 * the sentence beside the chart says so.
 *
 * ## A hole is a GAP and never a zero
 *
 * `spanGaps` stays at its default `false`. A record that did not carry the cell
 * columns arrives as `null` from `battery-health.ts`, and joining across it would
 * draw a dive to the floor — which on this chart is the picture of a dead cell.
 *
 * ## THE THRESHOLD IS DRAWN AND NEVER DECIDED HERE
 *
 * It arrives in the payload, from the API that raises the notice. Two copies of
 * that number would drift, and the drifting one would be the chart's — the reader
 * would see a line crossed and no notice, or a notice with nothing crossed. The
 * two mechanics that make the line visible are the ones `components/replay/
 * Chart.tsx` writes down: the y scale is WIDENED to contain it (uPlot fits the axis
 * to the data and would clip it away, with no error anywhere), and it is painted in
 * the `draw` hook rather than being a second series that nobody measured.
 */

interface Props {
  /** Millivolts per flight, in date order. `null` is a hole. */
  values: (number | null)[];
  /** One date per point, for the readout. `null` where the row carried none. */
  dates: (string | null)[];
  /** The line the API raises its notice at. `null` draws nothing. */
  threshold: number | null;
  /** The unit after the figure in the readout: «mV». */
  unit: string;
  /** What to print when there is not a single reading. */
  emptyLabel: string;
  /** What to print where a point has a hole. Never a zero. */
  absent: string;
  locale: NumberLocale;
  height?: number;
}

export default function CellSpreadChart({
  values,
  dates,
  threshold,
  unit,
  emptyLabel,
  absent,
  locale,
  height = 140,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLSpanElement>(null);
  const data = useMemo<uPlot.AlignedData>(
    () => [values.map((_, index) => index), values],
    [values],
  );
  const readable = values.some((value) => value !== null);

  useEffect(() => {
    const host = box.current;
    if (!host || !readable) return;

    const background = token('--card');
    const colours = {
      grid: hex(token('--border'), background),
      axis: hex(token('--muted-foreground'), background),
      line: hex(token('--foreground'), background),
      // The same tone the replay's reference line takes, because it is the same
      // kind of mark: a limit somebody else set, drawn over a measurement.
      reference: hex(token('--destructive'), background),
    };

    let plot: uPlot | null = null;
    const options: uPlot.Options = {
      width: host.clientWidth || 320,
      height,
      padding: [10, 8, 0, 0],
      legend: { show: false },
      cursor: { x: true, y: false, points: { show: true }, drag: { x: false, y: false } },
      scales: {
        x: { time: false },
        y: threshold
          ? {
              // WIDENED to contain the threshold. See the header: without this a
              // 100 mV line over a pack that never passed 60 lands outside the
              // plot area and is clipped, i.e. a limit that is not there.
              range: (_u, min, max): [number, number] => {
                const low = Math.min(Number.isFinite(min) ? min : threshold, threshold, 0);
                const high = Math.max(Number.isFinite(max) ? max : threshold, threshold);
                const pad = (high - low) * 0.1 || 1;
                return [Math.max(0, low - pad), high + pad];
              },
            }
          : {},
      },
      axes: [
        {
          stroke: colours.axis,
          grid: { show: false },
          ticks: { stroke: colours.grid, width: 1 },
          font: '10px var(--font-mono, monospace)',
          size: 30,
          // The x axis is FLIGHTS and its labels are DATES: the reader thinks in
          // «cuándo» and the series is sampled per flight, so the index is the
          // honest axis and the date is what is printed on it.
          values: (_u, splits) =>
            splits.map((value) => {
              const index = Math.round(value);
              const date = dates[index];
              return date ? date.slice(2, 7) : '';
            }),
        },
        {
          stroke: colours.axis,
          grid: { stroke: colours.grid, width: 1 },
          ticks: { show: false },
          font: '10px var(--font-mono, monospace)',
          size: 40,
        },
      ],
      series: [{}, { stroke: colours.line, width: 1.5, points: { show: false } }],
      hooks: {
        draw: [
          (u: uPlot) => {
            if (!threshold) return;
            const { ctx } = u;
            const { left, top, width: boxWidth, height: boxHeight } = u.bbox;
            ctx.save();
            ctx.beginPath();
            ctx.rect(left, top, boxWidth, boxHeight);
            ctx.clip();
            ctx.strokeStyle = colours.reference;
            ctx.lineWidth = 1.5;
            ctx.setLineDash([6, 4]);
            const y = u.valToPos(threshold, 'y', true);
            ctx.beginPath();
            ctx.moveTo(left, y);
            ctx.lineTo(left + boxWidth, y);
            ctx.stroke();
            ctx.restore();
          },
        ],
        setCursor: [
          (u) => {
            if (!readout.current) return;
            const index = u.cursor.idx;
            if (index == null) {
              readout.current.textContent = '';
              return;
            }
            const shown = formatDecimals(values[index], 0, absent, locale);
            const date = dates[index];
            readout.current.textContent = `${date ?? ''} ${shown} ${unit}`.trim();
          },
        ],
      },
    };

    plot = new uPlot(options, data, host);

    const observer = new ResizeObserver(() => {
      const width = host.clientWidth;
      if (width > 0 && plot) plot.setSize({ width, height });
    });
    observer.observe(host);

    return () => {
      observer.disconnect();
      plot?.destroy();
      plot = null;
    };
  }, [data, dates, values, threshold, unit, absent, locale, height, readable]);

  return (
    <figure className="mt-3 flex min-w-0 flex-col rounded-lg border border-border bg-card">
      <figcaption className="flex items-baseline justify-between gap-2 px-3 pt-2">
        <span className="text-meta text-muted-foreground">{unit}</span>
        <span ref={readout} className="truncate font-mono text-[11px] text-foreground" />
      </figcaption>
      {readable ? (
        <div ref={box} className="w-full" style={{ height }} />
      ) : (
        <p className="px-3 py-8 text-center text-xs text-muted-foreground">{emptyLabel}</p>
      )}
    </figure>
  );
}
