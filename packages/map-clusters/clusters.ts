// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Community spots grouped on the map: ONE definition for the four maps that
 * draw them (issue #299).
 *
 * Until 2026-09-23 every spot on every map was a DOM `Marker` — an `<img>` the
 * browser repositions on every frame of a pan. With the API's 500-pin ceiling
 * in view that is 500 absolutely positioned elements restyled per frame, and at
 * country zoom it was also a cloud of overlapping drops that answered no
 * question. Now the spots are a GeoJSON source with `cluster: true`, drawn by
 * the GPU: circles with a count while they are crowded, the same drop pin as a
 * symbol layer once they separate.
 *
 * ## Why this is a package and not a third copy
 *
 * The four maps live in two applications (`apps/web`: the home showcase, the
 * community map and the «dónde volar» map; `apps/backoffice-web`: `/datos`) and
 * the home showcase deliberately does NOT import `lib/maplibre-comun.ts`
 * (importing it drags MapLibre's stylesheet into the head of `/`, measured in
 * wave 84c). So the cluster rules had three possible homes. This file imports
 * NOTHING — not even MapLibre's types — which is the condition `packages/numbers`
 * and `packages/agent-ui` established for sharing by PATH: one alias per
 * `tsconfig.json`, one `COPY` per `Dockerfile`. Two copies of «how big is a
 * cluster and what does it say» would drift apart at the first change.
 *
 * Everything here is data or arithmetic, except the two DOM helpers at the end
 * (`rasterizePins`, `keepPinImages`), which only touch `document` when called.
 * `clusters.test.ts` runs the rest under `node --test`.
 *
 * ## What a cluster says, and what it does not
 *
 * - **A count, in INK on PAPER, and nothing else.** A cluster mixes verdicts, so
 *   colouring it by any of them would assert something about points the reader
 *   cannot see — a red cluster of nine green spots, or the reverse. The ring is
 *   `--foreground` and the fill `--background`, the brand's maximum-contrast
 *   pair, which inverts with the theme on its own (DESIGN.md, «el punto del
 *   rodaje»). The caller resolves the two tokens; this file never writes a colour.
 * - **The count is of what was LOADED.** The map route stops at its
 *   `MAP_CEILING` (20,000 since the 500 went, measured in `CLAUDE.md`), so in a
 *   box that held more a «37» is thirty-seven of the loaded ones. The maps say
 *   so in words exactly when the route says it stopped (`capped`), and that
 *   sentence is what keeps a count from reading as a census.
 * - **No point ever disappears.** Every layer here allows overlap and ignores
 *   placement: symbol collision would otherwise HIDE pins that do not fit, which
 *   is a map that looks complete while it is not.
 */

/** How close, in screen pixels, two spots have to be to fold into one circle. */
export const CLUSTER_RADIUS_PX = 50;

/**
 * The last zoom at which spots are still grouped. From the next one up every
 * spot is its own pin.
 *
 * 12 is roughly a town on screen: close enough that two spots a few hundred
 * metres apart are two pins, far enough that a province is still readable.
 * A map with a lower `maxZoom` has to separate them BEFORE its ceiling, or a
 * pair of neighbours would stay a «2» for ever — see `clusterMaxZoomFor`.
 */
export const CLUSTER_MAX_ZOOM = 12;

/**
 * The drawing of the pin, in its own units (`pinDataUri` in
 * `apps/web/src/components/spots/maps.ts`): 40×54, and the TIP sits 9 units
 * above the bottom edge because the shadow hangs below it.
 */
export const PIN_WIDTH = 40;
export const PIN_HEIGHT = 54;
export const PIN_TIP = 9;

/** A GeoJSON point collection, typed just enough to build and read one. */
export interface PointCollection {
  type: 'FeatureCollection';
  features: {
    type: 'Feature';
    geometry: { type: 'Point'; coordinates: [number, number] };
    properties: Record<string, string | number | boolean | null>;
  }[];
}

/**
 * The last clustered zoom for a map that stops at `mapMaxZoom`.
 *
 * The home showcase stops at 10: with the default 12 two spots in the same
 * village would never separate there, and a «2» that cannot be opened is a
 * button that does nothing.
 */
export function clusterMaxZoomFor(mapMaxZoom: number | null | undefined): number {
  if (mapMaxZoom == null || !Number.isFinite(mapMaxZoom)) return CLUSTER_MAX_ZOOM;
  return Math.max(0, Math.min(CLUSTER_MAX_ZOOM, Math.floor(mapMaxZoom) - 1));
}

/** The source: a GeoJSON collection with MapLibre's own clustering switched on. */
export function clusteredSource(data: PointCollection, maxZoom: number = CLUSTER_MAX_ZOOM) {
  return {
    type: 'geojson' as const,
    data,
    cluster: true,
    clusterRadius: CLUSTER_RADIUS_PX,
    clusterMaxZoom: maxZoom,
  };
}

/** The ids of the layers a clustered source gets, derived from the source id. */
export function clusterLayerIds(source: string): {
  circles: string;
  counts: string;
  points: string;
} {
  return {
    circles: `${source}-clusters`,
    counts: `${source}-cluster-count`,
    points: `${source}-points`,
  };
}

/** Only the features that are a cluster. */
export const IS_CLUSTER = ['has', 'point_count'];
/** Only the features that are a single spot. */
export const IS_POINT = ['!', ['has', 'point_count']];

/**
 * The circle grows with its count in four steps and never with the raw number:
 * a 480 twenty times wider than a 24 would cover the map it is summarising.
 * Each step is wide enough for the digits it has to hold at 12 px.
 */
export const CLUSTER_RADIUS_STEPS = ['step', ['get', 'point_count'], 14, 10, 17, 100, 21, 400, 25];

export interface ClusterColours {
  /** `--foreground`, already flattened to something the style spec reads. */
  ink: string;
  /** `--background`, same. */
  paper: string;
}

/**
 * The two layers that draw the clusters: the circle and its count.
 *
 * The count is the raw `point_count` and NOT `point_count_abbreviated`: the
 * latter is supercluster's English «1.2k», which in Spanish reads as one point
 * two. The map route stops at 20,000, so five digits at most.
 *
 * `font` has to be a stack the style's glyph server publishes — see
 * `labelFont`; a font it does not publish is not an error, it is a circle with
 * no number.
 */
// biome-ignore lint/suspicious/noExplicitAny: style-spec layers are plain JSON here.
export function clusterLayers(source: string, colours: ClusterColours, font: string[]): any[] {
  const ids = clusterLayerIds(source);
  return [
    {
      id: ids.circles,
      type: 'circle',
      source,
      filter: IS_CLUSTER,
      paint: {
        'circle-color': colours.paper,
        'circle-radius': CLUSTER_RADIUS_STEPS,
        'circle-stroke-color': colours.ink,
        'circle-stroke-width': 2,
      },
    },
    {
      id: ids.counts,
      type: 'symbol',
      source,
      filter: IS_CLUSTER,
      layout: {
        'text-field': ['to-string', ['get', 'point_count']],
        'text-font': font,
        'text-size': 12,
        'text-allow-overlap': true,
        'text-ignore-placement': true,
      },
      paint: { 'text-color': colours.ink },
    },
  ];
}

/**
 * The single spots, as the SAME drop the DOM markers drew, now a symbol.
 *
 * `icon` is a property of each feature (`pinImageId(verdict)`), so the verdict
 * still colours the body of the drop. `icon-offset` is in the image's own units
 * and MapLibre multiplies it by `icon-size`, so the tip lands on the coordinate
 * at any height — the same 9/54 `createMarker` applies to the DOM version.
 */
// biome-ignore lint/suspicious/noExplicitAny: same.
export function pinLayer(source: string, height: number): any {
  return {
    id: clusterLayerIds(source).points,
    type: 'symbol',
    source,
    filter: IS_POINT,
    layout: {
      'icon-image': ['get', 'icon'],
      'icon-size': height / PIN_HEIGHT,
      'icon-anchor': 'bottom',
      'icon-offset': [0, PIN_TIP],
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
      // A drop further south is drawn over the one behind it, as a row of
      // physical pins would be. With overlap allowed that is what `viewport-y`
      // orders by; it is written out so a style default cannot change it.
      'symbol-z-order': 'viewport-y',
    },
  };
}

/** The style image a verdict's pin is registered under. */
export function pinImageId(verdict: string): string {
  return `ll-pin-${verdict}`;
}

/**
 * The font stack for the counts, taken from the style that is loaded.
 *
 * The glyphs come from the tile provider's server, which publishes only the
 * stacks its own style uses — so the answer is read out of that style rather
 * than written here. A bold one if the style has it, because a count is a
 * figure somebody reads at a glance; otherwise whatever the labels use.
 */
export function labelFont(
  layers: readonly { type?: string; layout?: Record<string, unknown> }[] | null | undefined,
): string[] {
  const stacks: string[][] = [];
  for (const layer of layers ?? []) {
    const font = layer.layout?.['text-font'];
    if (
      layer.type === 'symbol' &&
      Array.isArray(font) &&
      font.length > 0 &&
      font.every((f) => typeof f === 'string')
    ) {
      stacks.push(font as string[]);
    }
  }
  return (
    stacks.find((stack) => stack.some((f) => /bold/i.test(f))) ??
    stacks[0] ?? ['Noto Sans Regular']
  );
}

/**
 * A list of things with coordinates, as the collection a clustered source
 * takes.
 *
 * Whatever is not a finite coordinate is LEFT OUT rather than planted at
 * (0, 0), which is where a `null` would otherwise land: a spot in the Gulf of
 * Guinea is worse than a spot that is not drawn. Properties can only be scalars
 * — MapLibre hands a nested object back to a click as «[object Object]».
 */
export function pointCollection<T>(
  items: readonly T[],
  at: (item: T) => [number, number],
  properties: (item: T) => Record<string, string | number | boolean | null>,
): PointCollection {
  const features: PointCollection['features'] = [];
  for (const item of items) {
    const [lon, lat] = at(item);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [lon, lat] },
      properties: properties(item),
    });
  }
  return { type: 'FeatureCollection', features };
}

