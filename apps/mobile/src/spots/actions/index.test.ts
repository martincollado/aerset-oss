// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  canBlockAuthor,
  canRecheck,
  MAX_PHOTOS_PER_SPOT,
  photoSlotsLeft,
  reviewParts,
  waitMinutes,
  waitSeconds,
} from './index';

/**
 * THE FIVE RULES THE SHEET'S ACTIONS OBEY.
 *
 * Every one of them is asymmetric, and every one of them fails by painting
 * something plausible rather than by throwing: a re-check button on a verdict
 * that already answered, a wait read as a failure, a camera opened for a slot
 * that does not exist, a review page that prices the gesture #77 stopped pricing,
 * a block offered on your own spot. So each is pinned from the side that would be
 * wrong.
 */

describe('when «Volver a comprobar» is offered', () => {
  it('is offered on «desconocido», which is the only state anybody can act on', () => {
    expect(canRecheck('desconocido')).toBe(true);
  });

  it('is NOT offered on a verdict that answered, whether permissive or restrictive', () => {
    // #195 retired the scheduled refresh on purpose; a button on every sheet
    // would be that refresh by hand, with the accounting question still open.
    for (const answered of ['libre', 'sencillo', 'urbano', 'restringido', 'sin_cobertura']) {
      expect(canRecheck(answered)).toBe(false);
    }
  });

  it('is not offered for a spot whose verdict has not been read yet', () => {
    // The sheet's first paint has no spot at all, and `undefined` there must not
    // be mistaken for «unknown verdict».
    expect(canRecheck(null)).toBe(false);
    expect(canRecheck(undefined)).toBe(false);
  });
});

describe('a refusal that is a WAIT', () => {
  it('reads the seconds the 429 body carries', () => {
    // `main.py` puts this beside the `Retry-After` header. It is not in the
    // generated schema, so it is read off the bag.
    expect(waitSeconds({ detail: 'Has vuelto a comprobar…', retry_after_seconds: 900 })).toBe(900);
  });

  it('is null for every refusal that is NOT a wait, so the sheet says the API sentence', () => {
    expect(waitSeconds({ detail: 'No se ha podido volver a comprobar el punto.' })).toBeNull();
    expect(waitSeconds({ detail: 'x', upgradable: true })).toBeNull();
    expect(waitSeconds(null)).toBeNull();
    expect(waitSeconds(undefined)).toBeNull();
    expect(waitSeconds('boom')).toBeNull();
  });

  it('refuses a wait of zero or less, because that is not a wait', () => {
    // The window had already closed by the time the answer got here. Printing
    // «espera 0 minutos» is worse than printing the refusal.
    expect(waitSeconds({ retry_after_seconds: 0 })).toBeNull();
    expect(waitSeconds({ retry_after_seconds: -5 })).toBeNull();
  });

  it('ignores a value that is not a finite number', () => {
    expect(waitSeconds({ retry_after_seconds: '900' })).toBeNull();
    expect(waitSeconds({ retry_after_seconds: Number.NaN })).toBeNull();
    expect(waitSeconds({ retry_after_seconds: Number.POSITIVE_INFINITY })).toBeNull();
  });

  it('rounds a wait UP to whole minutes and never to zero', () => {
    // Down would send somebody back one second early to be refused again, and
    // `Math.round` on 20 seconds gives a sentence that says «espera 0 minutos».
    expect(waitMinutes(20)).toBe(1);
    expect(waitMinutes(60)).toBe(1);
    expect(waitMinutes(61)).toBe(2);
    expect(waitMinutes(900)).toBe(15);
    expect(waitMinutes(3600)).toBe(60);
  });
});

describe('how many photographs still fit', () => {
  it('mirrors the API cap and does not raise it', () => {
    // `community/media.py::MAX_PER_SPOT`. The API is the arbiter; this only
    // decides whether a camera is worth opening.
    expect(MAX_PHOTOS_PER_SPOT).toBe(8);
  });

  it('counts down from an empty spot to a full one', () => {
    expect(photoSlotsLeft(0)).toBe(8);
    expect(photoSlotsLeft(7)).toBe(1);
    expect(photoSlotsLeft(8)).toBe(0);
  });

  it('never answers a negative number for a spot that already holds more', () => {
    // Reachable the day the cap is lowered, and «-2 huecos» is a sentence.
    expect(photoSlotsLeft(12)).toBe(0);
    expect(photoSlotsLeft(-1)).toBe(8);
  });
});

describe('what completes a review', () => {
  it('needs BOTH halves, in either order', () => {
    // `_pay_review_if_due` is called from rating AND from the photo upload for
    // exactly this reason: the order must not decide anything.
    expect(reviewParts('Se ve toda la bahía', true).complete).toBe(true);
    expect(reviewParts('Se ve toda la bahía', false).complete).toBe(false);
    expect(reviewParts('', true).complete).toBe(false);
    expect(reviewParts('', false).complete).toBe(false);
  });

  it('does not take whitespace for a comment', () => {
    // The API's own test is `coalesce(btrim(comment), '') <> ''`.
    expect(reviewParts('   \n  ', true)).toEqual({
      comment: false,
      photo: true,
      complete: false,
    });
  });

  it('reports the photograph as a floor: what THIS visit uploaded, never a denial', () => {
    // `PhotoOut` carries no `mine`, so a photograph uploaded last month is
    // indistinguishable from a stranger's. `photo: false` means «not visible from
    // here» and the sheet's sentence has to be an invitation, not a verdict.
    expect(reviewParts('Ya estuve', false).photo).toBe(false);
    expect(reviewParts('Ya estuve', true).photo).toBe(true);
  });
});

describe('whom «Bloquear a este usuario» is offered about', () => {
  it('is offered on somebody else’s spot, which is the whole of guideline 1.2', () => {
    expect(canBlockAuthor(false)).toBe(true);
  });

  it('is NOT offered on your own', () => {
    // `block.yourself` in `routes/spots.py` and `ck_community_blocks_not_yourself`
    // in 0121 both refuse it, so the button's only possible outcome would be a red
    // sentence about a thing nobody tried to do.
    expect(canBlockAuthor(true)).toBe(false);
  });

  it('offers it on a sheet that has not been read yet, rather than hiding it', () => {
    // The first paint has no spot at all. `undefined` there is «not read yet» and
    // not «mine», and the safe direction is to OFFER — the action is behind a
    // confirmation and the API is the arbiter either way. Hiding it would make the
    // one control guideline 1.2 is about appear on a second render.
    expect(canBlockAuthor(undefined)).toBe(true);
    expect(canBlockAuthor(null)).toBe(true);
  });
});
