#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
// The layout sweep of ADR-058: «los anchos los decide el contenedor, no el elemento».
//
//   scripts/layout_audit/stack.sh up         # the local stack, with data
//   pnpm layout:audit                        # every page × 375 / 768 / 1194×834 / 1440
//   pnpm layout:audit -- --only rodajes      # the pages whose path contains «rodajes»
//   pnpm layout:audit -- --only spots,normativa # several, comma-separated
//   pnpm layout:audit -- --surface panel     # one surface: web | studio | panel
//   pnpm layout:audit -- --ci                # the representative subset
//   pnpm layout:audit -- --out <dir> --shots # report + a capture of every page
//
// What it measures, per page and width (the rules live in `detect.js`):
//   page-scroll      the page scrolls sideways
//   truncated        text cut with «…» or clipped (unless data-allow-truncate)
//   overflow         content leaving its box
//   orphan-width     a boxed block narrower than the siblings that fill the column
//   orphan-floating  a boxed block with a max-w floating in a wide column
//   orphan-grid      a lone card in a grid row, or a last row left hanging
//   form-narrow      on a phone, an input or the submit button not filling the form
//   field-squeezed   on a phone, a text field crushed by the action on its own row
//   fixed-overflow   a fixed-size screen (Rodando at 1194×834) that needs scrolling
//   http-error       the page itself answered ≥ 400
//
// No dependency: Chrome over the DevTools protocol with Node's own WebSocket, the
// way every capture in this repository has been taken (CLAUDE.md, «Chrome sin
// cabeza por CDP»). Chrome is found in CHROME_PATH, the macOS app, the Linux
// binaries or the Playwright cache, in that order.
//
// Exit code 1 when anything is found (0 with --no-fail), so CI can gate on it.

import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ROUTES, resolvers, VIEWPORTS } from './routes.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const DETECT = readFileSync(join(HERE, 'detect.js'), 'utf8').replace(/^\s*\/\/.*$/gm, '').trim();

// ---------------------------------------------------------------- arguments

function parseArgs(argv) {
  const args = {
    web: process.env.LAYOUT_WEB_URL ?? 'http://localhost:13000',
    panel: process.env.LAYOUT_PANEL_URL ?? 'http://localhost:14322',
    api: process.env.LAYOUT_API_URL ?? 'http://127.0.0.1:18000',
    out: join(ROOT, '.layout-audit', 'report'),
    only: null,
    surface: null,
    viewports: null,
    ci: false,
    shots: false,
    fail: true,
    concurrency: 3,
    dark: false,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === '--') continue;
    else if (a === '--web') args.web = next();
    else if (a === '--panel') args.panel = next();
    else if (a === '--api') args.api = next();
    else if (a === '--out') args.out = resolve(next());
    else if (a === '--only') args.only = next();
    else if (a === '--surface') args.surface = next();
    else if (a === '--viewports') args.viewports = next().split(',');
    else if (a === '--concurrency') args.concurrency = Number(next());
    else if (a === '--ci') args.ci = true;
    else if (a === '--shots') args.shots = true;
    else if (a === '--dark') args.dark = true;
    else if (a === '--no-fail') args.fail = false;
    else throw new Error(`argumento desconocido: ${a}`);
  }
  return args;
}

// ------------------------------------------------------------------ chrome

function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ].filter(Boolean);
  const cache = [
    process.env.PLAYWRIGHT_BROWSERS_PATH,
    '/ms-playwright',
    join(homedir(), 'Library/Caches/ms-playwright'),
    join(homedir(), '.cache/ms-playwright'),
  ].filter(Boolean);
  for (const dir of cache) {
    if (!existsSync(dir)) continue;
    for (const entry of readdirSync(dir).filter((d) => d.startsWith('chromium')).sort().reverse()) {
      candidates.push(
        join(dir, entry, 'chrome-mac/Chromium.app/Contents/MacOS/Chromium'),
        join(dir, entry, 'chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium'),
        join(dir, entry, 'chrome-linux/chrome'),
      );
    }
  }
  const found = candidates.find((c) => existsSync(c));
  if (!found) throw new Error('no encuentro Chrome: pon CHROME_PATH');
  return found;
}

