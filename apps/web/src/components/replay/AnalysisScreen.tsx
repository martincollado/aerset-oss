// SPDX-License-Identifier: AGPL-3.0-or-later
import { numberLocale } from '@numbers';
import { Box } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import PlanNoticeCard from '@/components/PlanNoticeCard';
import AircraftView from '@/components/replay/AircraftView';
import CardMatcher from '@/components/replay/CardMatcher';
import Chart, { type ChartEventMark } from '@/components/replay/Chart';
import ChartPicker from '@/components/replay/ChartPicker';
import CursorReadout from '@/components/replay/CursorReadout';
import EventRuler from '@/components/replay/EventRuler';
import FlightFigures from '@/components/replay/FlightFigures';
import FlightScene3D from '@/components/replay/FlightScene3D';
import MediaRuler from '@/components/replay/MediaRuler';
import PhotoViewer from '@/components/replay/PhotoViewer';
import Scrubber from '@/components/replay/Scrubber';
import StickGauges from '@/components/replay/StickGauges';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { PlanNoticeCopy } from '@/lib/capacidades';
import type { Locale } from '@/lib/i18n';
import type {
  FlightAnalysisMessages,
  FlightMediaMessages,
  FlightScene3dMessages,
  ReplayMessages,
  StudioScene3dMessages,
} from '@/lib/i18n/messages';
import { studioMediaAddress } from '@/lib/replay/addresses';
import { measure, rangeCsv, rangeFilename } from '@/lib/replay/analysis';
import {
  ANALYSIS_DEFAULT_CHARTS,
  type AnalysisView,
  CHART_PIXELS,
  CHART_SIZES,
  type ChartSize,
  defaultAnalysisView,
  loadAnalysisView,
  saveAnalysisView,
} from '@/lib/replay/analysis-view';
import { type ChartPanel, chartPanels, type SeriesDef } from '@/lib/replay/charts';
import { type CardFile, isMediaEvent } from '@/lib/replay/media';
import { clock, parseReplay, type ReplayModel, SharedZoom, withFiles } from '@/lib/replay/model';
import type { PhotoMark } from '@/lib/replay/photos';
import { ReplayPlayer } from '@/lib/replay/player';
import { buildSticks } from '@/lib/replay/sticks';
import type { ReplayPayload } from '@/lib/replay/types';
import { canDraw3d } from '@/lib/scene3d/view';
import { cn } from '@/lib/utils';

/**
 * THE ANALYSIS VIEW: the same flight, big enough to read (issue #254).
 *
 * The owner's sentence is the whole brief: «un análisis de un incidente o
 * accidente ahora mismo es imposible». The cockpit draws up to ten graphs of
 * about 150 px in a 380 px column beside a map, which is a strip chart — good
 * for «is something moving», useless for «what happened at 6:38». This screen
 * draws the same panels at full width and 260 px by default, stacked, on one
 * shared cursor and one shared zoom.
 *
 * ## It reuses the cockpit's catalogue and does NOT invent series
 *
 * The ten panels of `lib/replay/charts.ts` already ARE the comparisons the brief
 * asks for — height against VPS, horizontal against vertical speed, battery
 * against temperature, the two cells and their spread, the two link directions,
 * the four sticks — because they were chosen by measuring what `replay.v1`
 * carries. What was wrong was never the catalogue, it was the size. What changes
 * here is which six open by default (`analysis-view.ts`) and that every one of
 * them reserves both axes, so the same second sits at the same x down the whole
 * stack.
 *
 * ## There is no 2D map, and since #303 there is a 3D one — OPENED, never default
 *
 * The brief of #254 offered a map as optional and it was left out: this screen
 * answers «how much and when», the replay one floor up answers «where», and a
 * small map here would mount MapLibre for a canvas nobody scrubs. The owner then
 * asked for the 3D map HERE («el mapa 3D lo quiero en el análisis de vuelo»,
 * 2026-09-23), and it comes in on the same terms: a switch on the toolbar,
 * off by default, that exists only on a computer or a tablet (`canDraw3d`) and
 * mounts `FlightScene3D`, which downloads the drawing and asks for the zones only
 * then. On a phone this screen is exactly what it was — the owner's rule, «en el
 * móvil nada de 3D, lo más sencillo». The switch is NOT remembered: reopening the
 * page must not spend an ENAIRE call nobody asked for.
 *
 * ## The state lives HERE and it is remembered per viewer
 *
 * Which panels, how tall, and whether the readout column is open — one document
 * in `localStorage`, separate from the cockpit's (`analysis-view.ts` argues why).
 * Every change goes through `changeView`, the only writer, which is what makes
 * «it is remembered» true for a switch nobody thought about.
 *
 * ## What this screen never says
 *
 * Not a sentence here rules on whether the flight was allowed (#223). It shows
 * what the log recorded, names its own gaps, and every height is above the
 * TAKE-OFF point (ADR-026).
 */

