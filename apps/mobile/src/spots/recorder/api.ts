// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import { refusalText } from '@/api/client';
import { OPERATIONS } from '@/api/operations';
import type { components } from '@/api/schema';
import type { RecordedTrackBody } from './model';

/**
 * The ONE call a recorded walk makes.
 *
 * ## The types are the CONTRACT's, and there is no cast left in this lane
 *
 * They were written by hand here for exactly as long as the route was landing:
 * `POST /v1/spots/{spot_id}/tracks/recorded` arrived from the API side in the
 * same wave, so until somebody ran `pnpm --filter mobile generate:api` there was
 * no generated type to reach for, and the shape lived here with its provenance
 * and one cast at one call site.
 *
 * That is over. The client was regenerated, `spotTrackRecord` lost its `pending`
 * marker, and the local `RecordedTrackOut` and the `UntypedPost` cast were
 * DELETED rather than left beside their replacements — the whole argument for
 * writing them was that they were temporary, and a temporary type nobody deletes
 * is the second copy of the wire this app is not allowed to have (`CLAUDE.md`,
 * the `/modelos` lesson). What is here now is `components['schemas'][…]`, so a
 * field that leaves the wire is a compile error and not a screen painting
 * nothing.
 *
 * The address still comes from `OPERATIONS.spotTrackRecord`, which is what the
 * contract guard reads, so the app goes on naming every route it calls in one
 * file.
 */

/** `TrackOut`, plus the two fields only a RECORDED track answers. */
export type RecordedTrackOut = components['schemas']['RecordedTrackOut'];

/** What a call answered, or why there is no answer at all — `src/import/api.ts`'s shape. */
export type Answer<T> =
  | { ok: true; data: T }
  | {
      ok: false;
      /** No line: `fetch` rejected. The walk stays on disk and «Reintentar» appears. */
      offline: boolean;
      /** The API's own sentence when there was one, else the caller's fallback. */
      detail: string;
      /**
       * The refusal's STABLE KEY, when the problem+json carried one.
       *
       * `null` for a transport failure and for anything the API answered without
       * a key. It exists for one decision the screen has to make and `detail`
       * cannot answer: whether offering «Reintentar» is honest. See
       * `grabar.tsx::send` and `main.py`'s handler, which is what puts it on the
       * wire.
       */
      code: string | null;
    };

/**
 * Send the walk. **This is the write, and the API composes the GPX.**
 *
 * A transport failure comes back as `offline: true` and the caller keeps the
 * walk on disk: what is on the other side is somebody who has just walked from
 * the car, and «no se pudo subir» with the recording thrown away is the one
 * outcome this screen must never produce.
 */
export async function uploadWalk(
  client: AersetClient,
  spotId: string,
  body: RecordedTrackBody,
  fallback: string,
): Promise<Answer<RecordedTrackOut>> {
  try {
    const answer = await client.POST(OPERATIONS.spotTrackRecord.path, {
      params: { path: { spot_id: spotId } },
      body,
    });
    if (answer.error || !answer.data) {
      return {
        ok: false,
        offline: false,
        detail: refusalText(answer.error, fallback),
        code: refusalCode(answer.error),
      };
    }
    return { ok: true, data: answer.data };
  } catch (failure) {
    // Said out loud in development and nowhere else — the rule
    // `SessionProvider.identify` and `src/import/api.ts` already write down.
    if (__DEV__) console.warn('recorder: transport failure', String(failure));
    return { ok: false, offline: true, detail: fallback, code: null };
  }
}

/**
 * The `code` of a problem+json, or `null`.
 *
 * It lives here and not in `src/api/client.ts` beside `refusalText` on purpose:
 * this is the only screen in the app that BRANCHES on which refusal came back,
 * and a helper in the shared client would invite the next one to branch on a
 * key without reading why these ones can never be retried.
 */
function refusalCode(error: unknown): string | null {
  if (error && typeof error === 'object' && 'code' in error) {
    const code = (error as { code?: unknown }).code;
    if (typeof code === 'string' && code) return code;
  }
  return null;
}