async function launch() {
  const profile = mkdtempSync(join(tmpdir(), 'layout-audit-'));
  const child = spawn(
    findChrome(),
    [
      '--headless=new',
      '--remote-debugging-port=0',
      `--user-data-dir=${profile}`,
      '--no-first-run',
      '--no-default-browser-check',
      '--hide-scrollbars',
      '--mute-audio',
      '--disable-background-timer-throttling',
      '--disable-renderer-backgrounding',
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  const portFile = join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 200 && !existsSync(portFile); i++) await sleep(100);
  if (!existsSync(portFile)) throw new Error('Chrome no ha abierto el puerto de depuración');
  const [port, path] = readFileSync(portFile, 'utf8').trim().split('\n');
  const cdp = await CDP.connect(`ws://127.0.0.1:${port}${path}`);
  return {
    cdp,
    close: () => {
      child.kill('SIGKILL');
      rmSync(profile, { recursive: true, force: true });
    },
  };
}

class CDP {
  static connect(url) {
    return new Promise((ok, fail) => {
      const ws = new WebSocket(url);
      ws.onopen = () => ok(new CDP(ws));
      ws.onerror = (e) => fail(e);
    });
  }
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.listeners = [];
    ws.onmessage = (msg) => {
      const data = JSON.parse(msg.data);
      if (data.id && this.pending.has(data.id)) {
        const { ok, fail } = this.pending.get(data.id);
        this.pending.delete(data.id);
        data.error ? fail(new Error(data.error.message)) : ok(data.result);
      } else if (data.method) {
        for (const l of this.listeners) l(data);
      }
    };
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params, sessionId }));
    return new Promise((ok, fail) => this.pending.set(id, { ok, fail }));
  }
  waitFor(method, sessionId, timeoutMs) {
    return new Promise((ok) => {
      const timer = setTimeout(() => done(false), timeoutMs);
      const listener = (m) => m.method === method && m.sessionId === sessionId && done(true);
      const done = (value) => {
        clearTimeout(timer);
        this.listeners = this.listeners.filter((l) => l !== listener);
        ok(value);
      };
      this.listeners.push(listener);
    });
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ------------------------------------------------------------------ routes

async function resolveRoutes(args) {
  const api = async (path) => {
    const res = await fetch(`${args.api}${path}`, { headers: { Authorization: 'Bearer dev-bypass-token' } });
    if (!res.ok) return null;
    return res.json();
  };
  const values = {};
  const skipped = [];
  for (const [name, find] of Object.entries(resolvers)) {
    try {
      values[name] = await find(api);
    } catch {
      values[name] = undefined;
    }
  }
  const routes = [];
  for (const route of ROUTES) {
    if (args.ci && !route.representative) continue;
    if (args.surface && route.surface !== args.surface) continue;
    if (args.only && !args.only.split(',').some((o) => route.path.includes(o))) continue;
    let missing = null;
    const path = route.path.replace(/\{(\w+)\}/g, (_, name) => {
      if (!values[name]) missing = name;
      return encodeURIComponent(values[name] ?? '');
    });
    if (missing) {
      skipped.push(`${route.surface} ${route.path}: no hay ningún «${missing}» en la base local`);
      continue;
    }
    routes.push({ ...route, resolved: path });
  }
  return { routes, skipped };
}

// ---------------------------------------------------------------- one page

function slug(text) {
  return text.replace(/^\//, '').replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '') || 'inicio';
}

async function waitSettled(cdp, sessionId) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    const { result } = await cdp.send(
      'Runtime.evaluate',
      {
        expression:
          "document.readyState === 'complete' && !document.querySelector('[data-pending], [aria-busy=\"true\"]:not([data-map-loading])')",
        returnByValue: true,
      },
      sessionId,
    );
    if (result.value) break;
    await sleep(300);
  }
  await cdp.send('Runtime.evaluate', { expression: 'document.fonts.ready.then(() => true)', awaitPromise: true }, sessionId);
  // Walk the page once so scroll-triggered reveals have run, as they would have
  // for a person reading it; then back to the top. The dev toolbar is Astro's,
  // not ours, and it would sit in every capture.
  await cdp.send(
    'Runtime.evaluate',
    {
      expression: `(async () => {
        const style = document.createElement('style');
        style.textContent = 'astro-dev-toolbar{display:none!important}';
        document.head.append(style);
        const step = Math.max(200, Math.floor(innerHeight * 0.8));
        for (let y = 0; y < document.documentElement.scrollHeight; y += step) {
          scrollTo({ top: y, behavior: "instant" });
          await new Promise((r) => setTimeout(r, 60));
        }
        scrollTo({ top: 0, behavior: "instant" });
        return true;
      })()`,
      awaitPromise: true,
    },
    sessionId,
  );
  await sleep(700);
}

