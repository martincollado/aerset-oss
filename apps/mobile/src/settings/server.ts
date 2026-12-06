// SPDX-License-Identifier: AGPL-3.0-or-later
import type { SettingsMessages } from '@/i18n/messages';

/**
 * WHICH SERVER this build talks to, and WHICH BUILD this is — decided without
 * touching a native module.
 *
 * Wave 87, from the owner: two distributions of this app exist and **both land
 * in TestFlight**. `eas.json` points the `testflight` profile at
 * `https://api.lowlevel.now` (staging) and the `production` profile at
 * `https://api.lowlevel.studio`; builds 10 and 14 were `production`, 7-9 and
 * 13/15-17 were `testflight`. Since wave 76a the keychain keeps one credential
 * per API host, so switching between them asks to link once — by design, and
 * documented three times over (`docs/MOBILE.md`, «Una credencial POR SERVIDOR»
 * and its 82d amendment). What nobody could do was answer the question that
 * comes first: **which of the two is installed on this phone right now.**
 *
 * Ajustes already printed the whole address and the credential's host key; what
 * it did not do was NAME the server, and an address is not a name — «producción»
 * and «pruebas» are what the owner says out loud, and `api.lowlevel.now` is what
 * a person has to remember maps onto one of them. This module is that mapping,
 * in one place, so the settings screen and the LINK screen cannot disagree about
 * it.
 *
 * ## Why it is a pure module with structural types
 *
 * The shape `push-state.ts` already established for exactly this reason: the
 * suite runs under Node (`jest.config.js`), so the half worth pinning — which
 * host means which server, and which of the four build numbers is the one frozen
 * in the binary — lives where a test can reach it, and the screens fill the
 * facts in field by field from the real `Constants`.
 */

/**
 * The three servers this product has, plus the honest fourth.
 *
 * `unknown` is a STATE and never an error: a build pointed at somebody's laptop
 * over a LAN, or at an address this module has not been taught, is a build whose
 * server we can print but cannot name. Guessing «producción» there is the one
 * answer that could get somebody to trust a screen they should not.
 */
export type ServerFlavour = 'production' | 'staging' | 'local' | 'unknown';

/**
 * The AUTHORITY of an address — host and port — or empty if it cannot be read.
 *
 * The port is kept, because this is also what gets PRINTED: `localhost:8000`
 * and `localhost:8001` are two studios on one laptop, which is the same reason
 * `hostKey()` keeps it in the keychain key (`src/auth/storage.ts`).
 */
