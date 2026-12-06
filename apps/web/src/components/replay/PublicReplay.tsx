// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, numberLocale } from '@numbers';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Chart from '@/components/replay/Chart';
import FlightMap from '@/components/replay/FlightMap';
import PhotoStrip from '@/components/replay/PhotoStrip';
import PhotoViewer from '@/components/replay/PhotoViewer';
import Scrubber from '@/components/replay/Scrubber';
import StickGauges from '@/components/replay/StickGauges';
import type { FlightShareMessages, ReplayMessages } from '@/lib/i18n/messages';
import { type ChartPanel, chartPanels } from '@/lib/replay/charts';
import { label } from '@/lib/replay/dji';
import { indexAt, parseReplay, type ReplayModel, SharedZoom } from '@/lib/replay/model';
import { ReplayPlayer } from '@/lib/replay/player';
import { buildSticks, type StickTable } from '@/lib/replay/sticks';
import type { ReplayPayload } from '@/lib/replay/types';
import { defaultView, type ReplayView } from '@/lib/replay/view';

/**
 * THE OTHER END OF A SHARED LINK (issue #248): a flight, and nothing else.
 *
 * ## It is the studio's screen with three quarters taken OUT, and that is a
 * decision rather than a subset
 *
 * The map, the cursor and the basic charts are the same components the studio
 * uses — one implementation, so a fix to the map reaches both. What is not here
 * is not hidden by CSS and is not fetched and dropped: the payload the API
 * serves this page is a REDUCED `replay.v1`, so there is no pilot name, no
 * serial, no paperwork and no crossing anywhere in the document. A page that
 * omitted them client-side would be a page that had them.
 *
 * ## THREE charts and not ten
 *
 * Height, speed and battery: what somebody who was not there can read. The
 * picker, the layer preferences and the shared zoom of ten panels are the
 * cockpit's, and a stranger has nothing to remember between visits — which is
 * also why the view is held in memory and NEVER written to storage. A public
 * page that leaves preferences behind in somebody's browser is a public page
 * that tracks.
 *
 * ## It rules on nothing (#223)
 *
 * Every height is above the TAKE-OFF point and the page says so, exactly as the
 * studio's does. Nothing here says whether the flight was one thing or another.
 */

interface Props {
  copy: ReplayMessages;
  share: FlightShareMessages;
  locale: string;
  /** The id of the `<script type="application/json">` the page wrote. */
  dataId: string;
}

/** The line under a live figure. Written by hand, never re-rendered — the same
 *  trade the studio's screen makes, and for the same reason: this updates ten
 *  times a second and a React state would re-render the page around it. */
function Figure({ name, node }: { name: string; node: (el: HTMLSpanElement | null) => void }) {
  return (
    <div className="flex flex-col">
      <span className="text-meta text-muted-foreground">{name}</span>
      <span ref={node} className="font-mono text-sm text-foreground">
        —
      </span>
    </div>
  );
}

/** What a visitor can read off a track. See the header. */
const PUBLIC_CHARTS = new Set(['height', 'speed', 'battery']);

