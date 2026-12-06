// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The relief READ, not drawn (#308): the Terrain Tiles the 3D views draw, decoded
 * in the browser so the profile, the zones' volumes and the pole under the
 * aircraft stand on the SAME model the person sees.
 *
 * Its own read and never `map.queryTerrainElevation`: measured in MapLibre 6.9,
 * that answers from whatever tile is loaded for the CURRENT camera — a coarse
 * parent far from it —, so a height would change with where somebody looked.
 * The browser's cache usually has the tiles already (the view asked for them).
 *
 * No heavy import (the tiles' URL comes in as an argument): only the drawings
 * call it, and they arrive behind the gate.
 */

import { DEM_TILE_PX, demPixel, sampleDem, terrariumMetres } from './flight-view';

/** The relief at a point, metres above the sea, or `null` outside the tiles read. */
export type Relief = (lon: number, lat: number) => number | null;

/** More tiles than this for one view is not a VLOS flight nor an operation: the
 *  read refuses rather than download a province. */
export const MAX_RELIEF_TILES = 36;

/**
 * Reads the `z/x/y` tiles and answers a bilinear sampler over them. Any tile
 * that fails makes the whole answer `null`: the callers then say they could not
 * read the relief instead of mixing two references.
 */
export async function readRelief(template: string, keys: string[]): Promise<Relief | null> {
  if (keys.length === 0 || keys.length > MAX_RELIEF_TILES) return null;
  const tiles = new Map<string, Float32Array>();
  let zoom = 0;
  try {
    await Promise.all(
      keys.map(async (key) => {
        const [z, x, y] = key.split('/');
        zoom = Number(z);
        const url = template.replace('{z}', z).replace('{x}', x).replace('{y}', y);
        const response = await fetch(url);
        if (!response.ok) throw new Error(`relief tile ${key}: ${response.status}`);
        const bitmap = await createImageBitmap(await response.blob(), {
          premultiplyAlpha: 'none',
          colorSpaceConversion: 'none',
        });
        const canvas = new OffscreenCanvas(DEM_TILE_PX, DEM_TILE_PX);
        const ctx = canvas.getContext('2d', { willReadFrequently: true });
        if (!ctx) throw new Error('no 2d context');
        ctx.drawImage(bitmap, 0, 0);
        bitmap.close();
        const rgba = ctx.getImageData(0, 0, DEM_TILE_PX, DEM_TILE_PX).data;
        const metres = new Float32Array(DEM_TILE_PX * DEM_TILE_PX);
        for (let k = 0; k < metres.length; k++) {
          metres[k] = terrariumMetres(rgba[k * 4], rgba[k * 4 + 1], rgba[k * 4 + 2]);
        }
        tiles.set(key, metres);
      }),
    );
  } catch (error) {
    console.warn('[scene3d] the relief could not be read', error);
    return null;
  }
  const pixel = (ix: number, iy: number): number | null => {
    const tx = Math.floor(ix / DEM_TILE_PX);
    const ty = Math.floor(iy / DEM_TILE_PX);
    const tile = tiles.get(`${zoom}/${tx}/${ty}`);
    if (!tile) return null;
    return tile[(iy - ty * DEM_TILE_PX) * DEM_TILE_PX + (ix - tx * DEM_TILE_PX)];
  };
  return (lon, lat) => {
    const { x, y } = demPixel(lon, lat, zoom);
    return sampleDem(x, y, pixel);
  };
}