/** What a click landed on. */
export type Hit =
  | { kind: 'cluster'; clusterId: number; count: number; lngLat: [number, number] }
  | { kind: 'point'; id: string }
  | null;

/**
 * The first feature under the pointer, told apart as a cluster or a spot.
 *
 * Takes what `queryRenderedFeatures` returns (top-most first), so the pin drawn
 * on top wins over the one underneath. A spot is recognised by its `id`
 * property, which every collection built for these maps carries.
 */
export function hitOf(
  features:
    | readonly {
        properties?: Record<string, unknown> | null;
        geometry?: { type?: string; coordinates?: unknown } | null;
      }[]
    | null
    | undefined,
): Hit {
  for (const feature of features ?? []) {
    const p = feature.properties ?? {};
    if (p.cluster === true && typeof p.cluster_id === 'number') {
      const c = feature.geometry?.coordinates;
      if (!Array.isArray(c) || typeof c[0] !== 'number' || typeof c[1] !== 'number') continue;
      return {
        kind: 'cluster',
        clusterId: p.cluster_id,
        count: typeof p.point_count === 'number' ? p.point_count : 0,
        lngLat: [c[0], c[1]],
      };
    }
    if (typeof p.id === 'string' && p.id) return { kind: 'point', id: p.id };
  }
  return null;
}

