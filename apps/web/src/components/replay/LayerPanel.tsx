// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useState } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { RampLegend } from '@/lib/replay/colors';
import {
  LAYER_IDS,
  type LayerId,
  LINE_WIDTHS,
  type LineWidthName,
  type ReplayView,
  TRACK_COLOR_BY,
  type TrackColorBy,
} from '@/lib/replay/view';

/**
 * The map's own controls: which layers, what colour, how thick.
 *
 * ## It is a DISCLOSURE and not a permanent column, and that is the whole design
 *
 * The map is the screen. A panel with nine switches, three colourings, three
 * widths and a legend permanently open over it eats the top-left quarter of the
 * thing somebody came to look at, and on a phone it eats the map. So it is a
 * button that opens a sheet, and it closes again — the choices are remembered
 * (`lib/replay/view.ts`), so the panel is opened once and then not for weeks.
 *
 * What stays visible with the panel shut is the LEGEND, and only when the track
 * is coloured by a value: a colour ramp nobody can read is a decoration, and
 * «which end is fast» is not guessable. Since #254 it is three numbers and a
 * grey swatch rather than two numbers, which is why the sheet above it has to
 * be able to shrink — see the class list, it is a fix and not tidiness.
 *
 * ## A layer with nothing in it is not offered
 *
 * The pilot's own trace is the case that matters: most flights do not carry one,
 * and a switch that does nothing teaches the reader that the switches do nothing.
 * `available` says which of the nine have something behind them for THIS flight —
 * and since #244 the context is the second of them, because a flight over open
 * country crosses no zone and no protected space.
 *
 * ## Nothing here says anything about the flight
 *
 * The switches name what is drawn. They do not qualify it: there is no «traza
 * correcta», no «altura permitida» (#223), and the three numbers beside the ramp
 * are the minimum, the middle and the maximum of the series and nothing else —
 * they describe THIS log and never a limit. Every height is above the take-off
 * point, like everything on this screen (ADR-026).
 */

interface Props {
  copy: ReplayMessages;
  view: ReplayView;
  onChange: (view: ReplayView) => void;
  /** Which of the nine layers this flight actually has something to draw for. */
  available: Record<LayerId, boolean>;
  /**
   * The legend of the active colouring, or `null` when the track is coloured by
   * time — and also when the chosen series is not in the log, which is why the
   * panel can say so in words instead of drawing a ramp of one colour.
   */
  legend: RampLegend | null;
  /** The three resolved colours of the ramp, low to high. */
  ramp: [string, string, string] | null;
  /**
   * The grey a segment with no value for the active mode is drawn in.
   *
   * It travels from the map rather than being written here, exactly like the
   * ramp and for the same reason: `--muted-foreground` is resolved once off the
   * live document and handed to MapLibre, so a legend that read the token again
   * could disagree with what is on the map — and this swatch exists precisely to
   * say «that grey means we do not know».
   */
  neutral: string | null;
  locale: NumberLocale;
}

/**
 * A word out of the catalogue per switch. The maps are READERS and not sentences,
 * so the copy stays in one file and this one cannot hold half a translation.
 *
 * They used to be `keyof ReplayMessages` and a lookup, and wave 57 turned them
 * into readers for a reason worth keeping: `ReplayMessages` also holds `Record`s
 * and, since #244, two nested BLOCKS, so a key could name something that is not a
 * string at all — which the lookup papered over by returning the empty string,
 * i.e. a switch with no label and no error anywhere. A reader is checked by the
 * compiler, and it is what lets the seventh switch take its word from
 * `context.layerLabel` where the rest of that panel's copy lives.
 */
