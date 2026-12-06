// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A recorded flight drawn in 3D on the analysis screen (#303): the relief, the
 * extruded buildings and the UAS zones of the square it flew in — the shoot view's
 * own pieces (`layers.ts`) — plus the track at its real altitude and the aircraft
 * wearing the attitude the log recorded at the shared cursor (`flight-layer.ts`).
 *
 * **Only reached through a dynamic `import()` behind `view.ts::canDraw3d`.** By
 * the owner's rule of 2026-09-23 a phone never downloads a byte of it, and its
 * analysis screen stays exactly as it was. `test_scene3d_gate.py` fails if
 * anything light imports this module statically.
 *
 * ## One clock, both ways
 *
 * The replay's `ReplayPlayer` is the clock of the whole analysis screen (charts,
 * sticks, readout, scrubber). This view is one more subscriber — `setTime` — and
 * one more writer: a click on the track seeks that clock (`onSeek`), so the charts'
 * cursors jump to the moment somebody pointed at in the scene. Play, pause, speed
 * and scrubbing stay where they are, on the sticky scrubber at the bottom.
 *
 * ## The camera
 *
 * `follow` sits behind the aircraft along its smoothed heading, looking at the
 * aircraft itself (the centre's elevation is set to its altitude, so the camera
 * does not look at the ground under it); `orbit` keeps it in the centre and leaves
 * the angle to the person's drag; `free` never moves by itself. With
 * `prefers-reduced-motion` the view opens in `free` and every camera change jumps
 * instead of easing: no automatic sweeps.
 *
 * ## The zones as VOLUMES, and the aircraft against them (#308, 2026-09-25)
 *
 * The zones are blocks of air clipped to a STUDY AREA around the track
 * (`volumes.ts`), drawn by `zone-volumes.ts` on the relief read from the tiles
 * the view draws (`dem.ts`). The same read gives the profile its ground, so the
 * track is coloured by the zone whose volume held the aircraft with the
 * profile's own estimate, and the pole under the aircraft is ticked at the
 * floors of the zones above that point, from that same ground.
 *
 * ## The budget
 *
 * The track is decimated for drawing (`decimateTrack`, 133 vertices for the
 * reference record's 4.323 samples at 0,1 m), the aircraft is interpolated per
 * frame (`poseAt`), nothing repaints by itself — a frame is asked for when the
 * clock moves — and the relief, the buildings and the zones carry the shoot
 * view's measured limits (`DEM_MAXZOOM`, buildings from z14, pixel ratio ≤ 2).
 */

import {
  Map as LibreMap,
  Marker,
  NavigationControl,
  ScaleControl,
  type StyleSpecification,
} from 'maplibre-gl';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { FlightScene, SceneCadastre, SceneZone } from '@/lib/api';
import {
  addOrthophoto,
  baseStyle,
  devHandle,
  maplibreLocale,
  showOrthophoto,
  themedStyle,
} from '@/lib/maplibre-comun';
import { type Relief, readRelief } from './dem';
import {
  createFlightLayer,
  FLIGHT_LAYER_ID,
  type FlightLayer,
  type TrackVertex,
} from './flight-layer';
import {
  absoluteAltitude,
  type CameraMode,
  decimateTrack,
  demTilesFor,
  demTilesForBox,
  type FlightColumns,
  followDistanceM,
  type GroundUnderTrack,
  heightOverGround,
  heightProfile,
  located,
  nearestPoint,
  poseAt,
  smoothBearing,
  type TakeoffGround,
  takeoffGround,
  takeoffIndex,
  zoneProfiles,
  zoomForCameraDistance,
} from './flight-view';
import {
  DEM_MAXZOOM,
  DEM_TILES,
  isDark,
  mountBuildings,
  mountCadastre,
  mountRelief,
  palette,
  reducedMotion,
  SHARED_LAYERS,
  SOURCES,
  setVisibility,
  wireZoneHover,
  type ZoneHoverCopy,
  zoneHexColours,
} from './layers';
import { cadastreDrawable } from './view';
import { bandAt, poleTicks, studyBox, volumeStates, withTransitions, zoneBlocks } from './volumes';
import {
  createZoneVolumesLayer,
  type ZoneVolumesCopy,
  type ZoneVolumesLayer,
} from './zone-volumes';

export type FlightLayerName = 'terrain' | 'buildings' | 'zones' | 'track' | 'satellite';

export interface FlightSceneInput {
  scene: FlightScene;
  columns: FlightColumns;
  aircraft: AircraftModel3D | null;
  locale: string;
  camera: CameraMode;
  /** What the card over a zone says (the zone list's own sentences). */
  zoneCopy: ZoneHoverCopy;
  /** What a block's label and the pole's marks say. */
  volumeCopy: ZoneVolumesCopy & PoleCopy;
  /** The record's photos and recording stretches (2026-10-01); none when absent. */
  media?: FlightSceneMedia;
}

/**
 * The photos and the videos the record marked, for the 3D view (2026-10-01).
 *
 * A photo is a DOT over the track at the sample it was taken on — a real
 * `<button>` in the overlay, so it is reachable by the keyboard and seeks the
 * clock — and a video is a dashed band along the stretch (`flight-layer.ts`).
 */
export interface FlightSceneMedia {
  shots: readonly { n: number; tMs: number; index: number }[];
  clips: readonly { startMs: number; endMs: number }[];
  /** The accessible name of one photo's mark. */
  photoLabel: (n: number, tMs: number) => string;
}

/** How close the clock has to be to a photo for its dot to be «now». */
const LIVE_PHOTO_MS = 700;

/** The pole's two marks: «54 m sobre el suelo (est.)» at the aircraft and
 *  «60 m · base de CTR SANTANDER» at each floor above that point. */
export interface PoleCopy {
  /** After the aircraft's height over the ground. */
  poleAircraft: string;
  /** Before a zone's name, after the floor's height. */
  poleFloorOf: string;
  /** Before the name of the zone whose volume holds the aircraft right now. */
  poleInside: string;
}

/** What the view tells its React chrome, a few times a second at most. */
export interface FlightReadout {
  /** Metres above the take-off at the cursor. */
  heightM: number | null;
  /** Metres over the relief under the aircraft, estimated; null when unknown. */
  overGroundM: number | null;
}

export interface FlightSceneEvents {
  /** The reference the track hangs from moved (the relief answered). */
  onGround?: (ground: TakeoffGround) => void;
  /** A click on the track: seek the shared clock there. */
  onSeek?: (tMs: number) => void;
  onAircraft?: (state: 'model' | 'fallback') => void;
  onReadout?: (readout: FlightReadout) => void;
}

export interface FlightSceneHandle {
  setTime(tMs: number): void;
  /** Swap the Catastro's heights in (#303); returns whether anything was drawn. */
  setCadastre(answer: SceneCadastre): boolean;
  /**
   * The relief under every sample of the track, read from the drawn model (the
   * vertical profile's reference, 2026-09-24); `null` when it could not be read.
   */
  groundUnderTrack(): Promise<GroundUnderTrack | null>;
  setCamera(mode: CameraMode): void;
  setLayer(name: FlightLayerName, on: boolean): void;
  reset(): void;
  dispose(): void;
}

/** How far a jump of the clock has to be for the chasing camera to snap rather
 *  than turn: a scrub across the timeline is a cut, not a pan. */
const SNAP_AFTER_MS = 2_000;

/** The overview camera's pitch: oblique and low enough that a 60 m floor reads
 *  as a height, without laying the camera on the ground (measured by looking
 *  at the Miengo captures, 2026-09-25). */
const OVERVIEW_PITCH = 66;

/** The overview camera's bearing, degrees from north. */
const OVERVIEW_BEARING = -20;

/** Room around the study area in the overview, CSS pixels. */
const OVERVIEW_PADDING_PX = 48;

/**
 * The chasing camera (#308, second pass): never inside a block. The owner saw
 * «Seguir» from inside the Miengo CTR, a pink plane over half the screen; now it
 * flies `FOLLOW_CLEARANCE_M` above the highest top of the blocks drawn (their
 * drawn top, so at most the 600 m ceiling), at `FOLLOW_PITCH`, and never nearer
 * than `FOLLOW_MIN_DISTANCE_M`: the aircraft (drawn at a constant size) and the
 * nearest block, seen from outside.
 */
const FOLLOW_PITCH = 64;
const FOLLOW_CLEARANCE_M = 60;
const FOLLOW_MIN_DISTANCE_M = 350;

/** At most this many floor marks on the pole. */
const MAX_POLE_TICKS = 3;

export async function mountFlightScene(
  container: HTMLElement,
  input: FlightSceneInput,
  events: FlightSceneEvents = {},
): Promise<FlightSceneHandle> {
  const { scene, columns } = input;
  const zones: SceneZone[] = scene.zones.items;
  const start = takeoffIndex(columns);
  if (scene.lat == null || scene.lon == null || !scene.box || start == null) {
    throw new Error('flight scene without a take-off point');
  }
  const home = { lat: scene.lat, lon: scene.lon };
  const box = scene.box;
  const raw = await baseStyle();
  let p = palette();
  let zoneHex = zoneHexColours(zones, p);

  const on: Record<FlightLayerName, boolean> = {
    terrain: true,
    buildings: true,
    zones: true,
    track: true,
    satellite: false,
  };
  let mode: CameraMode = input.camera;
  /** The Catastro's heights, once they arrive (#303): see `layers.ts::mountCadastre`. */
  let cadastre: SceneCadastre | null = null;
  let ground = takeoffGround(null, scene.terrain.takeoff_m);
  let lastT = 0;
  let lastWall = 0;
  let bearing = Number.NaN;

  // The study area and the blocks in it (#308): pure, decided once.
  const trackPoints: { lon: number; lat: number }[] = [home];
  for (let i = 0; i < columns.n; i++) {
    if (located(columns.lat[i], columns.lon[i])) {
      trackPoints.push({ lon: columns.lon[i], lat: columns.lat[i] });
    }
  }
  const study = studyBox(trackPoints, box);
  const blocks = zoneBlocks(zones, box, study);

  /** The highest drawn top of the blocks, metres over the ground at a point. */
  const highestTopM = (lon: number, lat: number): number => {
    const g = relief ? relief(lon, lat) : null;
    let top = 0;
    for (const b of blocks) {
      const band = bandAt(zones[b.i], g);
      top = Math.max(top, band ? band.top : (zones[b.i].top_m ?? 0));
    }
    return top;
  };
  /** MapLibre's camera-to-centre distance in screen pixels (its default 36,87°
   *  field of view when the transform is not reachable). */
  const cameraToCenterPx = (): number => {
    // biome-ignore lint/suspicious/noExplicitAny: MapLibre's transform is not in its types.
    const t = (map as any).transform;
    const px = t?.cameraToCenterDistance;
    return typeof px === 'number' && px > 0 ? px : 1.5 * map.getCanvas().clientHeight;
  };

  const kept = decimateTrack(columns);
  /** Per sample, the zone whose volume held the aircraft; `null` until the
   *  relief is read (the whole track neutral until then). */
  let states: Int16Array | null = null;
  const trackVertices = (): TrackVertex[] => {
    const indices = states ? withTransitions(kept, states) : kept;
    return indices
      .filter((i) => located(columns.lat[i], columns.lon[i]))
      .map((i) => {
        const z = states ? states[i] : -1;
        const c = z >= 0 ? zoneHex[z] : null;
        return {
          lat: columns.lat[i],
          lon: columns.lon[i],
          height: columns.height[i],
          tMs: columns.tMs[i],
          flown: c ?? p.ink,
          ahead: c ?? p.muted,
        };
      });
  };

  // The camera cannot wander far from the square: every tile it would load
  // outside it is bytes and frames spent on nothing this view is about.
  const padLon = (box.east - box.west) * 0.6;
  const padLat = (box.north - box.south) * 0.6;
  const studyBounds: [[number, number], [number, number]] = [
    [study.west, study.south],
    [study.east, study.north],
  ];

  const map = new LibreMap({
    container,
    style: themedStyle(raw, isDark()) as StyleSpecification,
    bounds: studyBounds,
    fitBoundsOptions: { padding: OVERVIEW_PADDING_PX, maxZoom: 17.5 },
    pitch: OVERVIEW_PITCH,
    bearing: OVERVIEW_BEARING,
    minZoom: 12,
    maxZoom: 19,
    maxPitch: 80,
    maxBounds: [
      [box.west - padLon, box.south - padLat],
      [box.east + padLon, box.north + padLat],
    ],
    pixelRatio: Math.min(window.devicePixelRatio || 1, 2),
    attributionControl: { compact: false },
    locale: maplibreLocale(input.locale),
    fadeDuration: reducedMotion() ? 0 : 300,
  });
  map.addControl(new NavigationControl({ visualizePitch: true, showCompass: true }), 'top-right');
  map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left');
  devHandle('flight3d', map);
  let home0 = {
    center: map.getCenter(),
    zoom: map.getZoom(),
    pitch: OVERVIEW_PITCH,
    bearing: OVERVIEW_BEARING,
  };

  // The labels of the blocks and the marks of the pole: DOM over the canvas,
  // placed by projecting points of the local frame every frame.
  const overlay = document.createElement('div');
  overlay.className = 'scene3d-volume-overlay';
  map.getContainer().append(overlay);

  const colors = () => ({ flown: p.ink, ahead: p.muted, drop: p.ink, aircraft: p.ink });
  const layer: FlightLayer = createFlightLayer({
    home,
    vertices: trackVertices(),
    groundM: ground.metres,
    model: input.aircraft,
    colors: colors(),
  });
  void layer.ready.then((state) => {
    events.onAircraft?.(state);
    map.triggerRepaint();
  });

  // --- The record's photos and videos (2026-10-01) ------------------------------
  const media = input.media;
  const paintClips = () => {
    if (media?.clips.length) {
      layer.setClips(
        media.clips.map((c) => [c.startMs, c.endMs] as [number, number]),
        p.info,
      );
    }
  };
  paintClips();
  /** One dot per photo the record placed, with its point in the layer's frame. */
  const photoDots = (media?.shots ?? [])
    .filter((shot) => located(columns.lat[shot.index], columns.lon[shot.index]))
    .map((shot) => {
      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'scene3d-media-photo';
      el.dataset.mediaPhoto = String(shot.n);
      const name = media?.photoLabel(shot.n, shot.tMs) ?? '';
      el.setAttribute('aria-label', name);
      el.title = name;
      el.style.display = 'none';
      el.addEventListener('click', (event) => {
        event.stopPropagation();
        events.onSeek?.(shot.tMs);
      });
      overlay.append(el);
      const [x, z] = layer.localOf(columns.lat[shot.index], columns.lon[shot.index]);
      const y = Number.isFinite(columns.height[shot.index]) ? columns.height[shot.index] : 0;
      return { el, x, y, z, tMs: shot.tMs };
    });
  let livePhoto = -1;
  const placePhotos = () => {
    for (const dot of photoDots) {
      const s = on.track ? layer.project(dot.x, dot.y, dot.z) : null;
      if (!s) {
        dot.el.style.display = 'none';
        continue;
      }
      dot.el.style.display = '';
      dot.el.style.transform = `translate(${Math.round(s[0])}px, ${Math.round(s[1])}px)`;
    }
  };
  const lightPhoto = (tMs: number) => {
    let best = -1;
    let gap = LIVE_PHOTO_MS;
    for (let k = 0; k < photoDots.length; k++) {
      const d = Math.abs(photoDots[k].tMs - tMs);
      if (d <= gap) {
        gap = d;
        best = k;
      }
    }
    if (best === livePhoto) return;
    if (livePhoto >= 0) photoDots[livePhoto].el.dataset.live = 'false';
    if (best >= 0) photoDots[best].el.dataset.live = 'true';
    livePhoto = best;
  };

  // --- The relief, read once: the profile's ground, the blocks' ground, the pole's.
  const reliefKeys = [
    ...new Set([...demTilesFor(trackPoints, DEM_MAXZOOM), ...demTilesForBox(study, DEM_MAXZOOM)]),
  ];
  const reliefRead: Promise<Relief | null> = readRelief(DEM_TILES, reliefKeys);
  /** The relief and the take-off's ground in it, once read. */
  let relief: Relief | null = null;
  let reference: number | null = null;
  let volumes: ZoneVolumesLayer | null = null;

  const underTrack: Promise<GroundUnderTrack | null> = reliefRead.then((r) => {
    const takeoffM = r ? r(home.lon, home.lat) : null;
    if (!r || takeoffM == null) return null;
    const belowM = new Float32Array(columns.n).fill(Number.NaN);
    for (let i = 0; i < columns.n; i++) {
      if (!located(columns.lat[i], columns.lon[i])) continue;
      const g = r(columns.lon[i], columns.lat[i]);
      if (g == null) return null;
      belowM[i] = g;
    }
    return { takeoffM, belowM };
  });

  void Promise.all([reliefRead, underTrack]).then(([r, under]) => {
    const takeoffM = r ? r(home.lon, home.lat) : null;
    relief = r && takeoffM != null ? r : null;
    reference = relief ? takeoffM : null;
    volumes = createZoneVolumesLayer({
      home,
      groundM: ground.metres,
      referenceM: reference ?? ground.metres,
      zones,
      blocks,
      relief,
      colours: zoneHex,
      inkColour: p.ink,
      overlay,
      study,
      copy: input.volumeCopy,
    });
    volumes.setVisible(on.zones);
    if (map.getLayer(FLIGHT_LAYER_ID) && !map.getLayer(volumes.id)) map.addLayer(volumes);
    // The track by state: the profile's estimate against the profile's bands.
    const profile = heightProfile(columns, under);
    const bands = zoneProfiles(columns, zones, box, profile, under).zones;
    states = volumeStates(profile, bands);
    layer.setTrack(trackVertices());
    draw(lastT, true);
  });

  /** The flight layer goes FIRST and the blocks after it: their faces write no
   *  depth, so drawn after the track they tint it without hiding it. */
  function applyTerrain() {
    if (on.terrain) {
      if (!map.getTerrain()) map.setTerrain({ source: SOURCES.dem, exaggeration: 1 });
    } else if (map.getTerrain()) {
      map.setTerrain(null);
    }
  }

  function mountOwnLayers() {
    if (!map.isStyleLoaded()) return;
    mountRelief(map, p);
    addOrthophoto(map, { visible: on.satellite });
    mountBuildings(map, p);
    mountCadastre(map, p, cadastre, on.buildings);
    for (const [name, ids] of Object.entries(SHARED_LAYERS)) {
      setVisibility(map, ids, on[name as FlightLayerName]);
    }
    map.setLight({
      anchor: 'viewport',
      position: [1.15, 210, 30],
      color: '#ffffff',
      intensity: 0.4,
    });
    applyTerrain();
    if (!map.getLayer(FLIGHT_LAYER_ID)) map.addLayer(layer);
    if (volumes && !map.getLayer(volumes.id)) map.addLayer(volumes);
    layer.setTrackVisible(on.track);
  }
  // `style.load` AND once `load`: the first `style.load` fires inside the
  // constructor with a style object (the trap measured in #292, see `map.ts`).
  map.on('style.load', mountOwnLayers);
  map.once('load', mountOwnLayers);

  // The take-off point: ink over paper, like the shoot's point.
  const dot = document.createElement('span');
  dot.className = 'll-escena-punto';
  const dressDot = () => {
    dot.style.background = p.ink;
    dot.style.borderColor = p.paper;
  };
  dressDot();
  new Marker({ element: dot }).setLngLat([home.lon, home.lat]).addTo(map);

  // Which zone is which: the card with its published band under the pointer.
  wireZoneHover(map, zones, input.zoneCopy, (x, y) => volumes?.pick(x, y) ?? []);

  /** The drawn relief under a point, or null when it has not answered there. */
  function drawnRelief(lon: number, lat: number): number | null {
    if (!map.getTerrain()) return null;
    const value = map.queryTerrainElevation([lon, lat]);
    return value == null || !Number.isFinite(value) ? null : value;
  }

  /** The reference follows the DRAWN relief as its tiles arrive: a sample at
   *  height 0 has to sit on the ground the person sees. */
  function settleGround() {
    const next = takeoffGround(drawnRelief(home.lon, home.lat), scene.terrain.takeoff_m);
    if (next.source === ground.source && Math.abs(next.metres - ground.metres) < 0.25) return;
    ground = next;
    layer.setGround(ground.metres);
    volumes?.setGround(ground.metres);
    events.onGround?.(ground);
    draw(lastT, true);
  }
  map.on('idle', settleGround);
  events.onGround?.(ground);

  // --- The pole's marks ---------------------------------------------------------
  interface PoleMark {
    el: HTMLElement;
    text: HTMLElement;
  }
  const mark = (kind: 'aircraft' | 'floor'): PoleMark => {
    const el = document.createElement('div');
    el.className = 'scene3d-pole-mark';
    el.dataset.kind = kind;
    const text = document.createElement('span');
    text.className = 'scene3d-pole-mark__text';
    el.append(text);
    el.style.display = 'none';
    overlay.append(el);
    return { el, text };
  };
  const aircraftMark = mark('aircraft');
  const floorMarks = Array.from({ length: MAX_POLE_TICKS }, () => mark('floor'));
  /** What the marks show, in the layer's frame; placed on every frame. */
  let poleState: {
    x: number;
    y: number;
    z: number;
    overGround: number | null;
    ticks: { y: number; i: number; floorM: number }[];
    /** The zone whose volume holds the aircraft at the cursor, or -1. */
    inside: number;
  } | null = null;

  function placeMarks() {
    const show = poleState && on.track;
    const canvas = map.getCanvas();
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    /** The marks placed this frame: none may cover another or leave the canvas. */
    const placed: { l: number; t: number; r: number; b: number }[] = [];
    const at = (m: PoleMark, y: number) => {
      const s = show && poleState ? layer.project(poleState.x, y, poleState.z) : null;
      if (!s) {
        m.el.style.display = 'none';
        return;
      }
      m.el.style.display = '';
      const width = m.el.offsetWidth;
      const height = m.el.offsetHeight;
      // The aircraft's figure to the LEFT of the pole, the floors to the right:
      // 54 m and a 60 m floor are five metres apart and would print on each other.
      // The figure takes the right when the left has no room; a mark with no room
      // on either side, or over another, is not drawn (the block's label and the
      // profile still say it).
      const sides = m === aircraftMark ? [true, false] : [false];
      for (const left of sides) {
        // A floor mark starts at the pole (its tick reaches back over it by CSS).
        const l = left ? s[0] - width - 2 : s[0] + 1;
        const box = { l, r: l + width, t: s[1] - height / 2, b: s[1] + height / 2 };
        const fits = box.l >= 4 && box.r <= w - 56 && box.t >= 4 && box.b <= h - 4;
        const free = !placed.some((o) => box.l < o.r && box.r > o.l && box.t < o.b && box.b > o.t);
        if (fits && free) {
          placed.push(box);
          m.el.dataset.side = left ? 'left' : 'right';
          m.el.style.transform = `translate(${Math.round(s[0])}px, ${Math.round(s[1])}px) ${left ? 'translateX(-100%)' : ''} translateY(-50%)`;
          return;
        }
      }
      m.el.style.display = 'none';
    };
    if (poleState && poleState.overGround != null) {
      const zone = poleState.inside >= 0 && on.zones ? zones[poleState.inside] : null;
      const height = document.createElement('span');
      height.textContent = `${Math.round(poleState.overGround)} m ${input.volumeCopy.poleAircraft}`;
      const lines: HTMLElement[] = [height];
      if (zone) {
        const where = document.createElement('span');
        where.className = 'scene3d-pole-mark__inside';
        where.textContent = `${input.volumeCopy.poleInside} ${zone.name ?? input.volumeCopy.unnamed}`;
        lines.push(where);
      }
      aircraftMark.text.replaceChildren(...lines);
      // Inside a zone's volume the mark wears that zone's colour, like the track.
      aircraftMark.el.style.setProperty(
        '--zone',
        zone ? (zoneHex[poleState.inside] ?? p.ink) : 'var(--foreground)',
      );
      at(aircraftMark, poleState.y);
    } else {
      aircraftMark.el.style.display = 'none';
    }
    floorMarks.forEach((m, k) => {
      const tick = poleState?.ticks[k];
      if (!tick || !on.zones) {
        m.el.style.display = 'none';
        return;
      }
      const z = zones[tick.i];
      m.text.textContent = `${Math.round(tick.floorM)} m · ${input.volumeCopy.poleFloorOf} ${z.name ?? input.volumeCopy.unnamed}`;
      m.el.style.setProperty('--zone', zoneHex[tick.i] ?? p.ink);
      at(m, tick.y);
    });
  }
  layer.onFrame = () => {
    placeMarks();
    placePhotos();
  };

  // The camera does not move until the map has loaded: a `jumpTo` with an
  // elevation before the style and the relief exist left the view grey and the
  // pitch at 20° (measured in headless Chrome, 2026-09-23).
  let loaded = false;
  map.once('load', () => {
    loaded = true;
    frameStudy();
    applyCamera();
  });

  /** The overview: the study area's four corners on screen, oblique. MapLibre
   *  fits bounds for a camera looking straight down; at 66° the near side
   *  swells, so the zoom steps back until every corner is inside the padding. */
  function frameStudy() {
    const fit = map.cameraForBounds(studyBounds, {
      padding: OVERVIEW_PADDING_PX,
      bearing: OVERVIEW_BEARING,
    });
    if (!fit) return;
    const canvas = map.getCanvas();
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    let zoom = fit.zoom ?? map.getZoom();
    const corners: [number, number][] = [
      [study.west, study.south],
      [study.east, study.south],
      [study.east, study.north],
      [study.west, study.north],
    ];
    for (let step = 0; step < 30; step++) {
      map.jumpTo({
        center: fit.center,
        zoom,
        pitch: OVERVIEW_PITCH,
        bearing: OVERVIEW_BEARING,
      });
      const inside = corners.every((c) => {
        const s = map.project(c);
        return (
          s.x >= OVERVIEW_PADDING_PX / 2 &&
          s.x <= w - OVERVIEW_PADDING_PX / 2 &&
          s.y >= OVERVIEW_PADDING_PX / 2 &&
          s.y <= h - OVERVIEW_PADDING_PX / 2
        );
      });
      if (inside) break;
      zoom -= 0.1;
    }
    home0 = { center: map.getCenter(), zoom, pitch: OVERVIEW_PITCH, bearing: OVERVIEW_BEARING };
  }

  let lastReadout = 0;
  let pendingReadout: ReturnType<typeof setTimeout> | null = null;
  function readout(pose: ReturnType<typeof poseAt>, below: number | null) {
    events.onReadout?.({
      heightM: Number.isFinite(pose.height) ? pose.height : null,
      overGroundM: heightOverGround(ground, pose.height, below),
    });
  }

  function draw(tMs: number, quiet = false) {
    const pose = poseAt(columns, tMs);
    const below = drawnRelief(pose.lon, pose.lat);
    // The pole stands on OUR read of the relief (the blocks' and the profile's
    // ground) once it is in; until then on the drawn relief, without marks.
    let pole: { bottom: number | null; top: number | null } = {
      bottom: below == null ? null : below - ground.metres,
      top: null,
    };
    if (Number.isFinite(pose.lat) && Number.isFinite(pose.lon)) {
      const [x, z] = layer.localOf(pose.lat, pose.lon);
      const g = relief ? relief(pose.lon, pose.lat) : null;
      if (g != null && reference != null) {
        const bottom = g - reference;
        const ticks = poleTicks(zones, pose.lon, pose.lat, g)
          .slice(0, MAX_POLE_TICKS)
          .map((t) => ({ ...t, y: bottom + t.floorM }));
        pole = { bottom, top: ticks.length ? ticks[ticks.length - 1].y : null };
        poleState = {
          x,
          y: pose.height,
          z,
          overGround: Number.isFinite(pose.height) ? pose.height - bottom : null,
          ticks: on.zones ? ticks : [],
          inside: states ? states[pose.index] : -1,
        };
      } else {
        poleState = { x, y: pose.height, z, overGround: null, ticks: [], inside: -1 };
      }
    } else {
      poleState = null;
    }
    layer.setPose(pose, tMs, pole, map.getZoom());
    lightPhoto(tMs);
    const wall = performance.now();
    const jumped = Math.abs(tMs - lastT) > SNAP_AFTER_MS;
    if (!quiet && loaded && Number.isFinite(pose.lat) && mode !== 'free') {
      const elevation = absoluteAltitude(ground, pose.height);
      if (mode === 'follow') {
        const dt = Math.min(200, wall - lastWall);
        bearing =
          jumped || !Number.isFinite(bearing)
            ? pose.yaw
            : smoothBearing(bearing, pose.yaw, Number.isFinite(dt) ? dt : 0);
        // Outside every block: above the highest top drawn around the aircraft
        // (and its margin), looking down at the aircraft along FOLLOW_PITCH.
        const groundAbs = below ?? ground.metres;
        const distance = followDistanceM(
          elevation,
          groundAbs + highestTopM(pose.lon, pose.lat) + FOLLOW_CLEARANCE_M,
          FOLLOW_PITCH,
          FOLLOW_MIN_DISTANCE_M,
        );
        map.jumpTo({
          center: [pose.lon, pose.lat],
          elevation,
          pitch: FOLLOW_PITCH,
          zoom: zoomForCameraDistance(distance, pose.lat, cameraToCenterPx()),
          bearing: Number.isFinite(bearing) ? bearing : map.getBearing(),
        });
      } else {
        map.jumpTo({ center: [pose.lon, pose.lat], elevation });
      }
    }
    lastT = tMs;
    lastWall = wall;
    // Ten times a second at most, and the LAST value always arrives: a throttle
    // that drops the final one leaves the figure behind the cursor.
    if (pendingReadout) clearTimeout(pendingReadout);
    pendingReadout = null;
    if (wall - lastReadout > 100 || quiet) {
      lastReadout = wall;
      readout(pose, below);
    } else {
      pendingReadout = setTimeout(() => {
        lastReadout = performance.now();
        readout(pose, below);
      }, 100);
    }
    map.triggerRepaint();
  }

  function applyCamera() {
    // The two moving modes look at the aircraft in the air, not at the ground
    // under it; `free` goes back to MapLibre's own ground-clamped centre.
    map.setCenterClampedToGround(mode === 'free');
    if (mode !== 'free') draw(lastT);
  }

  // A click on the track seeks the clock (the scene's half of «both ways»).
  map.on('click', (e) => {
    const k = nearestPoint(layer.screenPoints(), e.point.x, e.point.y);
    if (k != null) events.onSeek?.(layer.vertexTime(k));
  });

  const observer = new MutationObserver(() => {
    p = palette();
    zoneHex = zoneHexColours(zones, p);
    dressDot();
    layer.setColors(colors());
    layer.setTrack(trackVertices());
    paintClips();
    volumes?.setColours(zoneHex, p.ink);
    map.setStyle(themedStyle(raw, isDark()) as StyleSpecification);
  });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

  return {
    setTime(tMs) {
      draw(tMs);
    },
    setCadastre(answer) {
      cadastre = answer;
      // Mounted now if the style is up, else by `mountOwnLayers` when it is.
      if (map.isStyleLoaded()) mountCadastre(map, p, cadastre, on.buildings);
      map.triggerRepaint();
      return cadastreDrawable(answer);
    },
    groundUnderTrack() {
      return underTrack;
    },
    setCamera(next) {
      mode = next;
      bearing = Number.NaN;
      if (loaded) applyCamera();
    },
    setLayer(name, visible) {
      on[name] = visible;
      if (name === 'satellite') showOrthophoto(map, visible);
      else if (name === 'track') {
        layer.setTrackVisible(visible);
        map.triggerRepaint();
      } else if (name === 'zones') {
        volumes?.setVisible(visible);
        draw(lastT, true);
      } else {
        setVisibility(map, SHARED_LAYERS[name], visible);
        if (name === 'terrain') {
          applyTerrain();
          settleGround();
        }
      }
    },
    reset() {
      mode = 'free';
      map.setCenterClampedToGround(true);
      const view = { ...home0 };
      if (reducedMotion()) map.jumpTo(view);
      else map.easeTo({ ...view, duration: 600 });
    },
    dispose() {
      if (pendingReadout) clearTimeout(pendingReadout);
      observer.disconnect();
      volumes?.dispose();
      overlay.remove();
      map.remove();
    },
  };
}
