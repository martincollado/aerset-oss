// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What the product's MapLibre maps share.
 *
 * It exists because since issue #212 there are SIX surfaces that draw a map —the
 * front page's showcase, the community map, the one in the «dónde volar»
 * assistant, the one that places a spot's point, the shoot's one and a spot's
 * page— and all of them need exactly the same things: the fix for Vite's worker,
 * OpenFreeMap's base style, the library's language, the conversion of an
 * `oklch()` token into something the style specification understands and, in two
 * of them, the IGN's orthophoto with its attribution. Several copies of that
 * drift apart at the first fix, and the first on the list gives no error at all
 * when it is forgotten: it gives a hung map.
 *
 * **The shoot's map (`components/LocationMap.astro`) had its own self-contained
 * copy until 2026-08-13** —worker, style, PNOA, language and the two functions
 * of the 1×1 canvas—, written on purpose because it is an Astro `<script>` and
 * not a React island. That was not a reason: an Astro `<script>` is bundled by
 * Vite with the same import graph as an island, so it can import from here just
 * the same. What does NOT come up is its palette (`paleta()`, `vestir()`): that
 * component dresses Positron layer by layer with the brand's tokens and the rest
 * derive the dark one from the style itself, which are two different decisions
 * about the same base map, and merging them is not deduplication, it is a
 * redesign.
 *
 * **It imports nothing from `apps/web/src/components`**, on purpose: the theme's
 * `isDark()` is passed to `themedStyle` as a PARAMETER. That way this module
 * does not drag `maps.ts` —which is where the pin drawing lives— into places
 * that only want a map, nor the other way round.
 *
 * ## Why MapLibre and not the Maps API
 *
 * Google Maps is billed per LOAD. These four screens are maps that get looked
 * at, dragged and reopened, and the cost split measured in `costs.py` said maps
 * were 72% of a Pro's variable cost. OpenFreeMap's tiles are explicitly free for
 * commercial use (openfreemap.org, read on 2026-08-05) and self-hostable, which
 * is the way out if that changes; MapTiler's free tier was evaluated first and
 * discarded for being non-commercial only.
 */

import { Marker as LibreMarker, setWorkerUrl } from 'maplibre-gl';

import 'maplibre-gl/dist/maplibre-gl.css';
// MapLibre v6 loads its worker from a SEPARATE file whose URL it builds at
// runtime with `new URL('./maplibre-gl-worker.mjs', import.meta.url)` — a
// dynamic expression no bundler can rewrite, so under Vite it 404s and the map
// hangs with the style loaded, with no fonts and with NOT A SINGLE ERROR (the
// worker pool's rejection is swallowed by it). `?worker&url` makes Vite bundle
// the worker with its own import graph and return a servable URL, the same in
// development as in the build.
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';

// `token` and `hex` live in `css-colour.ts`, which does not import `maplibre-gl`:
// the flight analysis charts use them and must not download the map.
export { hex, token } from '@/lib/css-colour';

setWorkerUrl(maplibreWorkerUrl);

// biome-ignore lint/suspicious/noExplicitAny: a style JSON has no useful type here.
export type StyleJson = any;

/** OpenFreeMap's light style. It is the only one they publish. */
export const OPENFREEMAP_STYLE = 'https://tiles.openfreemap.org/styles/positron';

/**
 * The base style, downloaded ONCE per document.
 *
 * It is fetched by hand instead of being handed to MapLibre by URL because both
 * variants —light and dark— come out of the same download: the dark one is
 * computed over the object. The promise is cached at module level, which is
 * enough here (unlike Google's loader, where the deduplication had to live in
 * the DOM because loading twice broke the map: here the worst that happens with
 * two copies is one extra 25 KB download).
 */
let stylePromise: Promise<StyleJson> | null = null;

export function baseStyle(): Promise<StyleJson> {
  if (!stylePromise) {
    stylePromise = fetch(OPENFREEMAP_STYLE)
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .catch((e) => {
        // A failure is not left cached: the next screen tries again.
        stylePromise = null;
        throw e;
      });
  }
  return stylePromise;
}

