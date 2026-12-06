// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

/**
 * WHERE A STORE BUILD POINTS, PINNED.
 *
 * `apiBaseUrl()` falls back to `http://localhost:8000` when
 * `EXPO_PUBLIC_API_URL` is absent, empty or blank — that is deliberate and
 * `client.ts` argues it: a production default would let a build that forgot to
 * say where it points reach a real studio's data quietly. The cost of the rule
 * is that the failure is SILENT in the other direction: a store build made
 * without the variable compiles, signs, uploads and ships, and every screen on
 * every phone says «no connection» for ever, because `localhost` on an iPhone is
 * the iPhone.
 *
 * And it is silent twice over, which is why a test rather than a sentence in the
 * docs: in a production bundle the variable does not exist at run time at all.
 * `babel-preset-expo` REPLACES the expression with its value while bundling
 * (`plugins/inline-env-vars.js`, `path.replaceWith(t.valueToNode(process.env[key]))`),
 * and `valueToNode(undefined)` is the identifier `undefined` — measured with
 * `@babel/types` 7.29.8 — so the IPA carries `undefined?.trim()` and takes the
 * fallback with nothing anywhere to say so.
 *
 * So the address lives in `eas.json` and this file is what keeps it there. It
 * reads both configs as TEXT, which is the idiom this app already uses for a
 * cross-file check (`src/map/style.test.ts` reads the web's module the same way):
 * the test is the only place with the whole repository in front of it.
 *
 * `docs/mobile/app-store.md` carries the release runbook this guards.
 */
const MOBILE = join(__dirname, '../..');

function config(name: string): Record<string, unknown> {
  return JSON.parse(readFileSync(join(MOBILE, name), 'utf8'));
}

/** The production API, published by `infra/kustomize/overlays/pro` (issue #87). */
const PRODUCTION_API = 'https://api.aerset.com';

describe('the production build profile', () => {
  const eas = config('eas.json') as {
    cli?: { appVersionSource?: string };
    build?: Record<string, { channel?: string; env?: Record<string, string> }>;
  };

  it('points at the production API and not at localhost', () => {
    expect(eas.build?.production?.env?.EXPO_PUBLIC_API_URL).toBe(PRODUCTION_API);
  });

  /**
   * The channel is stamped into the binary by EAS Build, so an update published
   * with `eas update --channel production` only reaches a build that carries it.
   * Without the pair —channel here, `updates.url` there— a store build is one
   * that can never be fixed without a new review.
   */
  it('carries the channel an OTA update is published to', () => {
    expect(eas.build?.production?.channel).toBe('production');
    const app = config('app.json') as { expo?: { updates?: { url?: string } } };
    expect(app.expo?.updates?.url).toEqual(expect.stringContaining('u.expo.dev'));
  });
});

describe('the version of the app', () => {
  const expo = (config('app.json') as { expo: Record<string, unknown> }).expo;

  /**
   * It is a semver because `runtimeVersion.policy` is `appVersion`: this string
   * is ALSO the runtime version an update is matched against, and App Store
   * Connect refuses a version it cannot order.
   */
  it('is a semver, which is also the runtime version', () => {
    expect(expo.version).toEqual(expect.stringMatching(/^\d+\.\d+\.\d+$/));
    expect(expo.runtimeVersion).toEqual({ policy: 'appVersion' });
  });

  /**
   * `cli.appVersionSource` is `remote`, so EAS owns the build number and
   * `autoIncrement` moves it. A number pinned here does not fail: it WINS, and
   * every build goes up with the same one until Apple refuses the upload.
   */
  it('pins no build number, because EAS owns them', () => {
    const ios = expo.ios as Record<string, unknown>;
    const android = expo.android as Record<string, unknown>;
    expect(ios.buildNumber).toBeUndefined();
    expect(android.versionCode).toBeUndefined();
    const eas = config('eas.json') as { cli?: { appVersionSource?: string } };
    expect(eas.cli?.appVersionSource).toBe('remote');
  });
});
