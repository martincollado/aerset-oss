// SPDX-License-Identifier: AGPL-3.0-or-later
import { buildDeviceLink, parseDeviceLink } from './deep-link';

describe('the one-time code the studio prints since carril B2', () => {
  it('reads the code and carries no row id at all', () => {
    // The id used to travel because «unlink» could only revoke through
    // `DELETE /v1/extension-tokens/{id}`. `POST /v1/auth/revoke` takes the
    // secret the phone holds, so there is nothing else to put in the link.
    expect(parseDeviceLink('aerset://link?code=aec_abc')).toEqual({
      kind: 'code',
      code: 'aec_abc',
    });
  });

  it('refuses a code that is not one of ours', () => {
    expect(parseDeviceLink('aerset://link?code=abc')).toBeNull();
    expect(parseDeviceLink('aerset://link?code=aex_abc')).toBeNull();
  });

  it('prefers the code when a link carries both', () => {
    // Not a shape anybody prints; what it must not do is put the phone back on
    // the credential that never expires.
    expect(parseDeviceLink('aerset://link?token=aex_abc&code=aec_abc')).toEqual({
      kind: 'code',
      code: 'aec_abc',
    });
  });

  it('round-trips what it builds', () => {
    const link = { kind: 'code', code: 'aec_zzz' } as const;
    expect(parseDeviceLink(buildDeviceLink(link))).toEqual(link);
  });
});

describe('the legacy link, still read', () => {
  it('reads the token and the id', () => {
    expect(parseDeviceLink('aerset://link?token=aex_abc&id=0f8b')).toEqual({
      kind: 'legacy',
      token: 'aex_abc',
      tokenId: '0f8b',
    });
  });

  it('accepts a link with no id, and says so with null', () => {
    // A phone that can log in but cannot revoke is worth more than a tidy
    // invariant: the screen tells the person to revoke from the studio.
    expect(parseDeviceLink('aerset://link?token=aex_abc')).toEqual({
      kind: 'legacy',
      token: 'aex_abc',
      tokenId: null,
    });
  });

  it('refuses a credential that is not an extension token', () => {
    // `auth.py` routes a bearer to `_resolve_extension_token` by the prefix.
    // Anything else is a Better Auth session token, which belongs to a browser
    // and would die with the cookie.
    expect(parseDeviceLink('aerset://link?token=sess_abc')).toBeNull();
  });

  it('refuses another scheme, another host and rubbish', () => {
    expect(parseDeviceLink('https://aerset.com/link?token=aex_abc')).toBeNull();
    expect(parseDeviceLink('aerset://otra?token=aex_abc')).toBeNull();
    expect(parseDeviceLink('aerset://link')).toBeNull();
    expect(parseDeviceLink('no es una url')).toBeNull();
  });

  it('round-trips what it builds', () => {
    const link = {
      kind: 'legacy',
      token: 'aex_zzz',
      tokenId: '11111111-2222-3333-4444-555555555555',
    } as const;
    expect(parseDeviceLink(buildDeviceLink(link))).toEqual(link);
    expect(
      parseDeviceLink(buildDeviceLink({ kind: 'legacy', token: 'aex_zzz', tokenId: null })),
    ).toEqual({ kind: 'legacy', token: 'aex_zzz', tokenId: null });
  });
});

describe('the same link as Expo Go hands it over', () => {
  it('reads the code from the exp:// form', () => {
    expect(parseDeviceLink('exp://192.0.2.182:8081/--/link?code=aec_abc')).toEqual({
      kind: 'code',
      code: 'aec_abc',
    });
  });

  it('reads the token and the id from the exp:// form', () => {
    const link = parseDeviceLink(
      'exp://192.0.2.182:8081/--/link?token=aex_abc&id=7d5fc419-8430-4bbf-99da-91280c679114',
    );
    expect(link).toEqual({
      kind: 'legacy',
      token: 'aex_abc',
      tokenId: '7d5fc419-8430-4bbf-99da-91280c679114',
    });
  });

  it('still refuses an exp:// address that is not the link screen', () => {
    expect(parseDeviceLink('exp://192.0.2.182:8081/--/flights?token=aex_abc')).toBeNull();
  });
});

describe('the scheme and the prefixes after the closing of the rename window (2026-11-02)', () => {
  it('reads the aerset:// link the studio prints', () => {
    expect(parseDeviceLink('aerset://link?code=aec_abc')).toEqual({
      kind: 'code',
      code: 'aec_abc',
    });
  });

  it('builds the aerset:// shape', () => {
    expect(buildDeviceLink({ kind: 'code', code: 'aec_abc' })).toBe('aerset://link?code=aec_abc');
  });

  it('refuses a look-alike scheme', () => {
    expect(parseDeviceLink('aerset2://link?code=aec_abc')).toBeNull();
  });

  it('refuses the scheme before the rename', () => {
    expect(parseDeviceLink('lowlevel://link?code=aec_abc')).toBeNull(); // rename_aerset: keep (asserts the old scheme is refused)
  });

  it('refuses the spellings before the rename', () => {
    expect(parseDeviceLink('aerset://link?code=llc_abc')).toBeNull();
    expect(parseDeviceLink('aerset://link?token=llx_abc')).toBeNull();
  });

  it('keeps each kind in its own door', () => {
    expect(parseDeviceLink('aerset://link?code=aex_abc')).toBeNull();
    expect(parseDeviceLink('aerset://link?token=aec_abc')).toBeNull();
    expect(parseDeviceLink('aerset://link?token=aea_abc')).toBeNull();
  });
});