/** What `zoomIntoCluster` needs of a map; MapLibre's `Map` fits it. */
export interface ClusterMap {
  // biome-ignore lint/suspicious/noExplicitAny: MapLibre's source union adds nothing here.
  getSource(id: string): any;
  getMaxZoom(): number;
  easeTo(options: { center: [number, number]; zoom: number }): unknown;
}

/**
 * Click on a cluster → zoom to where it splits, centred on it.
 *
 * `getClusterExpansionZoom` is a Promise since MapLibre 3 (it asks the worker).
 * The answer is capped at the map's own ceiling, and a source that is gone
 * (the map was torn down mid-question) is a quiet `null` rather than an error:
 * nobody is left to show it to.
 */
export async function zoomIntoCluster(
  map: ClusterMap,
  source: string,
  hit: { clusterId: number; lngLat: [number, number] },
): Promise<number | null> {
  const src = map.getSource(source);
  if (!src || typeof src.getClusterExpansionZoom !== 'function') return null;
  const zoom = Math.min(await src.getClusterExpansionZoom(hit.clusterId), map.getMaxZoom());
  map.easeTo({ center: hit.lngLat, zoom });
  return zoom;
}

// --- The compact answer of `/v1/public/spots/map` -------------------------------

/** One spot as the clustered maps need it, and nothing more. */
export interface MapSpot {
  slug: string;
  name: string;
  lon: number;
  lat: number;
  verdict: string;
}

