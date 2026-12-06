// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { RememberedShare } from './store';
import { tokenFor } from './store';

/** One link, as `GET /v1/flights/{id}/shares` lists it. */
export type Share = components['schemas']['ShareOut'];

/**
 * Is this link still opening anything?
 *
 * The two halves the API itself checks in `_resolve`: revoked, or past its
 * deadline. The list route answers the DEAD ones too — deliberately, because the
 * question «who did I show this flight to» cannot be answered by a list of what
 * is still open — so the phone has to do this arithmetic to draw a live list.
 *
 * `now` is a parameter and not `new Date()` inside, so the boundary is testable
 * and so one render cannot disagree with itself halfway down a list.
 */
export function isLive(share: Share, now: Date = new Date()): boolean {
  if (share.revoked_at) return false;
  const deadline = Date.parse(share.expires_at);
  // An unparseable deadline is treated as dead. It cannot happen against this
  // contract, and the other reading — «no deadline I understand, so forever» —
  // is the one that would keep a link open on a bad date.
  if (Number.isNaN(deadline)) return false;
  return deadline > now.getTime();
}

/**
 * The live link this phone can still OPEN, if there is one.
 *
 * «Can open» is narrower than «is live», and the gap is the contract's:
 * `token` comes back once, so a link minted from the studio is one this phone can
 * see and revoke and never re-open. See `store.ts`.
 *
 * Among the ones it can open it takes the **longest-lived**, not the newest.
 * That is a property of the rows rather than an assumption about their order —
 * the route documents newest first, and a `find` that silently depends on it is
 * how a re-ordering becomes a link that expires under somebody tomorrow.
 */
export function usableShare(
  shares: readonly Share[],
  remembered: readonly RememberedShare[],
  now: Date = new Date(),
): { share: Share; token: string } | null {
  let best: { share: Share; token: string } | null = null;
  for (const share of shares) {
    if (!isLive(share, now)) continue;
    const token = tokenFor(remembered as RememberedShare[], share.id);
    if (!token) continue;
    if (!best || Date.parse(share.expires_at) > Date.parse(best.share.expires_at)) {
      best = { share, token };
    }
  }
  return best;
}

/** Every live one, longest-lived first — the list a person revokes from. */
export function liveShares(shares: readonly Share[], now: Date = new Date()): Share[] {
  return shares
    .filter((share) => isLive(share, now))
    .sort((a, b) => Date.parse(b.expires_at) - Date.parse(a.expires_at));
}

/**
 * What one link carries, in the studio's own three sentences.
 *
 * The two flags are the whole of it: everything else a `replay.v1` holds is in
 * every share by construction (`SHARED_FIELDS` in `flight_share.py`), so a third
 * phrase here would be describing a decision that is not made per link.
 */
export function carries(
  share: Share,
  copy: { includesPilot: string; includesPhotos: string; includesNothing: string },
): string {
  const parts: string[] = [];
  if (share.includes_pilot) parts.push(copy.includesPilot);
  if (share.includes_photos) parts.push(copy.includesPhotos);
  return parts.length > 0 ? parts.join(' · ') : copy.includesNothing;
}

/**
 * The calendar day a link stops working, `YYYY-MM-DD`.
 *
 * `expires_at` is a full timestamp and `formatDate` takes a DATE: it splits on
 * `-` and reads the third piece as a number, so `2026-09-17T10:00:00+00:00`
 * yields `NaN` and the helper falls back to printing the ISO string whole.
 * Measured against `src/format.ts` before writing this — it is the shape of bug
 * that ships, because the fallback looks deliberate.
 */
export function expiryDay(share: Share): string {
  return share.expires_at.slice(0, 10);
}
