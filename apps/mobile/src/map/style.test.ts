// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { pnoaTileUrl } from '@/locations/tiles';
import { PALETTES } from '@/theme/tokens';
import {
  baseMap,
  firstLabelLayer,
  forgetBaseMap,
  OPENFREEMAP_CREDIT,
  OPENFREEMAP_STYLE,
  PNOA_ATTRIBUTION,
  PNOA_CREDIT,
  PNOA_MAX_ZOOM,
  PNOA_TILE_SIZE,
  PNOA_TILE_TEMPLATE,
  pnoaSource,
  themedStyle,
  toneInk,
} from './style';

/**
 * THE CROSS-CHECK BETWEEN THE PHONE'S MAP AND THE WEB'S.
 *
 * The spirit is `packages/shared-domain/tests/test_maplibre_twins.py`, which
 * keeps `apps/web`'s module and the back office's copy from drifting: what is
 * asserted is the OVERLAP, and it is a written register rather than a computed
 * one, because a computed intersection loses a renamed name and coverage shrinks
 * with nothing going red.
 *
 * **What is NOT asserted here is that the two files look alike**, and that is
 * deliberate: this is React Native, so there is no `document`, no canvas and no
 * `?worker&url`, and the palette arrives as `#rrggbb` instead of `oklch()`. What
 * has to be identical is the part that a third party owns — the addresses we
 * fetch from and the sentence their licence demands — because a licence string
 * that has been «adapted» on one of the two surfaces is one nobody can audit.
 *
 * It reads `apps/web`'s file as TEXT, like `test_web_tokens.py` and
 * `test_brand.py` do, for the same reason: the test is the only place with the
 * whole repository in front of it.
 */
const WEB = path.join(__dirname, '..', '..', '..', 'web', 'src', 'lib', 'maplibre-comun.ts');

function webSource(): string {
  return readFileSync(WEB, 'utf8');
}

/** The single-quoted literal a `const NAME =` is assigned, over one or two lines. */
function literalOf(text: string, name: string): string {
  const found = text.match(new RegExp(`${name}\\s*=\\s*\\n?\\s*'([^']*)'`));
  if (!found?.[1]) throw new Error(`apps/web no longer declares ${name} as a plain string`);
  return found[1];
}

/** Every single-quoted fragment inside the `tiles: [ … ]` of `pnoaSource`. */
function webTileTemplate(text: string): string {
  const block = text.match(/tiles:\s*\[([\s\S]*?)\],/);
  if (!block?.[1]) throw new Error('apps/web no longer declares pnoaSource().tiles as an array');
  const pieces = block[1].match(/'([^']*)'/g);
  if (!pieces) throw new Error('apps/web declares no tile fragment');
  return pieces.map((piece) => piece.slice(1, -1)).join('');
}

describe('the web file is still the one this crosses against', () => {
  it('declares the four things this test reads', () => {
    const text = webSource();
    expect(text).toContain('OPENFREEMAP_STYLE');
    expect(text).toContain('PNOA_ATTRIBUTION');
    expect(text).toContain('export function pnoaSource()');
    // A guard whose subject moved and that keeps passing is the vacuity this
    // repository has paid for twice; the file is named rather than searched.
    expect(text.length).toBeGreaterThan(1000);
  });
});

describe('the addresses are the web s, character for character', () => {
  it('serves the same OpenFreeMap style', () => {
    expect(OPENFREEMAP_STYLE).toBe(literalOf(webSource(), 'OPENFREEMAP_STYLE'));
  });

  it('asks the IGN for the same tile, by the same KVP GetTile', () => {
    expect(PNOA_TILE_TEMPLATE).toBe(webTileTemplate(webSource()));
  });

  it('keeps the WMTS row/column order, which is the swap that moves Santander', () => {
    expect(PNOA_TILE_TEMPLATE).toContain('TileMatrix={z}&TileRow={y}&TileCol={x}');
  });

  it('reads the tiles at the size and the ceiling the web measured', () => {
    const text = webSource();
    expect(text).toContain(`tileSize: ${PNOA_TILE_SIZE}`);
    expect(text).toContain(`maxzoom: ${PNOA_MAX_ZOOM}`);
  });

  it('agrees with the raster grid, so the two mobile copies cannot drift', () => {
    const filled = PNOA_TILE_TEMPLATE.replace('{z}', '15')
      .replace('{y}', '11982')
      .replace('{x}', '16037');
    expect(pnoaTileUrl(15, 16037, 11982)).toBe(filled);
  });
});

describe('the PNOA attribution is a licence condition', () => {
  it('is the web s wording, byte for byte', () => {
    expect(PNOA_ATTRIBUTION).toBe(literalOf(webSource(), 'PNOA_ATTRIBUTION'));
  });

  it('is what the phone PRINTS, with the anchor removed and nothing reworded', () => {
    const withoutMarkup = PNOA_ATTRIBUTION.replace(/<[^>]*>/g, '')
      .replace(/\s+/g, ' ')
      .trim();
    expect(PNOA_CREDIT).toBe(withoutMarkup);
    expect(PNOA_CREDIT).toContain('Instituto Geográfico Nacional de España');
  });

  it('rides in the source, so it can only be shown while the imagery is', () => {
    expect(pnoaSource().attribution).toBe(PNOA_ATTRIBUTION);
  });
});

