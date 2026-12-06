// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A MAP ON A PHONE WITH NO NATIVE MODULE: the tile arithmetic.
 *
 * **AMENDMENT, wave 70 (2026-09-10): the phone HAS a native map now, and none of
 * what follows is retired.** The app ships as a dev client, so
 * `@maplibre/maplibre-react-native` can be built in, and `src/map/*` is the map
 * somebody DRAGS — the pin picker and «Volar aquí». Everything measured below is
 * still true word for word **about Expo Go**, and this grid keeps the job it was
 * chosen for: the PICTURE of a place. A live map inside a long sheet brings back
 * the scroll trap `DESIGN.md` closed with `interactive: false`, it costs a GL
 * surface per card, and it needs a layout round trip before it paints. The two
 * are different things and both stay; `docs/MOBILE.md`, «El mapa nativo», has the
 * table that says which is which.
 *
 * ## The measurement that chose this, 2026-09-10
 *
 * `DESIGN.md` («Y la ficha de un spot dejó de ser una IMAGEN») settles the web's
 * half: a static map is an instance of MapLibre and not a paid PNG. On a phone
 * inside **Expo Go** MapLibre is not on the table —
 * `@maplibre/maplibre-react-native` is a native module and needs a dev build — so
 * the two candidates were measured, not preferred:
 *
 * **(a) A `WebView` on the web's own map page. IMPOSSIBLE, and not merely
 * unavailable.** There is no sessionless page that draws ONE location: a location
 * is tenant data, `/studio/**` sits behind the session cookie (`src/middleware.ts`
 * lists `/studio` under `PLATFORM_ONLY`) and the old public `/spots` is a 301 to
 * the home page since 2026-08-05. What this app holds is an `aex_` API credential
 * and not a web session, and a `WKWebView` inside an app has its own cookie jar —
 * the same finding `src/papers/file.ts` wrote down for `SFSafariViewController`.
 * So (a) would render the studio's LOGIN screen, and it would cost a new
 * dependency (`react-native-webview`) to do it.
 *
 * **(b) A raster tile grid composed with `<Image>`. What is here.** Measured
 * against the two servers `DESIGN.md` names, on 2026-09-10:
 *
 * - **PNOA (IGN)** answers `200 image/jpeg`, **24.437 B**, over the Santander
 *   tile `z15/16037/11982` through the KVP `GetTile` the web already uses
 *   (`apps/web/src/lib/maplibre-comun.ts`, whose header carries the rest of that
 *   measurement: `access-control-allow-origin: *`, a year of `cache-control`, the
 *   `GoogleMapsCompatible` matrix set at 256 px and z20).
 * - **OpenFreeMap has no raster tiles.** `/styles/positron` is `200
 *   application/json` (a vector style) and `/raster/15/16037/11982.png` answers
 *   **403**. A vector style needs a renderer, which is the native module this app
 *   does not have.
 *
 * So the orthophoto is the only honest raster source of the two, and this file is
 * the arithmetic that turns a bounding box into the nine addresses of a 3×3 grid
 * and any coordinate into a pixel inside it. **`DESIGN.md`'s objection to
 * composing tiles does not apply here and that is worth saying**: what it rules
 * out is a SERVER-side compositor — «CPU por visita y un caché que mantener» —
 * and this composition happens in the phone's own view tree, at zero cost to us,
 * out of images the platform caches by URL.
 *
 * ## The frame, and why 3×3 is enough
 *
 * The grid is `cells × cells` tiles drawn at `size / cells` points each, so the
 * plane and the window are the SAME square: no clipping, no offset, and the
 * projection below is exact. The grid starts at `floor(centre) - 1`, so whatever
 * the fractional part of the centre is, there is at least **one whole tile of
 * margin on each side** — which is why `zoomFor` only has to make the box fit
 * inside two tiles for the whole of it to be on screen.
 */

/** How many tiles across. Three, for the margin argument above. */
export const CELLS = 3;

/**
 * The zoom the orthophoto is asked for at most.
 *
 * The service reaches z20 (measured; see `maplibre-comun.ts`) and the web's own
 * maps cap at 18 and 19. Eighteen, because that is where the PNOA over Cantabria
 * is 25 cm per pixel and because asking for more detail than a 131-point tile can
 * show is bytes nobody sees.
 */
