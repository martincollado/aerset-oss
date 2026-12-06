// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The pieces of a 3D scene that the SHOOT's view (#292) and the FLIGHT's (#303,
 * the analysis screen's replay in 3D) draw the same way: the relief, the extruded
 * buildings, the card over a zone, and the palette they are all painted in —
 * each zone's own colour included. The zones themselves are blocks drawn by
 * `zone-volumes.ts` since #308.
 *
 * **One module and not two copies**, for the reason every twin in this repository
 * has taught: a zone drawn one way on the shoot's page and another on the
 * flight's is a zone that looks like two zones. `map.ts` and `flight-map.ts` both
 * mount these; each adds only what is its own (the operation and the 120 m disc
 * around a planned point; the track and the aircraft of a recorded flight).
 *
 * **Heavy by construction**: it imports MapLibre's types and the map helpers, so
 * like `map.ts` it is only reached from inside the dynamically imported drawing
 * — `test_scene3d_gate.py` names it among the modules no light file may import.
 *
 * ## The layer ids are the shoot view's, and they are load-bearing
 *
 * `escena-*`, as #292 shipped them: the ORDER of the extrusions is decided by
 * these ids (`below()` in both views), because every fill-extrusion shares one
 * depth buffer and a translucent one drawn first hides what lies behind it —
 * measured in #292, see `map.ts`.
 */

import { type Map as LibreMap, Popup } from 'maplibre-gl';
import type { SceneBox, SceneCadastre, SceneZone } from '@/lib/api';
import { hex, token } from '@/lib/maplibre-comun';
import { boxPolygon, cadastreDrawable, cadastreFeatures } from './view';
import { zoneColourTokens } from './volumes';
import './scene3d.css';

export const DEM_TILES = 'https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png';

/**
 * Where the DEM stops. Measured over Santander on 2026-09-23: z11 27 KB, z12
 * 59 KB, z13 84 KB, z14 45 KB, all EU-DEM (25 m). At 43° N a z12 tile of 256 px
 * is ~28 m a pixel, i.e. the model's own resolution; z13 would download 40 %
 * more bytes for pixels the model does not have. MapLibre over-zooms past it.
 */
export const DEM_MAXZOOM = 12;

/** Terrain Tiles' required attribution (tilezen/joerd, `docs/attribution.md`),
 *  for the sources that cover Spain. It is a licence condition, not courtesy. */
export const DEM_ATTRIBUTION =
  'Relieve: <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank" rel="noopener noreferrer">Terrain Tiles</a> · Produced using Copernicus data and information funded by the European Union - EU-DEM layers · SRTM and GMTED2010 courtesy of the U.S. Geological Survey · ETOPO1: NOAA';

export const SOURCES = {
  dem: 'escena-dem',
  hillshade: 'escena-dem-sombreado',
} as const;

/** The ids of the shared MapLibre layers, by what a toggle calls them. The zones
 *  are not among them since #308: they are the three.js layer of
 *  `zone-volumes.ts`, which the views switch on and off themselves. */
export const SHARED_LAYERS = {
  terrain: ['escena-sombreado'],
  buildings: ['escena-edificios', 'escena-edificios-catastro'],
} as const;

// biome-ignore lint/suspicious/noExplicitAny: a style layer is JSON here.
type Json = any;

export type Palette = ReturnType<typeof palette>;

/** The palette, resolved against the theme set RIGHT NOW (the tokens carry it). */
export function palette() {
  const paper = hex(token('--background'), '#ffffff');
  const over = (value: string) => hex(value, paper);
  return {
    paper,
    ink: over(token('--foreground')),
    prohibited: over(token('--destructive')),
    notice: over(token('--warn')),
    info: over(token('--info')),
    other: over(token('--muted-foreground')),
    building: over(token('--muted-foreground')),
    // The 120 m disc is a reference, not a zone: grey since #308, so it does not
    // read as a second zone next to the blocks, which wear the brand's colours
    // (`--info` among them).
    ceiling: over(token('--muted-foreground')),
    shadow: over(token('--foreground')),
    muted: over(token('--muted-foreground')),
    cadastre: over(token('--chart-4')),
  };
}

export function isDark(): boolean {
  return document.documentElement.classList.contains('dark');
}

