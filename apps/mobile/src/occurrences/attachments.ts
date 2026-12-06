// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';

/**
 * A PHOTOGRAPH kept with a report — the multipart half, MEASURED on 2026-09-10.
 *
 * `POST /v1/occurrences/{id}/attachments` takes `file: UploadFile`, so the body is
 * `multipart/form-data` and the generated type for it is `{ file: string }` —
 * `openapi-typescript` writes every `format: binary` as `string`, because
 * TypeScript has no type for «bytes on a wire». That is the whole reason this
 * function exists instead of a call at the site.
 *
 * ## Three things that are not obvious and each one silently fails otherwise
 *
 * 1. **`bodySerializer` must return the `FormData` UNTOUCHED.** `openapi-fetch`
 *    JSON-encodes a body by default, so without it the API receives
 *    `{"_parts":[…]}` with a JSON content type and answers 422 about a missing
 *    `file` field — a refusal that names the right field for the wrong reason.
 * 2. **`Content-Type` must NOT be set by hand.** React Native's `fetch` computes
 *    the multipart boundary itself when the body is a `FormData`; writing
 *    `multipart/form-data` without a boundary makes the server unable to split the
 *    parts, and FastAPI then reports the field as absent. So the header is left
 *    alone — which the client's own middleware is happy with, it only adds the
 *    credential.
 * 3. **The part is `{ uri, name, type }` and not a `Blob`.** That object is React
 *    Native's own way of appending a file from the filesystem, and it is what
 *    `expo-image-picker` hands over: an asset's `uri` is a local `file://` path.
 *    Reading it into a `Blob` first would put a whole photograph in the JS heap
 *    for no reason. TypeScript does not model that shape, hence the one cast in
 *    this file, confined here and explained.
 *
 * ## And the ORDER: the report first, the pictures after
 *
 * The route needs the report's id, so a picture cannot travel with the creation.
 * That is not a limitation to route around — it is what makes a failed upload
 * cheap: the narrative is already written and the screen says a photo did not
 * make it, instead of losing the report because a JPEG did not fit.
 */
export type PhotoToAttach = {
  /** A local `file://` path, as `expo-image-picker` returns it. */
  uri: string;
  /** What the file is called on the wire. The API caps it at 255 characters. */
  name: string;
  /** The asset's mime type; the route refuses anything outside its own list. */
  type: string;
};

export type AttachOutcome = { sent: number; failed: number };

/**
 * The part React Native appends for a file, and the ONE cast of this module.
 *
 * It is a function of its own so it can be measured, and that is not a stylistic
 * choice: **the `FormData` of a jest environment is NOT the one the device uses.**
 * Measured on 2026-09-10 — under `jest-expo`'s node environment the global is
 * Node's own (undici), whose `append` coerces a plain object to the string
 * `"[object Object]"`, while React Native's polyfill keeps the object in `_parts`
 * and hands `{ uri, name, type }` to the native networking layer. So a test that
 * read the part back out of a `FormData` would be measuring the polyfill and not
 * this code. What the tests can check, and do, is this function's answer plus
 * that the serialiser hands the form through untouched.
 */
export function filePart(photo: PhotoToAttach): Blob {
  return {
    uri: photo.uri,
    name: photo.name,
    type: photo.type,
  } as unknown as Blob;
}

/**
 * Attaches the photographs one by one and reports how many made it.
 *
 * **One request per picture and never a batch**, because the route takes one file:
 * a loop is what the contract offers. And the loop does NOT stop at the first
 * failure — three photographs where the second is too big should leave two
 * attached, not one, and the screen only has to say that some did not make it.
 */
export async function attachPhotos(
  client: AersetClient,
  occurrenceId: string,
  photos: PhotoToAttach[],
): Promise<AttachOutcome> {
  let sent = 0;
  let failed = 0;

  for (const photo of photos) {
    const form = new FormData();
    form.append('file', filePart(photo));

    try {
      const answer = await client.POST('/v1/occurrences/{occurrence_id}/attachments', {
        params: { path: { occurrence_id: occurrenceId } },
        // The generated body type is `{ file: string }`; what travels is the form.
        body: form as unknown as { file: string },
        bodySerializer: (body) => body,
      });
      if (answer.error) failed += 1;
      else sent += 1;
    } catch {
      // A transport failure REJECTS out of `openapi-fetch`. It counts as a failed
      // picture and nothing else: the report is already written.
      failed += 1;
    }
  }

  return { sent, failed };
}
