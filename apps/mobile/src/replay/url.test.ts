// SPDX-License-Identifier: AGPL-3.0-or-later
import { publicReplayUrl } from './url';

describe('publicReplayUrl', () => {
  const declared = process.env.EXPO_PUBLIC_STUDIO_URL;
  afterEach(() => {
    if (declared === undefined) delete process.env.EXPO_PUBLIC_STUDIO_URL;
    else process.env.EXPO_PUBLIC_STUDIO_URL = declared;
  });

  it('composes against the build own web when it was told one', () => {
    process.env.EXPO_PUBLIC_STUDIO_URL = 'https://aerset.test/';
    expect(publicReplayUrl({ token: 'abc', url: 'http://localhost:3000/p/vuelo/abc' })).toBe(
      'https://aerset.test/p/vuelo/abc',
    );
  });

  it('falls back to the address the API composed', () => {
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
    expect(publicReplayUrl({ token: 'abc', url: 'https://site.test/p/vuelo/abc' })).toBe(
      'https://site.test/p/vuelo/abc',
    );
  });

  it('answers empty when nobody said, rather than inventing a host', () => {
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
    expect(publicReplayUrl({ token: 'abc' })).toBe('');
    expect(publicReplayUrl({ token: null, url: null })).toBe('');
  });

  it('uses the remembered token even with no url beside it', () => {
    process.env.EXPO_PUBLIC_STUDIO_URL = 'https://aerset.test';
    expect(publicReplayUrl({ token: 'tok-2' })).toBe('https://aerset.test/p/vuelo/tok-2');
  });
});
