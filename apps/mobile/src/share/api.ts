// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import type { Share } from './model';
import { usableShare } from './model';
import { pruneRemembered, readRemembered, rememberShare, type ShareStorage } from './store';

/**
 * The three calls of one flight's links, and the one decision on top of them.
 *
 * ## Every call is `settle`d, and that is not defensive noise
 *
 * `openapi-fetch` does not swallow a transport failure: `fetch` REJECTS and the
 * rejection comes out whole (`docs/MOBILE.md`, «lo que encontró la
 * verificación»). An unguarded `await` on a phone in a field is a red screen
 * where a sentence belongs. So «there was no answer at all» is a value here
 * (`offline`), distinct from a refusal, because on this screen the two also
 * differ in what can be done about them.
 */

export type Outcome<T> =
  | { ok: true; value: T }
  | { ok: false; offline: true; detail: null }
  | { ok: false; offline: false; detail: unknown };

const OFFLINE = { ok: false, offline: true, detail: null } as const;

async function settle<T>(
  read: Promise<{ data?: T; error?: unknown }>,
): Promise<Outcome<T | undefined>> {
  try {
    const answer = await read;
    if (answer.error) return { ok: false, offline: false, detail: answer.error };
    return { ok: true, value: answer.data };
  } catch {
    return OFFLINE;
  }
}

/** Every link ever made for this flight, live or not, newest first. */
export async function loadShares(
  client: AersetClient,
  flightId: string,
): Promise<Outcome<Share[]>> {
  const answer = await settle(
    client.GET('/v1/flights/{flight_id}/shares', {
      params: { path: { flight_id: flightId } },
    }) as Promise<{ data?: Share[]; error?: unknown }>,
  );
  if (!answer.ok) return answer;
  return { ok: true, value: answer.value ?? [] };
}

/**
 * How long a link the phone makes lives. **Seven days, and the number is the
 * API's** (`flight_share.py::DEFAULT_SHARE_DAYS`) — copied here, with its source
 * named, and only because the generated client leaves no way to stay silent:
 * `openapi-typescript` renders a schema DEFAULT as a required property, so
 * `ShareIn` arrives in `schema.ts` with all three fields non-optional (measured,
 * line 11439). The wire would take `{}`; the types would take a cast, and a cast
 * is how a contract stops being checked.
 *
 * The blind spot, said out loud: if the API ever moves its own default, this
 * phone keeps asking for seven and nothing goes red — the contract guard watches
 * the FIELD, not the number behind it.
 */
export const SHARE_DAYS = 7;

/**
 * Mint one. **The phone asks none of the studio's three questions.**
 *
 * The dialog on `/studio/vuelos/{id}` asks how many days, whether the pilot's own
 * trace travels and whether the photographs do. Here all three are answered by
 * this file, at the safe end of each: the API's own week, and both flags OFF.
 * That is not a form simplified — it is a decision. A gesture made one-handed in
 * a field must not be the one that hands a stranger where the pilot was standing,
 * and widening a link stays where the questions are, beside the text that says
 * what it is being widened to.
 */
export async function createShare(client: AersetClient, flightId: string): Promise<Outcome<Share>> {
  const answer = await settle(
    client.POST('/v1/flights/{flight_id}/share', {
      params: { path: { flight_id: flightId } },
      body: { expires_in_days: SHARE_DAYS, includes_pilot: false, includes_photos: false },
    }) as Promise<{ data?: Share; error?: unknown }>,
  );
  if (!answer.ok) return answer;
  if (!answer.value) return { ok: false, offline: false, detail: null };
  return { ok: true, value: answer.value };
}

/** Stop one working. 204, and idempotent — a second call is not an error. */
export async function revokeShare(
  client: AersetClient,
  flightId: string,
  shareId: string,
): Promise<Outcome<null>> {
  const answer = await settle(
    client.DELETE('/v1/flights/{flight_id}/share/{share_id}', {
      params: { path: { flight_id: flightId, share_id: shareId } },
    }) as Promise<{ data?: undefined; error?: unknown }>,
  );
  if (!answer.ok) return answer;
  return { ok: true, value: null };
}

export type EnsuredShare = {
  share: Share;
  /** The plaintext. Either the one remembered, or the one the `POST` returned. */
  token: string;
  /** `true` when a link was minted for this gesture. The band says so. */
  created: boolean;
  /** The flight's links, as they stand after the gesture. */
  shares: Share[];
};

/**
 * A LINK FOR THIS FLIGHT: the one it already has, or a new one.
 *
 * Reuse is the whole reason this is a function and not two calls at a screen.
 * Pressing «Reproducir» three times must not leave three live links behind, and
 * the API's ceiling is five per flight — a screen that minted on every tap would
 * teach people that the ceiling is the bug.
 *
 * What «already has» means is narrowed by the contract and not by taste: a link
 * is reusable when it is live AND this phone still holds its plaintext, because
 * the plaintext comes back once (`store.ts` carries the argument). A live link
 * made on the computer is therefore not reused — it is listed, and it says so.
 *
 * The read comes first even when it will end in a `POST`, and it earns its round
 * trip twice: it is what finds the reusable link, and it is what prunes the store
 * of rows the API no longer has.
 */
export async function ensureShare(deps: {
  client: AersetClient;
  storage: ShareStorage;
  flightId: string;
  now?: Date;
}): Promise<Outcome<EnsuredShare>> {
  const { client, storage, flightId } = deps;
  const now = deps.now ?? new Date();

  const listed = await loadShares(client, flightId);
  if (!listed.ok) return listed;
  const shares = listed.value;

  const remembered = await pruneRemembered(
    storage,
    flightId,
    shares.map((share) => share.id),
  );
  const usable = usableShare(shares, remembered, now);
  if (usable) {
    return {
      ok: true,
      value: { share: usable.share, token: usable.token, created: false, shares },
    };
  }

  const made = await createShare(client, flightId);
  if (!made.ok) return made;
  const share = made.value;
  // `token` is non-null on exactly this answer, and the type says it may be null
  // on every one. A `POST` that came back without it is a contract that moved,
  // and the honest end of that is the screen's refusal — not a link of `''`.
  const token = share.token?.trim();
  if (!token) return { ok: false, offline: false, detail: null };

  await rememberShare(storage, {
    shareId: share.id,
    flightId,
    token,
    at: now.toISOString(),
  });
  return { ok: true, value: { share, token, created: true, shares: [share, ...shares] } };
}

/** Read what this phone still holds. Exported for the screen's own list. */
export { readRemembered };