// --- The dark theme is DERIVED, not maintained by hand ------------------------

function rgbToHsl(r: number, g: number, b: number, a: number): [number, number, number, number] {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) * 60;
    else if (max === gn) h = ((bn - rn) / d + 2) * 60;
    else h = ((rn - gn) / d + 4) * 60;
  }
  return [h, s * 100, l * 100, a];
}

function readColor(value: string): [number, number, number, number] | null {
  const v = value.trim().toLowerCase();
  if (v === 'white') return [0, 0, 100, 1];
  if (v === 'black') return [0, 0, 0, 1];

  const hexMatch = v.match(/^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/);
  if (hexMatch) {
    let h = hexMatch[1];
    if (h.length === 3)
      h = h
        .split('')
        .map((c) => c + c)
        .join('');
    const r = Number.parseInt(h.slice(0, 2), 16);
    const g = Number.parseInt(h.slice(2, 4), 16);
    const b = Number.parseInt(h.slice(4, 6), 16);
    const a = h.length === 8 ? Number.parseInt(h.slice(6, 8), 16) / 255 : 1;
    return rgbToHsl(r, g, b, a);
  }

  const rgb = v.match(
    /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/,
  );
  if (rgb)
    return rgbToHsl(Number(rgb[1]), Number(rgb[2]), Number(rgb[3]), rgb[4] ? Number(rgb[4]) : 1);

  const hsl = v.match(
    /^hsla?\(\s*([\d.]+)\s*,\s*([\d.]+)%\s*,\s*([\d.]+)%\s*(?:,\s*([\d.]+)\s*)?\)$/,
  );
  if (hsl) return [Number(hsl[1]), Number(hsl[2]), Number(hsl[3]), hsl[4] ? Number(hsl[4]) : 1];

  return null;
}

/**
 * A colour from the light style, taken to the dark theme.
 *
 * OpenFreeMap only publishes Positron (the light one), so the dark one is
 * computed: invert the lightness and halve the little saturation it has, so
 * that the water and the parks read as HUE and not as a glare over a dark page.
 * That keeps ONE style upstream instead of a fork maintained by hand that would
 * drift apart, at the price of a palette that is derived instead of being
 * designed.
 */
function darkColor(value: string): string | null {
  const parsed = readColor(value);
  if (!parsed) return null;
  const [h, s, l, a] = parsed;
  const l2 = Math.min(92, Math.max(4, 100 - l));
  return `hsla(${h.toFixed(0)}, ${(s * 0.55).toFixed(1)}%, ${l2.toFixed(1)}%, ${a})`;
}

/** Colour lives inside `paint`; it is walked and every string that looks like one changes. */
function walkPaint(node: unknown): unknown {
  if (typeof node === 'string') return darkColor(node) ?? node;
  if (Array.isArray(node)) return node.map(walkPaint);
  if (node && typeof node === 'object')
    return Object.fromEntries(Object.entries(node).map(([k, v]) => [k, walkPaint(v)]));
  return node;
}

/**
 * Positron labels in `name:latin`/`name_en`, that is «Spain» on a screen where
 * everything else is in Spanish. OpenMapTiles' tiles carry `name:es`, so the
 * text field is replaced by a chain of fallbacks that starts with the Spanish
 * one.
 */
function inSpanish(layer: StyleJson): StyleJson {
  const field = layer.layout?.['text-field'];
  if (!field || !JSON.stringify(field).includes('name')) return layer;
  return {
    ...layer,
    layout: {
      ...layer.layout,
      'text-field': ['coalesce', ['get', 'name:es'], ['get', 'name:latin'], ['get', 'name']],
    },
  };
}

/** The base style with Spanish labels and, where due, the derived dark theme. */
export function themedStyle(base: StyleJson, dark: boolean): StyleJson {
  return {
    ...base,
    layers: base.layers.map((layer: StyleJson) => {
      const translated = inSpanish(layer);
      return dark && translated.paint
        ? { ...translated, paint: walkPaint(translated.paint) }
        : translated;
    }),
  };
}

// --- The IGN's orthophoto -----------------------------------------------------

