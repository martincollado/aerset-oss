// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { carries, expiryDay, isLive, liveShares, usableShare } from './model';
import type { RememberedShare } from './store';

type Share = components['schemas']['ShareOut'];

const NOW = new Date('2026-09-10T12:00:00Z');

function share(over: Partial<Share> = {}): Share {
  return {
    id: 'share-1',
    flight_id: 'flight-1',
    created_at: '2026-09-08T10:00:00+00:00',
    expires_at: '2026-09-15T10:00:00+00:00',
    includes_pilot: false,
    includes_photos: false,
    revoked_at: null,
    token: null,
    url: null,
    ...over,
  } as Share;
}

const copy = {
  includesPilot: 'con la traza del piloto',
  includesPhotos: 'con las fotos',
  includesNothing: 'solo el recorrido',
};

describe('isLive', () => {
  it('is the two halves the API itself checks', () => {
    expect(isLive(share(), NOW)).toBe(true);
    expect(isLive(share({ revoked_at: '2026-09-09T00:00:00+00:00' }), NOW)).toBe(false);
    expect(isLive(share({ expires_at: '2026-09-01T00:00:00+00:00' }), NOW)).toBe(false);
  });

  it('treats a deadline it cannot read as dead', () => {
    expect(isLive(share({ expires_at: 'nope' }), NOW)).toBe(false);
  });
});

describe('usableShare', () => {
  const remembered = (rows: Partial<RememberedShare>[]): RememberedShare[] =>
    rows.map((row) => ({
      shareId: 'share-1',
      flightId: 'flight-1',
      token: 'tok',
      at: NOW.toISOString(),
      ...row,
    }));

  it('takes the LONGEST-LIVED, not the first one in the list', () => {
    const rows = [
      share({ id: 'soon', expires_at: '2026-09-11T10:00:00+00:00' }),
      share({ id: 'later', expires_at: '2026-09-20T10:00:00+00:00' }),
    ];
    const tokens = remembered([
      { shareId: 'soon', token: 'a' },
      { shareId: 'later', token: 'b' },
    ]);
    expect(usableShare(rows, tokens, NOW)?.share.id).toBe('later');
  });

  it('ignores a live link whose token this phone never held', () => {
    expect(usableShare([share({ id: 'web' })], [], NOW)).toBeNull();
  });

  it('ignores a remembered token whose link is dead', () => {
    const dead = share({ id: 'dead', revoked_at: '2026-09-09T00:00:00+00:00' });
    expect(usableShare([dead], remembered([{ shareId: 'dead' }]), NOW)).toBeNull();
  });
});

describe('liveShares', () => {
  it('keeps the live ones, longest-lived first', () => {
    const rows = [
      share({ id: 'soon', expires_at: '2026-09-11T10:00:00+00:00' }),
      share({ id: 'dead', revoked_at: '2026-09-09T00:00:00+00:00' }),
      share({ id: 'later', expires_at: '2026-09-20T10:00:00+00:00' }),
    ];
    expect(liveShares(rows, NOW).map((row) => row.id)).toEqual(['later', 'soon']);
  });
});

describe('carries', () => {
  it('says «solo el recorrido» when both flags are off', () => {
    expect(carries(share(), copy)).toBe('solo el recorrido');
  });

  it('joins the two flags when they are on', () => {
    expect(carries(share({ includes_pilot: true, includes_photos: true }), copy)).toBe(
      'con la traza del piloto · con las fotos',
    );
  });
});

describe('expiryDay', () => {
  it('hands `formatDate` a DATE, because it splits on `-` and reads the third piece', () => {
    expect(expiryDay(share({ expires_at: '2026-09-17T10:00:00+00:00' }))).toBe('2026-09-17');
  });
});
