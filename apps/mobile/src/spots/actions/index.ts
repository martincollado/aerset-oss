// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE PURE HALF OF WHAT A SPOT'S SHEET WRITES.
 *
 * `src/spots/sheet.ts` holds what the sheet READS — the classification bag, the
 * histogram, the vocabularies. This file holds the five rules that decide what
 * its ACTIONS may do, and every one of them is a rule this repository already
 * wrote down somewhere else and the phone was carrying by hand:
 *
 * - when «Volver a comprobar» is offered at all (`CLAUDE.md` #221);
 * - what a refusal that is a WAIT looks like, as against one that is a failure
 *   (the 429 of `apps/api/src/aerset_api/ratelimit.py`);
 * - how many photographs still fit before the API says no;
 * - what completes a review, which is the half of #77 the screen has to say out
 *   loud and the half it must never turn into a promise of points;
 * - **whom «Bloquear a este usuario» may be offered about, and what a successful
 *   block does to the screen it was pressed on** (App Review 1.2, migration
 *   0121).
 *
 * They live here rather than inline in `SpotSheet.tsx` for the split that file
 * already makes for the reads: a rule inlined in a screen is a rule that can only
 * be checked with a simulator, and four of these five are asymmetric enough that
 * getting them backwards paints something wrong without failing.
 */

/**
 * THE ONLY VERDICT «Volver a comprobar» IS OFFERED ON.
 *
 * `CLAUDE.md`, «Un veredicto permisivo GUARDADO tiene que probarse antes de
 * enseñarse»: since #221 `desconocido` means both things at once — the classifier
 * really failed, or a stored permissive verdict was degraded on the way out
 * because its detail could not prove itself. Either way it is the one state a
 * person can do something about, and `/v1/spots/{id}/reclassify` is what they do.
 *
 * On any other verdict the button would be a manual refresh, which is exactly
 * what #195 retired **on purpose** — a scheduled re-check has an unanswered
 * accounting question behind it (`usage_events.tenant_id` is `NOT NULL` and a
 * worker job has no tenant to charge). Here there is a person with a session, so
 * there is a tenant; there is no such person behind a refresh button on a verdict
 * that already answered.
 */
export function canRecheck(difficulty: string | null | undefined): boolean {
  return difficulty === 'desconocido';
}

/**
 * A WAIT, out of a refusal. `null` when the refusal is not one.
 *
 * `apps/api/src/aerset_api/main.py` puts `retry_after_seconds` into the
 * `application/problem+json` body of every 429 — beside the `Retry-After` header,
 * because a header one has to remember to read is a header that gets forgotten.
 * It is NOT in `src/api/schema.ts`: FastAPI describes an error response as a bare
 * `HTTPValidationError`, so the generated type knows nothing about this field and
 * it has to be read off the bag defensively. That is the whole reason this is a
 * function with a test rather than a property access at the call site.
 *
 * **Why the phone has to do anything at all.** `RECLASSIFY_SPOT` is 20/hour per
 * USER (`packages/shared-domain/src/aerset_domain/rate_limits.py`), and the
 * sentence the API sends with it is hard-coded Spanish — the one refusal on this
 * screen that does not go through `refusal()`. So `refusalText` alone would show
 * an English reader a Spanish sentence, under a red heading, saying nothing about
 * when to come back. A 429 is not a failure: nothing is broken, nothing is for
 * sale (`ratelimit.py`: «a 429 is NOT a 402»), and the only useful thing to say is
 * how long.
 *
 * Zero and negative are read as «already over» and answer `null`: a wait of zero
 * seconds is not a wait, and printing «espera 0 minutos» is worse than printing
 * the refusal.
 */
export function waitSeconds(error: unknown): number | null {
  if (!error || typeof error !== 'object') return null;
  const seconds = (error as { retry_after_seconds?: unknown }).retry_after_seconds;
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) return null;
  return Math.ceil(seconds);
}

/**
 * The wait ROUNDED UP to whole minutes, which is what a sentence can carry.
 *
 * Up and never down, and never to zero: `Math.round` on 20 seconds gives «espera
 * 0 minutos», and rounding a 61-second wait down to one minute sends somebody
 * back one second early to be refused again. Anything of a minute or less is
 * `1` — the screen has a shorter sentence for that case and picks it itself.
 */
export function waitMinutes(seconds: number): number {
  return Math.max(1, Math.ceil(seconds / 60));
}

/**
 * HOW MANY PHOTOGRAPHS FIT IN ONE SPOT.
 *
 * **This is a MIRROR and never a ceiling of its own.** The number that decides is
 * `MAX_PER_SPOT` in `apps/api/src/aerset_api/community/media.py`, checked by
 * `routes/spots.py::upload_photo`, which refuses with `spot.photo_cap` — the API
 * is the arbiter and stays the arbiter. It is not served in any payload this
 * screen reads (`PanelOut` carries the photographs, not the limit), so mirroring
 * it is the only way the phone can say «no caben más» BEFORE opening a camera,
 * taking a picture, re-encoding it and uploading four megabytes to be told no.
 *
 * If the two ever disagree the API wins and the screen looks stale by one slot;
 * that is the safe direction, and it is why this must only ever be LOWERED or
 * left alone here. Raising it would not raise anything — it would just move the
 * refusal back to where it used to be.
 */
export const MAX_PHOTOS_PER_SPOT = 8;

/**
 * How many more fit. Never negative — a spot that somehow holds more than the cap
 * (the cap was lowered, or a photograph arrived from somewhere else) has zero
 * slots left, not minus one.
 */