export function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function setVisibility(map: LibreMap, ids: readonly string[], visible: boolean): void {
  for (const id of ids) {
    if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none');
  }
}

/**
 * The DEM sources and the hillshade under the labels. Idempotent: called on every
 * `style.load`, because a theme change is a `setStyle` and MapLibre's diff takes
 * down whatever the new style does not carry — i.e. ours.
 */
export function mountRelief(map: LibreMap, p: Palette): void {
  const firstLabel = map.getStyle().layers.find((l: Json) => l.type === 'symbol')?.id;
  for (const id of [SOURCES.dem, SOURCES.hillshade]) {
    // Two sources over the SAME tiles, terrain and hillshade: MapLibre's own
    // example keeps them apart, and the browser's cache serves the second read.
    if (!map.getSource(id)) {
      map.addSource(id, {
        type: 'raster-dem',
        tiles: [DEM_TILES],
        encoding: 'terrarium',
        tileSize: 256,
        maxzoom: DEM_MAXZOOM,
        attribution: DEM_ATTRIBUTION,
      });
    }
  }
  if (!map.getLayer('escena-sombreado')) {
    map.addLayer(
      {
        id: 'escena-sombreado',
        type: 'hillshade',
        source: SOURCES.hillshade,
        paint: {
          'hillshade-shadow-color': p.shadow,
          'hillshade-highlight-color': p.paper,
          'hillshade-accent-color': p.shadow,
          'hillshade-exaggeration': 0.35,
        },
      } as Json,
      firstLabel,
    );
  }
}

/** OpenFreeMap's `building` layer, extruded by `render_height`. */
export function mountBuildings(map: LibreMap, p: Palette): void {
  if (!map.getLayer('escena-edificios')) {
    map.addLayer({
      id: 'escena-edificios',
      type: 'fill-extrusion',
      source: 'openmaptiles',
      'source-layer': 'building',
      minzoom: 14,
      filter: ['!=', ['get', 'hide_3d'], true],
      paint: {
        'fill-extrusion-color': p.building,
        'fill-extrusion-height': ['max', 0, ['coalesce', ['get', 'render_height'], 0]],
        'fill-extrusion-base': ['max', 0, ['coalesce', ['get', 'render_min_height'], 0]],
        'fill-extrusion-opacity': 0.75,
      },
    } as Json);
  }
}

/** The OpenStreetMap buildings' own filter, before any Catastro swap. */
const OSM_BUILDINGS_FILTER: Json = ['!=', ['get', 'hide_3d'], true];

/**
 * THE CATASTRO'S HEIGHTS swapped in (#303), after the view is interactive.
 *
 * Inside the box the Catastro was asked, OpenStreetMap's buildings are hidden (a
 * building that TOUCHES the box: `distance` to the box polygon is 0) and the
 * Catastro's parts are extruded to their ESTIMATED height, in `--chart-4` so the
 * two sources read apart and the legend can say which is which. Idempotent and
 * re-applied on every `style.load` (a theme change drops our layers). Returns
 * whether anything was swapped: an answer without parts leaves OpenStreetMap
 * standing, and the page says why.
 */
export function mountCadastre(
  map: LibreMap,
  p: Palette,
  answer: SceneCadastre | null,
  visible: boolean,
): boolean {
  const drawn = cadastreDrawable(answer);
  if (map.getLayer('escena-edificios')) {
    map.setFilter(
      'escena-edificios',
      drawn
        ? ['all', OSM_BUILDINGS_FILTER, ['>', ['distance', boxPolygon(answer.box as SceneBox)], 0]]
        : OSM_BUILDINGS_FILTER,
    );
  }
  if (!drawn) return false;
  if (!map.getSource('escena-catastro')) {
    // The attribution is a licence condition (CC BY 4.0), so it rides on the source
    // and shows in the map's attribution control while the layer is there.
    map.addSource('escena-catastro', {
      type: 'geojson',
      data: cadastreFeatures(answer.parts),
      attribution: `${answer.attribution} · <a href="${answer.licence_url}" target="_blank" rel="noopener noreferrer">${answer.licence}</a>`,
    });
  }
  if (!map.getLayer('escena-edificios-catastro')) {
    // Right after the OpenStreetMap buildings: the low things first, for the
    // depth-buffer reason in the header.
    const next = map.getStyle().layers.findIndex((l: Json) => l.id === 'escena-edificios');
    const before = next >= 0 ? map.getStyle().layers[next + 1]?.id : undefined;
    map.addLayer(
      {
        id: 'escena-edificios-catastro',
        type: 'fill-extrusion',
        source: 'escena-catastro',
        minzoom: 14,
        layout: { visibility: visible ? 'visible' : 'none' },
        paint: {
          'fill-extrusion-color': p.cadastre,
          'fill-extrusion-height': ['get', 'height'],
          'fill-extrusion-base': 0,
          'fill-extrusion-opacity': 0.8,
        },
      } as Json,
      before,
    );
  } else {
    map.setPaintProperty('escena-edificios-catastro', 'fill-extrusion-color', p.cadastre);
  }
  return true;
}

