// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { BlockedMessages } from '@/i18n/messages';

/**
 * WHAT ONE ROW OF «USUARIOS BLOQUEADOS» SAYS, decided away from the screen.
 *
 * The same split `src/settings/role.ts` and `src/notices/push-state.ts` make, and
 * for the same reason: what a row says is a FOLD over fields that may be absent,
 * and a fold written inline in a screen can only be checked with a simulator.
 *
 * ## Why every field of `BlockOut` can be missing, and why that is the feature
 *
 * `BlockOut` carries `handle` and `name` and both are nullable — read in
 * `routes/spots.py`, not assumed. Neither is a failure to load:
 *
 * - **`handle` is `null` for anybody whose public page is switched off**, which
 *   is the same rule `SpotDetail.author_handle` follows. Those people can be
 *   blocked (the sheet names the SPOT, not a handle), so the unblock screen has
 *   to work without one.
 * - **`name` is `null` when there is nothing to sign with** — no community
 *   profile and no account name the list may show.
 *
 * And the reason the API has to hand this row over through a definer at all is
 * the feature biting its own tail: `community_profile_block` hides a blocked
 * person's profile FROM THE BLOCKER, so a plain join would answer this one
 * screen with nothing. Which means a row with no name is the ORDINARY case here,
 * not the edge — and the screen must never present it as data that failed to
 * arrive.
 *
 * ## The id is the referent and the id is enough
 *
 * Unblocking is `DELETE /v1/spots/blocks/{id}`, so a nameless, handle-less row is
 * still fully actionable. That is the whole reason `BlockOut` leads with an id
 * instead of a handle, and it is why this fold never has to refuse to draw a row.
 */
export type Block = components['schemas']['BlockOut'];

export type BlockedRow = {
  /** What to call them: their name, their handle, or the «no public name» state. */
  title: string;
  /**
   * Whether `title` is a CODE (a handle) rather than prose (a name). The row
   * sets a code in the monospace and a name in prose — the split `Row`'s `mono`
   * prop already draws, and the same one `roleLabel` decides.
   */
  code: boolean;
  /**
   * Their public address, and ONLY when it really exists — the rule
   * `SpotDetail.author_handle` follows. `null` when there is no page, and `null`
   * too when the handle is already doing duty as the title, because printing it
   * twice is a row that looks like it holds two facts and holds one.
   */
  handle: string | null;
};

/** A string with something in it, or `null`. Whitespace is not a name. */
function trimmed(value: string | null | undefined): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/**
 * The three states of a row, in the order they are reached.
 *
 * A NAME first, because it is what the blocker saw when they pressed the button
 * — `BlockOut.name` is documented as exactly that. Then the HANDLE, which is an
 * address and therefore a code. Then the honest state: somebody with neither,
 * named by a sentence that says there is no public name rather than by a dash,
 * which would read as «this failed to load» on a screen where it never did.
 */
export function blockedRow(block: Block, copy: BlockedMessages): BlockedRow {
  const name = trimmed(block.name);
  const handle = trimmed(block.handle);
  if (name) return { title: name, code: false, handle };
  if (handle) return { title: handle, code: true, handle: null };
  return { title: copy.unnamed, code: false, handle: null };
}
