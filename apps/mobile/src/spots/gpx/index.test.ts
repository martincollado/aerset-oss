// SPDX-License-Identifier: AGPL-3.0-or-later
import { NoTrackForSpot, SharingUnavailable, spotGpx, trackFilename } from './index';

/**
 * THE SPOT'S TRACK, both ends of the pipe.
 *
 * This file used to assert that the door was CLOSED (`PendingIssue108`). It is open
 * now, onto a narrower route than the door assumed — the header of `index.ts`
 * carries the measurement — so what is pinned here is the shape of the two ends
 * and, above all, **the case where there is nothing to export**: a spot nobody has
 * uploaded a track for. That is the answer the phone must never paper over by
 * drawing a one-point GPX out of `lat`/`lon`.
 *
 * `expo-file-system` and `expo-sharing` are faked: both are native modules and the
 * real ones throw on import under Node. Everything else — the two reads, the order
 * they happen in, the header — is the real thing.
 */
// The `mock` prefix is not decoration: `jest.mock`'s factory is hoisted above the
// module scope and may only reach a variable whose name starts with it.
const mockDownloads: { url: string; headers: Record<string, string> }[] = [];
const mockShared: { uri: string; options: Record<string, unknown> }[] = [];
const mockSharing = { available: true };

jest.mock('expo-file-system', () => ({
  Paths: { cache: { uri: 'file:///cache/' } },
  Directory: class {
    exists = false;
    create() {
      this.exists = true;
    }
  },
  // Constructible AND carrying the static: the real module is both, and a
  // static-only class would not be what the code under test calls.
  File: class {
    name: string;
    constructor(_folder: unknown, name: string) {
      this.name = name;
    }
    static async downloadFileAsync(
      url: string,
      _destination: unknown,
      options: { headers: Record<string, string> },
    ) {
      mockDownloads.push({ url, headers: options.headers });
      return { uri: 'file:///cache/spot-tracks/tr-1-aproximacion.gpx' };
    }
  },
}));

jest.mock('expo-sharing', () => ({
  isAvailableAsync: async () => mockSharing.available,
  shareAsync: async (uri: string, options: Record<string, unknown>) => {
    mockShared.push({ uri, options });
  },
}));

type Answer = { data?: unknown; error?: unknown };
const answers: Record<string, Answer> = {};

const client = {
  GET: async (path: string) => answers[path] ?? { error: { detail: 'no' } },
} as never;

const access = { client, baseUrl: 'http://api.test', token: 'aex_test' };

beforeEach(() => {
  mockDownloads.length = 0;
  mockShared.length = 0;
  mockSharing.available = true;
  for (const key of Object.keys(answers)) delete answers[key];
});

describe('asking for a spot track', () => {
  it('reads the sheet for its id and then its tracks, and downloads with the credential', async () => {
    answers['/v1/spots/{slug}'] = { data: { id: 'sp-1', slug: 'faro-del-caballo' } };
    answers['/v1/spots/{spot_id}/tracks'] = {
      data: [{ id: 'tr-1', name: 'Aproximación', size_bytes: 1024 }],
    };

    const track = await spotGpx.exportSpot('faro-del-caballo', access);

    expect(track.spotSlug).toBe('faro-del-caballo');
    expect(track.name).toBe('Aproximación');
    expect(track.uri).toContain('file://');
    // Two reads and not one: the tracks route is keyed by the spot's uuid and a
    // phone holds its slug. That is the API's shape, not a choice here.
    expect(mockDownloads).toHaveLength(1);
    expect(mockDownloads[0]?.url).toBe('http://api.test/v1/spots/tracks/tr-1/download');
    // The bytes go through the credential and never through a signed URL.
    expect(mockDownloads[0]?.headers.Authorization).toBe('Bearer aex_test');
  });

  it('refuses with NoTrackForSpot when nobody has uploaded one', async () => {
    answers['/v1/spots/{slug}'] = { data: { id: 'sp-1', slug: 'mirador-de-prueba' } };
    answers['/v1/spots/{spot_id}/tracks'] = { data: [] };

    await expect(spotGpx.exportSpot('mirador-de-prueba', access)).rejects.toBeInstanceOf(
      NoTrackForSpot,
    );
    // And nothing is composed: the phone does not draw a GPX out of a coordinate.
    expect(mockDownloads).toHaveLength(0);
  });

  it('refuses the same way when the sheet cannot be read', async () => {
    // A spot that is not there and a spot with no track are the same answer on
    // screen — «there is nothing to take» — and the way out is the web's sheet.
    await expect(spotGpx.exportSpot('no-existe', access)).rejects.toBeInstanceOf(NoTrackForSpot);
    expect(mockDownloads).toHaveLength(0);
  });

  it('picks the OLDEST track rather than handing a chooser to somebody in a field', async () => {
    answers['/v1/spots/{slug}'] = { data: { id: 'sp-1', slug: 'faro-del-caballo' } };
    answers['/v1/spots/{spot_id}/tracks'] = {
      data: [
        { id: 'tr-old', name: 'Primera', size_bytes: 10 },
        { id: 'tr-new', name: 'Segunda', size_bytes: 10 },
      ],
    };
    const track = await spotGpx.exportSpot('faro-del-caballo', access);
    // The API orders them `created_at`, so the first is the one the community has
    // had longest to correct.
    expect(track.name).toBe('Primera');
    expect(mockDownloads[0]?.url).toContain('tr-old');
  });

  it('sends no header at all with no credential, instead of the word null', async () => {
    answers['/v1/spots/{slug}'] = { data: { id: 'sp-1', slug: 'x' } };
    answers['/v1/spots/{spot_id}/tracks'] = { data: [{ id: 'tr-1', name: 'r', size_bytes: 1 }] };
    await spotGpx.exportSpot('x', { ...access, token: null });
    expect(mockDownloads[0]?.headers).toEqual({});
  });
});

describe('handing it to the phone', () => {
  const track = { spotSlug: 'faro-del-caballo', name: 'Aproximación', uri: 'file:///x.gpx' };

  it('is the share sheet and not a write into somebody filesystem', async () => {
    await spotGpx.openInMaps(track);
    expect(mockShared).toHaveLength(1);
    expect(mockShared[0]?.uri).toBe('file:///x.gpx');
    // Android reads `mimeType` and iOS reads `UTI`, so both travel: the sheet then
    // offers whatever this phone walks with instead of a text editor.
    expect(mockShared[0]?.options.mimeType).toBe('application/gpx+xml');
    expect(mockShared[0]?.options.UTI).toBe('com.topografix.gpx');
  });

  it('says the platform cannot do it, which is not the same as a failure', async () => {
    mockSharing.available = false;
    await expect(spotGpx.openInMaps(track)).rejects.toBeInstanceOf(SharingUnavailable);
    expect(mockShared).toHaveLength(0);
  });
});

describe('the name the file lands under', () => {
  it('keeps the extension, because that is what the share sheet reads', () => {
    expect(trackFilename('Aproximación', 'tr-1')).toBe('tr-1-Aproximaci_n.gpx');
    expect(trackFilename('ruta.gpx', 'tr-2')).toBe('tr-2-ruta.gpx');
  });

  it('cannot escape the cache directory with a name somebody typed', () => {
    const name = trackFilename('../../etc/passwd', 'tr-3');
    expect(name).not.toContain('/');
    expect(name).not.toContain('..');
  });

  it('falls back to a name rather than to nothing', () => {
    expect(trackFilename('🚁', 'tr-4')).toBe('tr-4-ruta.gpx');
  });
});
