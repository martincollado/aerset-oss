// SPDX-License-Identifier: AGPL-3.0-or-later
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import {
  type BuildFacts,
  buildLine,
  buildNumberOf,
  type ServerFlavour,
  serverFlavour,
  serverLine,
  serverName,
  versionOf,
} from './server';

/**
 * Which server a build talks to, and which build it is.
 *
 * What this pins is not «the function returns a string»: it is the MAPPING,
 * which is the piece a person reasons with in front of a phone. The two
 * addresses below are the ones `eas.json` really carries —
 * `https://api.lowlevel.now` for the `preview`/`testflight` profiles and
 * `https://api.lowlevel.studio` for `production` — so this file is what stops
 * the two ever swapping meaning without somebody noticing.
 */

const copy = es.settings;

describe('which server an address is', () => {
  it.each<[string, ServerFlavour]>([
    // The two that ship, verbatim from `eas.json`.
    ['https://api.lowlevel.studio', 'production'],
    ['https://api.lowlevel.now', 'staging'],
    // The trailing slash `apiBaseUrl()` strips, in case somebody stops stripping it.
    ['https://api.lowlevel.studio/', 'production'],
    // Any host under the zone: `mcp.lowlevel.studio` is production too.
    ['https://mcp.lowlevel.studio', 'production'],
    ['https://lowlevel.studio', 'production'],
    ['https://lowlevel.now', 'staging'],
    // Aerset (#317): the new zones, and a look-alike that is not one.
    ['https://api.aerset.com', 'production'],
    ['https://app.aerset.com', 'production'],
    ['https://api.aerset.app', 'staging'],
    ['https://aerset.app', 'staging'],
    ['https://aerset.com.evil.example', 'unknown'],
    // A laptop: the compose default, the simulator's forwarder, a LAN address.
    ['http://localhost:8000', 'local'],
    ['http://127.0.0.1:8010', 'local'],
    ['http://10.0.0.40:8010', 'local'],
    ['http://192.168.1.40:8000', 'local'],
    ['http://172.20.0.3:8000', 'local'],
    // Not private: 172.32 is outside 172.16-31, and this is the boundary that
    // gets written wrong.
    ['http://172.32.0.3:8000', 'unknown'],
    ['http://11.0.0.1:8000', 'unknown'],
  ])('%s is %s', (url, flavour) => {
    expect(serverFlavour(url)).toBe(flavour);
  });

  it('refuses a LOOK-ALIKE domain instead of calling it production', () => {
    // The reason the suffix test carries its leading dot. Without it every one
    // of these would be named «Producción» on the screen that exists to say
    // which server somebody's data is going to.
    expect(serverFlavour('https://api.lowlevel.studio.evil.example')).toBe('unknown');
    expect(serverFlavour('https://notlowlevel.studio')).toBe('unknown');
    expect(serverFlavour('https://api.lowlevel.now.evil.example')).toBe('unknown');
    expect(serverFlavour('https://xlowlevel.now')).toBe('unknown');
  });

  it('reads the host and never the rest of the address', () => {
    // A path, a query or a userinfo section is not the host, and each of these
    // is a way of writing an address that mentions the other server.
    expect(serverFlavour('https://api.lowlevel.now/v1/api.lowlevel.studio')).toBe('staging');
    expect(serverFlavour('https://api.lowlevel.studio@api.lowlevel.now')).toBe('staging');
    expect(serverFlavour('https://api.lowlevel.now?to=api.lowlevel.studio')).toBe('staging');
  });

  it('answers `unknown` for an address it cannot read, and never throws', () => {
    // `apiBaseUrl()` can only produce what `EXPO_PUBLIC_API_URL` was built with,
    // and `babel-preset-expo` inlines a missing variable as the identifier
    // `undefined` — so a nonsense address is reachable and must be a state.
    expect(serverFlavour('')).toBe('unknown');
    expect(serverFlavour('   ')).toBe('unknown');
    expect(serverFlavour('api.lowlevel.studio')).toBe('unknown');
    expect(serverFlavour('not an address at all')).toBe('unknown');
  });
});

describe('what the screen says', () => {
  it('names the three servers in both catalogues', () => {
    expect(serverName('production', es.settings)).toBe('Producción');
    expect(serverName('staging', es.settings)).toBe('Pruebas (stg)');
    expect(serverName('local', es.settings)).toBe('Local');
    expect(serverName('unknown', es.settings)).toBe('Sin reconocer');
    expect(serverName('production', en.settings)).toBe('Production');
    expect(serverName('staging', en.settings)).toBe('Testing (stg)');
  });

  it('prints the NAME and the HOST, because they answer different questions', () => {
    // The name is what somebody reasons with; the host is what they check.
    expect(serverLine('https://api.lowlevel.studio', copy)).toBe(
      'Producción · api.lowlevel.studio',
    );
    expect(serverLine('https://api.lowlevel.now', copy)).toBe('Pruebas (stg) · api.lowlevel.now');
    // The port goes with the host on a laptop: two local APIs are two studios.
    expect(serverLine('http://10.0.0.40:8010', copy)).toBe('Local · 10.0.0.40:8010');
  });

  it('prints the name alone when there is no host to print', () => {
    expect(serverLine('', copy)).toBe('Sin reconocer');
  });
});

describe('which build is installed', () => {
  const store: BuildFacts = {
    version: '0.2.1',
    // What a TestFlight build reports: the native number is there and the
    // manifest's is not, because `app.json` deliberately sets none.
    nativeIosBuild: '14',
    manifestIosBuild: null,
  };

  it('prefers the NATIVE number, which cannot be moved by an update', () => {
    // The manifest can be rewritten under an installed app by an OTA; the
    // binary cannot. The question this row answers is which BINARY is on the
    // phone, so a disagreement is won by the native one.
    expect(buildNumberOf({ ...store, manifestIosBuild: '99' })).toBe('14');
    expect(buildLine(store, copy)).toBe('Compilación 14 · v0.2.1');
    expect(buildLine(store, en.settings)).toBe('Build 14 · v0.2.1');
  });

  it('falls back to the manifest, which is all a development client has', () => {
    expect(buildNumberOf({ version: '0.2.1', manifestIosBuild: '3' })).toBe('3');
    expect(buildNumberOf({ version: '0.2.1', manifestAndroidBuild: 7 })).toBe('7');
  });

  it('reads an Android version code, which is a NUMBER and not a string', () => {
    expect(buildNumberOf({ nativeAndroidBuild: 21 })).toBe('21');
    // Zero is a legal version code and is not «no build number».
    expect(buildNumberOf({ nativeAndroidBuild: 0 })).toBe('0');
    expect(buildNumberOf({ nativeAndroidBuild: Number.NaN })).toBeNull();
  });

  it('says the version alone rather than an em dash where a number goes', () => {
    // Expo Go and the simulator: `platform.ios.buildNumber` is null there, by
    // that module's own documentation. «Compilación —» reads as «this build has
    // no number», which is false of every binary ever made.
    expect(buildLine({ version: '0.2.1' }, copy)).toBe('v0.2.1');
    expect(buildLine({ nativeIosBuild: '14' }, copy)).toBe('Compilación 14');
    expect(buildLine({}, copy)).toBeNull();
  });

  it('treats blank and absent as the same nothing', () => {
    expect(versionOf({ version: '  ' })).toBeNull();
    expect(buildNumberOf({ nativeIosBuild: '', manifestIosBuild: '  ' })).toBeNull();
  });
});
