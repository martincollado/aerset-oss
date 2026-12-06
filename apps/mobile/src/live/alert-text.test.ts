// SPDX-License-Identifier: AGPL-3.0-or-later
import { alertText } from './parts';
import { canRecognise } from './recognition';

/**
 * Two small promises of the phone's «Rodando» (#341) that the screen leans on.
 */

const notam = {
  key: 'notam.active:V38805/26',
  type: 'notam',
  priority: 3,
  severity: 'caution',
  source: 'enaire',
  message: 'NOTAM V38805/26 activo ahora en este punto desde GND. Consulta su texto.',
  reason: 'live.notam.active',
  facts: { notam_id: 'V38805/26', lower: 'GND' },
} as never;

describe('an alert is read in the language of the SCREEN', () => {
  it('keeps the API sentence when the account speaks the same language', () => {
    expect(alertText(notam, 'es', 'es')).toBe(
      'NOTAM V38805/26 activo ahora en este punto desde GND. Consulta su texto.',
    );
  });

  it('composes it in English when the phone is in English and the account is not', () => {
    const text = alertText(notam, 'en', 'es');
    expect(text).toMatch(/^NOTAM V38805\/26 active/);
    expect(text).not.toMatch(/activo/);
  });

  it('keeps the API sentence for a reason the announcer does not know', () => {
    const odd = { ...(notam as object), reason: 'live.something.new' } as never;
    expect(alertText(odd, 'en', 'es')).toMatch(/activo ahora/);
  });
});

describe('the phone recogniser', () => {
  it('answers «cannot» instead of throwing where the native module is missing', () => {
    expect(canRecognise()).toBe(false);
  });
});