const LAYER_LABEL: Record<LayerId, (copy: ReplayMessages) => string> = {
  telemetry: (copy) => copy.layerTelemetry,
  aircraft: (copy) => copy.layerAircraft,
  media: (copy) => copy.layerMedia,
  events: (copy) => copy.layerEvents,
  pilot: (copy) => copy.layerPilotTrack,
  simplified: (copy) => copy.layerSimplified,
  context: (copy) => copy.context.layerLabel,
  curtain: (copy) => copy.layerCurtain,
  drops: (copy) => copy.layerDrops,
  // The tenth draws nothing on the map: it is the instrument beside the live
  // figures (#256). It is switched from here because this is where the reader
  // already answers «what do I want on screen while I scrub».
  sticks: (copy) => copy.sticks.layerLabel,
  model3d: (copy) => copy.model3d.layerLabel,
};

const COLOR_BY_LABEL: Record<TrackColorBy, (copy: ReplayMessages) => string> = {
  time: (copy) => copy.colorByTime,
  speed: (copy) => copy.colorBySpeed,
  height: (copy) => copy.colorByHeight,
};

const WIDTH_LABEL: Record<LineWidthName, (copy: ReplayMessages) => string> = {
  thin: (copy) => copy.widthThin,
  normal: (copy) => copy.widthNormal,
  thick: (copy) => copy.widthThick,
};