/**
 * The PNOA attribution, which is a LICENCE CONDITION and not a courtesy.
 *
 * It is the wording the IGN itself demands for its orthophotos. It goes in the
 * source and not in a `<p>` of the template so it appears exactly when the image
 * is being seen: MapLibre only publishes the attribution of the sources on
 * screen, so turning the layer off withdraws it and turning it on brings it back.
 */
export const PNOA_ATTRIBUTION =
  'PNOA cedido por © <a href="https://www.ign.es/" target="_blank" rel="noopener noreferrer">Instituto Geográfico Nacional de España</a>';

/** The id the orthophoto's source and layer are registered under. */
export const PNOA_ID = 'pnoa';

/**
 * The orthophoto's tiles, in KVP and NOT in the RESTful form.
 *
 * Measured against the service on 2026-08-13: the path
 * `/wmts/pnoa-ma/1.0.0/OI.OrthoimageCoverage/default/GoogleMapsCompatible/{z}/{y}/{x}.jpeg`
 * —which is the one going round in tutorials— answers **400
 * `MissingParameterValue`**, and the service's `GetCapabilities` publishes not a
 * single `<ResourceURL>`, meaning the RESTful encoding is not offered. What does
 * work is `GetTile` by parameters, checked with a real 256×256 JPEG at z12 and z18.
 *
 * Two more things that came out of that measurement and are not visible in the URL:
 *
 * - **`access-control-allow-origin: *` and `cache-control: max-age=31536000`**, so
 *   MapLibre can read them and the browser does not ask for them again.
 * - **The layer is called «Imágenes de satélite Sentinel y ortofotos PNOA»**:
 *   outside Spain it still answers 200 with Sentinel instead of leaving the gap
 *   blank. That matters here because the community uploads spots worldwide.
 *
 * The `GoogleMapsCompatible` matrix set reaches **z20** with 256 px tiles; at z18
 * over Cantabria the PNOA is seen at 25 cm, which in rural Spain is a BETTER
 * image than the one Google serves.
 *
 * **The 20 was re-measured on 2026-08-13 while gathering `LocationMap.astro`'s
 * copy here, which said 19.** Over the same Santander tile: z18 →
 * `200 image/jpeg` 17.273 B, z19 → 17.962 B, z20 → 13.749 B. All three are real
 * imagery, so the 19 was the conservative number and not the measured one. It
 * makes no difference to what is seen —both maps cap at `maxZoom: 18` and 19—
 * but two different figures for the same service are two claims, and one of the
 * two was wrong.
 */
export function pnoaSource() {
  return {
    type: 'raster' as const,
    tiles: [
      'https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0' +
        '&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg' +
        '&tilematrixset=GoogleMapsCompatible&TileMatrix={z}&TileRow={y}&TileCol={x}',
    ],
    tileSize: 256,
    maxzoom: 20,
    attribution: PNOA_ATTRIBUTION,
  };
}

/**
 * Puts the orthophoto into an ALREADY loaded map, underneath the labels.
 *
 * Placing it before the first symbol layer is what reproduces the
 * `mapTypeId: 'hybrid'` there used to be: the image covers the vector fill
 * (land, water, roads) and the place names stay on top. Without that it would be
 * plain satellite, which is a different screen.
 */
export function addOrthophoto(
  // biome-ignore lint/suspicious/noExplicitAny: MapLibre's `Map` type adds nothing here.
  map: any,
  { visible }: { visible: boolean },
): void {
  if (map.getSource(PNOA_ID)) return;
  map.addSource(PNOA_ID, pnoaSource());
  // biome-ignore lint/suspicious/noExplicitAny: same as above.
  const firstLabel = map.getStyle().layers.find((c: any) => c.type === 'symbol')?.id;
  map.addLayer(
    {
      id: PNOA_ID,
      type: 'raster',
      source: PNOA_ID,
      layout: { visibility: visible ? 'visible' : 'none' },
    },
    firstLabel,
  );
}

/** Turns on or off the orthophoto of a map that already has it in place. */
// biome-ignore lint/suspicious/noExplicitAny: same as above.
export function showOrthophoto(map: any, visible: boolean): void {
  if (!map?.getLayer?.(PNOA_ID)) return;
  map.setLayoutProperty(PNOA_ID, 'visibility', visible ? 'visible' : 'none');
}