/** The record's events without the photo and video marks. See `rulerEvents`. */
function notMedia<T extends { kind: string }>(events: readonly T[]): T[] {
  return events.filter((event) => !isMediaEvent(event));
}

interface Props {
  copy: ReplayMessages;
  analysis: FlightAnalysisMessages;
  locale: Locale;
  /** The id of the `<script type="application/json">` the page wrote. */
  dataId: string;
  /** The row's id, from the ADDRESS — see `FlightIdentityFacts.id`: under
   *  `?fixture=1` the payload carries the reference flight's id, not this row's. */
  flightId: string;
  /** Back to the cockpit. Composed by the page, which owns the addresses. */
  replayHref: string;
  /** The 3D model of this airframe, resolved by the page against the catalogue
   *  (#273); `null` when the catalogue has none or could not be read. */
  aircraft3d: AircraftModel3D | null;
  /** The 3D view of the flight (#303), and the shoot view's copy it shares. */
  flight3d: FlightScene3dMessages;
  /**
   * The plan's notice for the 3D view (issue #306), composed by the page through
   * `capacidades.ts::planNotice`, or `null` when the view is open — which is
   * always, during the closed beta. With a notice the switch still exists and
   * still opens: what it opens is the notice, not a view that would be refused.
   */
  flight3dNotice: PlanNoticeCopy | null;
  scene3d: StudioScene3dMessages;
  /** The photos and the videos the record marked (2026-10-01). */
  mediaCopy: FlightMediaMessages;
}