export default function LayerPanel({
  copy,
  view,
  onChange,
  available,
  legend,
  ramp,
  neutral,
  locale,
}: Props) {
  const [open, setOpen] = useState(false);

  const toggle = (id: LayerId) =>
    onChange({ ...view, layers: { ...view.layers, [id]: !view.layers[id] } });

  const chip = (on: boolean) =>
    `rounded px-2 py-1 text-[11px] ${on ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'}`;

  return (
    /* The column is bounded TOP AND BOTTOM, which is what makes the sheet below
       able to scroll: a `max-h` in per cent resolves against a parent whose own
       height is its content, i.e. against itself. `items-start` keeps the chips
       from stretching to the column's new width. */
    <div className="pointer-events-none absolute inset-y-3 left-3 flex max-w-[calc(100%-1.5rem)] flex-col items-start gap-2">
      <div
        data-intrinsic-width
        className="pointer-events-auto flex shrink-0 flex-wrap gap-1 rounded-lg border border-border bg-card/90 p-1 backdrop-blur"
      >
        <button
          type="button"
          onClick={() => onChange({ ...view, orthophoto: !view.orthophoto })}
          aria-pressed={view.orthophoto}
          className={chip(view.orthophoto)}
        >
          {copy.layerOrthophoto}
        </button>
        <button
          type="button"
          onClick={() => onChange({ ...view, relief: !view.relief })}
          aria-pressed={view.relief}
          className={chip(view.relief)}
        >
          {copy.layerRelief}
        </button>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className={chip(open)}
        >
          {copy.layersHeading}
        </button>
      </div>

      {open && (
        /* The sheet SCROLLS, and that is a fix rather than a precaution: wave 60
           took the switches from seven to nine and the legend from one row to
           three, and the map pane the studio gives this island is 360 CSS px
           tall — measured — so the column ran past the bottom edge and the
           legend and the gimbal note went off screen with nothing to say so.
           `min-h-0` is the load-bearing half: without it a flex item refuses to
           shrink below its content and the overflow never engages. */
        <div className="pointer-events-auto min-h-0 w-[17rem] max-w-full shrink overflow-y-auto overscroll-contain rounded-lg border border-border bg-card/95 p-3 backdrop-blur">
          <fieldset className="border-0 p-0">
            <legend className="text-meta text-muted-foreground">{copy.layersHeading}</legend>
            <div className="mt-1 flex flex-col gap-1">
              {LAYER_IDS.filter((id) => available[id]).map((id) => (
                <label key={id} className="flex items-center gap-2 text-xs text-foreground">
                  <input
                    type="checkbox"
                    checked={view.layers[id]}
                    onChange={() => toggle(id)}
                    className="accent-foreground"
                  />
                  {LAYER_LABEL[id](copy)}
                </label>
              ))}
            </div>
            {/* What the outlines of the seventh layer are, said once and only
                while that layer has something behind it: a sentence about a shape
                that is not on screen is one more thing over the map for nothing —
                the same rule the gimbal note below follows. */}
            {available.context && view.layers.context && (
              <p className="mt-1 text-[11px] text-muted-foreground">{copy.context.layerNote}</p>
            )}
          </fieldset>

          <fieldset className="mt-3 border-0 p-0">
            <legend className="text-meta text-muted-foreground">{copy.colorHeading}</legend>
            <div className="mt-1 flex flex-wrap gap-1">
              {TRACK_COLOR_BY.map((mode) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={view.colorBy === mode}
                  onClick={() => onChange({ ...view, colorBy: mode })}
                  className={`rounded-md border border-border ${chip(view.colorBy === mode)}`}
                >
                  {COLOR_BY_LABEL[mode](copy)}
                </button>
              ))}
            </div>
            {view.colorBy !== 'time' && !legend && (
              <p className="mt-2 text-[11px] text-muted-foreground">{copy.colorUnavailable}</p>
            )}
          </fieldset>

          <fieldset className="mt-3 border-0 p-0">
            <legend className="text-meta text-muted-foreground">{copy.widthHeading}</legend>
            <div className="mt-1 flex flex-wrap gap-1">
              {LINE_WIDTHS.map((name) => (
                <button
                  key={name}
                  type="button"
                  aria-pressed={view.lineWidth === name}
                  onClick={() => onChange({ ...view, lineWidth: name })}
                  className={`rounded-md border border-border ${chip(view.lineWidth === name)}`}
                >
                  {WIDTH_LABEL[name](copy)}
                </button>
              ))}
            </div>
          </fieldset>
        </div>
      )}

      {legend && ramp && (
        /* The scale of the active colouring, and it stays visible with the panel
           shut: a colour ramp nobody can read is a decoration.

           THREE stops and not two, which is the whole of #254 in this file. With
           only the ends labelled the eye has to interpolate a colour it cannot
           interpolate — the middle one is `--ok`, and it is where most of a
           flight sits. And the neutral grey is printed with its words, because
           «slow» and «we do not know» are drawn differently on the map and that
           difference is invisible without saying it. */
        <div
          data-intrinsic-width
          className="pointer-events-auto flex w-fit shrink-0 flex-col gap-1 rounded-lg border border-border bg-card/90 px-2 py-1.5 backdrop-blur"
        >
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] text-foreground">
              {`${formatDecimals(legend.low, legend.decimals, copy.unknownValue, locale)}${legend.unit}`}
            </span>
            {/* The ramp itself, as a gradient of the three resolved colours. It is
                an inline style and not a class because the colours are read off the
                live tokens at runtime — the same three MapLibre was handed, so the
                legend cannot disagree with the map. */}
            <span
              aria-hidden="true"
              className="h-2 w-24 rounded-full"
              style={{ background: `linear-gradient(to right, ${ramp.join(', ')})` }}
            />
            <span className="font-mono text-[11px] text-foreground">
              {`${formatDecimals(legend.high, legend.decimals, copy.unknownValue, locale)}${legend.unit}`}
            </span>
          </div>
          {/* The middle stop sits under the middle of the ramp rather than in the
              row above: put in line it reads as a third end. */}
          <div className="flex items-center justify-center">
            <span className="font-mono text-[11px] text-muted-foreground">
              {`${formatDecimals(legend.mid, legend.decimals, copy.unknownValue, locale)}${legend.unit}`}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="h-2 w-4 rounded-full border border-border"
              style={{ background: neutral ?? undefined }}
            />
            <span className="text-[11px] text-muted-foreground">{copy.legendNoData}</span>
          </div>
        </div>
      )}

      {/* The note explains the camera's cone, so it goes when the cone goes: a
          sentence about a shape that is not on screen is one more thing over the
          map for nothing. */}
      {view.layers.aircraft && (
        <p className="pointer-events-auto max-w-[16rem] shrink-0 rounded-lg border border-border bg-card/90 px-2 py-1 text-[11px] text-muted-foreground backdrop-blur">
          {copy.gimbalNote}
        </p>
      )}
    </div>
  );
}
