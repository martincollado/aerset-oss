#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Derive every raster the public web serves — ONCE, on a laptop, not in a pod.
 *
 * ## Why this file exists, with the stack trace (wave 86a, 2026-09-14)
 *
 * `/login` in production answered a hole. The page rendered
 *
 *     /_image?href=%2F_astro%2Flogin-scene.OQWImmO4.png&w=1792&h=2400&f=webp
 *
 * and that address returned **500, `text/plain`, 21 bytes, in 0,16 s**. The pod
 * log says what it was, and it was never slowness:
 *
 *     MissingSharp: Could not find Sharp.
 *         at loadSharp (file:///app/dist/server/chunks/sharp_*.mjs:50:9)
 *
 * `astro.config.ts` kept `sharp` OUT of the server bundle (`ssr.external`)
 * because it carries native `libvips` binaries that cannot be bundled, and
 * issue #147 then stopped copying `node_modules` into the runtime stage of
 * `apps/web/Dockerfile` (the image weighed 759 MB and a pod sat over an hour in
 * `ContainerCreating`). Each half is right on its own. Together they ship an
 * image whose server asks for a module that is not in it. Nothing went red:
 * the build passes, the container boots, the healthcheck probes `/` — and the
 * one address that needs Sharp is the one nothing probes.
 *
 * ## Why the fix is NOT "put Sharp back in the image"
 *
 * Because the work should not happen there at all. `output: 'server'` means
 * every access page is rendered per request, so its `<Image>` never gets
 * processed at `astro build` — it becomes an `/_image` call that re-derives the
 * same three widths of the same file for every visitor, for ever. The web pod
 * asks for `50m` of CPU (limit `1`, memory limit `512Mi`); resizing a
 * 1792x2400 RGBA source there is the most expensive thing it would ever do, and
 * it would do it on the FIRST page a person ever sees.
 *
 * The derivatives are the same bytes every time. So they are computed here,
 * once, and committed. `astro.config.ts` then declares
 * `passthroughImageService()`, which removes the `/_image` endpoint from the
 * build entirely — there is no longer an address that could 500.
 *
 * ## How to run it
 *
 *     cd apps/web && pnpm run images          # rewrite every derivative
 *     cd apps/web && pnpm run images -- --check   # fail if any is stale
 *
 * It runs from `apps/web` so that `sharp` resolves out of that workspace, where
 * it is a devDependency: the ONLY place it is still needed is this script.
 *
 * `--check` re-encodes into memory and compares bytes, so it answers "is what
 * is committed what this manifest describes?". It is not wired into CI: CI has
 * no reason to own an image encoder, and the Python guard
 * `test_web_images_are_not_computed_at_request_time.py` covers the thing that
 * actually breaks (a `<Image>` sneaking back onto an SSR page). Run it by hand
 * after touching a source.
 *
 * ## The rules this manifest follows, each measured on this tree
 *
 * - **Never upscale.** Every width here is <= the source width. `fit: 'inside'`
 *   with `withoutEnlargement` makes that structural rather than remembered.
 * - **`removeAlpha()` on all four rasters.** Measured: `login-scene.png`,
 *   `hoy.png`, `spot.png` and `volar-aqui.png` all carry an alpha channel whose
 *   every pixel is 255 (`sharp().stats().isOpaque === true`). A quarter of each
 *   file was a constant.
 * - **Two formats only where a second one pays.** The login scene is the first
 *   thing on the first page of the funnel, so it gets AVIF as well as WebP
 *   (-42% over WebP at 960 w). The three phone screenshots are below the fold
 *   and `loading="lazy"`; a second format there buys ~53 KB nobody waits for,
 *   against three more binaries in the tree and a second `<source>` in the
 *   markup. Measured, then declined.
 * - **Quality by CONTENT, not one global number.** `q=72` matches what
 *   `lib/cdn-image.ts` already asks Sanity for, and it is right for a
 *   photograph behind an 85% veil. UI screenshots keep text edges, so they go
 *   at `q=90`: at `q=82` they are 24% smaller and the type starts to fringe.
 * - **Derivatives are COMMITTED, not generated in the Dockerfile.** Three
 *   reasons, in order: the whole point of this wave is that no build stage and
 *   no pod runs Sharp; a derivative generated at build time cannot be looked
 *   at in a diff, and an image changing is exactly the change you want to see;
 *   and it is ~1,1 MB of output against an 8,6 MB source that has been in the
 *   tree all along. The cloud-synced-folder warning cuts the same way — the fewer
 *   large binaries, the better — but the source is the large binary here, and
 *   it is not the one we get to remove.
 */

import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const WEB = join(REPO, 'apps', 'web');

/**
 * `sharp` is resolved from `apps/web`, NOT from this file's own directory.
 *
 * Node resolves a bare specifier by walking up from the IMPORTER, and this
 * script lives in `scripts/`, so a plain `import sharp from 'sharp'` looks in
 * the repo root's `node_modules` — a different pnpm workspace, which does not
 * have it (`ERR_MODULE_NOT_FOUND`, measured). `apps/web` is the one workspace
 * that declares it, as a devDependency, and it is declared there rather than in
 * a scratch workspace of its own precisely so that no new version enters the
 * tree: it is the same 0.35.4 the lockfile already pinned, so the 24h
 * `minimumReleaseAge` quarantine has nothing new to judge.
 */
const require = createRequire(pathToFileURL(join(WEB, 'package.json')));
const sharp = require('sharp');

/**
 * Every derivative the built site serves, and where it comes from.
 *
 * `out` paths under `src/assets/` are imported with `?url` from an `.astro`
 * file, so Vite hashes them into `/_astro/` — which is the ONLY surface this
 * site serves with `public, max-age=31536000, immutable`, and therefore the
 * only one Cloud CDN keeps at the edge (`USE_ORIGIN_HEADERS`, wave 85a).
 * Measured against production the same day: everything under `public/` comes
 * back `public, max-age=0`, so the 423 KB of phone screenshots were being
 * re-fetched from the pod on every single visit. Moving them out of `public/`
 * is half of what this wave buys them; re-encoding them is the other half.
 */
const PLAN = [
  {
    src: 'src/assets/login-scene.png',
    note: 'The access stage: /login, /signup and the five other Access.astro pages.',
    outputs: [
      // `sizes="66vw"` on a column that only exists at >= lg (1024 px), so the
      // narrowest real request is 676 CSS px and the widest useful one is the
      // source itself. These are the three widths the page already asked
      // `/_image` for — the candidate list does not change, only who computes
      // it and when.
      ...[960, 1440, 1792].flatMap((width) => [
        { out: `src/assets/derived/login-scene-${width}.avif`, width, format: 'avif', quality: 50 },
        { out: `src/assets/derived/login-scene-${width}.webp`, width, format: 'webp', quality: 72 },
      ]),
    ],
  },
  ...['hoy', 'volar-aqui', 'spot'].map((name) => ({
    src: `src/assets/app/${name}.png`,
    note: 'A phone screenshot in the "Aerset in your pocket" row of / and /producto.',
    outputs: [
      // ONE width: the box is `w-full max-w-[220px]`, so 572 px is already
      // 2,6x the largest CSS size it is ever drawn at. Asking for more would
      // be upscaling a screenshot, and asking for less would soften the type
      // on a 3x phone.
      { out: `src/assets/derived/app-${name}.webp`, width: 572, format: 'webp', quality: 90 },
    ],
  })),
  // The hero's two posters (issue #275), rendered FROM the 3D scene itself in
  // development (`/?hero-still=wide|narrow`, see `HeroStage.tsx`), so the first
  // paint is the scene's exact framing. They are the LCP-adjacent background
  // of the front page for every visitor the live stage does not reach — phones,
  // reduced motion, Save-Data — so they get the widths a real viewport asks for
  // and nothing above the source.
  {
    src: 'src/assets/hero-stage-wide.png',
    note: 'The hero poster at >= md: aircraft right, headline left (camera A).',
    outputs: [1280, 1920, 2560].flatMap((width) => [
      { out: `src/assets/derived/hero-stage-wide-${width}.avif`, width, format: 'avif', quality: 50 },
      { out: `src/assets/derived/hero-stage-wide-${width}.webp`, width, format: 'webp', quality: 72 },
    ]),
  },
  {
    src: 'src/assets/hero-stage-narrow.png',
    note: 'The hero poster on a phone: aircraft low, headline above (camera C).',
    outputs: [640, 1170].flatMap((width) => [
      { out: `src/assets/derived/hero-stage-narrow-${width}.avif`, width, format: 'avif', quality: 50 },
      { out: `src/assets/derived/hero-stage-narrow-${width}.webp`, width, format: 'webp', quality: 72 },
    ]),
  },
  // «Antes de despegar» on / and /en (issue #307): seven REAL studio screens,
  // captured with headless Chrome over CDP at 2,25x from a local stack on demo
  // shoots, in both themes. The sources are LOSSLESS WebP (1,4 MB for the
  // fourteen, against ~3,5 MB as PNG) because the source is what sits in the
  // tree. One frame at a time is visible on a desktop (tabs) and the section is
  // far below the fold, so two widths and no second format: 800 w for a phone at
  // 2x and a 1x desktop, 1600 w for the ~900 CSS px panel on a 2x screen. q=90,
  // because they are UI with text on them.
  // `tramite` (#313, added 2026-10-01 with «Rodando»): the drafted request to the
  // aerodrome, captured the same way at 2x over a demo shoot at the Magdalena with
  // made-up operator data; q95 source at 1920 w.
  ...['semaforo', 'tramite', 'rodaje3d', 'trafico', 'meteo', 'luz', 'gnss', 'cobertura'].flatMap((name) =>
    ['light', 'dark'].map((theme) => ({
      src: `src/assets/preflight/${name}-${theme}.webp`,
      note: `«Antes de despegar» on /: the ${name} screen, ${theme} theme.`,
      outputs: [800, 1600].map((width) => ({
        out: `src/assets/derived/preflight-${name}-${theme}-${width}.webp`,
        width,
        format: 'webp',
        quality: 90,
      })),
    })),
  ),
  // «Rodando» on / and /en (#341): seven REAL screens of the live view, captured
  // with headless Chrome over CDP at 2x (1440x900 CSS px; the phone at 3x, two
  // screens side by side on the theme's `--muted`) from the DEVELOPMENT fixture
  // of `pages/studio/rodajes/[id]/rodando.astro` — sample data, said so under the
  // section. Sources are q95 WebP at 1920 w (2,8 MB for the fourteen; lossless
  // was 6 MB), and the derivatives follow «Antes de despegar»: 800 w and 1600 w,
  // q90, one frame visible at a time.
  ...['mando', 'trafico', 'parte', 'preguntar', 'voz', 'sinred', 'telefono'].flatMap((name) =>
    ['light', 'dark'].map((theme) => ({
      src: `src/assets/rodando/${name}-${theme}.webp`,
      note: `«Rodando» on /: the ${name} screen, ${theme} theme.`,
      outputs: [800, 1600].map((width) => ({
        out: `src/assets/derived/rodando-${name}-${theme}-${width}.webp`,
        width,
        format: 'webp',
        quality: 90,
      })),
    })),
  ),
  {
    src: 'src/assets/og-source.jpg',
    note: 'The social card. Stays JPEG at 1200x630 and stays at /og.jpg.',
    outputs: [
      // The one derivative that does NOT go under `src/assets/`, and it has to
      // be that way: `/og.jpg` is an ABSOLUTE URL in every page's metadata and
      // scrapers have it cached, so a content hash in the name would break
      // every card already shared. It therefore keeps `public/`'s
      // `max-age=0` — which costs nothing, because the only clients are
      // scrapers that fetch it once.
      { out: 'public/og.jpg', width: 1200, format: 'jpeg', quality: 88 },
    ],
  },
];

/** Encode one output. Pure: same source and same entry give the same bytes. */
async function encode(sourcePath, entry) {
  // `withoutEnlargement` is what makes "never upscale" structural. A source
  // narrower than the requested width comes back at its own size rather than
  // stretched, which is the honest answer and also the cheap one.
  const pipeline = sharp(sourcePath)
    .resize({ width: entry.width, fit: 'inside', withoutEnlargement: true })
    // All four sources are fully opaque (`stats().isOpaque`), so the alpha
    // channel is a constant 255 taking up a quarter of every pixel. Dropping it
    // is lossless for these files and is checked below rather than trusted.
    .removeAlpha();

  if (entry.format === 'avif') return pipeline.avif({ quality: entry.quality, effort: 6 }).toBuffer();
  if (entry.format === 'webp') return pipeline.webp({ quality: entry.quality, effort: 6 }).toBuffer();
  if (entry.format === 'jpeg')
    return pipeline.jpeg({ quality: entry.quality, mozjpeg: true, progressive: true }).toBuffer();
  throw new Error(`unknown format: ${entry.format}`);
}

const check = process.argv.includes('--check');
const rows = [];
let stale = 0;

for (const group of PLAN) {
  const sourcePath = join(WEB, group.src);
  const source = await readFile(sourcePath);
  const stats = await sharp(source).stats();
  if (!stats.isOpaque) {
    // Not a warning: `removeAlpha()` would silently flatten real transparency
    // onto black, and a hero photo losing its alpha is the kind of change that
    // looks fine in a thumbnail and wrong on the page.
    throw new Error(`${group.src} is NOT fully opaque; removeAlpha() would destroy it`);
  }
  const meta = await sharp(source).metadata();

  for (const entry of group.outputs) {
    if (entry.width > meta.width) {
      throw new Error(`${entry.out} asks for ${entry.width} px from a ${meta.width} px source`);
    }
    const target = join(WEB, entry.out);
    const bytes = await encode(sourcePath, entry);

    if (check) {
      const onDisk = await readFile(target).catch(() => null);
      const same = onDisk !== null && onDisk.equals(bytes);
      if (!same) stale += 1;
      rows.push({ out: entry.out, bytes: bytes.length, state: same ? 'ok' : 'STALE' });
      continue;
    }

    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, bytes);
    rows.push({ out: entry.out, bytes: bytes.length, state: 'written' });
  }

  rows.push({
    out: `  ↑ from ${relative(WEB, sourcePath)} (${meta.width}x${meta.height})`,
    bytes: source.length,
    state: createHash('sha256').update(source).digest('hex').slice(0, 12),
  });
}

for (const row of rows) {
  console.log(`${String(row.bytes).padStart(10)}  ${row.state.padEnd(8)}  ${row.out}`);
}

if (check && stale > 0) {
  console.error(`\n${stale} derivative(s) do not match the manifest. Run: pnpm run images`);
  process.exit(1);
}
