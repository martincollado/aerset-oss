// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useMemo, useRef } from 'react';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';
import { hex, token } from '@/lib/maplibre-comun';

/**
 * The panel's four bar charts: flights by aircraft, by battery, by duration and by
 * hour of the day (issue #245, phase 4).
 *
 * ## Why uPlot, and why ONE island for the four
 *
 * uPlot is already in this project — the replay screen draws ten synchronised
 * panels with it and `components/replay/Chart.tsx` writes down the measurement
 * that chose it over recharts. So the panel adds **no new dependency**, which is
 * the issue's own constraint.
 *
 * The four live in a single island because they are hydrated together and share
 * one `ResizeObserver` per plot and one read of the theme's tokens. Four islands
 * would be four React roots on the first screen of the day for four canvases that
 * never change after they are drawn.
 *
 * ## Nothing here re-renders
 *
 * Same discipline as the replay charts: React mounts the canvases once, the
 * readout is written into a `<span>` by hand on hover, and no `useState` is
 * involved. A panel that renders on every mouse move on the home screen is the
 * cost this whole file exists to avoid.
 *
 * ## A hole is a hole, and a bucket the API sent is a real zero
 *
 * The two are different and both arrive here already decided by
 * `flight-stats.ts`: an hour of the day with no flights IS zero (we own both ends
 * of that set), and a chart the record carries no column for arrives as an EMPTY
 * spec and prints its own sentence instead of a plot of nothing. A bar chart of
 * zeros looks like an answer.
 */

/** One chart: as many bars as labels, and a word for the unit of the readout. */
export interface BarChartSpec {
  /** The heading over the plot. Copy, composed by the page. */
  title: string;
  /** What the x axis is: one label per bar, already in the reader's language. */
  labels: string[];
  values: number[];
  /**
   * A second line for the readout, one per bar — the time flown, the serial, «sin
   * emparejar». `null` where there is nothing to add. It exists because a bar's
   * height answers «cuántos» and the reader's next question is always «cuánto
   * tiempo», and a second chart for it would be a chart nobody compares.
   */
  notes: (string | null)[];
  /** What to print when this chart has no bars at all. */
  emptyLabel: string;
  /** How many x labels to skip between the ones that are printed. `1` prints them
   *  all; the twenty-four hours print every third. */
  labelEvery?: number;
}

interface Props {
  charts: BarChartSpec[];
  /** In what convention a figure is written (issue #178). The readout is a number
   *  somebody reads, so it obeys the same rule as every other one in the studio. */
  locale: NumberLocale;
  /** The word after the bar's figure in the readout: «vuelos». */
  unit: string;
  height?: number;
}

/** The frame's colours, resolved once against the live tokens. Same four names
 *  `components/replay/Chart.tsx` reads, so the two surfaces cannot drift. */
function frameColours() {
  const background = token('--card');
  return {
    grid: hex(token('--border'), background),
    axis: hex(token('--muted-foreground'), background),
    bar: hex(token('--foreground'), background),
  };
}

/** The height is REQUIRED here and optional on the island: `Omit<Props, 'charts'>`
 *  would carry the `?` in, and then every `setSize` needs a coalesce for a value
 *  the parent has already defaulted. */
interface OneChartProps {
  spec: BarChartSpec;
  locale: NumberLocale;
  unit: string;
  height: number;
}

function OneChart({ spec, locale, unit, height }: OneChartProps) {
  const box = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLSpanElement>(null);
  // Memoised: a fresh array every render would tear the plot down and rebuild it.
  const data = useMemo<uPlot.AlignedData>(
    () => [spec.labels.map((_, index) => index), spec.values],
    [spec],
  );

  useEffect(() => {
    const host = box.current;
    if (!host || spec.labels.length === 0) return;

    const colours = frameColours();
    const every = Math.max(1, spec.labelEvery ?? 1);
    /** Long names would take the whole axis and push the neighbours off it, so the
     *  axis carries a short form and the READOUT carries the whole name — which is
     *  the half a reader asks for once, on the bar they care about. */
    const short = (label: string) => (label.length > 14 ? `${label.slice(0, 13)}…` : label);

    let plot: uPlot | null = null;
    const options: uPlot.Options = {
      width: host.clientWidth || 320,
      height,
      padding: [10, 8, 0, 0],
      legend: { show: false },
      cursor: { x: true, y: false, points: { show: false }, drag: { x: false, y: false } },
      scales: {
        x: { time: false, range: [-0.6, spec.labels.length - 0.4] },
        // From ZERO always. A bar chart whose baseline is not zero misstates every
        // proportion on it, and proportion is the only thing a bar is for.
        y: { range: (_u, _min, max) => [0, Math.max(1, max) * 1.08] },
      },
      axes: [
        {
          stroke: colours.axis,
          grid: { show: false },
          ticks: { stroke: colours.grid, width: 1 },
          font: '10px var(--font-mono, monospace)',
          size: 30,
          // The splits are whatever uPlot picked; only the ones that land on a bar
          // get a word, and a half index gets nothing rather than a wrong label.
          splits: () => spec.labels.map((_, index) => index).filter((index) => index % every === 0),
          values: (_u, splits) =>
            splits.map((value) => {
              const index = Math.round(value);
              return spec.labels[index] === undefined ? '' : short(spec.labels[index]);
            }),
        },
        {
          stroke: colours.axis,
          grid: { stroke: colours.grid, width: 1 },
          ticks: { show: false },
          font: '10px var(--font-mono, monospace)',
          size: 38,
        },
      ],
      series: [
        {},
        {
          paths: uPlot.paths.bars?.({ size: [0.68, 34] }),
          fill: colours.bar,
          stroke: colours.bar,
          width: 0,
          points: { show: false },
        },
      ],
      hooks: {
        setCursor: [
          (u) => {
            if (!readout.current) return;
            const index = u.cursor.idx;
            if (index == null) {
              readout.current.textContent = '';
              return;
            }
            const note = spec.notes[index];
            const figure = formatDecimals(spec.values[index], 0, '—', locale);
            readout.current.textContent = `${spec.labels[index]} · ${figure} ${unit}${
              note ? ` · ${note}` : ''
            }`;
          },
        ],
      },
    };

    plot = new uPlot(options, data, host);

    // The panel's charts sit in a grid that goes from two columns to one, so the
    // width changes with the viewport and not only on load.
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
  }, [spec, data, locale, unit, height]);

  return (
    <figure className="flex min-w-0 flex-col rounded-lg border border-border bg-card">
      <figcaption className="flex items-baseline justify-between gap-2 px-3 pt-2">
        <span className="text-meta text-muted-foreground">{spec.title}</span>
        <span ref={readout} className="truncate font-mono text-[11px] text-foreground" />
      </figcaption>
      {spec.labels.length === 0 ? (
        <p className="px-3 py-8 text-center text-xs text-muted-foreground">{spec.emptyLabel}</p>
      ) : (
        <div ref={box} className="w-full" style={{ height }} />
      )}
    </figure>
  );
}

export default function FleetCharts({ charts, locale, unit, height = 150 }: Props) {
  return (
    // ADR-058: an odd last chart takes the whole row instead of leaving a hole
    // beside it (the hour of day, 24 bars, is the third of three).
    <div className="grid gap-4 sm:grid-cols-2 sm:[&>*:last-child:nth-child(odd)]:col-span-full">
      {charts.map((spec) => (
        <OneChart key={spec.title} spec={spec} locale={locale} unit={unit} height={height} />
      ))}
    </div>
  );
}
