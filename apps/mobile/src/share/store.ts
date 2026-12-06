// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE TOKENS THIS PHONE MINTED, remembered — and the reason this file exists is
 * a property of the contract, not a convenience.
 *
 * `GET /v1/flights/{id}/shares` answers `token: null` and `url: null` on every
 * row **except the one just created**: the plaintext exists once, in the answer
 * to the `POST`, and the row keeps only its hash (`routes/flight_share.py`,
 * `ShareOut`'s own docstring). A screen that could re-read a token would be a
 * database that hands out working links.
 *
 * So «reuse the link this flight already has» is not something the API can be
 * asked. The only party who can answer it is whoever was holding the plaintext
 * when it was minted. This phone was, for the ones it made — so it writes them
 * down, and for the ones it did not it says so out loud (`share.elsewhere`)
 * instead of offering a button that opens a 404.
 *
 * ## Why `AsyncStorage` and not `expo-secure-store`
 *
 * Because of what a share token IS. The device credential in `expo-secure-store`
 * speaks FOR the studio: it reads the logbook, the crew, the papers. A share
 * token is the opposite kind of string — a capability over ONE flight's reduced
 * replay, minted precisely in order to be sent to somebody outside, and already
 * bounded by the API in three ways (thirty days at most, five live per flight, and
 * revocable). Filing it beside the credential would say the two are the same kind
 * of secret, and the day somebody reasons about the credential from that shelf
 * they would reason wrong.
 *
 * What is kept is the token and the id of its row, and **nothing about the
 * flight beyond its id** — no track, no place, no date. A movement record does
 * not get a second home in a key-value store.
 *
 * ## The list prunes itself
 *
 * Every read is given the ids the API says exist; the rest are dropped. So a
 * revoked link, a link that expired, and a flight somebody deleted all clear
 * themselves the next time the screen opens, without a sweep and without this
 * module knowing what «live» means — that question is `model.ts`'s.
 */

/** The port. This module knows no `AsyncStorage`, the rule `pending.ts` set. */
export type ShareStorage = {
  read(key: string): Promise<string | null>;
  write(key: string, value: string): Promise<void>;
};

export type RememberedShare = {
  shareId: string;
  flightId: string;
  /** The plaintext, which exists nowhere else once the `POST` has been answered. */
  token: string;
  /** ISO-8601. It decides who is dropped when the cap bites. */
  at: string;
};

export const SHARE_TOKENS_KEY = 'aerset.share-tokens';

/**
 * How many are kept, newest first. **Fifty**, which is ten flights' worth of the
 * API's own per-flight ceiling (`MAX_LIVE_SHARES = 5`) — big enough that the cap
 * is never what loses a link somebody is still using, small enough that this is a
 * list and not an archive. It is a bound and not a policy: pruning against what
 * the API says exists is what really empties it.
 */
export const MAX_TOKENS_REMEMBERED = 50;

function isRemembered(value: unknown): value is RememberedShare {
  if (!value || typeof value !== 'object') return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.shareId === 'string' &&
    row.shareId.length > 0 &&
    typeof row.flightId === 'string' &&
    typeof row.token === 'string' &&
    row.token.length > 0 &&
    typeof row.at === 'string'
  );
}

/** Everything written down, newest first. A broken store reads as empty. */
export async function readRemembered(storage: ShareStorage): Promise<RememberedShare[]> {
  const raw = await storage.read(SHARE_TOKENS_KEY);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isRemembered);
  } catch {
    // A store somebody's half-written JSON left behind is not a reason to refuse
    // to share a flight: the worst it costs is one extra link.
    return [];
  }
}

/** The token this phone holds for one row, or `null`. */
export function tokenFor(rows: RememberedShare[], shareId: string): string | null {
  return rows.find((row) => row.shareId === shareId)?.token ?? null;
}

/** Write one down. A second call for the same row replaces it. */
export async function rememberShare(
  storage: ShareStorage,
  entry: RememberedShare,
): Promise<RememberedShare[]> {
  const rows = await readRemembered(storage);
  const next = [entry, ...rows.filter((row) => row.shareId !== entry.shareId)].slice(
    0,
    MAX_TOKENS_REMEMBERED,
  );
  await storage.write(SHARE_TOKENS_KEY, JSON.stringify(next));
  return next;
}

/** One row forgotten — what revoking does to the plaintext beside it. */
export async function forgetShare(
  storage: ShareStorage,
  shareId: string,
): Promise<RememberedShare[]> {
  const rows = await readRemembered(storage);
  const next = rows.filter((row) => row.shareId !== shareId);
  if (next.length !== rows.length) await storage.write(SHARE_TOKENS_KEY, JSON.stringify(next));
  return next;
}

/**
 * Drop the tokens of rows this flight no longer has, and keep every other
 * flight's untouched.
 *
 * The second half is the trap worth naming: the caller only ever holds the shares
 * of ONE flight, so a prune written as «keep what is in this list» would empty the
 * store every time a different flight was opened.
 */
export async function pruneRemembered(
  storage: ShareStorage,
  flightId: string,
  liveShareIds: readonly string[],
): Promise<RememberedShare[]> {
  const rows = await readRemembered(storage);
  const alive = new Set(liveShareIds);
  const next = rows.filter((row) => row.flightId !== flightId || alive.has(row.shareId));
  if (next.length !== rows.length) await storage.write(SHARE_TOKENS_KEY, JSON.stringify(next));
  return next;
}
