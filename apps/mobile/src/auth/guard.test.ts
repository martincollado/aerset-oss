// SPDX-License-Identifier: AGPL-3.0-or-later
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { guardMethod, guardRow, guardRowState, lockNotice } from './guard';

/**
 * What the screens SAY about the lock in front of the credential.
 *
 * Carril **A5** of `docs/decisiones/acceso-movil-dossier.md`. Pure, like
 * `push-state.test.ts` and for the same reason: the four states and the sentence
 * for each are what is worth pinning, and pinning them here needs no native
 * module and no renderer.
 */

describe('the four states of the row', () => {
  it('is ELSEWHERE on the web, where there is no keychain to guard', () => {
    expect(guardRowState({ web: true, can: true, guard: null })).toBe('elsewhere');
    // Belt and braces: a credential the store itself reports as `web`.
    expect(guardRowState({ web: false, can: true, guard: 'web' })).toBe('elsewhere');
  });

  it('is UNAVAILABLE when the handset cannot authenticate, whatever is stored', () => {
    expect(guardRowState({ web: false, can: false, guard: 'biometric' })).toBe('unavailable');
    expect(guardRowState({ web: false, can: false, guard: 'plain' })).toBe('unavailable');
    expect(guardRowState({ web: false, can: false, guard: null })).toBe('unavailable');
  });

  it('reads ON and OFF off HOW the credential is held, never off the capability', () => {
    expect(guardRowState({ web: false, can: true, guard: 'biometric' })).toBe('on');
    expect(guardRowState({ web: false, can: true, guard: 'plain' })).toBe('off');
    // No sibling item: the credential really is unguarded, so the row says off.
    expect(guardRowState({ web: false, can: true, guard: null })).toBe('off');
  });
});

describe('the words of the row', () => {
  it('names the method the OS will ask for, per platform', () => {
    expect(guardMethod('ios', es.guard)).toBe(es.guard.methodIos);
    expect(guardMethod('android', es.guard)).toBe(es.guard.methodAndroid);
    expect(guardMethod('ios', en.guard)).toBe(en.guard.methodIos);
  });

  it('labels it «Face ID» on iOS and «biometría» on Android', () => {
    expect(guardRow('off', 'ios', es.guard).label).toBe(es.guard.askIos);
    expect(guardRow('off', 'android', es.guard).label).toBe(es.guard.askAndroid);
  });

  it('offers turning it ON when it is off, and OFF when it is on', () => {
    expect(guardRow('off', 'ios', es.guard)).toMatchObject({
      value: es.guard.off,
      action: es.guard.turnOn,
      on: false,
    });
    expect(guardRow('on', 'ios', es.guard)).toMatchObject({
      value: es.guard.on,
      action: es.guard.turnOff,
      on: true,
    });
  });

  it('offers NOTHING to press where the handset cannot, and says WHY', () => {
    // A button that cannot work is the thing this family of decisions exists to
    // avoid — the same rule `pushRow` follows.
    const row = guardRow('unavailable', 'android', es.guard);
    expect(row.action).toBeNull();
    expect(row.value).toBe(es.guard.unavailable);
    expect(row.explain).toBe(es.guard.unavailableBody);
  });

  it('says the same in English, key for key', () => {
    expect(guardRow('on', 'ios', en.guard)).toMatchObject({
      label: en.guard.askIos,
      value: en.guard.on,
      action: en.guard.turnOff,
    });
  });
});

describe('what the «Desbloquear» screen says', () => {
  it('names the method for a REFUSED prompt, and offers only a retry', () => {
    const line = lockNotice('refused', 'ios', es.guard);

    expect(line.title).toBe(es.guard.lockedTitle);
    expect(line.body).toContain(es.guard.methodIos);
    expect(line.body).not.toContain('{method}');
    expect(line.retry).toBe(es.guard.retry);
    // Offering a second door beside the retry invites somebody to burn a
    // credential over a mistyped passcode.
    expect(line.relink).toBeNull();
  });

  it('swaps the method per platform inside the same sentence', () => {
    expect(lockNotice('refused', 'android', es.guard).body).toContain(es.guard.methodAndroid);
    expect(lockNotice('refused', 'ios', en.guard).body).toContain(en.guard.methodIos);
  });

  it('opens the second door for UNAVAILABLE, which retrying cannot fix', () => {
    const line = lockNotice('unavailable', 'ios', es.guard);

    expect(line.title).toBe(es.guard.unavailableTitle);
    expect(line.body).toBe(es.guard.unavailableExplain);
    expect(line.relink).toBe(es.guard.relink);
    // And the retry stays: the classification of an OS message is a guess about
    // wording, so the cheap way out is never taken away.
    expect(line.retry).toBe(es.guard.retry);
  });

  it('never promises that nothing was lost without saying it', () => {
    // The whole point of this screen: §2.13 — only a 401 or a 403 wipes a phone.
    expect(es.guard.lockedBody).toContain('No se ha borrado nada');
    expect(en.guard.lockedBody).toContain('Nothing has been deleted');
  });
});
