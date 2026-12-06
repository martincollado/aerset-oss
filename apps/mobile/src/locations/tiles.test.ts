// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  boundsOfRings,
  CELLS,
  MAX_ZOOM,
  MIN_ZOOM,
  PNOA_CREDIT,
  POINT_ZOOM,
  pnoaTileUrl,
  project,
  ringPath,
  tileGrid,
  tileOf,
  zoomFor,
} from './tiles';

/**
 * THE TILE ARITHMETIC, against a tile that was fetched for real.
 *
 * The anchor is not a number somebody derived twice: `z15/16037/11982` is the tile
 * the IGN answered `200 image/jpeg`, **24.437 B**, for Santander on 2026-09-10
 * (`43.4623, -3.8100`, the coordinate the simulator is set to). If this file and
 * the service ever disagree, this test is what says which of the two moved.
 *
 * The rest is the frame: the box of two real areas of «La Magdalena», the grid the
 * screen draws from it, and the two degenerate cases where the arithmetic would
 * happily answer something absurd.
 */
describe('a tile address', () => {
  it('is the one the IGN served for Santander at z15', () => {
    const { x, y } = tileOf(-3.81, 43.4623, 15);
    expect(Math.floor(x)).toBe(16037);
    expect(Math.floor(y)).toBe(11982);
  });

  it('is assembled by KVP GetTile, with the row as y and the column as x', () => {
    const url = pnoaTileUrl(15, 16037, 11982);
    // The order is what puts Santander in front of Somalia when it is wrong.
    expect(url).toContain('TileRow=11982');
    expect(url).toContain('TileCol=16037');
    expect(url).toContain('TileMatrix=15');
    // The RESTful path answers 400 `MissingParameterValue`; measured.
    expect(url).toContain('request=GetTile');
    expect(url).toContain('tilematrixset=GoogleMapsCompatible');
  });

  it('clamps latitude to Mercator instead of dividing by zero at the pole', () => {
    const north = tileOf(0, 89.9, 4);
    expect(Number.isFinite(north.y)).toBe(true);
    // 85,05112878 is the edge of the projection, so the pole lands on the top row —
    // at zero give or take the ulp the clamp itself leaves behind.
    expect(north.y).toBeCloseTo(0, 6);
    expect(north.y).toBeCloseTo(tileOf(0, 85.05112878, 4).y, 6);
  });
});

describe('the box of the rings', () => {
  // «La campa del faro» (a circle, 65 vertices) and «La península» (a polygon), the
  // two areas the local studio really has, cut down to their corners.
  const rings = [
    [
      [-3.765731, 43.4732263],
      [-3.7662169, 43.473209],
      [-3.7645, 43.4718],
    ],
    [
      [-3.7745, 43.4718],
      [-3.7702, 43.465],
      [-3.7602, 43.4671],
    ],
  ];

  it('is LON FIRST, which is what the API stores', () => {
    const bounds = boundsOfRings(rings);
    expect(bounds).not.toBeNull();
    // A reader that swapped the pair would put the west at 43 and the south at −3.
    expect(bounds?.west).toBeCloseTo(-3.7745, 6);
    expect(bounds?.east).toBeCloseTo(-3.7602, 6);
    expect(bounds?.south).toBeCloseTo(43.465, 6);
    expect(bounds?.north).toBeCloseTo(43.4732263, 6);
  });

  it('is null with no usable vertex, rather than the Gulf of Guinea', () => {
    expect(boundsOfRings([])).toBeNull();
    expect(boundsOfRings([[]])).toBeNull();
    // A vertex that is not two finite numbers is skipped and not read as zero.
    expect(boundsOfRings([[[Number.NaN, 1]], [[1]]])).toBeNull();
  });
});

describe('the zoom', () => {
  it('fits those two areas at z15', () => {
    expect(zoomFor({ west: -3.7745, east: -3.7602, south: 43.465, north: 43.4735 })).toBe(15);
  });

  it('answers POINT_ZOOM for a box with no extent, never MAX_ZOOM', () => {
    expect(zoomFor({ west: -3.81, east: -3.81, south: 43.46, north: 43.46 })).toBe(POINT_ZOOM);
    expect(POINT_ZOOM).toBeLessThan(MAX_ZOOM);
  });

  it('bottoms out at MIN_ZOOM for the whole world', () => {
    expect(zoomFor({ west: -180, east: 180, south: -85, north: 85 })).toBe(MIN_ZOOM);
  });

  it('never asks the orthophoto for more than it is capped at', () => {
    // A ten-metre box would otherwise ask for z25.
    const tiny = { west: -3.81, east: -3.80995, south: 43.4623, north: 43.46234 };
    expect(zoomFor(tiny)).toBe(MAX_ZOOM);
  });

  it('puts the whole box inside the grid at whatever zoom it picks', () => {
    // The property the 3x3 grid is chosen for: at least one whole tile of margin
    // either side of the centre, so a box under two tiles is certainly on screen.
    const bounds = { west: -3.7745, east: -3.7602, south: 43.465, north: 43.4735 };
    const grid = tileGrid(bounds, { size: 345 });
    for (const [lon, lat] of [
      [bounds.west, bounds.north],
      [bounds.east, bounds.south],
    ] as const) {
      const { x, y } = project(lon, lat, grid);
      expect(x).toBeGreaterThanOrEqual(0);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(grid.size);
      expect(y).toBeLessThanOrEqual(grid.size);
    }
  });
});

