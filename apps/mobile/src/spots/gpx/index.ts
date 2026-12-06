// SPDX-License-Identifier: AGPL-3.0-or-later
import { Directory, File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import type { AersetClient } from '@/api/client';

/**
 * A spot, taken out to the field as a track. **The door of issue #108, now open —
 * and it opens onto a NARROWER route than the header of this file assumed.**
 *
 * ## What was decided here, and still is
 *
 * That the phone does NOT compose the GPX. A track is composed by the API or it
 * does not exist, for the same reason a share link's address is: so it lives in
 * one place. That half is untouched.
 *
 * ## The phone RECORDS now, and that rule survived it intact (wave 69, lane E)
 *
 * `src/spots/recorder/` walks a person from the car to the point with the GPS
 * running and uploads the result as that spot's track — which is the owner's
 * sentence, «para el GPX ya tenemos app móvil, no necesitamos recomendar apps de
 * terceros». **It still does not compose a GPX.** What leaves the phone is a
 * list of FIXES — latitude, longitude, elevation, instant, accuracy — and
 * `POST /v1/spots/{spot_id}/tracks/recorded` writes the document, exactly as it
 * does for a file somebody uploads through `spotTrackUpload`. So the product
 * still has ONE writer of a track's XML, and a phone that learned to record did
 * not quietly become a second one.
 *
 * The consequence for THIS module is none: a recorded walk arrives back here as
 * an ordinary `TrackOut`, downloaded by `exportSpot` like any other.
 *
 * ## What the measurement changed, on 2026-09-10
 *
 * This file said `/v1/spots/{id}/export.gpx` «does not exist yet» and refused to
 * guess it. Read against `apps/api/src/aerset_api/routes/spots.py`: **it still
 * does not exist, and it is not the route this needs.** What exists is a pair,
 * and they are a different shape:
 *
 * - `GET /v1/spots/{spot_id}/tracks` — the approach tracks somebody UPLOADED to
 *   that spot (migration 0033, `spot_tracks`), each with its name, its point
 *   count and its distance.
 * - `GET /v1/spots/tracks/{track_id}/download` — those bytes, served
 *   `application/gpx+xml` with a `Content-Disposition`.
 *
 * So a spot's track is not derived from the spot: it is a FILE a member of the
 * community walked and shared. That difference is the whole of this module's
 * behaviour — a spot nobody has uploaded a track for has **nothing to export**,
 * and the honest answer is to say so and offer the sheet, never to draw a
 * one-point GPX out of `lat`/`lon`. Composing that here would be exactly what the
 * paragraph above forbids, dressed as a courtesy.
 *
 * **The gap that remains, reported rather than papered over**: there is no route
 * that exports the SPOT — its point, its take-off spot, its approach — as a track
 * for a spot with no uploaded file. `routes/flight_export.py` shows the shape the
 * API already knows how to serve (`…/export.gpx`, `application/gpx+xml`, a
 * filename in the disposition), so the missing piece is a route and not a design.
 *
 * ## The two ends of the pipe, unchanged
 *
 * `exportSpot()` ASKS for the file; `openInMaps()` hands it to whatever the phone
 * walks with, which on both platforms is the share sheet and never a write into
 * somebody's filesystem. The download carries the credential in a header and
 * lands in the CACHE, which is `src/papers/file.ts`'s measurement reused: a body
 * that is not JSON does not go through `openapi-fetch`, `WebBrowser` cannot carry
 * a header, and `Sharing` is what the simulator can actually be seen doing.
 */

/**
 * The track as it reached the phone: a LOCAL FILE and not a string.
 *
 * The door's first draft typed this as `gpx: string`, and that is the one field
 * that changed. The invariant it was protecting — «never composed on the phone» —
 * is about who WRITES the document, not about how it is held; and what the share
 * sheet takes is a URI. Reading the bytes into memory only to write them back out
 * would be a copy of a file we already have on disk, for a document that can be
 * megabytes of track.
 */
export type SpotTrack = {
  spotSlug: string;
  /** The name the uploader gave it, which the sheet also prints. */
  name: string;
  /** `file://…` in the cache. Downloaded from the API, never written by us. */
  uri: string;
};

/** What the two functions need to reach the API: the typed client, and the header. */
export type SpotGpxAccess = {
  client: AersetClient;
  baseUrl: string;
  token: string | null;
};

export interface SpotGpx {
  /** The spot's track, as the API serves it. */
  exportSpot(slug: string, access: SpotGpxAccess): Promise<SpotTrack>;
  /** Hand it to the phone: the share sheet, not a path. */
  openInMaps(track: SpotTrack): Promise<void>;
}

/**
 * The spot exists and carries no uploaded track.
 *
 * A first-class answer and not a failure: most spots are a point somebody put on
 * the map, and «nobody has walked this one for you yet» is what the screen says.
 * It is told apart from every other outcome because it is the only one where
 * trying again changes nothing and the way out is the web's sheet.
 */
export class NoTrackForSpot extends Error {
  readonly slug: string;
  constructor(slug: string) {
    super(`${slug}: no hay ninguna ruta subida a este spot`);
    this.name = 'NoTrackForSpot';
    this.slug = slug;
  }
}

/** The phone cannot hand a file to another application at all. */
export class SharingUnavailable extends Error {
  constructor() {
    super('este teléfono no puede pasar un fichero a otra aplicación');
    this.name = 'SharingUnavailable';
  }
}

/** Where a downloaded track lands: the CACHE, like a paper. */
const CACHE_FOLDER = 'spot-tracks';

/**
 * A name the file system will take, with the track's id in front.
 *
 * `safeFilename`'s rule from `src/papers/file.ts`, and it is needed for the same
 * reason plus one more: the name is text somebody typed on the web, so it arrives
 * with accents, spaces and possibly a `/`, and the extension is what the share
 * sheet reads to decide which applications can open the file. The id in front is
 * what keeps two tracks called «Aproximación» from being one file in the cache.
 */
export function trackFilename(name: string, trackId: string): string {
  const cleaned = name
    .replace(/[^A-Za-z0-9._-]+/g, '_')
    .replace(/^[._]+/, '')
    .slice(-60);
  const base = cleaned || 'ruta';
  return `${trackId}-${base.endsWith('.gpx') ? base : `${base}.gpx`}`;
}

export const spotGpx: SpotGpx = {
  async exportSpot(slug: string, access: SpotGpxAccess): Promise<SpotTrack> {
    // The sheet is asked for FIRST because the tracks route is keyed by the
    // spot's uuid and a phone holds its slug — which is the address the map, the
    // web and every share link use. Two reads and not one, and that is the API's
    // shape rather than a choice here.
    const sheet = await access.client.GET('/v1/spots/{slug}', {
      params: { path: { slug } },
    });
    const spotId = sheet.data?.id;
    if (!spotId) throw new NoTrackForSpot(slug);

    const tracks = await access.client.GET('/v1/spots/{spot_id}/tracks', {
      params: { path: { spot_id: spotId } },
    });
    // The API orders them `created_at`, so the first is the oldest — which is the
    // one the community has had longest to correct. Picking one is deliberate:
    // handing a chooser to somebody standing in a field with a phone in the wind
    // is a decision they did not come to make, and the sheet lists them all.
    const track = tracks.data?.[0];
    if (!track) throw new NoTrackForSpot(slug);

    const folder = new Directory(Paths.cache, CACHE_FOLDER);
    if (!folder.exists) folder.create({ idempotent: true });
    const destination = new File(folder, trackFilename(track.name, track.id));
    const downloaded = await File.downloadFileAsync(
      `${access.baseUrl}/v1/spots/tracks/${track.id}/download`,
      destination,
      {
        headers: access.token ? { Authorization: `Bearer ${access.token}` } : {},
        idempotent: true,
      },
    );
    return { spotSlug: slug, name: track.name, uri: downloaded.uri };
  },

  async openInMaps(track: SpotTrack): Promise<void> {
    if (!(await Sharing.isAvailableAsync())) throw new SharingUnavailable();
    await Sharing.shareAsync(track.uri, {
      // Android reads `mimeType` and iOS reads `UTI`. Both are the ones the API
      // answers with and the ones the platform registers for a track, so the
      // sheet offers whatever this phone walks with instead of a text editor.
      mimeType: 'application/gpx+xml',
      UTI: 'com.topografix.gpx',
    });
  },
};
