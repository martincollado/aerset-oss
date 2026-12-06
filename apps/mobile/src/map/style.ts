// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Palette } from '@/theme/tokens';
import type { ChipTone } from '@/ui';

/**
 * THE MAP'S STYLE ON THE PHONE — the same base map the web draws, the same
 * orthophoto, the same licence lines.
 *
 * ## Why this file exists NOW and did not before
 *
 * `src/locations/tiles.ts` composes nine JPEGs by hand and its header says why:
 * inside **Expo Go** MapLibre is not on the table, because
 * `@maplibre/maplibre-react-native` is a native module and Expo Go carries a
 * fixed set of them. The app ships a **dev client** since wave 69, so the module
 * can be built in — and a vector renderer is exactly what that measurement said
 * was missing («OpenFreeMap NO tiene teselas ráster … un estilo vectorial
 * necesita un renderizador, que es justo el módulo nativo que no hay»).
 *
 * The raster grid does NOT go away: a location card wants a picture that cannot
 * steal a scroll, and nine `<Image>` are cheaper than a GL surface for that. What
 * arrives here is the map somebody DRAGS — the pin picker of «alta de spot» and
 * «Volar aquí».
 *
 * ## What is copied from `apps/web/src/lib/maplibre-comun.ts`, and what is not
 *
 * COPIED, character for character, and crossed by `style.test.ts` against that
 * file's own text: the OpenFreeMap style URL, the PNOA `GetTile` address with
 * its KVP parameters, its `tileSize`/`maxzoom`, and **the PNOA attribution,
 * which is a LICENCE CONDITION and not a courtesy**. The derivation of the dark
 * theme is ported too, because a base map that stays white on a dark screen is
 * the one thing a reader notices before anything else.
 *
 * NOT copied, and this is the phone's own half:
 *
 * - **`token()` and `hex()` have nothing to do here.** They exist on the web
 *   because the brand's tokens are `oklch()`, which the style specification does
 *   not understand, and the only converter in front of a browser is a 1×1
 *   canvas. On the phone `theme/tokens.ts` already holds the palette as
 *   `#rrggbb` — computed from the same `oklch()` and checked one by one by
 *   `tokens.test.ts` — so the colour a layer gets is the colour the screen
 *   around it is painted in, with no conversion in the middle.
 * - **The attribution is drawn by US and never by the library.** MapLibre native
 *   publishes it behind a button (`RasterSource.attribution` is «shown when the
 *   attribution button is pressed»), and `DESIGN.md` is explicit: «una atribución
 *   detrás de un clic no es una atribución visible». So `MapView` prints the two
 *   lines under the frame, the same decision `StaticMap` already took.
 * - **The base credit is READ, not transcribed.** OpenFreeMap's style declares no
 *   attribution: it travels in the TileJSON its vector source points at. Copying
 *   that sentence into a constant here would be a licence line that cannot go
 *   stale visibly, so it is fetched with the style and `OPENFREEMAP_CREDIT` is
 *   only the floor for when the network is not there.
 */

// biome-ignore lint/suspicious/noExplicitAny: a style JSON has no useful type here.
export type StyleJson = any;

/** OpenFreeMap's light style. It is the only one they publish. */
export const OPENFREEMAP_STYLE = 'https://tiles.openfreemap.org/styles/positron';

/**
 * What the base map is credited to when the TileJSON could not be read.
 *
 * Measured on 2026-09-10 at `https://tiles.openfreemap.org/planet`, which is
 * where `/styles/positron`'s only vector source points: its `attribution` is
 * «OpenFreeMap © OpenMapTiles Data from OpenStreetMap» with three anchors. The
 * wording is theirs, with the markup removed and not one word rewritten — the
 * same transformation `PNOA_CREDIT` already applies to the IGN's.
 */
export const OPENFREEMAP_CREDIT = 'OpenFreeMap © OpenMapTiles Data from OpenStreetMap';

/**
 * The PNOA attribution, VERBATIM from `apps/web/src/lib/maplibre-comun.ts`.
 *
 * It is the wording the IGN demands for its orthophotos. It is kept in its HTML
 * form —which a `<Text>` cannot paint— for one reason: it is what the cross-check
 * compares against the web, character for character, and a licence string that
 * has been «adapted» on one of the two surfaces is a licence string nobody can
 * audit. What gets printed is `PNOA_CREDIT`, the same sentence with the anchor
 * taken out.
 */
export const PNOA_ATTRIBUTION =
  'PNOA cedido por © <a href="https://www.ign.es/" target="_blank" rel="noopener noreferrer">Instituto Geográfico Nacional de España</a>';

/**
 * The IGN's credit as TEXT, which is what a phone paints.
 *
 * Re-exported and not re-declared: `src/locations/tiles.ts` already stripped that
 * anchor for the raster grid, and two copies of a licence sentence are two
 * sentences.
 */
export { PNOA_CREDIT } from '@/locations/tiles';

/** The id the orthophoto's source and its layer are registered under. */
export const PNOA_ID = 'pnoa';

/** 256 px tiles, and the `GoogleMapsCompatible` matrix set reaches z20. */
export const PNOA_TILE_SIZE = 256;
export const PNOA_MAX_ZOOM = 20;

