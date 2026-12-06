// SPDX-License-Identifier: AGPL-3.0-or-later
import { es } from '@/i18n/es';
import { roleLabel } from './role';

/**
 * The role, in words — and the baseline is transcribed BY HAND.
 *
 * Comparing the catalogue with itself would pass whatever it said, so the three
 * words are written here as `apps/web/src/lib/i18n/es.ts::chrome.picker.roles`
 * prints them. The day somebody «improves» one of them in the phone's catalogue,
 * this file says the studio and the app have stopped calling the same thing by
 * the same name.
 */
describe('a member’s role', () => {
  it.each([
    ['owner', 'Titular'],
    ['admin', 'Administración'],
    ['member', 'Equipo'],
  ])('says %s the way the studio says it: %s', (code, word) => {
    expect(roleLabel(code, es.roles)).toEqual({ text: word, code: false });
  });

  it('shows a role it does not know as the RAW CODE, and marks it as one', () => {
    // Inventing a translation for a role added next month would put a word in
    // front of somebody that matches nothing in the studio's own screens.
    expect(roleLabel('viewer', es.roles)).toEqual({ text: 'viewer', code: true });
  });

  it('does not read the prototype: `toString` is not a role', () => {
    expect(roleLabel('toString', es.roles)).toEqual({ text: 'toString', code: true });
  });

  it('says nothing it does not know while the session resolves', () => {
    expect(roleLabel(null, es.roles)).toEqual({ text: '—', code: true });
  });
});