async function auditPage(cdp, sessionId, args, route, vp) {
  const base = route.surface === 'panel' ? args.panel : args.web;
  const url = `${base}${route.resolved}`;
  await cdp.send(
    'Emulation.setDeviceMetricsOverride',
    { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: Boolean(vp.mobile) },
    sessionId,
  );
  await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: Boolean(vp.mobile || vp.tablet) }, sessionId);
  const loaded = cdp.waitFor('Page.loadEventFired', sessionId, 60000);
  await cdp.send('Page.navigate', { url }, sessionId);
  await loaded;
  await waitSettled(cdp, sessionId);
  if (route.open) {
    // An island closed on load is measured OPEN, or it is never measured at all.
    const { result: clicked } = await cdp.send(
      'Runtime.evaluate',
      { expression: `(() => { const el = document.querySelector(${JSON.stringify(route.open)}); el?.click(); return Boolean(el); })()`, returnByValue: true },
      sessionId,
    );
    if (!clicked.value) throw new Error(`no hay ningún «${route.open}» que abrir en ${url}`);
    await sleep(800);
    await waitSettled(cdp, sessionId);
  }

  const { result: statusResult } = await cdp.send(
    'Runtime.evaluate',
    { expression: "performance.getEntriesByType('navigation')[0]?.responseStatus ?? 0", returnByValue: true },
    sessionId,
  );
  const status = statusResult.value;
  const fixed = Boolean(route.fixed && vp.tablet);
  const { result, exceptionDetails } = await cdp.send(
    'Runtime.evaluate',
    { expression: `(${DETECT})(${JSON.stringify({ fixed })})`, returnByValue: true },
    sessionId,
  );
  if (exceptionDetails) throw new Error(`el detector falló en ${url}: ${exceptionDetails.exception?.description}`);
  const findings = result.value.findings;
  if (status >= 400) findings.unshift({ kind: 'http-error', selector: 'document', detail: `la página contesta ${status}`, rect: null, crop: null });

  const name = `${route.surface}__${slug(route.path)}${route.variant ? `__${route.variant}` : ''}__${vp.name}`;
  const pageDir = join(args.out, 'crops');
  mkdirSync(pageDir, { recursive: true });
  let index = 0;
  for (const f of findings) {
    if (!f.crop) continue;
    // The crop is the culprit with its context: the context's width, and the
    // culprit's height plus some air, never taller than the viewport (only what
    // is in the viewport is painted). Measured AFTER scrolling the culprit into
    // view, because sticky and scroll-driven blocks move when the page scrolls.
    const { result: measured } = await cdp.send(
      'Runtime.evaluate',
      {
        expression: `(async () => {
          const el = document.querySelector('[data-layout-finding="${f.id}"]');
          const ctx = document.querySelector('[data-layout-context-${f.id}]') || el;
          if (!el) return null;
          el.scrollIntoView({ block: 'center', behavior: 'instant' });
          await new Promise((r) => setTimeout(r, 300));
          const a = el.getBoundingClientRect();
          const b = ctx.getBoundingClientRect();
          return { a: [a.left, a.top, a.right, a.bottom], b: [b.left, b.top, b.right, b.bottom], sy: scrollY, sx: scrollX };
        })()`,
        awaitPromise: true,
        returnByValue: true,
      },
      sessionId,
    );
    const m = measured.value;
    if (!m) continue;
    const pad = 16;
    const left = Math.max(0, Math.min(m.a[0], m.b[0]) - pad);
    const right = Math.min(vp.width, Math.max(m.a[2], m.b[2]) + pad);
    const top = Math.max(0, Math.max(m.b[1], m.a[1] - 160) - pad);
    const bottom = Math.min(vp.height, Math.min(m.b[3], m.a[3] + 160) + pad);
    const clip = {
      x: left + m.sx,
      y: top + m.sy,
      width: Math.max(40, right - left),
      height: Math.max(40, bottom - top),
      scale: 1,
    };
    try {
      const { data } = await cdp.send('Page.captureScreenshot', { format: 'png', clip }, sessionId);
      const file = join(pageDir, `${name}__${String(++index).padStart(2, '0')}-${f.kind}.png`);
      writeFileSync(file, Buffer.from(data, 'base64'));
      f.capture = file;
    } catch {
      f.capture = null;
    }
  }
  let shot = null;
  if (args.shots) {
    const { result: size } = await cdp.send(
      'Runtime.evaluate',
      { expression: 'document.documentElement.scrollHeight', returnByValue: true },
      sessionId,
    );
    mkdirSync(join(args.out, 'pages'), { recursive: true });
    const height = Math.min(size.value, fixed ? vp.height : 4000);
    // A tall viewport for the full-page capture (what Puppeteer's fullPage does):
    // painting beyond the viewport is not reliable.
    await cdp.send('Runtime.evaluate', { expression: "scrollTo({ top: 0, behavior: 'instant' })" }, sessionId);
    await cdp.send(
      'Emulation.setDeviceMetricsOverride',
      { width: vp.width, height, deviceScaleFactor: 1, mobile: Boolean(vp.mobile) },
      sessionId,
    );
    await sleep(500);
    const { data } = await cdp.send(
      'Page.captureScreenshot',
      { format: 'png', clip: { x: 0, y: 0, width: vp.width, height, scale: 1 } },
      sessionId,
    );
    shot = join(args.out, 'pages', `${name}.png`);
    writeFileSync(shot, Buffer.from(data, 'base64'));
  }
  return { surface: route.surface, path: route.path, variant: route.variant, url, viewport: vp.name, status, shot, findings };
}