/**
 * The orthophoto's tiles, in KVP and NOT in the RESTful form.
 *
 * The reasoning and the measurement are the web's (`maplibre-comun.ts`) and were
 * re-measured for the raster grid (`locations/tiles.ts`): the RESTful path every
 * tutorial repeats answers 400 `MissingParameterValue` and the service publishes
 * no `<ResourceURL>` at all. `TileRow` is y and `TileCol` is x — the swap that
 * puts Santander in front of Somalia.
 *
 * This is the TEMPLATE, with MapLibre's own placeholders. `pnoaTileUrl` in
 * `locations/tiles.ts` fills the same three by hand for the `<Image>` grid, and
 * `style.test.ts` crosses the two so they cannot drift.
 */
export const PNOA_TILE_TEMPLATE =
  'https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0' +
  '&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg' +
  '&tilematrixset=GoogleMapsCompatible&TileMatrix={z}&TileRow={y}&TileCol={x}';

/** The raster source, in the shape `@maplibre/maplibre-react-native` asks for. */
export function pnoaSource(): {
  tiles: string[];
  tileSize: number;
  maxzoom: number;
  attribution: string;
} {
  return {
    tiles: [PNOA_TILE_TEMPLATE],
    tileSize: PNOA_TILE_SIZE,
    maxzoom: PNOA_MAX_ZOOM,
    attribution: PNOA_ATTRIBUTION,
  };
}

// --- The base map, downloaded once -------------------------------------------

/** One line of credit out of one HTML attribution. */
function stripMarkup(html: string): string {
  return html
    .replace(/<[^>]*>/g, '')
    .replace(/&copy;/gi, '©')
    .replace(/&amp;/g, '&')
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** The base map: the style JSON and the sentence it has to be credited with. */
export type BaseMap = { style: StyleJson; credit: string };

let basePromise: Promise<BaseMap> | null = null;

async function json(url: string): Promise<StyleJson> {
  const answer = await fetch(url);
  if (!answer.ok) throw new Error(String(answer.status));
  return answer.json();
}

/**
 * Whatever the style's own sources say they must be credited with.
 *
 * A source either carries `attribution` or points at a TileJSON that does
 * (OpenFreeMap's does the second). A source that answers neither is skipped
 * rather than guessed at, and a TileJSON that will not download does not take the
 * map down with it: the map is how somebody sees whether their point falls in a
 * UAS zone, and turning it off would be turning off a safety function.
 */
async function creditFor(style: StyleJson): Promise<string> {
  const sources: StyleJson[] = Object.values(style?.sources ?? {});
  const lines: string[] = [];
  for (const source of sources) {
    if (typeof source?.attribution === 'string') {
      lines.push(stripMarkup(source.attribution));
      continue;
    }
    if (typeof source?.url !== 'string') continue;
    try {
      const tilejson = await json(source.url);
      if (typeof tilejson?.attribution === 'string') lines.push(stripMarkup(tilejson.attribution));
    } catch {
      // Left out: the floor below says who the map belongs to.
    }
  }
  const found = lines.filter((line) => line.length > 0);
  return found.length > 0 ? found.join(' · ') : OPENFREEMAP_CREDIT;
}

/**
 * The base map, fetched ONCE per process.
 *
 * By hand rather than handed to MapLibre as a URL, for the web's own reason: both
 * variants —light and dark— come out of the same download, because the dark one
 * is computed over the object. A failure is not left cached, so the next screen
 * tries again.
 */
export function baseMap(): Promise<BaseMap> {
  if (!basePromise) {
    basePromise = json(OPENFREEMAP_STYLE)
      .then(async (style) => ({ style, credit: await creditFor(style) }))
      .catch((error) => {
        basePromise = null;
        throw error;
      });
  }
  return basePromise;
}

/** Only for tests: forgets the cached download. */
export function forgetBaseMap(): void {
  basePromise = null;
}

// --- The dark theme is DERIVED, not maintained by hand ------------------------
//
// Ported from `apps/web/src/lib/maplibre-comun.ts` with its behaviour intact:
// OpenFreeMap publishes Positron (the light one) and nothing else, so the dark
// one is computed — invert the lightness, halve the little saturation there is —
// which keeps ONE style upstream instead of a fork maintained by hand.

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
    let h = hexMatch[1] ?? '';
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
 * everything else is in Spanish. OpenMapTiles' tiles carry `name:es`.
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
    layers: (base?.layers ?? []).map((layer: StyleJson) => {
      const translated = inSpanish(layer);
      return dark && translated.paint
        ? { ...translated, paint: walkPaint(translated.paint) }
        : translated;
    }),
  };
}

/**
 * The id of the first label layer of a style, which is where anything drawn
 * UNDER the names has to be inserted.
 *
 * It is what reproduces Google's old `mapTypeId: 'hybrid'`: the orthophoto covers
 * the vector fill —land, water, roads— and the place names stay on top. Without
 * it the screen is plain satellite, which is a different screen.
 */
export function firstLabelLayer(style: StyleJson): string | undefined {
  const layers: StyleJson[] = style?.layers ?? [];
  return layers.find((layer) => layer?.type === 'symbol')?.id;
}

// --- The brand's ink for a map ------------------------------------------------

/**
 * The colour a `ChipTone` is drawn in on a map.
 *
 * The same table `StaticMap` used to keep to itself, moved here when the native
 * map needed it too: two answers to «what colour is a warn zone» is exactly how
 * the raster card and the vector map would have ended up drawing the same polygon
 * in two colours.
 */
export function toneInk(tone: ChipTone, colors: Palette): string {
  switch (tone) {
    case 'ok':
      return colors.ok;
    case 'warn':
      return colors.warn;
    case 'info':
      return colors.info;
    case 'bad':
      return colors.destructive;
    case 'neutral':
      return colors.mutedForeground;
  }
}