export const MAX_ZOOM = 18;

/** Below this the grid is three tiles of ocean; a location is never this big. */
export const MIN_ZOOM = 3;

/**
 * The zoom a single POINT is drawn at, when there is no area to fit.
 *
 * Fifteen: about 1,2 km across the three tiles at this latitude, which puts a
 * take-off point in its own field with the road that reaches it.
 */
export const POINT_ZOOM = 15;

/**
 * The PNOA's credit, as TEXT.
 *
 * The web's constant is HTML (`PNOA_ATTRIBUTION` carries an `<a>`), and a phone
 * paints a `<Text>`: the wording is the IGN's own, word for word, with the anchor
 * removed and nothing rewritten. It is a **licence condition** and not a
 * courtesy, so it is printed under every map this module composes, and the
 * component refuses to draw without it.
 */
export const PNOA_CREDIT = 'PNOA cedido por © Instituto Geográfico Nacional de España';

/**
 * One tile of the orthophoto, by KVP `GetTile`.
 *
 * The RESTful path everybody's tutorial repeats answers **400
 * `MissingParameterValue`** and the service publishes no `<ResourceURL>` at all —
 * measured on 2026-08-13 by `maplibre-comun.ts` and re-measured here. So the
 * address is assembled the same way, from the same parameters, and the row/column
 * order is the WMTS one (`TileRow` is y, `TileCol` is x), which is the mistake
 * that puts Santander in front of Somalia.
 */
export function pnoaTileUrl(z: number, x: number, y: number): string {
  return (
    'https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0' +
    '&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg' +
    `&tilematrixset=GoogleMapsCompatible&TileMatrix=${z}&TileRow=${y}&TileCol=${x}`
  );
}

export type Bounds = { west: number; south: number; east: number; north: number };

/** A fractional tile coordinate: the integer part is the tile, the rest the pixel. */
export type TilePoint = { x: number; y: number };

/**
 * Web Mercator, the slippy-map convention: `[0, 2^z)` in both axes, y growing
 * SOUTHWARD from the north edge.
 *
 * The latitude is clamped to Mercator's own limit rather than allowed to run to
 * infinity at the pole: a spot at 89° is a spot, and `Math.tan(π/2)` is not a
 * number a tile address can be built from.
 */
export function tileOf(lon: number, lat: number, z: number): TilePoint {
  const n = 2 ** z;
  const clampedLat = Math.max(-85.05112878, Math.min(85.05112878, lat));
  const rad = (clampedLat * Math.PI) / 180;
  return {
    x: ((lon + 180) / 360) * n,
    y: ((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) * n,
  };
}

/**
 * The box that holds every ring, `[[lon, lat], …]` — **LON FIRST**, which is what
 * the API stores (`AreaIn.ring` says so) and the opposite of what a mapping
 * library wants for a point. `null` when there is not a single usable vertex,
 * because a box computed from nothing would be the Gulf of Guinea.
 */
export function boundsOfRings(rings: readonly (readonly number[][])[]): Bounds | null {
  let west = Number.POSITIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  let seen = false;
  for (const ring of rings) {
    for (const vertex of ring) {
      const lon = vertex[0];
      const lat = vertex[1];
      if (lon === undefined || lat === undefined) continue;
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
      seen = true;
      west = Math.min(west, lon);
      east = Math.max(east, lon);
      south = Math.min(south, lat);
      north = Math.max(north, lat);
    }
  }
  return seen ? { west, south, east, north } : null;
}

/**
 * The largest zoom at which the box fits inside TWO tiles in both axes.
 *
 * Two, for the margin argument in this file's header: the 3×3 grid guarantees one
 * whole tile either side of the centre, so a box narrower than two tiles is
 * certainly on screen whatever the fractional offset of the centre is. `0.85`
 * takes it off the very edge, so a ring does not graze the frame.
 *
 * A box with no extent — one point, or a circle stored as a single vertex — is
 * `POINT_ZOOM` and not `MAX_ZOOM`: the arithmetic would happily divide by zero
 * and answer «infinitely close», which is a photograph of a square metre.
 */
export function zoomFor(bounds: Bounds): number {
  const spanLon = Math.abs(bounds.east - bounds.west);
  const north = tileOf(bounds.west, bounds.north, 0);
  const south = tileOf(bounds.west, bounds.south, 0);
  const spanY0 = Math.abs(south.y - north.y);
  const spanX0 = spanLon / 360;
  const span = Math.max(spanX0, spanY0);
  if (span <= 0) return POINT_ZOOM;
  // `span` is in tiles AT z0, and one tile at z0 is 2^z tiles at z: the fit is
  // `span * 2^z <= 2 * 0.85`.
  const fitted = Math.floor(Math.log2((2 * 0.85) / span));
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, fitted));
}

