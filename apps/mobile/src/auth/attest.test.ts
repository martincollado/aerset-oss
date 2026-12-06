// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * App Attest on this handset — carril C1, the phone's half.
 *
 * Two files, two questions. This one is about `src/auth/attest.ts`: what the
 * app does where App Attest does not exist, which is the ordinary case (a
 * simulator, the web build, Expo Go, every Android handset while Play Integrity
 * is out of C1). `attest-exchange.test.ts` next door is about the FLOW.
 *
 * The native module is mocked because there is none in Node — which is also the
 * production truth this file is about: `attest.ts` requires it lazily precisely
 * so that a missing module is a state and not an import-time crash.
 */

// The `mock` prefix is not decoration: `jest.mock` is hoisted above the imports,
// so its factory may only close over names that start with it. Without that,
// babel refuses the file with «out-of-scope variables» and the suite fails to
// compile rather than to assert.
const mockAttestKey = jest.fn();
const mockGenerateKey = jest.fn();
const mockNative = { isSupported: true };

jest.mock('@expo/app-integrity', () => ({
  get isSupported() {
    return mockNative.isSupported;
  },
  generateKeyAsync: () => mockGenerateKey(),
  attestKeyAsync: (keyId: string, challenge: string) => mockAttestKey(keyId, challenge),
}));

// `react-native` is NOT mocked: under `jest-expo` `Platform.OS` is a writable,
// configurable property of the real module (measured), so the platform is moved
// by assigning it. Replacing the whole module would swap out the one thing
// `jest-expo`'s preset maps for us, and the symptom is `Platform` arriving
// undefined — which is how this file was written the first time.
import { Platform } from 'react-native';

import { attestationSupport, attestForLink } from './attest';

beforeEach(() => {
  jest.clearAllMocks();
  (Platform as { OS: string }).OS = 'ios';
  mockNative.isSupported = true;
  mockGenerateKey.mockResolvedValue('key-id-from-the-enclave');
  mockAttestKey.mockResolvedValue('BASE64-ATTESTATION');
});

describe('what this handset can do about proving itself', () => {
  it('reports the module as available on a device that supports it', () => {
    expect(attestationSupport()).toBe('available');
  });

  it('reports a device that does not support App Attest, without throwing', () => {
    mockNative.isSupported = false;
    expect(attestationSupport()).toBe('unsupported-device');
  });

  it('reports ANDROID as a platform question and not a device one', () => {
    // Play Integrity is out of C1 — no Google account for this product yet — so
    // every Android handset lives here. Telling it apart from an unsupported
    // iPhone is what lets the screen say the right thing when that changes.
    (Platform as { OS: string }).OS = 'android';
    expect(attestationSupport()).toBe('unsupported-platform');
  });

  it('reports the WEB build the same way', () => {
    (Platform as { OS: string }).OS = 'web';
    expect(attestationSupport()).toBe('unsupported-platform');
  });

  it('never asks the native module on a platform that has none', () => {
    (Platform as { OS: string }).OS = 'android';
    attestationSupport();
    expect(mockGenerateKey).not.toHaveBeenCalled();
  });
});

describe('the proof itself', () => {
  it('mints a key and has Apple attest it against the studio nonce', async () => {
    const proof = await attestForLink('llq_the-studios-nonce');
    expect(proof).toEqual({ keyId: 'key-id-from-the-enclave', attestation: 'BASE64-ATTESTATION' });
    expect(mockAttestKey).toHaveBeenCalledWith('key-id-from-the-enclave', 'llq_the-studios-nonce');
  });

  it('mints a FRESH key every time, because Apple attests a key exactly once', async () => {
    await attestForLink('llq_one');
    await attestForLink('llq_two');
    expect(mockGenerateKey).toHaveBeenCalledTimes(2);
  });

  it('answers null on a device that cannot attest, and asks Apple nothing', async () => {
    mockNative.isSupported = false;
    expect(await attestForLink('llq_x')).toBeNull();
    expect(mockGenerateKey).not.toHaveBeenCalled();
  });

  it('answers null on Android', async () => {
    (Platform as { OS: string }).OS = 'android';
    expect(await attestForLink('llq_x')).toBeNull();
  });

  it('answers null —never throws— when Apple refuses', async () => {
    // «Cannot» and «went wrong» are collapsed on purpose: from the link screen's
    // point of view they are the same fact, the phone has no proof to send, and
    // the studio is the only place that decides what to do about it.
    mockAttestKey.mockRejectedValue(new Error('DCError.serverUnavailable'));
    expect(await attestForLink('llq_x')).toBeNull();
  });

  it('answers null when the key cannot even be minted', async () => {
    mockGenerateKey.mockRejectedValue(new Error('DCError.featureUnsupported'));
    expect(await attestForLink('llq_x')).toBeNull();
  });
});
