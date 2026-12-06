// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The shoot's area drawn in 3D (issue #292): relief, buildings, UAS zone volumes,
 * the operation, the 120 m plane and the sun.
 *
 * **Only reached through a dynamic `import()` behind `view.ts::canDraw3d`.** By
 * the owner's rule of 2026-09-23 a phone gets the same facts as text and must
 * not download a byte of this — MapLibre, the terrain tiles or three.js — and
 * `test_scene3d_gate.py` fails if anything imports this module statically.
 *
 * ## The four sources, and why each
 *
 * - **Relief: AWS Terrain Tiles** (terrarium PNG, `elevation-tiles-prod`),
 *   Mapzen's open dataset on the AWS Registry of Open Data. Over Spain every tile
 *   from z11 up is EU-DEM (Copernicus, 25 m) — read in the tiles' own
 *   `x-amz-meta-x-imagery-sources` header on 2026-09-23 — and z10 mixes in SRTM,
 *   GMTED2010 and ETOPO1. Free for commercial use with attribution
 *   (`DEM_ATTRIBUTION`, from tilezen/joerd's `docs/attribution.md`). MapTiler is
 *   out by licence; the IGN's MDT is served as a STYLED image (WMTS layers
 *   «Elevaciones» and «Relieve», PNG/JPEG colour ramps and hillshade), never as
 *   encoded heights, so MapLibre cannot build a terrain from it.
 * - **Buildings: OpenFreeMap's `building` layer** (OpenMapTiles), extruded by
 *   `render_height`/`render_min_height`: no extra call, the base map's own tiles.
 * - **Zones, terrain figure and buildings summary: `GET /v1/shoots/{id}/scene`**,
 *   already converted and clipped by the API.
 * - **Sun: `/v1/geo/light`**, arithmetic on the API.
 *
 * ## The budget, measured (see CLAUDE.md «El rodaje en 3D»)
 *
 * The DEM stops at z12 (`DEM_MAXZOOM`: the 25 m model gains nothing from z13's
 * bytes), buildings start at z14 (where OpenMapTiles has them all), the pixel
 * ratio is capped at 2, the camera cannot leave the scene's square and nothing
 * animates on its own: the map repaints when somebody moves it.
 */

import {
  Map as LibreMap,
  Marker,
  NavigationControl,
  ScaleControl,
  type StyleSpecification,
} from 'maplibre-gl';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { LocationArea, SceneCadastre, ShootScene, SunSample } from '@/lib/api';
import {
  addOrthophoto,
  baseStyle,
  devHandle,
  maplibreLocale,
  showOrthophoto,
  themedStyle,
} from '@/lib/maplibre-comun';
import { readRelief } from './dem';
import { demTilesForBox } from './flight-view';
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
  SOURCES as SHARED_SOURCES,
  setVisibility as setLayerVisibility,
  wireZoneHover,
  type ZoneHoverCopy,
  zoneHexColours,
} from './layers';
import {
  cadastreDrawable,
  cells,
  cellsWithin,
  circle,
  lightPosition,
  towardsBearing,
} from './view';
import { shootStudyBox, zoneBlocks } from './volumes';
import type { ZoneVolumesCopy, ZoneVolumesLayer } from './zone-volumes';

// The relief's constants moved to `layers.ts` with the rest of what the flight's
// view (#303) draws the same way; re-exported so this module's surface is unchanged.
export { DEM_ATTRIBUTION, DEM_MAXZOOM, DEM_TILES } from './layers';

/** The 120 m plane is a mosaic of cells this size, so it follows the ground. */
export const CEILING_CELL_M = 200;

/**
 * The 120 m plane is drawn within this distance of the take-off point, not over
 * the whole square. Measured in the browser: a plane over all 3 km at 120 m
 * reads as the ground itself from a tilted camera; a floating disc around the
 * operation shows its edge, and the edge is what makes its height legible.
 */
export const CEILING_RADIUS_M = 600;

/** The take-off point, drawn as a column this wide when the location has no area. */
export const POINT_RADIUS_M = 8;