export type GridTile = {
  /** Stable across renders, so `<Image>` is not remounted on every repaint. */
  key: string;
  url: string;
  left: number;
  top: number;
};

export type Grid = {
  z: number;
  /** The top-left tile of the grid. */
  x0: number;
  y0: number;
  cells: number;
  /** The side of one tile, in points. */
  tilePx: number;
  /** The side of the whole square, in points. Equal to `cells * tilePx`. */
  size: number;
  tiles: readonly GridTile[];
};

/**
 * The nine images and where each one goes, for a box and a width in points.
 *
 * Tiles outside the world are DROPPED rather than requested: at z3 near a pole
 * `y` runs off the matrix, and the service answers a refusal for an address that
 * cannot exist. A hole in the grid paints the card's own background, which is what
 * «there is no imagery here» looks like — and the same thing happens by itself
 * outside Spain, where this layer answers Sentinel instead of a blank (measured;
 * `maplibre-comun.ts`).
 */
export function tileGrid(
  bounds: Bounds,
  { size, cells = CELLS, zoom }: { size: number; cells?: number; zoom?: number },
): Grid {
  const z = zoom ?? zoomFor(bounds);
  const n = 2 ** z;
  const centre = tileOf((bounds.west + bounds.east) / 2, (bounds.south + bounds.north) / 2, z);
  const half = Math.floor(cells / 2);
  const x0 = Math.floor(centre.x) - half;
  const y0 = Math.floor(centre.y) - half;
  const tilePx = size / cells;

  const tiles: GridTile[] = [];
  for (let row = 0; row < cells; row += 1) {
    for (let column = 0; column < cells; column += 1) {
      const y = y0 + row;
      if (y < 0 || y >= n) continue;
      // The x axis WRAPS — it is a cylinder — so a grid straddling the
      // antimeridian asks for the tile on the other side instead of dropping it.
      const x = (((x0 + column) % n) + n) % n;
      tiles.push({
        key: `${z}/${x}/${y}`,
        url: pnoaTileUrl(z, x, y),
        left: column * tilePx,
        top: row * tilePx,
      });
    }
  }
  return { z, x0, y0, cells, tilePx, size: tilePx * cells, tiles };
}

/** A coordinate as a point inside the grid, in points from its top-left corner. */
export function project(lon: number, lat: number, grid: Grid): { x: number; y: number } {
  const point = tileOf(lon, lat, grid.z);
  return { x: (point.x - grid.x0) * grid.tilePx, y: (point.y - grid.y0) * grid.tilePx };
}

/**
 * A ring as an SVG path, closed.
 *
 * Two decimals: a path string is what crosses the bridge to the native side on
 * every render, and a 64-sided circle written to fifteen digits is four times the
 * bytes for a difference no display has pixels for.
 */
export function ringPath(ring: readonly number[][], grid: Grid): string | null {
  const steps: string[] = [];
  for (const vertex of ring) {
    const lon = vertex[0];
    const lat = vertex[1];
    if (lon === undefined || lat === undefined) continue;
    const { x, y } = project(lon, lat, grid);
    steps.push(`${steps.length === 0 ? 'M' : 'L'}${x.toFixed(2)} ${y.toFixed(2)}`);
  }
  // Two vertices are a segment and not a surface; a stroke over them would be a
  // shape the record does not hold.
  if (steps.length < 3) return null;
  return `${steps.join(' ')} Z`;
}
