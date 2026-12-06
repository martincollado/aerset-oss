// SPDX-License-Identifier: AGPL-3.0-or-later
import { Directory, File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

/**
 * OPENING A PAPER, which is the one thing on this screen that is not a read.
 *
 * ## Why it is a download plus a share sheet, MEASURED on 2026-09-10
 *
 * `GET /v1/documents/{id}/file` streams the bytes through the session — a signed
 * URL outlives the check that issued it, and these are somebody's insurance
 * policy and identity papers (`routes/documents.py`). So the address needs
 * `Authorization: Bearer aex_…`, and that rules out the two obvious ways of
 * showing it:
 *
 * - **`WebBrowser.openBrowserAsync(url)` cannot carry a header.** It hands the
 *   address to `SFSafariViewController`, which has its own cookie store and no
 *   credential of ours, so the API answers 401 and the person reads a refusal
 *   inside a browser sheet. There is no options field for headers in
 *   `expo-web-browser` 57.
 * - **`WebBrowser.openBrowserAsync(fileUri)` does not open a local file either.**
 *   That controller takes `http`/`https` only; a `file://` URL throws.
 *
 * What does work is downloading with the header and handing the local file to the
 * system: `File.downloadFileAsync(url, destination, { headers })` — the header
 * bag arrived with the new `expo-file-system` API and is checked against
 * `DownloadOptions` in 57.0.6, not assumed — and then `Sharing.shareAsync`, which
 * is the platform's own «open in…» sheet: Files, Mail, Preview, whatever the
 * phone has for a PDF. On the simulator that sheet exists, which is what makes
 * this verifiable without a device.
 *
 * ## The two failures are told apart, because they send somebody to two places
 *
 * `unsupported` is the sheet not existing at all (`isAvailableAsync`), which is a
 * property of the platform and is not going to change by trying again — a phone
 * that cannot hand a file to another app has no way to show a PDF and the screen
 * says so. Everything else is `failed`: a 404 for a ghost row, a 401 that the
 * client's middleware has already turned into «link again», or no line.
 */
export type OpenResult = 'shared' | 'unsupported' | 'failed';

/**
 * Where a downloaded paper lands. The CACHE and never the document directory:
 * these bytes are a copy of something the studio holds, so the system is welcome
 * to reclaim them, and a paper that is no longer archived must not survive on a
 * phone as a file nobody can see.
 */
const CACHE_FOLDER = 'papers';

/**
 * A name the file system will take, derived from the one the studio stored.
 *
 * The server's `filename` is text somebody typed, so it reaches here with
 * accents, spaces and — the one that matters — possibly a `/`. Writing it
 * verbatim under the cache directory is a path the caller did not intend, so
 * everything outside a conservative set becomes `_` and the name is capped. The
 * extension is kept when there is one, because it is what the share sheet reads
 * to decide which apps can open the file.
 */
export function safeFilename(filename: string, documentId: string): string {
  const cleaned = filename
    .replace(/[^A-Za-z0-9._-]+/g, '_')
    .replace(/^[._]+/, '')
    .slice(-80);
  // The id in front is what keeps two papers called `seguro.pdf` from being the
  // same file in the cache — and what makes a re-open of the SAME paper reuse
  // its own name rather than pile up copies.
  return `${documentId}-${cleaned || 'documento'}`;
}

export async function openDocumentFile({
  baseUrl,
  documentId,
  token,
  filename,
  contentType,
}: {
  baseUrl: string;
  documentId: string;
  token: string | null;
  filename: string;
  contentType: string | null;
}): Promise<OpenResult> {
  if (!(await Sharing.isAvailableAsync())) return 'unsupported';

  try {
    const folder = new Directory(Paths.cache, CACHE_FOLDER);
    // `idempotent` on the folder and on the download: opening the same paper
    // twice is the ordinary gesture, and the second time must not be an error
    // about a file that is already there.
    if (!folder.exists) folder.create({ idempotent: true });

    const destination = new File(folder, safeFilename(filename, documentId));
    const downloaded = await File.downloadFileAsync(
      `${baseUrl}/v1/documents/${documentId}/file`,
      destination,
      {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        idempotent: true,
      },
    );

    await Sharing.shareAsync(downloaded.uri, {
      // Android reads `mimeType` and iOS reads `UTI`; the stored content type is
      // what the API answers with, so it is passed through rather than guessed
      // from the extension. Absent, the platform falls back to the extension,
      // which is why the name keeps it.
      ...(contentType ? { mimeType: contentType } : {}),
    });
    return 'shared';
  } catch {
    // Deliberately not narrowed: the download rejects for a 404 ghost, for a
    // 401, for no line and for a full disk, and the screen has one sentence for
    // all of them because the action is the same — try again, or open it from
    // the studio. What it must never do is throw out of a press handler.
    return 'failed';
  }
}