// ------------------------------------------------------------------ report

function writeReport(args, results, skipped, startedAt) {
  const findings = results.flatMap((r) => r.findings.map((f) => ({ ...f, surface: r.surface, path: r.path, viewport: r.viewport })));
  const bySurface = {};
  for (const f of findings) {
    bySurface[f.surface] ??= {};
    bySurface[f.surface][f.kind] = (bySurface[f.surface][f.kind] ?? 0) + 1;
  }
  writeFileSync(
    join(args.out, 'report.json'),
    JSON.stringify({ generatedAt: new Date().toISOString(), seconds: Math.round((Date.now() - startedAt) / 1000), skipped, results }, null, 2),
  );
  const lines = [
    '# Barrido de anchos (ADR-058)',
    '',
    `${results.length} combinaciones página × ancho, ${findings.length} hallazgos, ${Math.round((Date.now() - startedAt) / 1000)} s.`,
    '',
    '| superficie | tipo | hallazgos |',
    '|---|---|---|',
    ...Object.entries(bySurface).flatMap(([s, kinds]) => Object.entries(kinds).map(([k, n]) => `| ${s} | ${k} | ${n} |`)),
    '',
  ];
  if (skipped.length) lines.push('## Sin probar', '', ...skipped.map((s) => `- ${s}`), '');
  const byPage = new Map();
  for (const r of results) {
    if (!r.findings.length) continue;
    const key = `${r.surface} ${r.path}${r.variant ? ` [${r.variant}]` : ''}`;
    if (!byPage.has(key)) byPage.set(key, []);
    byPage.get(key).push(r);
  }
  for (const [page, runs] of byPage) {
    lines.push(`## ${page}`, '');
    for (const r of runs) {
      lines.push(`### ${r.viewport}`, '');
      for (const f of r.findings) {
        lines.push(
          `- **${f.kind}** — ${f.detail}`,
          `  - \`${f.selector}\`${f.source ? ` · ${f.source}` : ''}`,
          ...(f.text ? [`  - «${f.text}»`] : []),
          ...(f.capture ? [`  - ${f.capture}`] : []),
        );
      }
      lines.push('');
    }
  }
  writeFileSync(join(args.out, 'report.md'), `${lines.join('\n')}\n`);
  return { findings, bySurface };
}

