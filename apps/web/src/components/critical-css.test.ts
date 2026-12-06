// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { after, test } from 'node:test';

import { servedHtml, stopServedPages } from '../lib/test/built-pages.ts';

/**
 * No public page may put a LIBRARY's stylesheet in its render-blocking `<head>`
 * for a component that is below the fold.
 *
 * Run after a build, with the runner this repository already has:
 *
 *     cd apps/web && pnpm build && pnpm test
 *
 * ## What went wrong, and why nothing caught it
 *
 * `sections/home/MapaComunidad.tsx` carried `import
 * 'maplibre-gl/dist/maplibre-gl.css'` at the top. A CSS `import` joins the
 * PAGE's stylesheet set, so Astro emitted it as `<link rel="stylesheet">` in the
 * `<head>` of `/`: **83.133 B of render-blocking CSS that Lighthouse reports as
 * 100% unused**, on the most crawled address of the site, to style a map that is
 * `client:visible` and sits below the fold (wave 84c, measured 2026-09-14).
 *
 * `astro check` and `biome` saw a perfectly ordinary import. The only place it
 * shows is the served `<head>`, so that is what this reads.
 *
 * **Both guards were run against the RECORDED pre-fix output** and both fail on
 * it: the head that carried `/_astro/maplibre-gl-worker.DSnsEFKn.css` and the
 * `<img src="/images/home/iphone-16-pro-bezel.png">`. A guard nobody has seen fail
 * is decoration.
 *
 * ## Why the assertion is about ANY vendor stylesheet and not about MapLibre
 *
 * The fix is `?url` plus a `<link>` built when the map is created, and a guard
 * that only named `maplibre` would pass the day the next island does the same
 * thing with another library. What is pinned is the SHAPE: a marketing page's
 * head carries the app's own bundle and nothing else. `SocialMeta.*.css` is that
 * bundle — Astro names the page's CSS chunk after one of its importers.
 */
const PUBLIC_PAGES = ['/', '/producto', '/precios', '/normativa', '/extension', '/contacto'];

/** The one stylesheet a public page is allowed to block on: its own bundle. */
const OWN_BUNDLE = /^\/_astro\/[A-Za-z0-9_.-]+\.css$/;

/**
 * Names that mean «this came out of `node_modules`». They are the file names
 * Vite gives a CSS chunk, which it takes from the module that pulled it in.
 */
const VENDOR = /(maplibre|uplot|leaflet|swiper|photoswipe|quill|cropper)/i;

function stylesheetsOf(html: string): string[] {
  const head = html.slice(0, html.indexOf('</head>'));
  return [...head.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)].map((m) => m[1]);
}

for (const page of PUBLIC_PAGES) {
  test(`${page} blocks on its own bundle and on nothing from a vendor`, async () => {
    const sheets = stylesheetsOf(await servedHtml(page));
    assert.ok(sheets.length > 0, `${page} served no stylesheet at all, which is a different bug`);
    for (const href of sheets) {
      assert.match(href, OWN_BUNDLE, `${page} blocks on a stylesheet from outside the build`);
      assert.doesNotMatch(
        href,
        VENDOR,
        `${page} puts a library's stylesheet in its <head>: ${href}. If the component ` +
          'that needs it is `client:visible`, import the CSS with `?url` and attach the ' +
          '<link> when the component runs — see `MapaComunidad.tsx::ensureMapStyles`. A ' +
          'dynamic `import()` is NOT enough: Astro walks dynamic edges when it collects ' +
          'a page’s styles (measured 2026-09-14).',
      );
    }
  });
}

/**
 * And the two `<img>` that answered 404.
 *
 * `/images/home/iphone-16-pro-bezel.png` is not in the repository and never was,
 * so the request fell through to the SSR handler and came back as Astro's 404
 * PAGE — 4.329 B of HTML served as an image, twice per load of the home page.
 * The guard is about the general case rather than that file: a marketing page may
 * not point an `<img>` at a `/images/**` path that the build does not ship.
 */
test('no public page references an image the build does not ship', async () => {
  const { existsSync } = await import('node:fs');
  const { dirname, resolve } = await import('node:path');
  const { fileURLToPath } = await import('node:url');
  const publicDir = resolve(dirname(fileURLToPath(import.meta.url)), '../../public');

  const missing: string[] = [];
  for (const page of PUBLIC_PAGES) {
    const html = await servedHtml(page);
    for (const match of html.matchAll(/<img[^>]+src="(\/[^":?]+)"/g)) {
      const src = match[1];
      if (src.startsWith('/_astro/')) continue;
      if (!existsSync(resolve(publicDir, `.${src}`))) missing.push(`${page} → ${src}`);
    }
  }
  assert.deepEqual(
    missing,
    [],
    'an <img> points at a file that is not in `public/`. That is not one missing file: ' +
      'the request falls through to the SSR handler and comes back as the 404 PAGE, ' +
      'served as an image, on every visit.',
  );
});

after(stopServedPages);