/** The drone model is drawn this many metres across, whatever its real size. */
export const AIRCRAFT_SPAN_M = 36;

export type LayerName =
  | 'terrain'
  | 'buildings'
  | 'zones'
  | 'operation'
  | 'ceiling'
  | 'sun'
  | 'aircraft'
  | 'satellite';

export interface SceneInput {
  scene: ShootScene;
  areas: LocationArea[];
  sun: SunSample | null;
  locale: string;
  aircraft: AircraftModel3D | null;
  /** What the card over a zone says (the zone list's own sentences). */
  zoneCopy: ZoneHoverCopy;
  /** What a zone block's label says (#308). */
  volumeCopy: ZoneVolumesCopy;
}

export interface SceneEvents {
  /** The aircraft layer: `loading` → `ready` | `failed`. */
  onAircraft?: (state: 'loading' | 'ready' | 'failed') => void;
}

export interface SceneHandle {
  setLayer(name: LayerName, on: boolean): void;
  /** Swap the Catastro's heights in (#303); returns whether anything was drawn. */
  setCadastre(answer: SceneCadastre): boolean;
  isOn(name: LayerName): boolean;
  setTilted(tilted: boolean): void;
  reset(): void;
  dispose(): void;
}

// biome-ignore lint/suspicious/noExplicitAny: a style layer is JSON here.
type Json = any;

const SOURCES = {
  ...SHARED_SOURCES,
  operation: 'escena-operacion',
  ceiling: 'escena-techo',
} as const;

const LAYERS: Record<
  Exclude<LayerName, 'sun' | 'aircraft' | 'satellite' | 'zones'>,
  readonly string[]
> = {
  ...SHARED_LAYERS,
  operation: ['escena-operacion'],
  ceiling: ['escena-techo'],
};

/** The operation's volume: the location's drawn areas, else a column at the point. */
function operationFeatures(input: SceneInput) {
  const { scene, areas } = input;
  const height = scene.max_height_m ?? 0;
  const rings =
    areas.length > 0
      ? areas.map((a) => a.ring)
      : [circle(scene.lon as number, scene.lat as number, POINT_RADIUS_M)];
  return {
    type: 'FeatureCollection' as const,
    features: rings.map((ring, i) => ({
      type: 'Feature' as const,
      id: i,
      properties: { top: height },
      geometry: { type: 'Polygon' as const, coordinates: [ring] },
    })),
  };
}

function ceilingFeatures(input: SceneInput) {
  const { box, lat, lon } = input.scene;
  if (!box || lat == null || lon == null) {
    return { type: 'FeatureCollection' as const, features: [] };
  }
  const top = input.scene.open_category_ceiling_m;
  return {
    type: 'FeatureCollection' as const,
    features: cellsWithin(cells(box, CEILING_CELL_M), lon, lat, CEILING_RADIUS_M).map(
      (ring, i) => ({
        type: 'Feature' as const,
        id: i,
        properties: { base: top - 1, top },
        geometry: { type: 'Polygon' as const, coordinates: [ring] },
      }),
    ),
  };
}