describe('the grid', () => {
  const bounds = { west: -3.7745, east: -3.7602, south: 43.465, north: 43.4735 };

  it('is nine tiles starting one tile before the centre', () => {
    const grid = tileGrid(bounds, { size: 345 });
    expect(grid.z).toBe(15);
    expect(grid.cells).toBe(CELLS);
    expect(grid.tiles).toHaveLength(9);
    // Measured against the fractional centre: 16041,087 / 11981,952.
    expect(grid.x0).toBe(16040);
    expect(grid.y0).toBe(11980);
    expect(grid.size).toBeCloseTo(345, 6);
    expect(grid.tilePx).toBeCloseTo(115, 6);
  });

  it('lays the nine out with no gap and no overlap', () => {
    const grid = tileGrid(bounds, { size: 345 });
    const lefts = [...new Set(grid.tiles.map((tile) => tile.left))].sort((a, b) => a - b);
    const tops = [...new Set(grid.tiles.map((tile) => tile.top))].sort((a, b) => a - b);
    expect(lefts).toEqual([0, 115, 230]);
    expect(tops).toEqual([0, 115, 230]);
    // The keys are stable, so `<Image>` is not remounted on every repaint.
    expect(new Set(grid.tiles.map((tile) => tile.key)).size).toBe(9);
  });

  it('WRAPS the x axis instead of asking for a tile that cannot exist', () => {
    // The antimeridian: the world is a cylinder east-west.
    const grid = tileGrid({ west: 179.99, east: 180, south: 0, north: 0.01 }, { size: 300 });
    const n = 2 ** grid.z;
    for (const tile of grid.tiles) {
      const column = Number(tile.key.split('/')[1]);
      expect(column).toBeGreaterThanOrEqual(0);
      expect(column).toBeLessThan(n);
    }
  });

  it('DROPS a row that is off the world instead of requesting it', () => {
    // At the top of the projection `y0` is negative, so the first row does not
    // exist: a hole paints the card's own background.
    const grid = tileGrid({ west: -1, east: 1, south: 84, north: 85 }, { size: 300, zoom: 4 });
    expect(grid.y0).toBeLessThan(0);
    expect(grid.tiles.length).toBeLessThan(9);
    for (const tile of grid.tiles) {
      expect(Number(tile.key.split('/')[2])).toBeGreaterThanOrEqual(0);
    }
  });
});

describe('a ring over the grid', () => {
  const bounds = { west: -3.7745, east: -3.7602, south: 43.465, north: 43.4735 };

  it('projects the location point where the arithmetic says', () => {
    const grid = tileGrid(bounds, { size: 345 });
    const { x, y } = project(-3.765731, 43.469629, grid);
    expect(x).toBeCloseTo(142.0, 1);
    expect(y).toBeCloseTo(219.02, 1);
  });

  it('is a CLOSED path with two decimals per vertex', () => {
    const grid = tileGrid(bounds, { size: 345 });
    const path = ringPath(
      [
        [-3.7745, 43.4718],
        [-3.7702, 43.465],
        [-3.7602, 43.4671],
      ],
      grid,
    );
    expect(path).not.toBeNull();
    expect(path?.startsWith('M')).toBe(true);
    expect(path?.endsWith(' Z')).toBe(true);
    expect(path?.match(/L/g)).toHaveLength(2);
    // Two decimals: a 64-sided circle written to fifteen digits is four times the
    // bytes for a difference no display has pixels for.
    for (const number of path?.match(/-?\d+\.\d+/g) ?? []) {
      expect(number.split('.')[1]).toHaveLength(2);
    }
  });

  it('refuses to draw a segment as if it were a surface', () => {
    const grid = tileGrid(bounds, { size: 345 });
    expect(
      ringPath(
        [
          [-3.7745, 43.4718],
          [-3.7702, 43.465],
        ],
        grid,
      ),
    ).toBeNull();
  });
});

describe("the IGN's credit", () => {
  it('is the wording the licence demands, with no markup', () => {
    // The web's constant carries an `<a>`; a phone paints a `<Text>`.
    expect(PNOA_CREDIT).toBe('PNOA cedido por © Instituto Geográfico Nacional de España');
    expect(PNOA_CREDIT).not.toContain('<');
  });
});
