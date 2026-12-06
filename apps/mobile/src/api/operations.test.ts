// SPDX-License-Identifier: AGPL-3.0-or-later
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { OPERATIONS } from './operations';

/**
 * Every operation the app names has to exist in the GENERATED client.
 *
 * This is the near half of the guard. The far half —that the generated client
 * still matches the live API— is
 * `apps/api/tests/test_mobile_openapi_client.py`, which runs in the `python`
 * job of CI and that job carries no path filter. Here what is checked is the
 * cheap direction, the one a laptop can run in a second: a path written in
 * `operations.ts` that `schema.ts` does not have.
 */
const SCHEMA = join(__dirname, 'schema.ts');
const APP = join(__dirname, '..', '..');

/** `client.GET('/v1/…')` and its four siblings, wherever a screen writes one. */
const CALL = /client\.(GET|POST|PATCH|PUT|DELETE)\(\s*'(\/v1\/[^']*)'/g;

/** Every `.ts`/`.tsx` of `src/` and `app/` that is not itself a test. */
function sources(from: string): string[] {
  const found: string[] = [];
  for (const entry of readdirSync(from, { withFileTypes: true })) {
    const path = join(from, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
      found.push(...sources(path));
      continue;
    }
    if (!/\.tsx?$/.test(entry.name) || /\.test\.tsx?$/.test(entry.name)) continue;
    found.push(path);
  }
  return found;
}

describe('the operations the app uses', () => {
  const client = readFileSync(SCHEMA, 'utf8');

  it('reads a generated client that really has paths in it', () => {
    expect(client).toContain('export interface paths');
    expect(Object.keys(OPERATIONS).length).toBeGreaterThan(0);
  });

  for (const [name, operation] of Object.entries(OPERATIONS)) {
    /**
     * An operation whose route is landing in the same wave from the API side.
     *
     * The assertion is INVERTED for those, and that is the whole point of the
     * marker: the day `pnpm --filter mobile generate:api` runs against an API
     * that serves the address, this test goes red and `pending` has to come off.
     * A `skip` would leave the operation unwatched for as long as somebody
     * forgot about it, which is how the client went stale before this file
     * existed.
     */
    if ('pending' in operation && operation.pending) {
      it(`${name} → ${operation.method.toUpperCase()} ${operation.path} is NOT generated yet`, () => {
        expect(client).not.toContain(`"${operation.path}": {`);
      });
      continue;
    }
    it(`${name} → ${operation.method.toUpperCase()} ${operation.path}`, () => {
      expect(client).toContain(`"${operation.path}": {`);
    });
  }
});

/**
 * The cross the other way round: an address the app CALLS and does not name.
 *
 * This is the half that was missing and the reason five routes went a whole wave
 * unwatched — the replay's telemetry and context, and the three of the share
 * link. Every guard here and in `apps/api/tests/test_mobile_openapi_client.py`
 * reads `operations.ts`, so a call written straight at a call site is a call
 * nothing checks: the route can be renamed in `routes/` and CI stays green until
 * somebody opens that screen on a phone.
 *
 * It reads the SOURCE and not the runtime, because that is what a grep can do
 * offline and in a second, and it deliberately skips test files: a fixture naming
 * an address is a fixture, not a call.
 */
describe('the addresses the app really calls', () => {
  const declared = new Set(
    Object.values(OPERATIONS).map(
      (operation) => `${operation.method.toUpperCase()} ${operation.path}`,
    ),
  );

  const called = new Map<string, string[]>();
  for (const file of [...sources(join(APP, 'src')), ...sources(join(APP, 'app'))]) {
    const text = readFileSync(file, 'utf8');
    for (const [, verb, path] of text.matchAll(CALL)) {
      const key = `${verb} ${path}`;
      called.set(key, [...(called.get(key) ?? []), file.slice(APP.length + 1)]);
    }
  }

  it('finds calls at all, because a reader that finds none always passes', () => {
    expect(called.size).toBeGreaterThan(20);
  });

  it('names every one of them in OPERATIONS', () => {
    const missing = [...called.entries()]
      .filter(([key]) => !declared.has(key))
      .map(([key, files]) => `${key} — called in ${[...new Set(files)].join(', ')}`);
    expect(missing).toEqual([]);
  });
});