export function photoSlotsLeft(count: number): number {
  return Math.max(0, MAX_PHOTOS_PER_SPOT - Math.max(0, count));
}

/**
 * The SIZE cap is deliberately NOT pre-checked, and that is a decision.
 *
 * `media.py::MAX_BYTES` is 10 MB and the obvious move is to weigh
 * `ImagePickerAsset.fileSize` before uploading. It would be wrong: what leaves
 * this phone is not what the picker returned. `asAttachable` re-encodes to JPEG
 * at quality 0.8 first — because an iPhone's library hands back HEIC and
 * `sniff_image` refuses it by signature — and that conversion usually makes the
 * file SMALLER. Refusing a 12 MB HEIC that would have arrived as a 4 MB JPEG is a
 * wall this app invented, on a photograph the API would have taken.
 *
 * So the byte cap stays where it can be measured against the real bytes: the API.
 * What the phone does about it is say the number in the hint before the picker
 * opens, which `spotSheet.photos.hint` already does.
 */
export const PHOTO_BYTES_CAP_LIVES_IN = 'apps/api/src/aerset_api/community/media.py::MAX_BYTES';

/**
 * WHAT COMPLETES A REVIEW — and what this screen is allowed to claim about it.
 *
 * `CLAUDE.md`, «Puntos sí, créditos no»: since #77 a star on its own pays
 * nothing. The milestone is paid to whoever was actually there, and the proof is
 * two things at once — **a photograph of theirs of that spot and a written
 * comment** (`routes/spots.py::_pay_review_if_due`, which is called from both the
 * rating and the photo upload precisely because the two halves arrive in either
 * order).
 *
 * **The sheet says what completes a review and never promises points**, which is
 * the whole point of the rule: pricing the gesture is what made putting up a star
 * the best-paid minute in the product. A sentence that says «+5 puntos» turns the
 * fix back into the defect.
 *
 * ## What the phone can and cannot see, and why this returns three fields
 *
 * The comment is in a box on this screen, so it is known exactly. The photograph
 * is not: `PhotoOut` carries `id`, `width`, `height` and `caption` and **no
 * `mine`** — read in `routes/spots.py`, not assumed — so a photograph somebody
 * uploaded to this spot last month is indistinguishable from a stranger's. The
 * only photograph this screen can attribute is one uploaded during THIS visit,
 * which is what `photoAddedHere` is.
 *
 * So `photo` is a floor and never a ceiling: `false` means «this screen cannot
 * see one», not «there is not one». That asymmetry is why `complete` is only ever
 * used to decide whether to show the reminder, and never to tell somebody their
 * review is incomplete — the sentence is an invitation, not a verdict on their
 * account.
 */
export type ReviewParts = {
  /** A comment with something in it, whitespace trimmed. */
  comment: boolean;
  /** A photograph THIS visit uploaded. Never a claim that there is not one. */
  photo: boolean;
  /** Both halves visible from here. Used to hide the reminder, nothing else. */
  complete: boolean;
};

export function reviewParts(comment: string, photoAddedHere: boolean): ReviewParts {
  const written = comment.trim().length > 0;
  return { comment: written, photo: photoAddedHere, complete: written && photoAddedHere };
}

/**
 * WHOM «BLOQUEAR A ESTE USUARIO» MAY BE OFFERED ABOUT — and it is the one
 * refusal on this screen the screen itself can prevent.
 *
 * App Review guideline 1.2 asks for a way to block whoever publishes something
 * abusive, and `POST /v1/spots/blocks` is it. The route refuses blocking
 * yourself twice over — `block.yourself` in `routes/spots.py` and
 * `ck_community_blocks_not_yourself` in migration 0121 — so a button on your own
 * spot is a button whose only possible outcome is a red sentence about a thing
 * nobody tried to do. `spot.mine` is already on the payload and already decides
 * «Editar» and «Retirar», so the frontier costs nothing to honour and is written
 * here for the reason every rule in this file is: it is a decision about an
 * action, and a decision inlined in a screen can only be checked with a
 * simulator.
 *
 * **`mine` is compared against `true` and not merely falsy-tested**, which is
 * the asymmetry worth pinning: the sheet's first paint has no spot at all, and
 * `undefined` there is «not read yet» and not «somebody else's». The safe
 * direction is to OFFER on an unread sheet — the action is behind a
 * confirmation, and the API is the arbiter either way — rather than to hide the
 * one control guideline 1.2 is about until a second render.
 *
 * ## What a successful block does to THIS screen, which is the other half
 *
 * The block is not a filter this app applies: migration 0121 puts a RESTRICTIVE
 * policy in front of the tables, so from the instant it commits the spot, its
 * photographs, its tracks and its ratings **stop existing for whoever pressed
 * the button** — `GET /v1/spots/{slug}` on this very address answers 404 from
 * here on. So the sheet cannot stay: staying would be a screen about a row that
 * is gone, and the next pull to refresh would repaint it as «No encontrado».
 *
 * It is exactly the ending a withdrawal already has and it arrives for a
 * different reason — a withdrawal deletes the row for everybody, a block deletes
 * nobody's row — so the screen takes the same exit it already had: `onWithdrawn`
 * in the pane, which drops the selection, and `router.back()` on the pushed
 * route. **One direction and no oracle**: the blocked person's map does not
 * change and they are not told, so nothing this screen says may suggest that
 * something happened to them.
 */
export function canBlockAuthor(mine: boolean | null | undefined): boolean {
  return mine !== true;
}
