// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, numberLocale } from '@numbers';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import AircraftView from '@/components/replay/AircraftView';
import Chart, { type ChartReference } from '@/components/replay/Chart';
import ChartPicker from '@/components/replay/ChartPicker';
import ContextPanel from '@/components/replay/ContextPanel';
import EventList from '@/components/replay/EventList';
import ExportMenu from '@/components/replay/ExportMenu';
import FlightFigures from '@/components/replay/FlightFigures';
import FlightIdentity from '@/components/replay/FlightIdentity';
import FlightMap from '@/components/replay/FlightMap';
import PhotoStrip from '@/components/replay/PhotoStrip';
import PhotoViewer from '@/components/replay/PhotoViewer';
import Scrubber from '@/components/replay/Scrubber';
import ShareDialog from '@/components/replay/ShareDialog';
import StickGauges from '@/components/replay/StickGauges';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { Locale } from '@/lib/i18n';
import type {
  FlightAnalysisMessages,
  FlightExportMessages,
  FlightShareMessages,
  ReplayMessages,
} from '@/lib/i18n/messages';
import { studioMediaAddress } from '@/lib/replay/addresses';
import { measure, type RecordFigures } from '@/lib/replay/analysis';
import { type ChartPanel, chartPanels } from '@/lib/replay/charts';
import { aboveLimit, type FlightContext, type FlightPapers } from '@/lib/replay/context';
import { seriesAddress } from '@/lib/replay/deletions';
import { label } from '@/lib/replay/dji';
import { indexAt, parseReplay, type ReplayModel, SharedZoom, withFiles } from '@/lib/replay/model';
import type { PhotoMark } from '@/lib/replay/photos';
import { ReplayPlayer } from '@/lib/replay/player';
import { buildSticks, type StickTable } from '@/lib/replay/sticks';
import type { ReplayPayload } from '@/lib/replay/types';
import {
  DEFAULT_CHARTS,
  defaultView,
  loadView,
  type ReplayView,
  saveView,
} from '@/lib/replay/view';

/**
 * THE BLACK BOX: the screen where time is in charge (issue #243).
 *
 * Dragging the cursor moves the aircraft on the 3D map, the vertical line in
 * every chart and the highlighted event; hovering a chart moves everything
 * else. That is the whole product of this screen, and it is why the clock is an
 * observable rather than React state — see `lib/replay/player.ts`.
 *
 * ## The payload does NOT travel as a property
 *
 * `replay.v1` is 1,6 MB of JSON. As an island property it would be JSON
 * stringified, HTML-escaped and re-parsed inside an `astro-island` attribute;
 * as a `<script type="application/json">` written by the page it is the same
 * bytes with no escaping and one `JSON.parse`. The page owns the fetch — the
 * browser holds no API token, and never has — and this reads what the page
 * left in the document.
 *
 * ## Two layouts, ONE set of components
 *
 * On a phone the map is on top, the scrubber is pinned at the bottom and the
 * charts live in tabs; on a desktop everything is visible at once. It is the
 * same tree either way, with one difference that is not cosmetic: **when the
 * screen is narrow only the ACTIVE chart is mounted.** A uPlot instance in a
 * hidden box has zero width and comes back mis-sized, and ten of them are ten
 * canvases painting for nobody.
 *
 * ## THE VIEW LIVES HERE, and it is one document
 *
 * The map's six layers, the colouring of the track, the line width and WHICH of
 * the ten chart panels are on screen are one preference, remembered per viewer in
 * their own browser (`lib/replay/view.ts`). It is owned here and handed down
 * because two consumers read it — the map and the chart column — and a preference
 * split in two is a preference that half-saves. Every change goes through
 * `changeView`, which is the only writer: that is what makes «it is remembered»
 * true for a switch nobody thought about.
 *
 * ## THE CONTEXT SITS BESIDE THE EVENTS, and it is a tab in both layouts (#244)
 *
 * The crossing with the catalogue, ENAIRE, MITECO, the AIS and the archive is not
 * a function of the cursor: it is about the flight, so it does not belong in the
 * column that moves. It shares the bottom box of the aside with the event
 * timeline, behind two tabs, and on a phone it is one more entry in the strip
 * that already carries the charts and the events — ONE tab list per layout, so
 * there is one thing to learn. `events` stays the tab the screen opens on: this
 * panel is new and nothing that was already on screen goes behind a click for it.
 *
 * ## What this screen never says
 *
 * Not a sentence here rules on whether a flight was allowed (#223). It shows
 * what the log recorded, names its own gaps, and leaves the verdict to whoever
 * signs it. Every height is above the TAKE-OFF point and says so (ADR-026). The
 * context panel is held to the same line one floor down: it prints the limit our
 * catalogue gives and the height the log measured, and stops there.
 */

