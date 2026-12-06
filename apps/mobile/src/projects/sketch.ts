// SPDX-License-Identifier: AGPL-3.0-or-later
import { Directory, File, Paths } from 'expo-file-system';

/**
 * THE SKETCH OF A FRAME, which is the one thing on the storyboard strip that is
 * not JSON.
 *
 * ## The measurement, made on 2026-09-10 in the simulator
 *
 * `GET /v1/storyboard/{frame_id}/sketch` answers `image/jpeg` behind the
 * credential — it has to, because whether the image carries the plan's watermark
 * is decided by the tenant's entitlements and there is deliberately no parameter
 * that can express the opposite (`routes/storyboard.py`). So the address needs
 * `Authorization: Bearer aex_…`, and React Native's own `<Image>` has no header
 * bag: `source={{ uri }}` is a plain `NSURLRequest` with no credential, and the
 * API answers 401. `src/catalogue/*` hit exactly this for the aircraft photos and
 * said «sin foto» rather than draw a broken frame.
 *
 * Three ways out were weighed:
 *
 * - **`expo-image` with `source={{ uri, headers }}`.** It does carry headers and
 *   it is bundled into Expo Go, so it would work. It was NOT taken: it is a new
 *   native dependency in the root `pnpm-lock.yaml` — a file five lanes of this
 *   wave share — bought for one `<Image>` on one screen, when the app already
 *   ships something that solves it.
 * - **Reading the bytes into a `data:` URI.** A base64 string of a JPEG is a
 *   third bigger than the file and lives in the JS heap for as long as the strip
 *   is mounted; seven frames of a real storyboard is several megabytes of string.
 * - **What is here: download with the header, then point `<Image>` at the local
 *   file.** `File.downloadFileAsync(url, destination, { headers })` is the same
 *   call `src/papers/file.ts` already measured against `DownloadOptions` in
 *   `expo-file-system` 57.0.6, and a `file://` uri is something `<Image>` takes
 *   with no options at all. Zero new dependencies and one code path for «bytes
 *   behind the credential» in the whole app.
 *
 * ## Why it re-downloads instead of trusting the cache
 *
 * Regenerating a sketch reuses the SAME storage key — the route's own header says
 * so, and that is why it answers `Cache-Control: private, max-age=60`. A file
 * kept on the phone under the frame's id would therefore show last week's drawing
 * for ever. `idempotent: true` overwrites, so a frame redrawn in the studio is
 * the drawing this screen shows the next time it is opened.
 */

/**
 * Where a downloaded sketch lands. The CACHE and never the document directory:
 * these bytes are a copy of something the studio holds, and a project that is no
 * longer in the studio must not survive on a phone as a file nobody can see.
 * Same rule, and the same folder discipline, as `papers`.
 */
const CACHE_FOLDER = 'sketches';

/**
 * The frame's id is the whole filename, and that is safe by construction: it is a
 * uuid the API minted, so unlike a paper's `filename` — text somebody typed, with
 * accents and possibly a `/` in it — there is nothing here to sanitise. The
 * extension is written because it is what the platform reads to decode the file.
 */
export function sketchFilename(frameId: string): string {
  return `${frameId}.jpg`;
}

/**
 * The local `file://` for one frame's sketch, or `null` if it could not be had.
 *
 * `null` and not a throw: this is called from a `useEffect` over a list, and one
 * frame whose bytes did not arrive must cost that frame's picture and nothing
 * else. The screen tells the two cases apart before it ever calls here —
 * `has_sketch: false` is «nobody has drawn it», which is a fact about the
 * storyboard and never a failure — so `null` from this function means only «there
 * is one and this phone could not fetch it», which is the sentence the strip
 * prints.
 */
export async function fetchSketch({
  baseUrl,
  frameId,
  token,
}: {
  baseUrl: string;
  frameId: string;
  token: string | null;
}): Promise<string | null> {
  try {
    const folder = new Directory(Paths.cache, CACHE_FOLDER);
    if (!folder.exists) folder.create({ idempotent: true });

    const destination = new File(folder, sketchFilename(frameId));
    const downloaded = await File.downloadFileAsync(
      `${baseUrl}/v1/storyboard/${frameId}/sketch`,
      destination,
      {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        idempotent: true,
      },
    );
    return downloaded.uri;
  } catch {
    // Deliberately not narrowed, for the reason `openDocumentFile` gives: the
    // download rejects for a 404 ghost, for a 401 the client's middleware has
    // already turned into «link again», for no line and for a full disk, and the
    // strip has one sentence for all four because the way out is the same.
    return null;
  }
}