// -------------------------------------------------------------------- main

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const startedAt = Date.now();
  rmSync(join(args.out, 'crops'), { recursive: true, force: true });
  rmSync(join(args.out, 'pages'), { recursive: true, force: true });
  mkdirSync(args.out, { recursive: true });
  const { routes, skipped } = await resolveRoutes(args);
  const viewports = VIEWPORTS.filter((v) => !args.viewports || args.viewports.includes(v.name));
  const jobs = routes.flatMap((route) => viewports.map((vp) => ({ route, vp })));
  console.log(`barrido: ${routes.length} páginas × ${viewports.length} anchos = ${jobs.length}`);

  const browser = await launch();
  const { cdp } = browser;
  const cookieFile = join(ROOT, '.layout-audit', 'panel-cookie');
  if (existsSync(cookieFile)) {
    const [name, ...rest] = readFileSync(cookieFile, 'utf8').trim().split('=');
    const host = new URL(args.panel).hostname;
    await cdp.send('Storage.setCookies', { cookies: [{ name, value: rest.join('='), domain: host, path: '/' }] });
  } else {
    skipped.push('panel: sin `.layout-audit/panel-cookie` las pantallas del panel contestan con el login');
  }

  const results = [];
  const queue = [...jobs];
  async function worker() {
    const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
    await cdp.send('Page.enable', {}, sessionId);
    await cdp.send('Runtime.enable', {}, sessionId);
    // The studio and the site answer in Spanish; with the headless default
    // (en-US) the web offers the English page in a floating band over every capture.
    await cdp.send('Network.setUserAgentOverride', { userAgent: (await cdp.send('Browser.getVersion')).userAgent, acceptLanguage: 'es-ES,es' }, sessionId);
    if (args.dark) {
      // The studio and the site take their theme from `localStorage.theme` (an inline
      // script in `Base.astro`/`Marketing.astro`), not from the media query: without
      // this, `--dark` captured the LIGHT theme and said nothing (measured, #372).
      await cdp.send(
        'Page.addScriptToEvaluateOnNewDocument',
        { source: "try { localStorage.setItem('theme', 'dark'); } catch (e) {}" },
        sessionId,
      );
    }
    await cdp.send(
      'Emulation.setEmulatedMedia',
      {
        features: [
          { name: 'prefers-reduced-motion', value: 'reduce' },
          { name: 'prefers-color-scheme', value: args.dark ? 'dark' : 'light' },
        ],
      },
      sessionId,
    );
    while (queue.length) {
      const { route, vp } = queue.shift();
      try {
        // One retry: a page that navigates itself while loading (a client-side
        // redirect, the router) takes the evaluation down with it once.
        const r = await auditPage(cdp, sessionId, args, route, vp).catch(() => auditPage(cdp, sessionId, args, route, vp));
        results.push(r);
        const n = r.findings.length;
        console.log(`${n ? '✗' : '✓'} ${route.surface.padEnd(6)} ${vp.name.padEnd(8)} ${route.resolved}${route.variant ? ` [${route.variant}]` : ''}${n ? `  (${n})` : ''}`);
      } catch (err) {
        results.push({ surface: route.surface, path: route.path, url: route.resolved, viewport: vp.name, status: 0, findings: [{ kind: 'audit-error', selector: 'document', detail: String(err.message ?? err), rect: null, crop: null }] });
        console.log(`! ${route.surface} ${vp.name} ${route.resolved}: ${err.message ?? err}`);
      }
    }
  }
  await Promise.all(Array.from({ length: Math.max(1, args.concurrency) }, worker));
  browser.close();

  results.sort((a, b) => `${a.surface}${a.path}${a.viewport}`.localeCompare(`${b.surface}${b.path}${b.viewport}`));
  const { findings, bySurface } = writeReport(args, results, skipped, startedAt);
  console.log(`\n${findings.length} hallazgos en ${results.length} combinaciones · ${join(args.out, 'report.md')}`);
  for (const [s, kinds] of Object.entries(bySurface)) console.log(`  ${s}: ${Object.entries(kinds).map(([k, n]) => `${k} ${n}`).join(', ')}`);
  for (const s of skipped) console.log(`  sin probar: ${s}`);
  process.exit(findings.length && args.fail ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(2);
});