describe('the base map', () => {
  const style = {
    version: 8,
    sources: { openmaptiles: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' } },
    layers: [
      { id: 'water', type: 'fill', paint: { 'fill-color': '#cfd8dc' } },
      { id: 'labels', type: 'symbol', layout: { 'text-field': ['get', 'name:latin'] } },
    ],
  };

  beforeEach(() => {
    forgetBaseMap();
  });

  afterEach(() => {
    forgetBaseMap();
    // @ts-expect-error the stub is the test's, not the runtime's
    global.fetch = undefined;
  });

  function serve(table: Record<string, unknown>) {
    global.fetch = jest.fn(async (url: string) => {
      const body = table[url];
      if (body === undefined) return { ok: false, status: 404, json: async () => ({}) };
      return { ok: true, status: 200, json: async () => body };
    }) as unknown as typeof fetch;
  }

  it('reads the credit the sources declare instead of transcribing it', async () => {
    serve({
      [OPENFREEMAP_STYLE]: style,
      'https://tiles.openfreemap.org/planet': {
        attribution: '<a href="https://openfreemap.org">OpenFreeMap</a> &copy; OpenMapTiles',
      },
    });
    const map = await baseMap();
    expect(map.credit).toBe('OpenFreeMap © OpenMapTiles');
  });

  it('falls back to the written floor when the TileJSON will not download', async () => {
    serve({ [OPENFREEMAP_STYLE]: style });
    const map = await baseMap();
    // The map is how somebody sees whether their point falls in a UAS zone, so a
    // credit that could not be read never takes the map down with it.
    expect(map.credit).toBe(OPENFREEMAP_CREDIT);
  });

  it('does not cache a failure: the next screen tries again', async () => {
    serve({});
    await expect(baseMap()).rejects.toBeTruthy();
    serve({ [OPENFREEMAP_STYLE]: style });
    await expect(baseMap()).resolves.toBeTruthy();
  });
});

describe('themedStyle', () => {
  const base = {
    layers: [
      { id: 'water', type: 'fill', paint: { 'fill-color': '#ffffff' } },
      { id: 'labels', type: 'symbol', layout: { 'text-field': ['get', 'name:latin'] } },
    ],
  };

  it('leaves the light theme alone but for the language of the labels', () => {
    const light = themedStyle(base, false);
    expect(light.layers[0].paint['fill-color']).toBe('#ffffff');
    // OpenMapTiles carries `name:es`, so «Spain» stops being «Spain».
    expect(light.layers[1].layout['text-field']).toEqual([
      'coalesce',
      ['get', 'name:es'],
      ['get', 'name:latin'],
      ['get', 'name'],
    ]);
  });

  it('DERIVES the dark theme instead of forking the style', () => {
    const dark = themedStyle(base, true);
    // White inverts to the floor of the ramp, not to black: the derivation is
    // `100 - l` clamped, which is what keeps water reading as hue.
    expect(dark.layers[0].paint['fill-color']).toBe('hsla(0, 0.0%, 4.0%, 1)');
  });

  it('never touches a layer with no paint', () => {
    const dark = themedStyle(base, true);
    expect(dark.layers[1].paint).toBeUndefined();
  });
});

describe('firstLabelLayer', () => {
  it('finds the first symbol layer, which is what the orthophoto goes under', () => {
    expect(
      firstLabelLayer({
        layers: [
          { id: 'water', type: 'fill' },
          { id: 'roads', type: 'line' },
          { id: 'places', type: 'symbol' },
          { id: 'more-places', type: 'symbol' },
        ],
      }),
    ).toBe('places');
  });

  it('answers nothing for a style with no labels, so the layer goes on top', () => {
    expect(firstLabelLayer({ layers: [{ id: 'water', type: 'fill' }] })).toBeUndefined();
  });
});

describe('toneInk', () => {
  it('paints the five tones from the theme and never from a hexadecimal', () => {
    const light = PALETTES.light;
    expect(toneInk('bad', light)).toBe(light.destructive);
    expect(toneInk('warn', light)).toBe(light.warn);
    expect(toneInk('info', light)).toBe(light.info);
    expect(toneInk('ok', light)).toBe(light.ok);
    // Grey is the honest colour for a class we could not establish.
    expect(toneInk('neutral', light)).toBe(light.mutedForeground);
  });

  it('inverts with the theme, because the tokens do', () => {
    expect(toneInk('bad', PALETTES.dark)).toBe(PALETTES.dark.destructive);
    expect(toneInk('bad', PALETTES.dark)).not.toBe(PALETTES.light.destructive);
  });
});
