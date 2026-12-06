// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  forgetShare,
  MAX_TOKENS_REMEMBERED,
  pruneRemembered,
  readRemembered,
  rememberShare,
  SHARE_TOKENS_KEY,
  type ShareStorage,
  tokenFor,
} from './store';

function memory(seed: string | null = null) {
  const box: ShareStorage & { value: string | null } = {
    value: seed,
    read: async (key) => (key === SHARE_TOKENS_KEY ? box.value : null),
    write: async (key, value) => {
      if (key === SHARE_TOKENS_KEY) box.value = value;
    },
  };
  return box;
}

const entry = (over: Partial<Parameters<typeof rememberShare>[1]> = {}) => ({
  shareId: 'share-1',
  flightId: 'flight-1',
  token: 'tok-1',
  at: '2026-09-10T12:00:00.000Z',
  ...over,
});

describe('the tokens this phone minted', () => {
  it('reads an empty store, and a broken one, as nothing', async () => {
    expect(await readRemembered(memory())).toEqual([]);
    expect(await readRemembered(memory('{oops'))).toEqual([]);
    expect(await readRemembered(memory('{"not":"a list"}'))).toEqual([]);
  });

  it('drops rows that are not a remembered share instead of trusting the file', async () => {
    const store = memory(JSON.stringify([entry(), { shareId: 'x' }, null, { token: '' }]));
    expect(await readRemembered(store)).toEqual([entry()]);
  });

  it('writes newest first and replaces the row of the same share', async () => {
    const store = memory();
    await rememberShare(store, entry());
    await rememberShare(store, entry({ shareId: 'share-2', token: 'tok-2' }));
    await rememberShare(store, entry({ token: 'tok-1-again' }));
    const rows = await readRemembered(store);
    expect(rows.map((row) => row.shareId)).toEqual(['share-1', 'share-2']);
    expect(tokenFor(rows, 'share-1')).toBe('tok-1-again');
  });

  it('is bounded, newest kept', async () => {
    const store = memory();
    for (let index = 0; index <= MAX_TOKENS_REMEMBERED; index += 1) {
      await rememberShare(store, entry({ shareId: `share-${index}`, token: `tok-${index}` }));
    }
    const rows = await readRemembered(store);
    expect(rows).toHaveLength(MAX_TOKENS_REMEMBERED);
    expect(rows[0]?.shareId).toBe(`share-${MAX_TOKENS_REMEMBERED}`);
  });

  it('forgets one row and leaves the rest', async () => {
    const store = memory(JSON.stringify([entry(), entry({ shareId: 'share-2' })]));
    const left = await forgetShare(store, 'share-1');
    expect(left.map((row) => row.shareId)).toEqual(['share-2']);
  });

  it('prunes THIS flight against what the API has, and never another flight', async () => {
    const store = memory(
      JSON.stringify([
        entry({ shareId: 'alive' }),
        entry({ shareId: 'gone' }),
        entry({ shareId: 'other', flightId: 'flight-2' }),
      ]),
    );
    const left = await pruneRemembered(store, 'flight-1', ['alive']);
    // The trap: a prune written as «keep what is in this list» would empty the
    // store every time a different flight is opened.
    expect(left.map((row) => row.shareId).sort()).toEqual(['alive', 'other']);
  });

  it('tokenFor answers null for a row this phone never minted', () => {
    expect(tokenFor([entry()], 'somebody-elses')).toBeNull();
  });
});
