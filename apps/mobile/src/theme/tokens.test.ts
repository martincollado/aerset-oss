// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { oklchToHex, parseOklch } from './oklch';
import { PALETTES, type Palette, type Scheme, TOKEN_SOURCE } from './tokens';

/**
 * The phone's palette against the web's, token by token.
 *
 * The failure this exists for is silent: `global.css` moves a colour, nothing in
 * this app refers to that file, and the two identities part without a single
 * error anywhere. It already happened once at repository scale — the branded
 * mail carried the dead mc-theme for eight days — and the answer then was the
 * same as here: derive, and compare against the source.
 */
const GLOBAL_CSS = join(__dirname, '../../../web/src/styles/global.css');

function declarations(selector: string): Map<string, string> {
  const css = readFileSync(GLOBAL_CSS, 'utf8');
  const start = css.indexOf(`${selector} {`);
  expect(start).toBeGreaterThanOrEqual(0);
  const end = css.indexOf('\n}', start);
  expect(end).toBeGreaterThan(start);
  const block = css.slice(start, end);

  const found = new Map<string, string>();
  for (const match of block.matchAll(/^\s*(--[a-z0-9-]+):\s*(oklch\([^)]*\));/gm)) {
    found.set(match[1] as string, match[2] as string);
  }
  return found;
}

const SELECTOR: Record<Scheme, string> = { light: ':root', dark: '.dark' };

describe.each(Object.keys(SELECTOR) as Scheme[])(
  'the %s palette comes from global.css',
  (scheme) => {
    const declared = declarations(SELECTOR[scheme]);

    it('reads a block that really has tokens in it', () => {
      // Without this the loop below could iterate over nothing and pass by finding
      // nothing at all, which is the shape of every vacuous guard this repository
      // has already paid for.
      expect(declared.size).toBeGreaterThan(10);
    });

    for (const [field, variable] of Object.entries(TOKEN_SOURCE) as [keyof Palette, string][]) {
      it(`${field} is ${variable}`, () => {
        const source = declared.get(variable);
        expect(source).toBeDefined();
        const colour = parseOklch(source as string);
        expect(colour).not.toBeNull();
        expect(oklchToHex(colour as NonNullable<typeof colour>)).toBe(PALETTES[scheme][field]);
      });
    }
  },
);

describe('the conversion itself', () => {
  it('gives the hexadecimals global.css writes down beside its own tokens', () => {
    // Four values the web's comments state explicitly after measuring them with
    // `brand.py`. If the port drifted, these move.
    const cases: [string, string][] = [
      ['oklch(0.541 0 0)', '#6f6f6f'],
      ['oklch(0.55 0.245 27.325)', '#dd0000'],
      ['oklch(0.48 0.13 75)', '#874f00'],
      ['oklch(0.53 0.16 255)', '#186bc5'],
    ];
    for (const [source, expected] of cases) {
      expect(oklchToHex(parseOklch(source) as Oklch)).toBe(expected);
    }
  });

  it('carries the alpha of the dark border', () => {
    expect(oklchToHex(parseOklch('oklch(1 0 0 / 10%)') as Oklch)).toBe('#ffffff1a');
  });

  it('refuses what it cannot read instead of returning a colour', () => {
    expect(parseOklch('#ffffff')).toBeNull();
    expect(parseOklch('oklch(0.5 0)')).toBeNull();
  });
});

type Oklch = NonNullable<ReturnType<typeof parseOklch>>;