/**
 * The three facts a PERSON wrote on this flight, as the row holds them.
 *
 * They arrive as a property and not inside the payload, and that is the whole
 * point: `replay.v1` is what the aircraft measured, and these live on `flights`
 * (migration 0106). A payload that carried them would be a second copy of a row
 * the logbook also edits, free to drift the moment somebody renames a flight
 * there. Three short strings are a perfectly good island property — it is the
 * 1,6 MB of telemetry that could not be one.
 */
export interface FlightIdentityFacts {
  /**
   * The id of the ROW, taken from the address and never from the payload.
   *
   * They are the same identifier in production and they are NOT under
   * `?fixture=1`, which is what found this: the fixture carries the reference
   * flight's own id, so an editor that wrote to `payload.flight.id` was renaming
   * a flight that is not the one on screen — a 404 in development and, the day
   * the two ever diverged for another reason, a silent write to the wrong row.
   * The address is what the reader is looking at.
   */
  id: string;
  name: string | null;
  /** `#rrggbb`, already checked by `flightLabel` before it got here. */
  color: string | null;
  notes: string | null;
}

interface Props {
  /** The 3D model of this flight's airframe, resolved on the server against
   *  the catalogue (issue #273). `null` is the normal case: no panel. */
  aircraft3d: AircraftModel3D | null;
  copy: ReplayMessages;
  /** The site's locale, for the number convention, for MapLibre's controls and
   *  —since #248— for the expiry dates of the share panel. It is typed as the
   *  catalogue's `Locale` and no longer as a bare string: the three consumers
   *  below all take that, and a cast at one of the call sites would be this file
   *  asserting something the page already knows. */
  locale: Locale;
  /** The id of the `<script type="application/json">` the page wrote. */
  dataId: string;
  identity: FlightIdentityFacts;
  /**
   * The crossing and the paperwork (issue #244), already read through
   * `lib/replay/context.ts` by the page.
   *
   * They travel as ISLAND PROPERTIES and not as a second `<script>` like the
   * telemetry, and the difference is two orders of magnitude: the context and the
   * papers are a few kilobytes of JSON between them, against 1,6 MB of samples.
   * The reason that mattered for the telemetry — escaping and re-parsing inside an
   * `astro-island` attribute — costs nothing at this size.
   *
   * `null` means «nobody has crossed this flight yet», which is a state the panel
   * has words and a button for. It is not an error.
   */
  context: FlightContext | null;
  papers: FlightPapers | null;
  /** The flight's own date, written in this reader's convention by the page. Every
   *  document standing is printed beside it — see `PapersBlock`. */
  flightDateText: string;
  /** True when the page's own POST asking for a recompute came back a failure. */
  recomputeFailed?: boolean;
  /**
   * SHARING AND EXPORTING (issue #248), and OPENING A REPORT FROM AN EVENT
   * (#239's hook into the black box).
   *
   * Three blocks of words handed down as properties, like everything else on
   * this screen: an island that imports the catalogue drags both languages of
   * every page into the browser bundle, which is measured and written down in
   * `messages.ts`.
   */
  share: FlightShareMessages;
  exportCopy: FlightExportMessages;
  /** The two words the event timeline needs to offer a report. */
  occurrence: { action: string; hint: string };
  /**
   * THE WAY INTO THE ANALYSIS VIEW (issue #254), and the figures it shares.
   *
   * The graphs beside the map are ~110 px tall, which is a strip chart: the
   * owner's own sentence is that reading an incident here is impossible. The
   * analysis screen is the same record at full width and it lives at its own
   * address, so this row carries the link to it — beside exporting and sharing,
   * because the three are what somebody does with a flight rather than to the
   * instant the cursor is on.
   *
   * The block of copy travels as a property like every other one: an island that
   * imports the catalogue drags both languages of every page into the browser
   * bundle, which is measured in `messages.ts`.
   */
  analysis: FlightAnalysisMessages;
  analysisHref: string;
}

