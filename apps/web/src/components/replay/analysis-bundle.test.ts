// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';

/**
 * The flight analysis island does not download the map library up front.
 *
 * Run AFTER a build (`cd apps/web && pnpm build && pnpm test`): it reads the
 * client chunks Vite wrote and walks the STATIC imports from the island's entry.
 *
 * The analysis screen draws charts, and on a phone that is all it draws — the
 * 3D view is a dynamic import behind the phone gate, and the 2D map is not on
 * this screen. Until 2026-09-23 `Chart.tsx` took `hex()` and `token()` from
 * `lib/maplibre-comun.ts`, which imports `maplibre-gl` at the top, and that one
 * line put a 1 MB worker chunk in front of every chart, phones included. The
 * helpers now live in `lib/css-colour.ts`, which imports nothing; this test is
 * what notices the next import that drags the library back in.
 */

const ASSETS = join(import.meta.dirname, '../../../dist/client/_astro');

function staticGraph(entry: string): Set<string> {
  const seen = new Set<string>();
  const queue = [entry];
  while (queue.length > 0) {
    const file = queue.shift() as string;
    if (seen.has(file)) continue;
    seen.add(file);
    const source = readFileSync(join(ASSETS, file), 'utf8');
    // Only `import … from "./x.js"` and bare `import "./x.js"` — an `import("./x.js")`
    // is dynamic and is exactly what is allowed to hold the map.
    for (const match of source.matchAll(/(?:from|import)\s*"\.\/([^"]+\.js)"/g)) {
      queue.push(match[1] as string);
    }
  }
  return seen;
}

test('the analysis island reaches no MapLibre chunk through a static import', () => {
  const entry = readdirSync(ASSETS).find((f) => /^AnalysisScreen\.[\w-]+\.js$/.test(f));
  assert.ok(entry, 'no AnalysisScreen chunk in dist/client/_astro: run `pnpm build` first');
  const offenders = [...staticGraph(entry)].filter((file) => {
    if (/^maplibre/.test(file)) return true;
    return readFileSync(join(ASSETS, file), 'utf8').includes('setWorkerUrl');
  });
  assert.deepEqual(
    offenders,
    [],
    `MapLibre is imported statically by the analysis screen: ${offenders.join(', ')}`,
  );
});