function hostOf(baseUrl: string): string {
  const m = baseUrl.trim().match(/^[a-zA-Z][\w+.-]*:\/\/(?:[^@/]*@)?([^/?#]*)/);
  return m?.[1] ? m[1].toLowerCase() : '';
}

/** The same thing with the port off, which is what NAMES a server. */
function hostForMatching(authority: string): string {
  // IPv6 comes in brackets and keeps them; anything else loses a trailing port.
  const bracketed = authority.match(/^(\[[^\]]*\])/);
  if (bracketed?.[1]) return bracketed[1];
  return authority.replace(/:\d+$/, '');
}

/** A private IPv4, i.e. a LAN address, i.e. somebody's laptop. */
function isPrivateIPv4(host: string): boolean {
  const parts = host.split('.');
  if (parts.length !== 4 || parts.some((p) => !/^\d{1,3}$/.test(p))) return false;
  const [a, b] = parts.map(Number) as [number, number, number, number];
  if (a === 10) return true;
  if (a === 127) return true;
  if (a === 192 && b === 168) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  return false;
}

/**
 * Which server an API address belongs to, matched on the HOST and never on the
 * whole string.
 *
 * The two production hosts are matched exactly and by suffix, so
 * `api.lowlevel.studio` and a future `mcp.lowlevel.studio` both answer
 * «production» while `lowlevel.studio.evil.example` does not — a suffix test
 * without the leading dot is how a look-alike domain gets called production.
 */
export function serverFlavour(baseUrl: string): ServerFlavour {
  const host = hostForMatching(hostOf(baseUrl));
  if (!host) return 'unknown';
  // Aerset since #317; the old names keep answering until the redirects expire.
  if (host === 'aerset.com' || host.endsWith('.aerset.com')) return 'production';
  if (host === 'aerset.app' || host.endsWith('.aerset.app')) return 'staging';
  if (host === 'lowlevel.studio' || host.endsWith('.lowlevel.studio')) return 'production';
  if (host === 'lowlevel.now' || host.endsWith('.lowlevel.now')) return 'staging';
  if (host === 'localhost' || host === '[::1]') return 'local';
  if (isPrivateIPv4(host)) return 'local';
  return 'unknown';
}

/** The word for a server, in the reader's language. */
export function serverName(flavour: ServerFlavour, copy: SettingsMessages): string {
  if (flavour === 'production') return copy.serverProduction;
  if (flavour === 'staging') return copy.serverStaging;
  if (flavour === 'local') return copy.serverLocal;
  return copy.serverUnknown;
}

/**
 * «Producción · api.lowlevel.studio» — the name AND the address, because the
 * name is what a person reasons with and the address is what they check.
 */
export function serverLine(baseUrl: string, copy: SettingsMessages): string {
  const host = hostOf(baseUrl);
  const name = serverName(serverFlavour(baseUrl), copy);
  return host ? `${name} · ${host}` : name;
}

/**
 * The fields of `expo-constants` this app reads to name a build, and nothing
 * else — the list IS this feature's whole dependency on that module.
 *
 * The distinction that matters is `platform` against `expoConfig`:
 *
 * - **`platform.ios.buildNumber` / `platform.android.versionCode` are the
 *   NATIVE ones**, and `expo-constants` says of the first, in as many words,
 *   that it «will never change for a given native binary» while
 *   `expoConfig.ios.buildNumber` «may differ, because the manifest can be
 *   updated». An OTA update can move the manifest under an installed app; it
 *   cannot move the binary. The question here is which BINARY is installed.
 * - **They are `null` inside Expo Go** — read from that module's own types, not
 *   assumed — so there is no danger of reporting Expo Go's own build number as
 *   ours. That danger is real for `expo-application`'s `nativeBuildVersion`,
 *   which is why `settings.tsx` refused to read it, and the refusal was too
 *   wide: it took the manifest's number instead, and `app.json` deliberately
 *   sets none (`cli.appVersionSource: "remote"` + `autoIncrement` keep it on
 *   EAS), so the row has been printing an em dash on every TestFlight build
 *   since the day it shipped.
 *
 * The manifest's value is kept as the fallback and not as the source: on a
 * development client it is the only one there is.
 */
export type BuildFacts = {
  /** `Constants.expoConfig?.version` — `app.json`'s, so `0.2.1` everywhere. */
  version?: string | null;
  /** `Constants.platform?.ios?.buildNumber` — frozen in the binary. */
  nativeIosBuild?: string | null;
  /** `Constants.platform?.android?.versionCode` — frozen in the binary. */
  nativeAndroidBuild?: number | null;
  /** `Constants.expoConfig?.ios?.buildNumber` — the manifest's. */
  manifestIosBuild?: string | null;
  /** `Constants.expoConfig?.android?.versionCode` — the manifest's. */
  manifestAndroidBuild?: number | null;
};

function text(value: string | number | null | undefined): string | null {
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : null;
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/** The build number of the binary that is installed, or `null` if we cannot say. */
export function buildNumberOf(facts: BuildFacts): string | null {
  return (
    text(facts.nativeIosBuild) ??
    text(facts.nativeAndroidBuild) ??
    text(facts.manifestIosBuild) ??
    text(facts.manifestAndroidBuild)
  );
}

/** `app.json`'s version, or `null`. */
export function versionOf(facts: BuildFacts): string | null {
  return text(facts.version);
}

/**
 * «Compilación 14 · v0.2.1», and just «v0.2.1» when the build number is not
 * knowable — which is the ordinary state in Expo Go and on a simulator.
 *
 * A dash where the number should be would read as «this build has no number»,
 * which is false: every binary has one, and this runtime is simply not one of
 * ours. `null` for a build with neither, so the caller can leave the line out
 * rather than print an empty one.
 */
export function buildLine(facts: BuildFacts, copy: SettingsMessages): string | null {
  const build = buildNumberOf(facts);
  const version = versionOf(facts);
  if (build && version) return `${copy.build} ${build} · v${version}`;
  if (build) return `${copy.build} ${build}`;
  if (version) return `v${version}`;
  return null;
}