/**
 * The WIRE of `/v1/public/spots/map`, field for field with the API's
 * `SpotMapOut` — `test_wire_field_names.py` crosses the two names by name.
 */
export interface MapWire {
  columns: string[];
  rows: unknown[][];
  count: number;
  ceiling: number;
  capped: boolean;
}

/** What `/v1/public/spots/map` (through `/api/spots?format=map`) answers, read. */
export interface MapAnswer {
  spots: MapSpot[];
  /** How many came. Never an estimate of how many there are. */
  count: number;
  /** The API's `MAP_CEILING`. */
  ceiling: number;
  /** The box held MORE than `ceiling`; the most rated came. Say so on screen. */
  capped: boolean;
}

/**
 * The compact answer read BY COLUMN NAME, not by position.
 *
 * The API sends `columns` once and rows of values (issue #299: 3.1 MB against
 * 10.7 MB for 46k spots). Reading by the names it sent means a column the API
 * adds tomorrow does not shift the others; a column this code needs and the
 * answer lacks is an ERROR, never a map of `undefined` pins. A row with a
 * coordinate that is not a number is skipped, as `pointCollection` does.
 */
export function readMapAnswer(body: unknown): MapAnswer {
  const b = body as { [K in keyof MapWire]?: unknown } | null;
  if (!b || !Array.isArray(b.columns) || !Array.isArray(b.rows)) {
    throw new Error('map answer without columns/rows');
  }
  const at: Record<string, number> = {};
  for (const need of ['slug', 'name', 'lon', 'lat', 'verdict']) {
    const i = b.columns.indexOf(need);
    if (i < 0) throw new Error(`map answer without the column «${need}»`);
    at[need] = i;
  }
  const spots: MapSpot[] = [];
  for (const row of b.rows) {
    if (!Array.isArray(row)) continue;
    const lon = row[at.lon];
    const lat = row[at.lat];
    if (typeof lon !== 'number' || typeof lat !== 'number') continue;
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
    spots.push({
      slug: String(row[at.slug]),
      name: String(row[at.name] ?? ''),
      lon,
      lat,
      verdict: String(row[at.verdict] ?? ''),
    });
  }
  return {
    spots,
    count: spots.length,
    ceiling: typeof b.ceiling === 'number' ? b.ceiling : 0,
    capped: b.capped === true,
  };
}

/** A viewport, as `/api/spots` takes it. */
export interface Bounds {
  north: number;
  south: number;
  east: number;
  west: number;
}