export default function PublicReplay({ copy, share, locale, dataId }: Props) {
  const [model, setModel] = useState<ReplayModel | null>(null);
  /** The four stick channels at full rate, when the shared payload carries them
   *  (#256). The API decides what a link carries; this never asks for more. */
  const [sticks, setSticks] = useState<StickTable | null>(null);
  const [broken, setBroken] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const figures = useRef<Record<string, HTMLSpanElement | null>>({});
  const numbers = numberLocale(locale);
  const player = useRef<ReplayPlayer | null>(null);
  const zoom = useRef(new SharedZoom());

  /** In memory and never in storage. See the header. */
  const [view, setView] = useState<ReplayView>(defaultView);
  const changeView = useCallback((next: ReplayView) => setView(next), []);
  /**
   * The photo viewer (issue #246), open on the same terms as the studio's.
   *
   * It exists here at all only because the link's author ticked «con las fotos»:
   * without that flag the API sends no photo rows, so `model.photos` is empty,
   * the strip renders nothing and the map draws no marks. Nothing on this page
   * asks for more than the payload carries.
   */
  const [photoAt, setPhotoAt] = useState<number | null>(null);
  const openPhoto = useCallback((at: number) => setPhotoAt(at), []);
  const closePhoto = useCallback(() => setPhotoAt(null), []);

  useEffect(() => {
    const node = document.getElementById(dataId);
    if (!node?.textContent) {
      setBroken(true);
      return;
    }
    try {
      const payload = JSON.parse(node.textContent) as ReplayPayload;
      const parsed = parseReplay(payload);
      player.current = new ReplayPlayer(parsed.durationMs);
      setSticks(buildSticks(payload.series, parsed.n));
      setModel(parsed);
    } catch (error) {
      // Loud where somebody can act on it, and a plain sentence on screen. A
      // contract that moved underneath must not paint an empty map.
      console.error('[replay] the shared telemetry could not be read', error);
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

  useEffect(() => {
    const active = player.current;
    if (!model || !active) return;
    const write = (key: string, text: string) => {
      const node = figures.current[key];
      if (node) node.textContent = text;
    };
    return active.subscribe((tMs: number) => {
      const i = indexAt(model, tMs);
      write('height', `${formatDecimals(model.height[i], 0, copy.unknownValue, numbers)} m`);
      write(
        'speed',
        `${formatDecimals(model.speed[i] === null ? null : model.speed[i] * 3.6, 1, copy.unknownValue, numbers)} km/h`,
      );
      write('battery', `${formatDecimals(model.battery[i], 0, copy.unknownValue, numbers)} %`);
      write('mode', label(copy.modes, model.modeCode(i)) || copy.unknownValue);
    });
  }, [model, copy, numbers]);

  const panels = useMemo<ChartPanel[]>(
    () => chartPanels(copy).filter((panel) => PUBLIC_CHARTS.has(panel.id)),
    [copy],
  );

  if (broken) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <div className="max-w-[52ch] rounded-lg border border-dashed border-border p-6">
          <h2 className="font-display text-lg text-foreground">{share.public.brokenTitle}</h2>
          <p className="mt-2 text-sm text-muted-foreground">{share.public.brokenBody}</p>
        </div>
      </div>
    );
  }

  if (!model || !player.current) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <p className="text-sm text-muted-foreground">{copy.loading}</p>
      </div>
    );
  }

  const clock = player.current;

  const mapPane = (
    <section className="relative min-h-0 flex-1 overflow-hidden">
      <h2 className="sr-only">{copy.mapHeading}</h2>
      <FlightMap
        aircraft3dAvailable={false}
        model={model}
        player={clock}
        copy={copy}
        locale={locale}
        numbers={numbers}
        view={view}
        onViewChange={changeView}
        /* No crossing on this page, and it is not a failure: `null` is what the
           map draws when nobody has crossed the flight, and here nobody ever
           will — the context is the studio's and does not travel with a link. */
        context={null}
        /* The pilot's layer is switched off unless the payload actually carries
           the series, which it only does when the person who made the link
           ticked it. Belt and braces: the API decides, and this never asks for a
           layer the model has no data for. */
        pilotGone={model.pilot === null}
        onPhoto={openPhoto}
      />
    </section>
  );

  const liveFigures = (
    <div className="flex shrink-0 flex-wrap items-end gap-x-6 gap-y-2 border-t border-border bg-card px-3 py-2 md:px-4">
      <Figure
        name={copy.liveHeight}
        node={(el) => {
          figures.current.height = el;
        }}
      />
      <Figure
        name={copy.liveSpeed}
        node={(el) => {
          figures.current.speed = el;
        }}
      />
      <Figure
        name={copy.liveBattery}
        node={(el) => {
          figures.current.battery = el;
        }}
      />
      <Figure
        name={copy.liveMode}
        node={(el) => {
          figures.current.mode = el;
        }}
      />
      {/* The same instrument the studio draws, when the shared record carries the
          channels (#256). Silent when it does not: a visitor cannot fix a log,
          so a sentence about a missing series is one more thing on a page that
          exists to show a flight. The studio's own screens say it, where whoever
          can act on it is looking. */}
      {view.layers.sticks && sticks?.present && (
        <div className="min-w-0">
          <StickGauges
            model={model}
            player={clock}
            sticks={sticks}
            copy={copy}
            locale={numbers}
            absent={copy.unknownValue}
            mode={view.stickMode}
            onModeChange={(stickMode) => changeView({ ...view, stickMode })}
            size="small"
          />
        </div>
      )}
    </div>
  );

  const chartOf = (chart: ChartPanel, height: number) => (
    <Chart
      key={chart.id}
      title={chart.title}
      model={model}
      player={clock}
      zoom={zoom.current}
      series={chart.series}
      missingLabel={copy.seriesMissing}
      locale={numbers}
      absent={copy.unknownValue}
      height={height}
    />
  );

  return (
    <div
      className={`flex min-h-0 flex-1 flex-col ${narrow ? 'overflow-y-auto' : 'overflow-hidden'}`}
    >
      {narrow ? (
        <div className="flex flex-col">
          {/* `flex flex-col` and NOT a bare block: `mapPane` is a `flex-1`
              section whose only child is `absolute inset-0`, so in a block
              parent it computes to ZERO height and clips the canvas away with
              nothing on screen saying why. The studio's screen writes the same
              trap down at 375 px. */}
          <div className="flex h-[45vh] min-h-[14rem] shrink-0 flex-col">{mapPane}</div>
          {liveFigures}
          <div className="flex flex-col gap-2 p-3">
            {panels.map((chart) => chartOf(chart, 150))}
          </div>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-row">
          <div className="flex min-h-0 flex-1 flex-col">
            {mapPane}
            {liveFigures}
          </div>
          <aside className="flex w-[340px] shrink-0 flex-col gap-2 overflow-y-auto border-l border-border bg-card p-2 xl:w-[380px]">
            {panels.map((chart) => chartOf(chart, 130))}
          </aside>
        </div>
      )}

      <div
        className={narrow ? 'sticky bottom-0 z-20 shadow-[0_-6px_16px_-12px_rgba(0,0,0,.5)]' : ''}
      >
        <PhotoStrip copy={copy.photos} marks={model.photos} player={clock} onOpen={openPhoto} />
        <Scrubber model={model} player={clock} copy={copy} />
      </div>

      {photoAt !== null && (
        <PhotoViewer
          copy={copy.photos}
          marks={model.photos}
          at={photoAt}
          onAt={setPhotoAt}
          onClose={closePhoto}
          model={model}
          locale={numbers}
          absent={copy.unknownValue}
        />
      )}
    </div>
  );
}
