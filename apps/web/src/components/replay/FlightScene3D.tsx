// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useRef, useState } from 'react';
import ModelCredit from '@/components/equipment/ModelCredit';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { FlightScene, SceneCadastre } from '@/lib/api';
import type {
  FlightMediaMessages,
  FlightScene3dMessages,
  Model3DMessages,
  StudioScene3dMessages,
} from '@/lib/i18n/messages';
import { clock, type ReplayModel } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import {
  CAMERA_MODES,
  type CameraMode,
  defaultCameraMode,
  type GroundUnderTrack,
  type HeightProfile,
  lowerIndex,
  type TakeoffGround,
} from '@/lib/scene3d/flight-view';
import { canDraw3d, zoneBandLine, zonesOverTakeoff, zoneTone } from '@/lib/scene3d/view';
import { studyBox, zoneBlocks, zoneColourTokens } from '@/lib/scene3d/volumes';
import FlightProfile from './FlightProfile';

/**
 * THE FLIGHT IN 3D, on the analysis screen (#303) — computers and tablets only.
 *
 * The owner, on 2026-09-23: «el mapa 3D lo quiero en el análisis de vuelo». The
 * analysis screen used to say «there is no map, and that is a decision»; this is
 * the one map it gets, and it is OPENED, never there by default: behind it are
 * MapLibre, the relief tiles, three.js, ENAIRE and Open-Meteo.
 *
 * ## Light by construction, heavy on demand
 *
 * This component imports nothing heavy — the arithmetic (`flight-view.ts`) and
 * the gate (`view.ts`) are pure. The drawing (`lib/scene3d/flight-map.ts`) is
 * reached by a dynamic `import()` AFTER `canDraw3d` says this device draws, and
 * the scene (zones and terrain) is asked of `/studio/api/vuelos/escena` at the
 * same moment. A phone never gets here: the analysis screen does not render the
 * switch that mounts this component unless the gate said `draw`, and even then
 * this asks again before importing (`test_scene3d_gate.py` pins the order).
 *
 * ## The clock is the analysis screen's, both ways
 *
 * The drawing subscribes to the same `ReplayPlayer` as every chart; a click on
 * the track calls `player.seek`, so the charts' cursors, the sticks and the
 * readout jump to the moment somebody pointed at in the scene. Nothing here is
 * React state on the tick: the two figures under the drawing are written into
 * their own nodes, ten times a second at most.
 *
 * ## What it never says
 *
 * Whether the flight was allowed (#223). Since 2026-09-24 it does say WHEN the
 * aircraft was inside a zone's published outline and on which side of its band
 * (the profile under the canvas, `FlightProfile.tsx`), in advisory words: what
 * the record says against what the sources publish today, each source with its
 * limit listed under the drawing.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  /** The row's id, from the address (see `AnalysisScreen`). */
  flightId: string;
  aircraft: AircraftModel3D | null;
  copy: FlightScene3dMessages;
  scene3d: StudioScene3dMessages;
  model3d: Model3DMessages;
  locale: string;
  numbers: NumberLocale;
  /** The record's photos and videos, drawn over the track (2026-10-01). */
  media: FlightMediaMessages;
}

type Status = 'loading' | 'ready' | 'no-track' | 'failed' | 'no-webgl';

// biome-ignore lint/suspicious/noExplicitAny: the heavy module's handle, typed there.
type Handle = any;

const LAYERS = ['terrain', 'buildings', 'zones', 'track', 'satellite'] as const;
type LayerName = (typeof LAYERS)[number];

function hasWebgl2(): boolean {
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2');
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
    return gl != null;
  } catch {
    return false;
  }
}