export async function mountScene(
  container: HTMLElement,
  input: SceneInput,
  events: SceneEvents = {},
): Promise<SceneHandle> {
  const { scene } = input;
  if (scene.lat == null || scene.lon == null || !scene.box) {
    throw new Error('scene without a point');
  }
  const lat = scene.lat;
  const lon = scene.lon;
  const box = scene.box;
  const raw = await baseStyle();
  let p = palette();

  const on: Record<LayerName, boolean> = {
    terrain: true,
    buildings: true,
    zones: true,
    operation: true,
    ceiling: true,
    sun: input.sun != null,
    aircraft: input.aircraft != null,
    satellite: false,
  };
  let tilted = true;
  /** The Catastro's heights, once they arrive (#303): see `layers.ts::mountCadastre`. */
  let cadastre: SceneCadastre | null = null;

  // The camera cannot wander far from the square: every tile it would load
  // outside it is bytes and frames spent on nothing this page is about.
  const padLon = (box.east - box.west) * 0.6;
  const padLat = (box.north - box.south) * 0.6;

  const map = new LibreMap({
    container,
    style: themedStyle(raw, isDark()) as StyleSpecification,
    center: [lon, lat],
    zoom: 15,
    pitch: 60,
    bearing: -20,
    minZoom: 12,
    maxZoom: 18,
    maxPitch: 75,
    maxBounds: [
      [box.west - padLon, box.south - padLat],
      [box.east + padLon, box.north + padLat],
    ],
    // The whole budget of a retina screen is not needed to read a relief.
    pixelRatio: Math.min(window.devicePixelRatio || 1, 2),
    attributionControl: { compact: false },
    locale: maplibreLocale(input.locale),
    fadeDuration: reducedMotion() ? 0 : 300,
  });
  map.addControl(new NavigationControl({ visualizePitch: true, showCompass: true }), 'top-right');
  map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left');
  devHandle('scene3d', map);

  const home = { center: [lon, lat] as [number, number], zoom: 15, pitch: 60, bearing: -20 };

  // The aircraft's custom layer, created on first use (see `ensureAircraft`).
  // biome-ignore lint/suspicious/noExplicitAny: MapLibre's custom layer interface.
  let aircraftLayer: any = null;
  let aircraftLoading: Promise<void> | null = null;
  /** The zones' blocks (#308), once three.js and the relief are in. */
  let volumes: ZoneVolumesLayer | null = null;

  /**
   * Where the aircraft goes in the stack: BEFORE the 120 m disc and the zones,
   * for the depth-buffer reason written in `mountOwnLayers` — added last, it
   * stood under the translucent disc and was never drawn (measured).
   */
  function below(): string | undefined {
    return map.getLayer('escena-techo') ? 'escena-techo' : undefined;
  }

  function setVisibility(ids: readonly string[], visible: boolean) {
    setLayerVisibility(map, ids, visible);
  }

  function applyLight() {
    const position = on.sun ? lightPosition(input.sun) : null;
    map.setLight(
      position
        ? { anchor: 'map', position, color: '#ffffff', intensity: 0.55 }
        : { anchor: 'viewport', position: [1.15, 210, 30], color: '#ffffff', intensity: 0.4 },
    );
  }

  function applyTerrain() {
    if (on.terrain && tilted) {
      if (!map.getTerrain()) map.setTerrain({ source: SOURCES.dem, exaggeration: 1 });
    } else if (map.getTerrain()) {
      map.setTerrain(null);
    }
  }

  /**
   * Everything this module adds to the style. Idempotent, and called on
   * `style.load`: a theme change is a `setStyle`, and MapLibre's diff takes down
   * the sources and layers the new style does not carry — i.e. ours.
   */
  function mountOwnLayers() {
    if (!map.isStyleLoaded()) return;
    mountRelief(map, p);
    addOrthophoto(map, { visible: on.satellite });
    mountBuildings(map, p);

    // ORDER MATTERS, measured: every fill-extrusion shares one depth buffer, so
    // a translucent layer drawn FIRST hides what lies behind it — the 120 m disc
    // swallowed the operation's column, and a TMA's floor plate at 305 m then
    // swallowed the disc. Seen from above, the low things go first: buildings,
    // the operation, the 120 m disc, and the zones' curtains last.
    if (scene.max_height_m != null && scene.max_height_m > 0) {
      if (!map.getSource(SOURCES.operation)) {
        map.addSource(SOURCES.operation, { type: 'geojson', data: operationFeatures(input) });
      }
      if (!map.getLayer('escena-operacion')) {
        map.addLayer({
          id: 'escena-operacion',
          type: 'fill-extrusion',
          source: SOURCES.operation,
          paint: {
            'fill-extrusion-color': p.ink,
            'fill-extrusion-base': 0,
            'fill-extrusion-height': ['get', 'top'],
            'fill-extrusion-opacity': 0.6,
          },
        } as Json);
      } else {
        map.setPaintProperty('escena-operacion', 'fill-extrusion-color', p.ink);
      }
    }

    if (!map.getSource(SOURCES.ceiling)) {
      map.addSource(SOURCES.ceiling, { type: 'geojson', data: ceilingFeatures(input) });
    }
    if (!map.getLayer('escena-techo')) {
      map.addLayer({
        id: 'escena-techo',
        type: 'fill-extrusion',
        source: SOURCES.ceiling,
        paint: {
          'fill-extrusion-color': p.ceiling,
          'fill-extrusion-base': ['get', 'base'],
          'fill-extrusion-height': ['get', 'top'],
          'fill-extrusion-opacity': 0.2,
        },
      } as Json);
    }

    mountCadastre(map, p, cadastre, on.buildings);
    for (const [name, ids] of Object.entries(LAYERS)) {
      setVisibility(ids, on[name as LayerName]);
    }
    applyLight();
    applyTerrain();
    // The zones' blocks go BEFORE the 120 m disc and the aircraft: their faces
    // write no depth, so the disc drawn after them tints them and hides nothing.
    if (volumes && !map.getLayer(volumes.id)) map.addLayer(volumes, below());
    if (aircraftLayer && !map.getLayer(aircraftLayer.id) && on.aircraft) {
      map.addLayer(aircraftLayer, below());
    }
  }

  // ONCE per style, on `style.load` — which fires on the first load and after
  // every `setStyle` (the theme switch). NOT on `styledata` or `idle`, which is
  // what the shoot's 2D map does: here `setLight` and `setTerrain` are style
  // changes themselves, so hanging them off `styledata` is a loop that repaints
  // for ever — measured, the map never reported `loaded()`.
  //
  // And ALSO once on `load`: with a style OBJECT the first `style.load` fires
  // inside the constructor, before this line can listen to it (measured: an
  // empty scene with no terrain requested). `load` is always later.
  map.on('style.load', mountOwnLayers);
  map.once('load', mountOwnLayers);

  // The take-off point: ink over paper, the shoot map's own decision. A DOM
  // marker sits on the terrain by itself and survives a `setStyle`.
  const dot = document.createElement('span');
  dot.className = 'll-escena-punto';
  const dressDot = () => {
    dot.style.background = p.ink;
    dot.style.borderColor = p.paper;
  };
  dressDot();
  new Marker({ element: dot }).setLngLat([lon, lat]).addTo(map);

  // THE ZONES AS BLOCKS (#308), clipped to a study area around the point, on
  // the relief read from the tiles the view draws. three.js arrives with them,
  // by a dynamic import: the same chunk as the aircraft's.
  const study = shootStudyBox({ lon, lat }, input.areas, box);
  const blocks = zoneBlocks(scene.zones.items, box, study);
  const overlay = document.createElement('div');
  overlay.className = 'scene3d-volume-overlay';
  map.getContainer().append(overlay);
  void (async () => {
    if (blocks.length === 0) return;
    const [{ createZoneVolumesLayer }, relief] = await Promise.all([
      import('./zone-volumes'),
      readRelief(DEM_TILES, demTilesForBox(study, DEM_MAXZOOM)),
    ]);
    const reference = relief ? relief(lon, lat) : null;
    const groundM = reference ?? scene.terrain.takeoff_m ?? 0;
    volumes = createZoneVolumesLayer({
      home: { lat, lon },
      groundM,
      referenceM: groundM,
      zones: scene.zones.items,
      blocks,
      relief: reference == null ? null : relief,
      colours: zoneHexColours(scene.zones.items, p),
      inkColour: p.ink,
      overlay,
      study,
      copy: input.volumeCopy,
    });
    volumes.setVisible(on.zones);
    // Our own layers mounted means the style is up; `isStyleLoaded()` answers
    // false while tiles load (measured, #303), and then `mountOwnLayers` adds it.
    if (map.getLayer('escena-sombreado') && !map.getLayer(volumes.id)) {
      map.addLayer(volumes, below());
    }
    map.triggerRepaint();
  })().catch((error) => {
    // The blocks are an addition to the view: without them it still stands, and
    // the list under it still names every zone.
    console.error('[scene3d] the zones could not be drawn', error);
  });
  wireZoneHover(map, scene.zones.items, input.zoneCopy, (x, y) => volumes?.pick(x, y) ?? []);

  // The sun's side: a marker 450 m from the point towards the solar azimuth.
  let sunMarker: Marker | null = null;
  if (input.sun && input.sun.elevation_deg > 0) {
    const el = document.createElement('span');
    el.className = 'll-escena-sol';
    el.setAttribute('aria-hidden', 'true');
    sunMarker = new Marker({ element: el })
      .setLngLat(towardsBearing(lon, lat, input.sun.azimuth_deg, 450))
      .addTo(map);
  }

  // ── The aircraft, only when asked for and only then downloaded ──
  async function ensureAircraft() {
    if (!input.aircraft || aircraftLayer || aircraftLoading) return aircraftLoading;
    events.onAircraft?.('loading');
    aircraftLoading = (async () => {
      try {
        const { createAircraftLayer } = await import('./aircraft-layer');
        await new Promise<void>((resolve) => {
          if (map.isStyleLoaded()) resolve();
          else map.once('idle', () => resolve());
        });
        const ground = map.queryTerrainElevation([lon, lat]) ?? 0;
        aircraftLayer = await createAircraftLayer({
          lon,
          lat,
          altitudeM: ground + (scene.max_height_m ?? scene.open_category_ceiling_m),
          model: input.aircraft as AircraftModel3D,
          spanM: AIRCRAFT_SPAN_M,
        });
        if (on.aircraft && !map.getLayer(aircraftLayer.id)) map.addLayer(aircraftLayer, below());
        events.onAircraft?.('ready');
      } catch {
        aircraftLayer = null;
        events.onAircraft?.('failed');
      } finally {
        aircraftLoading = null;
      }
    })();
    return aircraftLoading;
  }
  if (on.aircraft) {
    // After the first quiet frame: the relief and the zones come first.
    map.once('idle', () => {
      void ensureAircraft();
    });
  }

  const observer = new MutationObserver(() => {
    p = palette();
    dressDot();
    volumes?.setColours(zoneHexColours(scene.zones.items, p), p.ink);
    map.setStyle(themedStyle(raw, isDark()) as StyleSpecification);
  });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

  const move = (view: typeof home) => {
    if (reducedMotion()) map.jumpTo(view);
    else map.easeTo({ ...view, duration: 600 });
  };

  return {
    setLayer(name, visible) {
      on[name] = visible;
      if (name === 'satellite') showOrthophoto(map, visible);
      else if (name === 'terrain') {
        setVisibility(LAYERS.terrain, visible);
        applyTerrain();
      } else if (name === 'sun') {
        applyLight();
        if (sunMarker) sunMarker.getElement().style.display = visible ? '' : 'none';
      } else if (name === 'aircraft') {
        if (visible) {
          if (aircraftLayer && !map.getLayer(aircraftLayer.id))
            map.addLayer(aircraftLayer, below());
          else void ensureAircraft();
        } else if (aircraftLayer && map.getLayer(aircraftLayer.id)) {
          map.removeLayer(aircraftLayer.id);
        }
      } else if (name === 'zones') {
        volumes?.setVisible(visible);
      } else {
        setVisibility(LAYERS[name], visible);
      }
    },
    isOn(name) {
      return on[name];
    },
    setCadastre(answer) {
      cadastre = answer;
      // Mounted now if the style is up, else by `mountOwnLayers` when it is: the
      // answer is what decides, not the moment (measured: `isStyleLoaded()` is
      // false while tiles load, and the swap happened anyway on the next mount).
      if (map.isStyleLoaded()) mountCadastre(map, p, cadastre, on.buildings);
      return cadastreDrawable(answer);
    },
    setTilted(value) {
      tilted = value;
      applyTerrain();
      move(value ? home : { ...home, pitch: 0, bearing: 0 });
    },
    reset() {
      tilted = true;
      applyTerrain();
      move(home);
    },
    dispose() {
      observer.disconnect();
      volumes?.dispose();
      overlay.remove();
      map.remove();
    },
  };
}