// --- The pins -----------------------------------------------------------------

/**
 * ONE spot's marker: the same `pinDataUri` drawing, as a DOM element.
 *
 * Since issue #299 (2026-09-23) this is for the maps that draw a SINGLE pin —
 * the one that places a spot (draggable) and a spot's own card. A LIST of spots
 * is a clustered source drawn by `@map-clusters`: up to 500 DOM markers were
 * 500 elements restyled on every frame of a pan, measured at ~2.8 s of style
 * work in an eight-second session. `test_spot_maps_cluster.py` keeps the lists
 * off this function.
 *
 * The offset is not decoration: the drawing's tip sits 9/54 of the way above its
 * bottom edge (the shadow hangs below), so anchoring at the bottom would leave
 * the spot half a pin north of where it is.
 */
export function pinElement(uri: string, { height = 30, title = '' } = {}): HTMLImageElement {
  const img = document.createElement('img');
  img.src = uri;
  img.alt = '';
  if (title) img.title = title;
  img.width = Math.round((height * 40) / 54);
  img.height = height;
  img.draggable = false;
  img.style.cursor = 'pointer';
  return img;
}

/**
 * The marker already anchored by the drawing's TIP.
 *
 * `anchor: 'bottom'` puts the image's bottom edge over the coordinate, and down
 * there what sits is the shadow: without the offset the spot would end up half a
 * pin north of where it is. It lives in one place because every map paints the
 * same drawing and a repeated constant is one that drifts apart — the symbol
 * layer of `@map-clusters` applies the same 9/54 as `icon-offset`.
 */
export function createMarker(
  element: HTMLElement,
  { height = 30, draggable = false } = {},
): LibreMarker {
  return new LibreMarker({ element, anchor: 'bottom', offset: [0, height * (9 / 54)], draggable });
}

// --- Screen things ------------------------------------------------------------

/**
 * The library's own strings, in the source language.
 *
 * MapLibre ships them in English and for a long time there was no language here
 * but ours. It was `LocationMap.astro`'s LONG list and the islands' short one
 * (gestures only); they are unified into the long one because **a string that is
 * not used is inert**: the cooperative-gesture texts are only painted if the map
 * carries `cooperativeGestures`, and the attribution control's title only if it
 * is folded. Keeping two lists to save six dead strings is exactly how the two
 * of them drift apart.
 *
 * **It is NOT a translation of MapLibre's defaults and must not be turned into
 * one.** «Ver las fuentes del mapa» says what the control does; the library's
 * own «Toggle attribution» names a mechanism. The English below translates THESE
 * nine sentences, which is why the pair reads the same in both languages.
 */
export const MAPLIBRE_LOCALE_ES = {
  'Map.Title': 'Mapa',
  'Marker.Title': 'Marcador del mapa',
  'Popup.Close': 'Cerrar',
  'NavigationControl.ZoomIn': 'Acercar',
  'NavigationControl.ZoomOut': 'Alejar',
  'AttributionControl.ToggleAttribution': 'Ver las fuentes del mapa',
  'CooperativeGesturesHandler.WindowsHelpText': 'Usa Ctrl + rueda para hacer zoom',
  'CooperativeGesturesHandler.MacHelpText': 'Usa ⌘ + rueda para hacer zoom',
  'CooperativeGesturesHandler.MobileHelpText': 'Mueve el mapa con dos dedos',
};

/**
 * The same nine, in English (issue #226, phase 4).
 *
 * They are the LAST thing a reader of a translated map screen still met in
 * Spanish: the zoom buttons, the marker's title and the gesture hint are drawn
 * by the library out of this table, so an English studio had two Spanish words
 * inside every `aria-label` of every map — invisible to a sighted reader and the
 * whole of the experience for one using a screen reader.
 */
