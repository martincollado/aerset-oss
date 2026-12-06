// SPDX-License-Identifier: AGPL-3.0-or-later
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

/**
 * A SCREEN IS IMPORTED AT THE TOP OF ITS TEST, never required inside one (#302).
 *
 * Jest times a test from its first line to its last; it does NOT time the
 * evaluation of the test file itself. So a screen required INSIDE a test puts its
 * whole module graph — the screen, the provider, both catalogues, the kit — inside
 * that test's 5 s. Measured on `spots/recorder/screen.test.tsx`: the lazy require
 * cost ~520 ms idle and the first test took 1.5 s; with the machine loaded (two
 * suites at once plus busy loops) it took 1.6-5.3 s and timed out. Imported at the
 * top, the same test takes ~180 ms idle and ~1.1 s loaded.
 *
 * The one reason it had been lazy is written where it was fixed: a module that
 * calls a mocked native function AT LOAD (`TaskManager.defineTask`) must keep what
 * that double records inside the double, not in a `const` of the test file, which
 * is still in its temporal dead zone when the hoisted import runs.
 *
 * The signal is textual and its blind spot is written: it catches a `require` of a
 * file under `app/` by a relative path, which is how every screen test reaches its
 * screen. A `jest.isolateModules` or a dynamic `import()` would slip past.
 */
const SRC = join(__dirname, '..');

function testsUnder(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = join(directory, entry.name);
    if (entry.isDirectory()) return testsUnder(full);
    return entry.isFile() && /\.test\.tsx?$/.test(entry.name) ? [full] : [];
  });
}

const LAZY_SCREEN = /require\(\s*['"](?:\.\.\/)+app\//;

describe('screens load with the test file', () => {
  const files = testsUnder(SRC);

  it('walks a tree that really has screen tests in it', () => {
    const importing = files.filter((file) =>
      /from ['"](?:\.\.\/)+app\//.test(readFileSync(file, 'utf8')),
    );
    expect(importing.length).toBeGreaterThan(10);
  });

  it('no test requires a screen inside a test body', () => {
    const lazy = files
      // This file names the shape in its own probe below.
      .filter((file) => file !== __filename)
      .filter((file) => LAZY_SCREEN.test(readFileSync(file, 'utf8')))
      .map((file) => relative(SRC, file));
    expect(lazy).toEqual([]);
  });

  it('the signal is not vacuous', () => {
    expect(LAZY_SCREEN.test("const Screen = require('../../../app/(app)/x').default;")).toBe(true);
    expect(LAZY_SCREEN.test("import Screen from '../../../app/(app)/x';")).toBe(false);
  });
});
