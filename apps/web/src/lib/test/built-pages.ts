// SPDX-License-Identifier: AGPL-3.0-or-later
import { type ChildProcess, spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * The HTML this app actually SERVES, for tests that cannot be answered by the
 * source.
 *
 * ## Why a test needs the build at all
 *
 * Wave 77 found a framed action that was written framed and served bare, and
 * wave 78 found a `<style>` written once and served thirteen times. Neither is
 * visible in the source: the first is what Astro's SSR does with a React island
 * that is never hydrated, the second what React's SSR does with a `<style>` in
 * the render. `astro check`, `biome` and the source-level inventory
 * (`scripts/action_inventory.py`) all stayed green through both. The only place
 * they show is the served output, so these guards read it.
 *
 * ## What it does
 *
 * Boots `dist/server/entry.mjs` on a free port ONCE per test process, with no
 * environment: every variable of `astro.config.ts` is optional, so the public
 * pages render with no database and no API. Measured — the three public pages
 * come out byte for byte the same as against the full compose stack.
 *
 * ## When `dist/` is missing
 *
 * It throws, and that is deliberate: a guard that skips in silence is the guard
 * that let wave 77 through. `pnpm build` is what it asks for, and the verify
 * sequence of this app already runs the build before the tests.
 */
const HERE = dirname(fileURLToPath(import.meta.url));
const ENTRY = resolve(HERE, '../../../dist/server/entry.mjs');

let server: Promise<{ origin: string; child: ChildProcess }> | null = null;

async function freePort(): Promise<number> {
  return await new Promise((ok, fail) => {
    const probe = createServer();
    probe.on('error', fail);
    probe.listen(0, '127.0.0.1', () => {
      const address = probe.address();
      if (typeof address === 'string' || address === null) {
        probe.close(() => fail(new Error('the probe socket reported no port')));
        return;
      }
      probe.close(() => ok(address.port));
    });
  });
}

async function boot() {
  if (!existsSync(ENTRY)) {
    throw new Error(
      `there is no build to read at ${ENTRY}. These guards read the SERVED HTML, ` +
        'which is the only place the failures they chase are visible: run `pnpm build` first.',
    );
  }
  const port = await freePort();
  const child = spawn(process.execPath, [ENTRY], {
    // No inherited environment: what is checked is the build, and a laptop's
    // variables would make the assertions depend on whoever runs them.
    env: {
      PATH: process.env.PATH ?? '',
      HOST: '127.0.0.1',
      PORT: String(port),
      // The API is UNREACHABLE on purpose, and it is not enough to omit it:
      // `lib/config.ts` falls back to `http://localhost:8000`, which is exactly
      // where a developer's stack runs. Measured on 2026-09-17: with the local
      // API up, `/` served SEVEN framed pills — the community section renders
      // when the API answers with five spots or more — and the pin of six in
      // `action-frames.test.ts` broke on a change that touched nothing in
      // `apps/web`. Port 9 (discard) refuses the connection at once, so every
      // API-fed section is absent whoever runs this, which is what CI sees.
      API_URL: 'http://127.0.0.1:9',
    },
    stdio: ['ignore', 'ignore', 'pipe'],
  });
  let stderr = '';
  child.stderr?.on('data', (chunk) => {
    stderr += String(chunk);
  });
  const origin = `http://127.0.0.1:${port}`;

  const deadline = Date.now() + 30_000;
  for (;;) {
    if (child.exitCode !== null) {
      throw new Error(`the built server died on boot (${child.exitCode}):\n${stderr}`);
    }
    try {
      await fetch(`${origin}/`, { signal: AbortSignal.timeout(2_000) });
      break;
    } catch (error) {
      if (Date.now() > deadline) {
        throw new Error(`the built server never answered on ${origin}: ${error}\n${stderr}`);
      }
      await new Promise((ok) => setTimeout(ok, 200));
    }
  }
  process.on('exit', () => child.kill());
  return { origin, child };
}

/** The served HTML of `path`, from the production build. */
export async function servedHtml(path: string): Promise<string> {
  server ??= boot();
  const { origin } = await server;
  const answer = await fetch(origin + path);
  if (!answer.ok) throw new Error(`${path} answered ${answer.status}`);
  return await answer.text();
}

/** Stop the server this module booted. Call it from the last `after()` hook. */
export async function stopServedPages(): Promise<void> {
  if (!server) return;
  const { child } = await server;
  server = null;
  child.kill();
}