/**
 * The viewport snapped OUTWARD to a grid, so panning a little asks the same URL.
 *
 * The answer carries `Cache-Control: public, max-age=30` (and `s-maxage=60`
 * from the web), but a viewport's corners are floats that never repeat, so
 * without snapping no cache ever hit. The step is a «nice» number (1, 2 or 5
 * × 10ⁿ) near an eighth of the larger span, so the box grows by at most a
 * quarter per axis. A snapped box wider than `maxSpan` — the API's 24° — is
 * NOT sent: the original is, because widening it would turn a view the API
 * answers into a refusal.
 */
export function snapBounds(bounds: Bounds, maxSpan = 24): Bounds {
  const span = Math.max(bounds.north - bounds.south, bounds.east - bounds.west);
  if (!(span > 0) || !Number.isFinite(span)) return bounds;
  const raw = span / 8;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * power).find((c) => c >= raw) ?? 10 * power;
  // Rounded to the step's own decimals, so 0.1 × 3 does not come out 0.30000000000000004.
  const decimals = Math.max(0, -Math.floor(Math.log10(step)) + 1);
  const fix = (v: number) => Number(v.toFixed(decimals));
  const snapped = {
    north: fix(Math.min(90, Math.ceil(bounds.north / step) * step)),
    south: fix(Math.max(-90, Math.floor(bounds.south / step) * step)),
    east: fix(Math.min(180, Math.ceil(bounds.east / step) * step)),
    west: fix(Math.max(-180, Math.floor(bounds.west / step) * step)),
  };
  if (snapped.north - snapped.south > maxSpan || snapped.east - snapped.west > maxSpan) {
    return bounds;
  }
  return snapped;
}

// --- The two helpers that touch the DOM when called -----------------------------

/** A pin already rasterised, in the shape `addImage` takes. */
export interface PinImage {
  width: number;
  height: number;
  data: Uint8ClampedArray;
}

/** The density pins are rasterised at: sharp on a retina screen, cheap on the rest. */
export const PIN_PIXEL_RATIO = 2;

/**
 * Every pin drawing, rasterised ONCE, keyed by its style image id.
 *
 * Done by hand over a canvas instead of handing MapLibre the `<img>`, so the
 * size is decided here (`PIN_PIXEL_RATIO` × the drawing) and not by whatever
 * size the browser gives an SVG with no intrinsic one.
 */
export async function rasterizePins(uris: Record<string, string>): Promise<Record<string, PinImage>> {
  const width = PIN_WIDTH * PIN_PIXEL_RATIO;
  const height = PIN_HEIGHT * PIN_PIXEL_RATIO;
  const out: Record<string, PinImage> = {};
  for (const [id, uri] of Object.entries(uris)) {
    const img = new Image(width, height);
    img.src = uri;
    await img.decode();
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) continue;
    ctx.drawImage(img, 0, 0, width, height);
    const { data } = ctx.getImageData(0, 0, width, height);
    out[id] = { width, height, data };
  }
  return out;
}

/** What `keepPinImages` needs of a map. */
export interface ImageMap {
  hasImage(id: string): boolean;
  addImage(id: string, image: PinImage, options: { pixelRatio: number }): unknown;
  on(event: 'styleimagemissing', listener: (e: { id: string }) => void): unknown;
}

/**
 * Puts the pins into the style AND keeps them there.
 *
 * A style image does not survive a `setStyle` that is not a clean diff — which
 * is how the home showcase swaps theme — and a symbol whose image is missing is
 * not an error either: MapLibre fires `styleimagemissing` and draws nothing. So
 * the images are added now and re-added from that event, synchronously, from the
 * rasters this map already holds.
 */
export function keepPinImages(map: ImageMap, images: Record<string, PinImage>): void {
  const add = (id: string) => {
    const image = images[id];
    if (image && !map.hasImage(id)) map.addImage(id, image, { pixelRatio: PIN_PIXEL_RATIO });
  };
  for (const id of Object.keys(images)) add(id);
  map.on('styleimagemissing', (e) => add(e.id));
}
