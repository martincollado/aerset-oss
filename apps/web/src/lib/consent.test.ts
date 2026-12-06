// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CONSENT_GRANTED, CONSENT_KEY, isConsentGranted, readConsent } from './consent.ts';

const storing = (value: string | null) => ({
  getItem: (key: string) => (key === CONSENT_KEY ? value : 'granted'),
});

test('only the exact stored value `granted` is consent', () => {
  assert.equal(isConsentGranted(CONSENT_GRANTED), true);
  for (const other of ['denied', 'Granted', 'true', '1', '', ' granted', null, undefined]) {
    assert.equal(isConsentGranted(other), false, String(other));
  }
});

test('the reader looks at the banner key and nothing else', () => {
  assert.equal(CONSENT_KEY, 'ae-consent');
  assert.equal(readConsent(storing('granted')), true);
  assert.equal(readConsent(storing('denied')), false);
  assert.equal(readConsent(storing(null)), false);
});

test('a storage that throws, or is missing, is a refusal', () => {
  const throwing = {
    getItem: () => {
      throw new Error('SecurityError');
    },
  };
  assert.equal(readConsent(throwing), false);
  assert.equal(readConsent(undefined), false);
});
