// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { after, test } from 'node:test';

import { servedHtml, stopServedPages } from '../../lib/test/built-pages.ts';

/**
 * No page may ship the same `<style>` block twice.
 *
 * Run with the runner this repository already has, AFTER a build:
 *
 *     cd apps/web && pnpm build && pnpm test
 *
 * ## What went wrong, and why nothing caught it
 *
 * The Meridian `Button` returned its whole stylesheet as a `<style>` from
 * inside its own render, under a comment claiming `<style jsx global>`
 * deduplicates it. That is styled-jsx, which this project does not use. React's
 * SSR serialises a bare `<style>` once per instance and Astro's hoisting only
 * collects the `<style>` tags of an `.astro`, so the served HTML carried one
 * 6.712 B copy per button: **13 on `/producto`, 15 on `/`, 10 on `/precios` —
 * between a quarter and a third of the bytes of each page**, uncached, on every
 * visit. `astro check` and `biome` saw a perfectly good component.
 *
 * The fix moved the CSS to `global.css`. What this guard pins is not the fix
 * but the SHAPE of the failure: any component that emits CSS from a render
 * multiplies it by its instances, and the only place that is visible is the
 * output. So the assertion is deliberately about the whole page and not about
 * `Button` — the next one will not be `Button`.
 */

/** Every `<style>…</style>` of a page, exactly as served. */
function styleBlocks(html: string): string[] {
  return html.match(/<style[^>]*>[\s\S]*?<\/style>/g) ?? [];
}

const PAGES = ['/', '/producto', '/precios', '/en/producto', '/extension', '/blog'];

for (const page of PAGES) {
  test(`${page} ships no <style> block twice`, async () => {
    const html = await servedHtml(page);
    const blocks = styleBlocks(html);

    // Not an invariant worth asserting on its own — it is the premise of the
    // one below. A page that stopped carrying any inline style would make the
    // next assertion pass for the wrong reason.
    assert.ok(blocks.length > 0, `${page} carries no <style> at all: has the layout changed?`);

    const seen = new Map<string, number>();
    for (const block of blocks) seen.set(block, (seen.get(block) ?? 0) + 1);

    const repeated = [...seen.entries()]
      .filter(([, times]) => times > 1)
      .map(([block, times]) => ({
        times,
        bytes: Buffer.byteLength(block) * (times - 1),
        head: block.slice(0, 120).replace(/\s+/g, ' '),
      }));

    assert.deepEqual(
      repeated,
      [],
      `${page} repeats a <style> block. Those bytes travel on every visit and are ` +
        'never cached: move the CSS to global.css instead of returning it from a render. ' +
        JSON.stringify(repeated, null, 2),
    );
  });
}

after(stopServedPages);