export const MAPLIBRE_LOCALE_EN = {
  'Map.Title': 'Map',
  'Marker.Title': 'Map marker',
  'Popup.Close': 'Close',
  'NavigationControl.ZoomIn': 'Zoom in',
  'NavigationControl.ZoomOut': 'Zoom out',
  'AttributionControl.ToggleAttribution': 'See the map’s sources',
  'CooperativeGesturesHandler.WindowsHelpText': 'Use Ctrl + scroll to zoom',
  'CooperativeGesturesHandler.MacHelpText': 'Use ⌘ + scroll to zoom',
  'CooperativeGesturesHandler.MobileHelpText': 'Move the map with two fingers',
};

/** Every language this table is written in, by its two-letter code. */
export const MAPLIBRE_LOCALES: Record<string, Record<string, string>> = {
  es: MAPLIBRE_LOCALE_ES,
  en: MAPLIBRE_LOCALE_EN,
};

/**
 * The library's strings for one language, the source language as the floor.
 *
 * **It takes a `string` and not the site's `Locale`, and that is what keeps this
 * module importing nothing.** The two copies of this file have to say the same
 * thing character for character (`test_maplibre_twins.py`) and the back office
 * has no `@/lib/i18n` to import — so the type would be the one difference that
 * cannot be reconciled. It is also honest about what arrives: two of the five
 * callers read the value out of a `data-` attribute, where a locale stops being
 * a type and goes back to being text.
 *
 * `Object.hasOwn` and not `in`, for the reason `numberLocale()` measured: `in`
 * walks the prototype, so `'toString'` would have come back as a language.
 *
 * It never throws and never answers nothing: the worst that can happen is a map
 * whose buttons read as they read before the parameter existed.
 */
export function maplibreLocale(locale: string): Record<string, string> {
  return Object.hasOwn(MAPLIBRE_LOCALES, locale) ? MAPLIBRE_LOCALES[locale] : MAPLIBRE_LOCALE_ES;
}

/**
 * The current viewport as `/api/spots` and `/api/zonas` ask for it.
 *
 * MapLibre's `getBounds()` returns the four numbers directly, unlike Google's,
 * which returned two corners with methods.
 */
/**
 * The placeholder of a map container, taken down (issue #297).
 *
 * A container that will hold a map carries `data-map-loading` and
 * `aria-busy="true"` from the markup, and `global.css` pulses its background
 * while the canvas above it is still transparent. This is the one way to end
 * that: called when the map has painted, and ALSO when it never will — a style
 * that failed to load must not leave a placeholder pulsing for ever, which
 * would read as «still coming» over a map that is not coming.
 */
export function settle(node: HTMLElement): void {
  node.removeAttribute('data-map-loading');
  node.removeAttribute('aria-busy');
}

/**
 * `settle` once the map has loaded its style and first tiles, or on the first
 * error before that. `load` fires once and never again, so a map already loaded
 * when this is called is settled at once.
 */
// biome-ignore lint/suspicious/noExplicitAny: maplibre's Map, typed loosely like the rest of this file.
export function settleOnLoad(map: any, node: HTMLElement): void {
  if (map.loaded?.()) {
    settle(node);
    return;
  }
  map.once('load', () => settle(node));
  map.once('error', () => {
    if (!map.loaded?.()) settle(node);
  });
}

/**
 * A handle for looking at the map from the console, ONLY in development.
 *
 * MapLibre's classic failure is a blank canvas with no error at all, so what is
 * needed to diagnose it —the zoom, the centre, whether the style loaded— sits
 * inside an object that hangs off nowhere. The same thing the front page's
 * showcase does, here for all four.
 */
// biome-ignore lint/suspicious/noExplicitAny: same as above.
export function devHandle(name: string, map: any): void {
  if (!import.meta.env.DEV) return;
  // biome-ignore lint/suspicious/noExplicitAny: same as above.
  const w = window as any;
  w.__llmaps = w.__llmaps ?? {};
  w.__llmaps[name] = map;
}

// biome-ignore lint/suspicious/noExplicitAny: same as above.
export function visibleBounds(map: any): {
  north: number;
  south: number;
  east: number;
  west: number;
} {
  const b = map.getBounds();
  return { north: b.getNorth(), south: b.getSouth(), east: b.getEast(), west: b.getWest() };
}