export default function AnalysisScreen({
  copy,
  analysis,
  locale,
  dataId,
  flightId,
  replayHref,
  aircraft3d,
  flight3d,
  flight3dNotice,
  scene3d,
  mediaCopy,
}: Props) {
  const [model, setModel] = useState<ReplayModel | null>(null);
  /** Kept beside the model because the CSV export and the record-wide figures
   *  both need columns the model narrows away — see `measure`. */
  const [payload, setPayload] = useState<ReplayPayload | null>(null);
  const [broken, setBroken] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const [range, setRange] = useState<[number, number] | null>(null);
  const numbers = numberLocale(locale);
  /**
   * Whether this device may draw the 3D view at all (#303), decided ONCE in an
   * effect — `window` does not exist while Astro renders the island — and false
   * until then, so a phone never even renders the switch.
   */
  const [can3d, setCan3d] = useState(false);
  const [show3d, setShow3d] = useState(false);
  useEffect(() => {
    let webgl2 = false;
    try {
      const gl = document.createElement('canvas').getContext('webgl2');
      webgl2 = gl != null;
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
    } catch {
      webgl2 = false;
    }
    const answer = canDraw3d({
      width: window.innerWidth,
      screenShortSide: Math.min(window.screen.width, window.screen.height),
      finePointer: window.matchMedia('(any-pointer: fine)').matches,
      webgl2,
    });
    setCan3d(answer === 'draw');
  }, []);

  /** The remembered view. Read in an EFFECT and never inline: `localStorage`
   *  does not exist while Astro renders this island on the server. */
  const [view, setView] = useState<AnalysisView>(defaultAnalysisView);
  useEffect(() => {
    setView(loadAnalysisView());
  }, []);

  /** The only writer. Remembering is not optional and not a caller's job. */
  const changeView = useCallback((next: AnalysisView) => {
    setView(next);
    saveAnalysisView(next);
  }, []);

  const player = useRef<ReplayPlayer | null>(null);
  const zoom = useRef(new SharedZoom());

  useEffect(() => {
    const node = document.getElementById(dataId);
    if (!node?.textContent) {
      setBroken(true);
      return;
    }
    try {
      const parsed = JSON.parse(node.textContent) as ReplayPayload;
      const built = parseReplay(parsed);
      player.current = new ReplayPlayer(built.durationMs);
      setPayload(parsed);
      setModel(built);
    } catch (error) {
      console.error('[analysis] the telemetry could not be read', error);
      setBroken(true);
    }
    return () => {
      player.current?.destroy();
      player.current = null;
    };
  }, [dataId]);

  useEffect(() => {
    const query = window.matchMedia('(max-width: 1023px)');
    const read = () => setNarrow(query.matches);
    read();
    query.addEventListener('change', read);
    return () => query.removeEventListener('change', read);
  }, []);

  // The zoom is chrome here: it moves when a drag ends, a handful of times a
  // minute, and what it changes is a label and a button. The CURSOR is what
  // moves ten times a second, and that never goes through React.
  const shared = zoom.current;
  useEffect(() => {
    setRange(shared.value);
    return shared.subscribe(setRange);
  }, [shared]);

  const panels = useMemo(() => chartPanels(copy), [copy]);
  const shown = useMemo<ChartPanel[]>(
    () => panels.filter((panel) => view.charts.includes(panel.id)),
    [panels, view.charts],
  );

  /** Every figure the record carries and the header did not print. Measured once
   *  per flight: it walks the full-rate columns. */
  const figures = useMemo(
    () => (payload && model ? measure(payload, model) : null),
    [payload, model],
  );

  /**
   * The four stick channels at FULL RATE (#256), built once per flight.
   *
   * Not read off `model.chart.series` like every other number on this screen:
   * that table is decimated to 2 Hz and the cursor runs at 10, which for a thumb
   * is the difference between a gesture and five copies of one position. See
   * `lib/replay/sticks.ts`.
   */
  const sticks = useMemo(
    () => (payload && model ? buildSticks(payload.series, model.n) : null),
    [payload, model],
  );

  /**
   * The event marks, in SECONDS, resolved once for the whole stack.
   *
   * Once and not per chart: the conversion is the same for six canvases, and a
   * fresh array per chart would tear every plot down on each render — the array
   * is an effect dependency in `Chart`.
   */
  const marks = useMemo<ChartEventMark[]>(
    () =>
      model
        ? notMedia(model.events).map((event) => ({
            tSec: event.t_ms / 1000,
            severity: event.severity,
          }))
        : [],
    [model],
  );
  /** The events the ruler draws: the record's, minus the photo and video marks,
   *  which `MediaRuler` draws on a lane of their own. */
  const rulerEvents = useMemo(() => (model ? notMedia(model.events) : []), [model]);

  /**
   * The rows of the readout: every series of every panel on screen, in order,
   * de-duplicated.
   *
   * De-duplicated because two panels can name the same column — the attitude and
   * the gimbal both draw a pitch — and a table printing it twice reads as two
   * measurements of two different things.
   */
  const readoutRows = useMemo<SeriesDef[]>(() => {
    const seen = new Set<string>();
    const rows: SeriesDef[] = [];
    for (const panel of shown) {
      for (const series of panel.series) {
        if (seen.has(series.key)) continue;
        // A column the log did not carry is not a row: an empty line in a table
        // of numbers reads as a reading of nothing, which is not what happened.
        if (model?.chart.series[series.key] === undefined) continue;
        seen.add(series.key);
        rows.push(series);
      }
    }
    return rows;
  }, [shown, model]);

  /**
   * THE STRETCH, AS A FILE, built here and not asked of the API.
   *
   * `GET /v1/flights/{id}/export.csv` takes no range, so asking it for one would
   * mean a new query parameter and a second code path through `flight_export.py`
   * for data this browser already holds in full and at full rate. See
   * `rangeCsv`, which also says why the separators are the machine's and not the
   * reader's.
   *
   * The object URL is revoked on the next frame rather than immediately: a
   * revoke in the same tick can beat the browser to the download on some
   * engines, and what is lost is a few kilobytes for one frame.
   */
  /**
   * THE CARD'S FILES (0155). The matcher saves and removes them; the model is
   * rebuilt around the new list so the ruler's lane, the cockpit's strip (on the
   * next open) and the viewer read one answer.
   */
  const onFiles = useCallback((files: CardFile[]) => {
    setModel((m) => (m ? withFiles(m, files) : m));
  }, []);

  /** The viewer over the card's PHOTOS, opened from the ruler's third lane. */
  const [viewAt, setViewAt] = useState<number | null>(null);
  const cardPhotos = useMemo<PhotoMark[]>(
    () => (model ? model.photos.filter((p) => p.source === 'card') : []),
    [model],
  );
  const openFile = useCallback(
    (file: CardFile) => {
      const at = cardPhotos.findIndex((p) => p.mediaId === file.id);
      if (at >= 0) setViewAt(at);
    },
    [cardPhotos],
  );
  const removeCardPhoto = useCallback(
    async (mark: PhotoMark): Promise<string | null> => {
      if (!mark.mediaId) return mediaCopy.removeFailed;
      try {
        const res = await fetch(studioMediaAddress(flightId, mark.mediaId), { method: 'DELETE' });
        if (!res.ok && res.status !== 404) return mediaCopy.removeFailed;
      } catch {
        return mediaCopy.removeFailed;
      }
      setModel((m) =>
        m
          ? withFiles(
              m,
              m.media.files.filter((f) => f.id !== mark.mediaId),
            )
          : m,
      );
      setViewAt(null);
      return null;
    },
    [flightId, mediaCopy.removeFailed],
  );

  const exportRange = useCallback(() => {
    if (!payload || !model) return;
    const fromMs = range ? Math.round(range[0] * 1000) : 0;
    const toMs = range ? Math.round(range[1] * 1000) : model.durationMs;
    const blob = new Blob([rangeCsv(payload, model, fromMs, toMs)], {
      type: 'text/csv;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = rangeFilename(model.flight.flown_on, flightId, fromMs, toMs);
    anchor.click();
    requestAnimationFrame(() => URL.revokeObjectURL(url));
  }, [payload, model, range, flightId]);

  if (broken) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <div className="max-w-[52ch] rounded-lg border border-dashed border-border p-6">
          <h2 className="font-display text-lg text-foreground">{copy.brokenTitle}</h2>
          <p className="mt-2 text-sm text-muted-foreground">{copy.brokenBody}</p>
        </div>
      </div>
    );
  }

  if (!model || !payload || !player.current || !figures) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <p className="text-sm text-muted-foreground">{copy.loading}</p>
      </div>
    );
  }

  const active = player.current;
  const height = CHART_PIXELS[view.size];
  const button =
    'shrink-0 whitespace-nowrap rounded-md border border-control-border px-2 py-1 text-[11px] text-foreground hover:bg-control';

  const rangeText = range
    ? `${clock(range[0] * 1000)} – ${clock(range[1] * 1000)}`
    : `${clock(0)} – ${clock(model.durationMs)}`;

  const toolbar = (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-3 py-2 md:px-4">
      <a href={replayHref} className={cn('shrink-0', studioButtonVariants({ variant: 'row' }))}>
        {analysis.backToReplay}
      </a>
      {/* The 3D view is an ACTION, so it is framed and in ink, right next to the
          way back: as a grey chip at the end of the toolbar the owner could not
          find it on a 4K screen (2026-09-23). Filled while it is on. */}
      {can3d && (
        <button
          type="button"
          aria-pressed={show3d}
          onClick={() => setShow3d(!show3d)}
          className={cn(
            studioButtonVariants({ variant: show3d ? 'default' : 'row' }),
            'hidden shrink-0 md:inline-flex',
          )}
          data-flight3d-toggle
        >
          <Box aria-hidden="true" className="size-3.5" />
          {flight3d.toggle}
        </button>
      )}
      <span className="text-meta text-muted-foreground">{analysis.rangeLabel}</span>
      <span className="font-mono text-xs text-foreground">{rangeText}</span>
      <button type="button" className={button} onClick={() => zoom.current.set(null)}>
        {copy.resetZoom}
      </button>
      <button type="button" className={button} onClick={exportRange}>
        {analysis.exportRange}
      </button>

      {/* A `<fieldset>` and not a `role="group"`: the element the platform already
          has, with its label as a `<legend>` the eye does not need. */}
      <fieldset className="flex items-center gap-1 border-0 p-0">
        <legend className="sr-only">{analysis.sizeLabel}</legend>
        {CHART_SIZES.map((size) => (
          <button
            key={size}
            type="button"
            aria-pressed={view.size === size}
            onClick={() => changeView({ ...view, size })}
            className={`shrink-0 rounded-md border border-border px-2 py-1 text-[11px] ${
              view.size === size ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
            }`}
          >
            {analysis.sizes[size as ChartSize]}
          </button>
        ))}
      </fieldset>

      <button
        type="button"
        aria-pressed={view.readout}
        onClick={() => changeView({ ...view, readout: !view.readout })}
        className={`shrink-0 rounded-md border border-border px-2 py-1 text-[11px] ${
          view.readout ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
        }`}
      >
        {analysis.readoutToggle}
      </button>

      <span className="ml-auto flex items-center gap-2">
        <span className="hidden text-[11px] text-muted-foreground xl:inline">
          {analysis.zoomHint}
        </span>
        <ChartPicker
          copy={copy}
          panels={panels}
          charts={view.charts}
          defaults={ANALYSIS_DEFAULT_CHARTS}
          onChange={(charts) => changeView({ ...view, charts })}
        />
      </span>
    </div>
  );

  const stack =
    shown.length === 0 ? (
      <p className="px-3 py-10 text-center text-xs text-muted-foreground">
        {copy.chartPickerEmpty}
      </p>
    ) : (
      <div className="flex flex-col gap-3 p-3 md:px-4">
        {shown.map((panel) => (
          <Chart
            key={panel.id}
            title={panel.title}
            model={model}
            player={active}
            zoom={zoom.current}
            series={panel.series}
            missingLabel={copy.seriesMissing}
            locale={numbers}
            absent={copy.unknownValue}
            height={height}
            events={marks}
            alignAxes
          />
        ))}
      </div>
    );

  const ruler = (
    <EventRuler
      model={model}
      player={active}
      zoom={zoom.current}
      copy={copy}
      analysis={analysis}
      events={rulerEvents}
    />
  );

  /**
   * THE PHOTOS AND THE VIDEOS (2026-10-01), above the events and on the same
   * axis: what the camera did, then what the record noted, then the graphs. A
   * record that marked neither still gets the line that says so — «no photos»
   * is an answer to the question somebody opening a flight usually asks first.
   */
  const mediaRuler = (
    <MediaRuler
      media={model.media}
      durationMs={model.durationMs}
      player={active}
      zoom={zoom.current}
      copy={mediaCopy}
      locale={numbers}
      onOpenFile={openFile}
    >
      <CardMatcher
        model={model}
        flightId={flightId}
        copy={mediaCopy}
        locale={numbers}
        onFiles={onFiles}
      />
    </MediaRuler>
  );

  /**
   * THE FLIGHT IN 3D (#303), at the top of the graph column and only when opened.
   * Above the ruler because it answers «where» for the stretch the graphs below
   * answer «how much» about, on the same cursor.
   */
  const scene =
    can3d && show3d && flight3dNotice ? (
      <PlanNoticeCard notice={flight3dNotice} className="mx-3 mt-3 md:mx-4" />
    ) : can3d && show3d ? (
      <FlightScene3D
        model={model}
        player={active}
        flightId={flightId}
        aircraft={aircraft3d}
        media={mediaCopy}
        copy={flight3d}
        scene3d={scene3d}
        model3d={copy.model3d}
        locale={locale}
        numbers={numbers}
      />
    ) : null;

  /**
   * THE TWO STICKS, at the top of the readout column and NOT among the graphs.
   *
   * That column is the one that answers «what did it read at 6:38» — it is where
   * the reader already is when they need to know what the pilot was doing, and
   * it follows the same cursor and the same zoom as the table under it. Drawn
   * large on a wide screen, because this is the screen that exists so a stretch
   * can actually be read (#254), and because there is a 22 rem column to draw it
   * in.
   *
   * ON A PHONE IT IS THE SMALL ONE, and that is a measurement: there the readout
   * is a sticky box capped at 30 vh so the graphs stay reachable — 244 px at
   * 375×812 — and the large instrument is about 230 px of that, i.e. the table
   * it sits on top of. The small one wraps to two lines and takes 112, which
   * leaves the table its own scroll underneath.
   *
   * It is drawn even when the log carries no stick columns: this screen has no
   * layer panel, so there is no switch that could be hiding it, and the
   * instrument saying «this log does not carry the sticks» is the answer to a
   * question somebody just asked.
   */
  const gauges = sticks ? (
    <div className="shrink-0 border-b border-border px-3 py-3">
      <StickGauges
        model={model}
        player={active}
        sticks={sticks}
        copy={copy}
        locale={numbers}
        absent={copy.unknownValue}
        mode={view.stickMode}
        onModeChange={(stickMode) => changeView({ ...view, stickMode })}
        size={narrow ? 'small' : 'large'}
      />
    </div>
  ) : null;

  /**
   * THE AIRCRAFT IN 3D, large, wearing the attitude at the cursor (2026-09-20).
   *
   * The owner, with the cockpit's 64 px thumbnail in front of him: «sería
   * interesante que se viera en el análisis completo también porque hay más
   * detalles y que se ve más grande». `AircraftView`'s large size was written
   * for this screen and mounted nowhere.
   *
   * It goes at the TOP of the readout column, above the sticks, and not among
   * the graphs: that column is the one that answers «what was it doing at 6:38»
   * — the sticks say what the pilot did, this says what the aircraft did, the
   * table says what it read — and it is sticky, so the body stays in view while
   * the reader scrolls a stretch of graphs. Among the graphs it would scroll
   * away exactly when it is being looked at.
   *
   * ON A PHONE it goes ABOVE the ruler, in the flow: the sticky readout there is
   * capped at 30 vh so the graphs stay reachable, and a 3D box does not fit in
   * that. Gated the same way as the cockpit's: an attitude in the log and a
   * model of this airframe. There is no layer switch on this screen (the
   * header says why), so the box is either drawn or not there.
   */
  const aircraft =
    model.hasAttitude && aircraft3d ? (
      <div className="shrink-0 border-b border-border px-3 py-3">
        <AircraftView
          model={model}
          player={active}
          aircraft={aircraft3d}
          copy={copy.model3d}
          size="large"
        />
      </div>
    ) : null;

  const readout = (
    <div className="flex h-full min-h-0 flex-col">
      {narrow ? null : aircraft}
      {gauges}
      <div className="min-h-0 flex-1">
        <CursorReadout
          model={model}
          player={active}
          zoom={zoom.current}
          rows={readoutRows}
          copy={analysis}
          locale={numbers}
          absent={copy.unknownValue}
        />
      </div>
    </div>
  );

  return (
    // The whole column scrolls, unlike the cockpit: this is a document to read
    // down, not an instrument panel where everything has to stay put. The cursor
    // is pinned to the bottom of the viewport so a stretch can be picked without
    // scrolling back up for it.
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <FlightFigures
          figures={figures}
          flight={model.flight}
          copy={analysis}
          replay={copy}
          locale={numbers}
          absent={copy.unknownValue}
          modes
        />
        {toolbar}

        {narrow ? (
          <div className="flex flex-col">
            {/* On a phone the readout goes ABOVE the stack and sticks: the graphs
                are what the finger is on, so a table underneath them would be a
                table nobody sees while dragging. */}
            {view.readout && (
              /* `overflow-hidden` beside the `max-h` and it is not decoration: a
                 `max-h` on its own clips NOTHING without it, so the table spilled
                 over the graphs — measured with `elementFromPoint`, which came
                 back a cell of this table where the plot area is. The inner
                 scroll of `CursorReadout` only bounds itself once this box does. */
              <div className="sticky top-0 z-10 max-h-[30vh] overflow-hidden border-b border-border bg-card">
                {readout}
              </div>
            )}
            {aircraft}
            {scene}
            {mediaRuler}
            {ruler}
            {stack}
          </div>
        ) : (
          <div className="flex flex-row items-start">
            {/* THE RULER GOES INSIDE THE GRAPH COLUMN and not across the page,
                and that is not a layout preference: it is what makes it line up.
                Measured with the readout open at 1440 px — a ruler spanning the
                whole width ended 417 px past the plot area, so 6:38 sat a
                centimetre and a half from the notch drawn under it. See
                `PLOT_INSET`. */}
            <div className="min-w-0 flex-1">
              {scene}
              {mediaRuler}
              {ruler}
              {stack}
            </div>
            {view.readout && (
              <aside className="sticky top-0 max-h-[calc(100vh-12rem)] w-[22rem] shrink-0 overflow-hidden border-l border-border bg-card xl:w-[26rem]">
                {readout}
              </aside>
            )}
          </div>
        )}
      </div>

      <div className="sticky bottom-0 z-20 shadow-[0_-6px_16px_-12px_rgba(0,0,0,.5)]">
        <Scrubber model={model} player={active} copy={copy} cornerReserved showMedia />
      </div>

      {viewAt !== null && cardPhotos.length > 0 && (
        <PhotoViewer
          copy={copy.photos}
          marks={cardPhotos}
          at={Math.min(viewAt, cardPhotos.length - 1)}
          onAt={setViewAt}
          onClose={() => setViewAt(null)}
          model={model}
          locale={numbers}
          absent={copy.unknownValue}
          remove={{
            copy: {
              action: mediaCopy.remove,
              body: mediaCopy.removeOneBody,
              confirm: mediaCopy.removeOneConfirm,
              cancel: mediaCopy.cancel,
            },
            run: removeCardPhoto,
          }}
        />
      )}
    </div>
  );
}