/**
 * Each drawn zone's colour, `#rrggbb`, by index in the list (`null` for a zone
 * that is not drawn): the token `volumes.ts::zoneColourTokens` assigns it,
 * resolved against the theme set RIGHT NOW. The 3D block, its label, the track
 * inside it, the profile's band and the legend all read this one assignment.
 */
export function zoneHexColours(zones: SceneZone[], p: Palette): (string | null)[] {
  return zoneColourTokens(zones).map((t) => (t ? hex(token(t), p.paper) : null));
}

// --- Which zone is this (2026-09-24) ---------------------------------------------

/** The three sentences the card reuses from the zone list below the drawing. */
export interface ZoneHoverCopy {
  unnamed: string;
  published: string;
  capped: string;
}

/**
 * Pointing at a zone's block names the zone(s) under the pointer: the name,
 * ENAIRE's family and the band AS ENAIRE PUBLISHES IT, the same three things the
 * list below prints. `pick` answers which blocks a screen point falls on (a ray
 * cast through the three.js layer, `zone-volumes.ts`), nearest first.
 *
 * A click does the same, for a tablet with no hover. Written with `textContent`,
 * never HTML: the names are ENAIRE's text. Bound once on the map, which keeps its
 * listeners across `setStyle`. The list below stays the accessible version of
 * the same facts.
 */
export function wireZoneHover(
  map: LibreMap,
  zones: SceneZone[],
  copy: ZoneHoverCopy,
  pick: (x: number, y: number) => number[],
): void {
  const popup = new Popup({
    closeButton: false,
    closeOnClick: false,
    className: 'scene3d-zone-card',
    maxWidth: '22rem',
    offset: 12,
  });
  let frame = 0;
  let last = '';

  const show = (point: { x: number; y: number }, lngLat: { lng: number; lat: number }) => {
    const found = pick(point.x, point.y)
      .filter((i) => Number.isInteger(i) && zones[i])
      .sort((a, b) => (zones[a].base_m ?? 0) - (zones[b].base_m ?? 0));
    if (found.length === 0) {
      last = '';
      popup.remove();
      map.getCanvas().style.cursor = '';
      return;
    }
    map.getCanvas().style.cursor = 'help';
    const key = found.join(',');
    if (key !== last) {
      last = key;
      const root = document.createElement('div');
      for (const i of found) {
        const z = zones[i];
        const item = document.createElement('div');
        item.className = 'scene3d-zone-card__item';
        const head = document.createElement('p');
        head.className = 'scene3d-zone-card__name';
        head.textContent = z.family
          ? `${z.name ?? copy.unnamed} · ${z.family}`
          : (z.name ?? copy.unnamed);
        const band = document.createElement('p');
        band.className = 'scene3d-zone-card__band';
        band.textContent = `${copy.published}: ${z.lower_text ?? '—'} – ${z.upper_text ?? '—'}`;
        item.append(head, band);
        if (z.capped) {
          const note = document.createElement('p');
          note.className = 'scene3d-zone-card__note';
          note.textContent = copy.capped;
          item.append(note);
        }
        root.append(item);
      }
      popup.setDOMContent(root);
    }
    popup.setLngLat(lngLat);
    if (!popup.isOpen()) popup.addTo(map);
  };

  map.on('mousemove', (e) => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => show(e.point, e.lngLat));
  });
  map.on('click', (e) => show(e.point, e.lngLat));
  map.getCanvas().addEventListener('mouseleave', () => {
    cancelAnimationFrame(frame);
    last = '';
    popup.remove();
  });
}