export default function FlightScene3D({
  model,
  player,
  flightId,
  aircraft,
  copy,
  scene3d,
  model3d,
  locale,
  numbers,
  media,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const heightNode = useRef<HTMLSpanElement>(null);
  const groundNode = useRef<HTMLSpanElement>(null);
  const handle = useRef<Handle>(null);
  const [status, setStatus] = useState<Status>('loading');
  const [scene, setScene] = useState<FlightScene | null>(null);
  const [camera, setCamera] = useState<CameraMode>('free');
  const [layers, setLayers] = useState<Record<LayerName, boolean>>({
    terrain: true,
    buildings: true,
    zones: true,
    track: true,
    satellite: false,
  });
  const [ground, setGround] = useState<TakeoffGround | null>(null);
  const [aircraftState, setAircraftState] = useState<'model' | 'fallback' | null>(null);
  /** The Catastro's heights (#303): asked after the view is up. `null` until then. */
  const [cadastre, setCadastre] = useState<{ drawn: boolean; answer: SceneCadastre | null } | null>(
    null,
  );
  /** The relief under the track (the profile's reference): `undefined` while it
   *  is read, `null` when it could not be. */
  const [groundUnder, setGroundUnder] = useState<GroundUnderTrack | null | undefined>(undefined);
  /** The profile's heights, so the readout's «above the ground» is the SAME
   *  estimate the profile plots and not a second one from the drawn tiles. */
  const profileRef = useRef<HeightProfile | null>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let cancelled = false;
    let unsubscribe = () => {};
    const answer = canDraw3d({
      width: window.innerWidth,
      screenShortSide: Math.min(window.screen.width, window.screen.height),
      finePointer: window.matchMedia('(any-pointer: fine)').matches,
      webgl2: hasWebgl2(),
    });
    if (answer !== 'draw') {
      setStatus('no-webgl');
      return;
    }
    const start = defaultCameraMode();
    setCamera(start);

    (async () => {
      try {
        const [response, drawing] = await Promise.all([
          fetch(`/studio/api/vuelos/escena?flight=${encodeURIComponent(flightId)}`),
          import('@/lib/scene3d/flight-map'),
        ]);
        if (cancelled) return;
        if (!response.ok) {
          setStatus('failed');
          return;
        }
        const body = (await response.json()) as FlightScene;
        if (cancelled) return;
        setScene(body);
        if (!body.available) {
          setStatus(body.reason === 'no_track' ? 'no-track' : 'failed');
          return;
        }
        const h = await drawing.mountFlightScene(
          el,
          {
            scene: body,
            columns: model,
            aircraft,
            locale,
            camera: start,
            zoneCopy: {
              unnamed: scene3d.zonesUnnamed,
              published: scene3d.zonesPublished,
              capped: scene3d.zonesCapped,
            },
            volumeCopy: {
              unnamed: scene3d.zonesUnnamed,
              covers: scene3d.volumeCovers,
              capped: scene3d.volumeCapped,
              poleAircraft: copy.poleAircraft,
              poleFloorOf: copy.poleFloorOf,
              poleInside: copy.poleInside,
            },
            media: {
              shots: model.media.shots,
              clips: model.media.clips,
              photoLabel: (n: number, tMs: number) =>
                `${media.photoLabel
                  .replace('{n}', formatDecimals(n, 0, '—', numbers))
                  .replace(
                    '{total}',
                    formatDecimals(model.media.shots.length, 0, '—', numbers),
                  )} · ${clock(tMs)}`,
            },
          },
          {
            onGround: (g) => {
              if (!cancelled) setGround(g);
            },
            onSeek: (t) => player.seek(t),
            onAircraft: (state) => {
              if (!cancelled) setAircraftState(state);
            },
            onReadout: (r) => {
              if (heightNode.current) {
                heightNode.current.textContent = `${formatDecimals(r.heightM, 1, '—', numbers)} m`;
              }
              if (groundNode.current) {
                // The profile's estimate once it exists: one figure on the screen
                // for «above the ground», not two that disagree by a tile.
                const profile = profileRef.current;
                const fromProfile =
                  profile?.reference === 'ground'
                    ? profile.metres[lowerIndex(model.tMs, model.n, player.time)]
                    : null;
                const over =
                  fromProfile != null && Number.isFinite(fromProfile) ? fromProfile : r.overGroundM;
                groundNode.current.textContent =
                  over == null ? '—' : `${formatDecimals(over, 0, '—', numbers)} m`;
              }
            },
          },
        );
        if (cancelled) {
          h.dispose();
          return;
        }
        handle.current = h;
        h.setTime(player.time);
        unsubscribe = player.subscribe((t: number) => h.setTime(t));
        setStatus('ready');

        // The relief under the track, for the profile: the same tiles the view
        // draws, read once. A failure is `null`, and the profile says so.
        void h.groundUnderTrack().then((g: GroundUnderTrack | null) => {
          if (!cancelled) setGroundUnder(g);
        });

        // THE CATASTRO'S HEIGHTS, after the view is interactive: OpenStreetMap
        // stands until they come, and stays standing — said — when they do not.
        try {
          const r = await fetch(
            `/studio/api/escena/catastro?flight=${encodeURIComponent(flightId)}`,
          );
          const answer = r.ok ? ((await r.json()) as SceneCadastre) : null;
          if (cancelled) return;
          setCadastre({ drawn: answer ? h.setCadastre(answer) : false, answer });
        } catch {
          if (!cancelled) setCadastre({ drawn: false, answer: null });
        }
      } catch (error) {
        console.error('[flight3d] the scene could not be drawn', error);
        if (!cancelled) setStatus('failed');
      }
    })();

    return () => {
      cancelled = true;
      unsubscribe();
      handle.current?.dispose();
      handle.current = null;
    };
  }, [model, player, flightId, aircraft, locale, numbers, scene3d, copy, media]);

  const chooseCamera = (mode: CameraMode) => {
    setCamera(mode);
    handle.current?.setCamera(mode);
  };
  const toggleLayer = (name: LayerName) => {
    const next = !layers[name];
    setLayers({ ...layers, [name]: next });
    handle.current?.setLayer(name, next);
  };

  const chip = (pressed: boolean) =>
    `shrink-0 rounded-md border px-2 py-1 text-[11px] ${
      pressed
        ? 'border-input bg-accent text-accent-foreground'
        : 'border-border text-muted-foreground hover:bg-accent'
    }`;

  const layerLabel: Record<LayerName, string> = {
    terrain: scene3d.layers.terrain,
    buildings: scene3d.layers.buildings,
    zones: scene3d.layers.zones,
    track: copy.layers.track,
    satellite: scene3d.layers.satellite,
  };

  // The blocks drawn (#308): the same pure functions the drawing runs, so the
  // chip and the legend name exactly what is on the canvas.
  const items = scene?.zones.items ?? [];
  const study = (() => {
    if (!scene?.box) return null;
    const points: { lon: number; lat: number }[] = [];
    for (let i = 0; i < model.n; i++) points.push({ lon: model.lon[i], lat: model.lat[i] });
    return studyBox(points, scene.box);
  })();
  const blocks = study && scene?.box ? zoneBlocks(items, scene.box, study) : [];
  const colourTokens = zoneColourTokens(items);
  const overTakeoff = zonesOverTakeoff(items);
  const toneLabel: Record<string, string> = {
    prohibited: scene3d.legend.prohibited,
    notice: scene3d.legend.notice,
    info: scene3d.legend.info,
    other: scene3d.legend.other,
  };
  const swatch = (i: number) => ({ background: `var(${colourTokens[i] ?? '--muted-foreground'})` });

  const zonesNote = (() => {
    if (!scene) return null;
    const z = scene.zones;
    if (!z.available) {
      return z.reason === 'rate_limited' ? scene3d.zonesRateLimited : scene3d.zonesUnavailable;
    }
    const parts = [];
    if (z.stale) parts.push(scene3d.zonesStale);
    if (z.truncated) parts.push(scene3d.zonesTruncated);
    if (z.items.length === 0) parts.push(scene3d.zonesNone);
    return parts.length ? parts.join(' ') : null;
  })();

  const reference = (() => {
    if (!ground) return null;
    const figure = (v: number) => formatDecimals(v, 0, '—', numbers);
    const main =
      ground.source === 'none'
        ? copy.referenceNone
        : `${copy.referenceLead} ${figure(ground.metres)} ${
            ground.source === 'drawn' ? copy.referenceDrawn : copy.referenceApi
          }`;
    const other =
      ground.disagreementM != null && scene?.terrain.takeoff_m != null
        ? ` ${copy.referenceOtherBefore} ${figure(scene.terrain.takeoff_m)} ${copy.referenceOtherMiddle} ${formatDecimals(Math.abs(ground.disagreementM), 1, '—', numbers)} ${copy.referenceOtherAfter}`
        : '';
    return `${main}${other}`;
  })();

  const cadastreNote = (() => {
    const said = scene3d.cadastre;
    if (status !== 'ready') return null;
    if (!cadastre) return said.loading;
    if (cadastre.drawn && cadastre.answer) {
      return `${said.readyBefore} ${cadastre.answer.parts.length} ${said.readyAfter}`;
    }
    const reason = cadastre.answer?.reason;
    if (!cadastre.answer || reason === 'cadastre_unavailable') return said.unavailable;
    if (reason === 'rate_limited') return said.rateLimited;
    if (reason === 'no_coverage') return said.noCoverage;
    // Issue #306: the heights are not in this plan; OpenStreetMap stays.
    if (reason === 'plan') return said.notInPlan;
    return said.noParts;
  })();

  const message =
    status === 'loading'
      ? copy.loading
      : status === 'no-track'
        ? copy.noTrack
        : status === 'failed'
          ? copy.sceneFailed
          : status === 'no-webgl'
            ? scene3d.noWebgl
            : null;

  return (
    <section
      className="border-b border-border bg-card"
      aria-label={copy.kicker}
      data-flight3d
      data-status={status}
    >
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 md:px-4">
        <h2 className="text-meta text-muted-foreground">{copy.kicker}</h2>
        <fieldset className="flex items-center gap-1 border-0 p-0">
          <legend className="sr-only">{copy.cameraLabel}</legend>
          <span aria-hidden="true" className="text-meta text-muted-foreground">
            {copy.cameraLabel}
          </span>
          {CAMERA_MODES.map((mode) => (
            <button
              key={mode}
              type="button"
              aria-pressed={camera === mode}
              disabled={status !== 'ready'}
              onClick={() => chooseCamera(mode)}
              className={chip(camera === mode)}
            >
              {copy.cameras[mode]}
            </button>
          ))}
        </fieldset>
        <fieldset className="flex flex-wrap items-center gap-1 border-0 p-0">
          <legend className="sr-only">{scene3d.layersLabel}</legend>
          <span aria-hidden="true" className="text-meta text-muted-foreground">
            {scene3d.layersLabel}
          </span>
          {LAYERS.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={layers[name]}
              disabled={status !== 'ready'}
              onClick={() => toggleLayer(name)}
              className={chip(layers[name])}
            >
              {layerLabel[name]}
            </button>
          ))}
        </fieldset>
        <button
          type="button"
          disabled={status !== 'ready'}
          onClick={() => {
            setCamera('free');
            handle.current?.reset();
          }}
          className="ml-auto shrink-0 rounded-md border border-control-border px-2 py-1 text-[11px] text-foreground hover:bg-control"
        >
          {scene3d.resetView}
        </button>
      </div>

      {/* Two divs, the trap written in CLAUDE.md: `.maplibregl-map` brings
          `position: relative` and wins over an `absolute inset-0` in silence. */}
      <div className="relative h-[62vh] min-h-[420px] w-full">
        <div ref={box} className="ll-escena h-full w-full" />
        {message && (
          <p
            className="pointer-events-none absolute inset-0 grid place-items-center px-6 text-center text-sm text-muted-foreground"
            aria-live="polite"
          >
            {message}
          </p>
        )}
      </div>

      {/* The study area's note and the take-off's zones, UNDER the canvas and on
          one line (#308, second pass): over it, the note covered the blocks. */}
      {status === 'ready' && layers.zones && scene && blocks.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border px-3 py-1.5 text-[length:var(--scene3d-fs-sm)] text-muted-foreground md:px-4"
          data-flight3d-covering
        >
          <span>{copy.studyNote}</span>
          {overTakeoff.length > 0 && (
            <span className="flex flex-wrap items-center gap-1.5">
              <span>{scene3d.takeoffInsideShort}</span>
              {overTakeoff.map((i) => (
                <span
                  key={i}
                  className="inline-flex items-center gap-1 rounded-sm border border-border px-1.5 py-0.5 font-medium text-foreground"
                >
                  <span
                    className="inline-block h-2 w-2 shrink-0 rounded-sm"
                    style={swatch(i)}
                    aria-hidden="true"
                  />
                  {zoneBandLine(scene.zones.items[i], scene3d.zonesUnnamed)}
                </span>
              ))}
            </span>
          )}
        </div>
      )}

      {status === 'ready' && scene?.available && (
        <FlightProfile
          model={model}
          player={player}
          scene={scene}
          ground={groundUnder}
          copy={copy}
          scene3d={scene3d}
          numbers={numbers}
          onProfile={(p) => {
            profileRef.current = p;
          }}
        />
      )}

      <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1 border-t border-border px-3 py-2 font-mono text-xs md:px-4">
        <span className="text-muted-foreground">
          {copy.readoutHeight}:{' '}
          <span ref={heightNode} className="text-foreground">
            —
          </span>
        </span>
        <span className="text-muted-foreground">
          {copy.readoutOverGround}:{' '}
          <span ref={groundNode} className="text-foreground">
            —
          </span>
        </span>
        <span className="font-sans text-[11px] text-muted-foreground">{copy.seekHint}</span>
      </div>

      <ul
        className="flex flex-wrap gap-x-5 gap-y-2 border-t border-border px-3 py-2 text-xs text-muted-foreground md:px-4"
        aria-label={scene3d.legendLabel}
      >
        <li className="flex items-center gap-2">
          <span className="inline-block h-[3px] w-5 rounded-sm bg-foreground" aria-hidden="true" />
          {copy.legend.flown}
        </li>
        <li className="flex items-center gap-2">
          <span
            className="inline-block h-[2px] w-5 rounded-sm bg-muted-foreground opacity-75"
            aria-hidden="true"
          />
          {copy.legend.ahead}
        </li>
        <li className="flex items-center gap-2">
          <span className="inline-block h-3 w-[2px] bg-muted-foreground" aria-hidden="true" />
          {copy.legend.drop}
        </li>
        <li className="flex items-center gap-2">
          <span
            className="inline-block h-3 w-3 rounded-full border-2 border-background bg-foreground"
            aria-hidden="true"
          />
          {copy.legend.takeoff}
        </li>
        {model.media.shots.length > 0 && (
          <li className="flex items-center gap-2">
            <span
              className="inline-block size-3 rounded-full border-2 border-background bg-info"
              aria-hidden="true"
            />
            {media.legendPhoto}
          </li>
        )}
        {model.media.clips.length > 0 && (
          <li className="flex items-center gap-2">
            <span
              className="inline-block h-0 w-5 border-t-[3px] border-dashed border-info"
              aria-hidden="true"
            />
            {media.legendVideo}
          </li>
        )}
        {aircraftState && (
          <li>
            {aircraftState === 'model' ? copy.legend.aircraftModel : copy.legend.aircraftFallback}
          </li>
        )}
        {blocks.length > 0 && (
          <li className="flex items-center gap-2">
            <span className="inline-flex h-[3px] w-5 overflow-hidden rounded-sm" aria-hidden="true">
              {blocks.slice(0, 3).map((b) => (
                <span key={b.i} className="h-full flex-1" style={swatch(b.i)} />
              ))}
            </span>
            {copy.legend.trackInZone}
          </li>
        )}
        {blocks.map((b) => (
          <li key={`zone-${b.i}`} className="flex items-center gap-2">
            <span
              className="inline-block h-3 w-3 rounded-sm border-2"
              style={{
                borderColor: `var(${colourTokens[b.i] ?? '--muted-foreground'})`,
                background: `color-mix(in oklab, var(${colourTokens[b.i] ?? '--muted-foreground'}) 18%, transparent)`,
              }}
              aria-hidden="true"
            />
            <span>
              <span className="font-medium text-foreground">
                {zoneBandLine(items[b.i], scene3d.zonesUnnamed)}
              </span>{' '}
              · {toneLabel[zoneTone(items[b.i].type)]}
            </span>
          </li>
        ))}
        {blocks.length > 0 && (
          <>
            <li className="flex items-center gap-2">
              <span className="inline-block h-[2px] w-5 bg-foreground" aria-hidden="true" />
              {scene3d.legend.zoneEdge}
            </li>
            <li className="flex items-center gap-2">
              <span
                className="inline-block h-0 w-5 border-t-2 border-dashed border-foreground opacity-60"
                aria-hidden="true"
              />
              {scene3d.legend.zoneCut}
            </li>
          </>
        )}
        <li className="flex items-center gap-2">
          <span
            className="inline-block h-3 w-3 rounded-sm bg-muted-foreground"
            aria-hidden="true"
          />
          {scene3d.legend.buildings}
        </li>
        {cadastre?.drawn && (
          <li className="flex items-center gap-2">
            <span className="inline-block h-3 w-3 rounded-sm bg-chart-4" aria-hidden="true" />
            {scene3d.legend.buildingsCadastre}
          </li>
        )}
      </ul>

      <div className="space-y-2 border-t border-border px-3 py-3 text-xs text-muted-foreground md:px-4">
        <p className="text-foreground">{copy.advisory}</p>
        {cadastreNote && <p aria-live="polite">{cadastreNote}</p>}
        {reference && (
          <p>
            <span className="text-meta">{copy.referenceLabel}</span> · {reference}{' '}
            {copy.referenceAltitudeColumn}
          </p>
        )}
        {scene?.available && (
          <p>
            {copy.squareBefore} {formatDecimals((scene.half_side_m * 2) / 1000, 1, '—', numbers)}{' '}
            {copy.squareAfter} {scene.capped ? `${copy.squareCapped} ` : ''}
            {copy.zonesToday}
            {zonesNote ? ` ${zonesNote}` : ''}
          </p>
        )}
        <h3 className="text-meta pt-1">{copy.sourcesLabel}</h3>
        <ul className="list-disc space-y-1 pl-4">
          <li>{copy.sources.track}</li>
          <li>{copy.sources.relief}</li>
          <li>{copy.sources.buildings}</li>
          <li>{copy.sources.zones}</li>
          <li>{copy.sources.aircraft}</li>
        </ul>
        {aircraft && aircraftState === 'model' && (
          <ModelCredit aircraft={aircraft} copy={model3d} />
        )}
      </div>
    </section>
  );
}