/** The line under a live figure. Written by hand, never re-rendered. */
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

export default function ReplayScreen({
  aircraft3d,
  copy,
  locale,
  dataId,
  identity,
  context,
  papers,
  flightDateText,
  recomputeFailed = false,
  share,
  exportCopy,
  occurrence,
  analysis,
  analysisHref,
}: Props) {
  const [model, setModel] = useState<ReplayModel | null>(null);
  /**
   * The record-wide figures the header did not have (#254).
   *
   * Worked out HERE, from the payload this island already parses, and not read
   * from a property: they are measured over the FULL-RATE columns, which only
   * exist inside this component — the page holds the JSON but the model is built
   * here. `lib/replay/analysis.ts` is the one place they are computed, and the
   * analysis screen calls the same function.
   */
  const [recordSummary, setRecordSummary] = useState<RecordFigures | null>(null);
  /**
   * The four stick channels at FULL RATE (#256).
   *
   * Built here and not read off `model.chart.series`, which is the table every
   * other number on this screen comes from: the chart is decimated to 2 Hz and
   * the cursor runs at 10, and for a thumb those are not the same picture — the
   * instrument's trail is «the last five ticks», which over a 2 Hz table is one
   * position repeated five times. `lib/replay/sticks.ts` writes down what it
   * costs (69 KB on the reference record, built once).
   */
  const [sticks, setSticks] = useState<StickTable | null>(null);
  const [broken, setBroken] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const [pilotGone, setPilotGone] = useState(false);
  const figures = useRef<Record<string, HTMLSpanElement | null>>({});
  const numbers = numberLocale(locale);

  /**
   * The remembered view.
   *
   * It starts at the DEFAULT and is replaced by what storage holds in an effect,
   * not read inline. `localStorage` does not exist while Astro renders this
   * island on the server, and a `useState(loadView())` would throw there — and,
   * where it did not, would hand the server and the client two different first
   * renders, which is a hydration mismatch React repairs by throwing the server's
   * markup away.
   */
  const [view, setView] = useState<ReplayView>(defaultView);
  useEffect(() => {
    setView(loadView());
  }, []);

  /** The only writer. Remembering is not optional and not a caller's job. */
  const changeView = useCallback((next: ReplayView) => {
    setView(next);
    saveView(next);
  }, []);

  const [tab, setTab] = useState<string>('height');
  /**
   * Which of the two the aside's bottom box shows on a WIDE screen.
   *
   * It is state and not part of the remembered view on purpose: the view holds
   * what somebody reads on every flight —which layers, which panels— and this is
   * where they are looking right now on this one. Persisting it would mean opening
   * the next flight with the timeline hidden because of a question asked about the
   * previous one.
   */
  const [asideTab, setAsideTab] = useState<'events' | 'context'>('events');

  // The player and the shared zoom outlive every render and must never be
  // rebuilt: a second player would leave the first one ticking.
  const player = useRef<ReplayPlayer | null>(null);
  const zoom = useRef(new SharedZoom());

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
      setRecordSummary(measure(payload, parsed));
      setSticks(buildSticks(payload.series, parsed.n));
      setModel(parsed);
    } catch (error) {
      // Loud where somebody can act on it, and a plain message on screen. A
      // contract that moved underneath must not paint an empty map.
      console.error('[replay] the telemetry could not be read', error);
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

  // --- The live figures beside the cursor ---------------------------------
  useEffect(() => {
    const active = player.current;
    if (!model || !active) return;
    const write = (key: string, text: string) => {
      const node = figures.current[key];
      if (node) node.textContent = text;
    };
    const paint = (tMs: number) => {
      const i = indexAt(model, tMs);
      write('height', `${formatDecimals(model.height[i], 0, copy.unknownValue, numbers)} m`);
      write(
        'speed',
        `${formatDecimals(model.speed[i] === null ? null : model.speed[i] * 3.6, 1, copy.unknownValue, numbers)} km/h`,
      );
      write('battery', `${formatDecimals(model.battery[i], 0, copy.unknownValue, numbers)} %`);
      write('mode', label(copy.modes, model.modeCode(i)) || copy.unknownValue);
      if (model.homeDistance) {
        write('home', `${formatDecimals(model.homeDistance[i], 0, copy.unknownValue, numbers)} m`);
      }
      // `!pilotGone` and not just `model.pilotDistance`: the array is still in
      // memory after the series has been deleted on the server, and the figure it
      // feeds is no longer mounted. Reading it here would keep a deleted fact
      // alive in the hot path — quietly, which is the worst way.
      if (model.pilotDistance && !pilotGone) {
        write(
          'pilot',
          `${formatDecimals(model.pilotDistance[i], 0, copy.unknownValue, numbers)} m`,
        );
      }
    };
    return active.subscribe(paint);
  }, [model, copy, numbers, pilotGone]);

  /** The ten panels, resolved once against this reader's copy. */
  const panels = useMemo(() => chartPanels(copy), [copy]);
  /** The ones this reader asked to see, in the catalogue's order. */
  const shown = useMemo<ChartPanel[]>(
    () => panels.filter((panel) => view.charts.includes(panel.id)),
    [panels, view.charts],
  );

  // A tab that names a chart the reader has just closed would leave the phone
  // showing nothing at all, so it falls back to the first one still open — and to
  // the events when there is none.
  useEffect(() => {
    // The two tabs that are not charts are exempt: they name no panel, so a reader
    // who closes every chart while reading the context must not be dragged out of
    // it. Missing this for `context` would have made the panel unreachable exactly
    // for whoever had closed the five graphs.
    if (tab === 'events' || tab === 'context') return;
    if (!shown.some((panel) => panel.id === tab)) {
      setTab(shown[0]?.id ?? 'events');
    }
  }, [shown, tab]);

  /**
   * Which photo the viewer is showing, as an index into `model.photos`, or
   * `null` when it is closed (issue #246).
   *
   * It is React state and it is allowed to be, unlike everything else on this
   * screen: it changes when somebody clicks, not ten times a second, and the
   * viewer is a full-screen overlay — a re-render of the cockpit behind it is
   * one paint of a tree nobody is looking at.
   */
  const [photoAt, setPhotoAt] = useState<number | null>(null);
  const openPhoto = useCallback((at: number) => setPhotoAt(at), []);
  const closePhoto = useCallback(() => setPhotoAt(null), []);
  const onSeek = useCallback((tMs: number) => player.current?.seek(tMs), []);
  const onPilotDeleted = useCallback(() => setPilotGone(true), []);
  // The photos are part of the model: emptying them drops the strip, the marks
  // and the viewer at once, which is what «gone» has to mean on this screen.
  // The RECORD's frames only: the card's matched pictures (0155) are not in that
  // series and stay until somebody removes them on their own.
  const onPhotosDeleted = useCallback(
    () => setModel((m) => (m ? { ...m, photos: m.photos.filter((p) => p.source === 'card') } : m)),
    [],
  );

  /**
   * ONE frame, from the viewer that has it open (wave 82b, §6.7 of the dossier).
   *
   * The address is composed by `seriesAddress` and read back by the endpoint's
   * `readSeriesAsk`, crossed in `deletions.test.ts` — the branch was unreachable
   * precisely because two files each held their own literal.
   *
   * The FETCH lives here and not in the viewer for the same reason
   * `FlightIdentity`'s does: the model is this component's, and the strip, the
   * map's marks and the viewer are three readers of the one list. It answers with
   * the sentence to show, so the failure path stays the viewer's to draw.
   */
  const removeOnePhoto = useCallback(
    async (mark: PhotoMark): Promise<string | null> => {
      // A picture matched from the CARD (0155) is removed through its own door:
      // it is a file a person added, not a frame the record carried.
      const address =
        mark.source === 'card' && mark.mediaId
          ? studioMediaAddress(identity.id, mark.mediaId)
          : seriesAddress(identity.id, 'photos', mark.id);
      try {
        const response = await fetch(address, { method: 'DELETE' });
        if (!response.ok) {
          // The server's own sentence first: a 404 over somebody else's frame does
          // not read like a store that fell over. `res.json()` only in this branch
          // and with its own `.catch` — the success is a body the endpoint answers
          // as `{}` and a body nobody needs.
          const answer = (await response.json().catch(() => null)) as { error?: string } | null;
          return answer?.error ?? copy.deleteFailed;
        }
      } catch {
        return copy.deleteFailed;
      }
      // One frame out of the list. The strip, the map's pin and the viewer's
      // counter all follow from this, with no reload: the flight is still here.
      setModel((m) =>
        m
          ? mark.source === 'card'
            ? withFiles(
                m,
                m.media.files.filter((f) => f.id !== mark.mediaId),
              )
            : { ...m, photos: m.photos.filter((p) => p.id !== mark.id) }
          : m,
      );
      return null;
    },
    [identity.id, copy.deleteFailed],
  );

  /**
   * What the flown height did against the limit the catalogue gives (#244).
   *
   * Worked out HERE, once per flight and per crossing, because three consumers
   * read the same answer — the panel's sentence, the panel's list of stretches and
   * the height chart's band — and three of them computing it apart is three
   * chances to disagree about the same flight. It walks the full-rate column, so
   * it is memoised rather than recomputed per render.
   */
  const above = useMemo(
    () => (model ? aboveLimit(model.tMs, model.height, context?.height.data.limitM ?? null) : null),
    [model, context],
  );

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

  if (!model || !player.current) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <p className="text-sm text-muted-foreground">{copy.loading}</p>
      </div>
    );
  }

  const clock = player.current;
  const showsPilot = model.pilotDistance !== null && !pilotGone;

  const tabButton = (id: string, text: string) => (
    <button
      key={id}
      type="button"
      aria-pressed={tab === id}
      onClick={() => setTab(id)}
      className={`shrink-0 rounded-md border border-border px-2 py-1 text-[11px] ${
        tab === id ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
      }`}
    >
      {text}
    </button>
  );

  /** The two tabs of the aside's bottom box. Same shape as `tabButton` above and
   *  deliberately so: two tab strips that look different on one screen is two
   *  things to learn. */
  const asideTabButton = (id: 'events' | 'context', text: string) => (
    <button
      key={id}
      type="button"
      aria-pressed={asideTab === id}
      onClick={() => setAsideTab(id)}
      className={`shrink-0 rounded-md border border-border px-2 py-1 text-[11px] ${
        asideTab === id ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
      }`}
    >
      {text}
    </button>
  );

  const identityRow = (
    <FlightIdentity
      copy={copy}
      flightId={identity.id}
      name={identity.name}
      color={identity.color}
      notes={identity.notes}
      hasPilotTrack={model.pilot !== null}
      onPilotDeleted={onPilotDeleted}
      // The RECORD's frames: «Borrar las fotos» deletes those and never the card's (0155).
      hasPhotos={model.photos.some((p) => p.source !== 'card')}
      onPhotosDeleted={onPhotosDeleted}
      actions={
        <>
          {/* The analysis view first, then exporting, then sharing, in the order
              of how far the flight travels: a second reading of it stays on this
              screen, a file goes to the person already looking, a link goes to
              somebody who is not. */}
          <a
            href={analysisHref}
            className="shrink-0 whitespace-nowrap rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent"
          >
            {analysis.openAction}
          </a>
          <ExportMenu copy={exportCopy} flightId={identity.id} />
          <ShareDialog copy={share} flightId={identity.id} locale={locale} />
        </>
      }
    />
  );

  const mapPane = (
    <section className="relative min-h-0 flex-1 overflow-hidden">
      <h2 className="sr-only">{copy.mapHeading}</h2>
      <FlightMap
        aircraft3dAvailable={aircraft3d !== null}
        model={model}
        player={clock}
        copy={copy}
        locale={locale}
        numbers={numbers}
        view={view}
        onViewChange={changeView}
        context={context}
        pilotGone={pilotGone}
        onPhoto={openPhoto}
      />
    </section>
  );

  /* The live figures sit between the map and everything else because that is
     where the eye already is while scrubbing. */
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
      {model.homeDistance && (
        <Figure
          name={copy.liveHomeDistance}
          node={(el) => {
            figures.current.home = el;
          }}
        />
      )}
      {showsPilot && (
        <div className="flex items-end gap-2">
          <Figure
            name={copy.livePilotDistance}
            node={(el) => {
              figures.current.pilot = el;
            }}
          />
          <span className="max-w-[28ch] text-[11px] text-muted-foreground">
            {copy.pilotOnlyYou}
          </span>
        </div>
      )}
      {/* THE TWO STICKS (#256), IN THIS BAR AND NOT OVER THE MAP, and the
          decision was measured rather than argued.

          Over the map it costs no layout height at all, and that is its whole
          case — but every corner is taken: the layer panel owns the left edge
          top to bottom, MapLibre's navigation control owns the top right, and
          the PNOA and OpenFreeMap attribution — a licence condition, not a
          caption — runs along the bottom. What is left is a box pinned to a
          magic offset under the zoom buttons, over the flight, on a pane that at
          375 px is 45 vh tall.

          Here it costs height and covers nothing. Measured at 1440×900 with the
          aside open, so the map column is 1020 px: the bar goes from 56 to 125 px
          and the map pane from 314 to 245. The block is one 64 px row —
          heading, both squares, both pairs of numbers and the three chips, all
          on one line — so what it costs is one wrapped line and not two.

          `sticks.present` and not the switch alone: with no stick columns the
          panel does not offer the switch (`FlightMap`'s `available`), so a
          «this log has no sticks» line here would be one nobody could turn off.
          The screen that says it in words is the analysis one, which has no
          layer panel. */}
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
      {/* The aircraft itself, wearing the logged attitude (2026-09-18). Gated the
          same way as the sticks: on the switch AND on there being something to
          draw — an attitude in the log and a model of this airframe. */}
      {view.layers.model3d && model.hasAttitude && aircraft3d && (
        <div className="min-w-0">
          <AircraftView
            model={model}
            player={clock}
            aircraft={aircraft3d}
            copy={copy.model3d}
            size="small"
          />
        </div>
      )}
    </div>
  );

  const chartsHeader = (
    <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2">
      <h2 className="text-meta text-muted-foreground">{copy.chartsHeading}</h2>
      <div className="flex items-center gap-2">
        <span className="hidden text-[11px] text-muted-foreground 2xl:inline">{copy.zoomHint}</span>
        <button
          type="button"
          onClick={() => zoom.current.set(null)}
          className="shrink-0 whitespace-nowrap rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent"
        >
          {copy.resetZoom}
        </button>
        <ChartPicker
          copy={copy}
          panels={panels}
          charts={view.charts}
          defaults={DEFAULT_CHARTS}
          onChange={(charts) => changeView({ ...view, charts })}
        />
      </div>
    </div>
  );

  /**
   * The limit across the HEIGHT panel, and the sentence under it (#244).
   *
   * Only that panel: a limit in metres over the sticks or the cells would be a
   * line with no meaning at all. The spans are converted to SECONDS here because
   * that is the axis the chart draws in, and the chart is not the place to know
   * that the model counts in milliseconds.
   *
   * The sentence is the panel's own wording, composed from the two halves of the
   * catalogue with the two figures between them: what our catalogue says the limit
   * was, and what the log measured. Nothing after it (#223).
   */
  const heightReference: ChartReference | null =
    above && above.spans.length > 0
      ? {
          value: above.limitM,
          spans: above.spans.map(
            (span) => [span.fromMs / 1000, span.toMs / 1000] as [number, number],
          ),
        }
      : above
        ? { value: above.limitM, spans: [] }
        : null;

  const heightNote =
    above && above.spans.length > 0
      ? `${copy.context.heightAdviceLead} ${formatDecimals(above.limitM, 0, copy.unknownValue, numbers)} m${copy.context.heightAdviceThen} ${formatDecimals(above.peakM, 0, copy.unknownValue, numbers)} m.`
      : null;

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
      reference={chart.id === 'height' ? heightReference : null}
      note={chart.id === 'height' ? heightNote : null}
    />
  );

  const contextPanel = (
    <ContextPanel
      copy={copy}
      flightId={identity.id}
      context={context}
      papers={papers}
      flightDateText={flightDateText}
      above={above}
      recomputeFailed={recomputeFailed}
      numbers={numbers}
      onSeek={onSeek}
    />
  );

  const noCharts = (
    <p className="px-3 py-6 text-center text-xs text-muted-foreground">{copy.chartPickerEmpty}</p>
  );

  /**
   * Two arrangements, one set of components.
   *
   * Wide: the map takes the whole left column and the right one carries the
   * charts over the timeline, so nothing has to be looked for. Narrow: the map on
   * top, the charts and the timeline behind tabs, and the cursor pinned at the
   * bottom — and only the ACTIVE chart is mounted, because a uPlot in a hidden
   * box has zero width and comes back mis-sized.
   */
  /**
   * The record-wide figures, under the identity row and above everything that
   * moves (issue #254).
   *
   * They are about the FLIGHT and not about the instant, so they sit beside the
   * name and never in the live-figures bar — that one is written by the cursor
   * ten times a second, and a figure that never changes in a row that always
   * does is a figure the eye stops reading. One scrolling strip on a phone, the
   * shape the page header already took.
   */
  const recordFigures = recordSummary && (
    <FlightFigures
      figures={recordSummary}
      flight={model.flight}
      copy={analysis}
      replay={copy}
      locale={numbers}
      absent={copy.unknownValue}
    />
  );

  return (
    // `overflow-hidden` and not a scroll: this is a cockpit and the cursor has to
    // stay reachable. What scrolls is the charts panel and the event list, each
    // inside its own box.
    // NARROW the whole column scrolls and the cursor is pinned to the bottom of
    // the viewport — which is what «scrubber fijo abajo» means on a phone, and
    // the only way the map, the figures, the tabs and the panel all get room on
    // a screen whose studio chrome already eats 180 px. WIDE nothing scrolls:
    // this is a cockpit, and what scrolls is each box.
    <div
      className={`flex min-h-0 flex-1 flex-col ${narrow ? 'overflow-y-auto' : 'overflow-hidden'}`}
    >
      {identityRow}
      {recordFigures}
      {narrow ? (
        <div className="flex flex-col">
          {/* `flex flex-col` and NOT a bare block, and it cost a blank map at
              375 px to find. `mapPane` is a `flex-1` section whose only child is
              `absolute inset-0`, so in a block parent it has no in-flow content,
              computes to ZERO height and its `overflow-hidden` clips the canvas
              away — 375×300 pixels of map sitting inside a box of nothing, with
              the canvas still reporting its size and not one error anywhere. The
              same family as the `[&>astro-island]:contents` of the page and as
              the two divs inside `FlightMap`: a height that silently becomes zero
              is this screen's recurring failure. Making the wrapper a flex column
              is what gives `flex-1` something to grow into. */}
          <div className="flex h-[45vh] min-h-[14rem] shrink-0 flex-col">{mapPane}</div>
          {liveFigures}
          {/* The picker rides WITH the tabs on a phone and not in a header of its
              own: the tabs already are the list of charts, so «which of them
              exist» belongs at the end of that same row. It is outside the
              scrolling strip, or opening it would scroll the sheet off screen. */}
          <div className="flex shrink-0 items-center gap-2 border-t border-border bg-card px-3 py-2">
            <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
              {shown.map((chart) => tabButton(chart.id, chart.title))}
              {tabButton('events', copy.eventsHeading)}
              {/* ONE tab list per layout: the context joins the strip the charts
                  and the events already live in rather than opening a second
                  mechanism on a 375 px screen. */}
              {tabButton('context', copy.context.heading)}
            </div>
            <ChartPicker
              copy={copy}
              panels={panels}
              charts={view.charts}
              defaults={DEFAULT_CHARTS}
              onChange={(charts) => changeView({ ...view, charts })}
            />
          </div>
          <div className="bg-background">
            {tab === 'events' ? (
              <div className="h-[60vh]">
                <EventList
                  model={model}
                  player={clock}
                  copy={copy}
                  flightId={identity.id}
                  occurrence={occurrence}
                />
              </div>
            ) : tab === 'context' ? (
              /* Taller than the timeline because it is a document and not a list:
                 eight sections and seven blocks of paperwork, each scrolling
                 inside this box so the page's own strip stays put. */
              <div className="h-[72vh]">{contextPanel}</div>
            ) : (
              <div className="p-3">
                {shown.filter((chart) => chart.id === tab).map((chart) => chartOf(chart, 170))}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-row">
          <div className="flex min-h-0 flex-1 flex-col">
            {mapPane}
            {liveFigures}
          </div>
          <aside className="flex w-[380px] shrink-0 flex-col border-l border-border bg-card xl:w-[420px]">
            <div className="flex min-h-0 flex-1 flex-col">
              {chartsHeader}
              <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto p-2">
                {shown.length === 0 ? noCharts : shown.map((chart) => chartOf(chart, 110))}
              </div>
            </div>
            {/* The bottom box, shared by the timeline and the context.
                ONE height for both tabs and not a box that grows on the switch: a
                panel that resizes the chart column above it every time somebody
                looks something up is a cockpit that moves under the hand. */}
            <div className="flex h-[42%] min-h-[13rem] flex-col border-t border-border">
              <div className="flex shrink-0 gap-1 border-b border-border px-2 py-1.5">
                {asideTabButton('events', copy.eventsHeading)}
                {asideTabButton('context', copy.context.heading)}
              </div>
              <div className="min-h-0 flex-1">
                {/* The one that is NOT on screen is not mounted, for the reason the
                    narrow layout does not mount its hidden charts: a box of zero
                    width comes back mis-sized, and a panel painting for nobody is a
                    panel painting for nobody. */}
                {asideTab === 'events' ? (
                  <EventList
                    model={model}
                    player={clock}
                    copy={copy}
                    flightId={identity.id}
                    occurrence={occurrence}
                  />
                ) : (
                  contextPanel
                )}
              </div>
            </div>
          </aside>
        </div>
      )}

      <div
        className={narrow ? 'sticky bottom-0 z-20 shadow-[0_-6px_16px_-12px_rgba(0,0,0,.5)]' : ''}
      >
        {/* THE STRIP OF THUMBNAILS, above the transport and not inside it
            (issue #246). It renders NOTHING on a flight with no photos, which is
            almost all of them — see `PhotoStrip` for the measurement that put it
            here rather than in the event list. Inside this same sticky box on a
            phone, so the two travel together instead of one scrolling off. */}
        <PhotoStrip copy={copy.photos} marks={model.photos} player={clock} onOpen={openPhoto} />
        <Scrubber model={model} player={clock} copy={copy} cornerReserved showMedia />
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
          remove={{
            // The two shared sentences come from the screen's own catalogue, so
            // «Dejarlo como está» and the fallback failure are written ONCE for
            // the four deletions of this flight.
            copy: {
              action: copy.photos.deleteOneAction,
              body: copy.photos.deleteOneBody,
              confirm: copy.photos.deleteOneConfirm,
              cancel: copy.deleteCancel,
            },
            run: removeOnePhoto,
          }}
        />
      )}
    </div>
  );
}
