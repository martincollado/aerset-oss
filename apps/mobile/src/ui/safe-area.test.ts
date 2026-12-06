// SPDX-License-Identifier: AGPL-3.0-or-later
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

/**
 * THE SAFE-AREA RULE, ENFORCED.
 *
 * Every screen of this app has to be framed by `Screen`, because `Screen` is
 * what owns the top inset. Before wave 68 the root layout mounted
 * `SafeAreaProvider` and nothing consumed it, so on an iPhone with a dynamic
 * island the first line of EVERY screen was drawn behind hardware — no error, no
 * warning, and invisible to anyone testing on a simulator they never look at.
 *
 * A rule written in prose gets followed until the next screen; this is the same
 * rule as a signal, so a screen added without the frame goes red instead of
 * shipping with its title under the clock.
 *
 * The signal is textual and its blind spot is written: it looks for the import,
 * so a file that imports `Screen` and renders something else passes. What it
 * does catch is the failure that actually happens — somebody writes the next
 * screen starting from a bare `<View>`.
 */
const APP = join(__dirname, '../../app');

function screensUnder(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = join(directory, entry.name);
    if (entry.isDirectory()) return screensUnder(full);
    return entry.isFile() && entry.name.endsWith('.tsx') ? [full] : [];
  });
}

/**
 * A layout is not a screen: it renders a navigator, and a navigator that also
 * drew a frame would be the second thing painting the top of the display — which
 * is how a title ends up under the status bar again.
 *
 * `app/index.tsx` is the only screen-shaped file that legitimately paints no
 * frame: it is the app's single fork (is there a credential or not) and renders
 * either `Loading` — which carries its own safe area — a `Redirect`, or (since
 * carril A5) `UnlockScreen`, which lives under `src/` and brings its own
 * `Screen`. The exemption is about this file painting no frame, not about it
 * having exactly two branches.
 *
 * This list may only SHRINK, and the test below fails when an entry stops
 * naming a real file.
 */
const NOT_A_FRAMED_SCREEN: Record<string, string> = {
  '_layout.tsx': 'a layout renders a navigator, never a frame',
  'index.tsx': 'only at the app root: the fork between `Loading` and a `Redirect`',
};

describe('every screen is framed by the kit', () => {
  const files = screensUnder(APP).map((file) => relative(APP, file));

  it('walks a tree that really has screens in it', () => {
    // Without this the loop below could iterate over nothing and pass by finding
    // nothing at all, which is the shape of every vacuous guard this repository
    // has already paid for.
    expect(files.length).toBeGreaterThan(5);
  });

  const framed = files.filter((file) => !(file.endsWith('_layout.tsx') || file === 'index.tsx'));

  it.each(framed)('%s imports `Screen` from the kit', (file) => {
    const source = readFileSync(join(APP, file), 'utf8');
    expect(source).toMatch(/import \{[^}]*\bScreen\b[^}]*\} from '@\/ui'/);
  });

  it('exempts only layouts and the root fork, with the reason written down', () => {
    const exempt = files.filter((file) => !framed.includes(file));
    for (const file of exempt) {
      const reason =
        NOT_A_FRAMED_SCREEN[file.endsWith('_layout.tsx') ? '_layout.tsx' : file] ?? null;
      expect({ file, reason }).toEqual({ file, reason: expect.any(String) });
    }
    // The exemption for `index.tsx` is the ROOT one and not any index: a screen
    // called `flights/index.tsx` is a screen.
    expect(exempt).toContain('index.tsx');
    expect(exempt).not.toContain(join('(app)', 'flights', 'index.tsx'));
  });
});
