// SPDX-License-Identifier: AGPL-3.0-or-later
import { es } from '@/i18n/es';
import { isBillingNotice, KINDS, kindKicker, phoneRoute, relativeTime, studioUrl } from './feed';

/**
 * The bell's arithmetic. Pure, so this is where the decisions live rather than in
 * an assertion about a rendered row.
 */

describe('which section a notice is about', () => {
  it('names the eleven the product writes, in the studio’s own words', () => {
    expect(kindKicker('FLIGHT_IMPORT', es.notices)).toEqual({
      text: 'Libro de vuelo',
      code: false,
    });
    expect(kindKicker('OCCURRENCE', es.notices).text).toBe('Incidencias');
    // The two about money share one word, exactly as the studio's inbox does.
    expect(kindKicker('TRIAL_ENDING', es.notices).text).toBe(
      kindKicker('PAYMENT_FAILED', es.notices).text,
    );
  });

  it('prints an UNKNOWN kind ITSELF rather than swallowing it', () => {
    // The last resort, and the right one: a bell that hid a warning would be worse
    // than one showing a wire value. `code` is what puts it in the monospace.
    expect(kindKicker('AN_UNKNOWN_KIND', es.notices)).toEqual({
      text: 'AN_UNKNOWN_KIND',
      code: true,
    });
  });

  it('has an entry for every kind the studio’s inbox has', () => {
    // The two surfaces are crossed against the CODE by
    // `test_notice_kinds_are_named.py`; this is the cheap half, here, so a key
    // added to one of the two maps and not the other fails in the mobile suite as
    // well as in the Python one.
    // TWELVE since migration 0136: `ANNOUNCEMENT`, the panel's broadcast, is the
    // first kind a PERSON writes on purpose. The number is a literal on purpose —
    // it is what makes somebody notice a map that grew on one side only — and when
    // it moves, both maps and the Python sweep move with it.
    expect(Object.keys(KINDS).length).toBe(12);
    for (const field of Object.values(KINDS)) {
      expect(typeof es.notices.kinds[field]).toBe('string');
    }
  });
});

describe('how long ago', () => {
  const now = Date.parse('2026-09-10T12:00:00Z');
  const ago = (ms: number) => relativeTime(new Date(now - ms).toISOString(), es.notices, now);

  it('says «ahora mismo» under a minute, and never «hace 0 min»', () => {
    expect(ago(0)).toBe('ahora mismo');
    expect(ago(59_000)).toBe('ahora mismo');
  });

  it('counts in minutes, hours and days', () => {
    expect(ago(5 * 60_000)).toBe('hace 5 min');
    expect(ago(3 * 3_600_000)).toBe('hace 3 h');
    expect(ago(2 * 86_400_000)).toBe('hace 2 d');
  });

  it('stops being relative after a week and shows the date', () => {
    // «hace 34 d» is a number nobody converts into a day. The stamp is ISO and not
    // localised: it is a figure an operator transcribes.
    expect(ago(34 * 86_400_000)).toBe('2026-08-07');
  });

  it('reads a clock out of step as «ahora mismo» and never as a negative', () => {
    expect(relativeTime(new Date(now + 60_000).toISOString(), es.notices, now)).toBe('ahora mismo');
  });

  it('answers a dash to something that is not a date', () => {
    expect(relativeTime('mañana', es.notices, now)).toBe('—');
  });
});

describe('what a tap can actually do', () => {
  it('opens the logbook, one flight of it, and the field checklist', () => {
    expect(phoneRoute('/studio/vuelos')).toBe('/(app)/flights');
    expect(phoneRoute('/studio/vuelos/0198f2aa-0000-7000-8000-000000000001')).toBe(
      '/(app)/flights/0198f2aa-0000-7000-8000-000000000001',
    );
    expect(phoneRoute('/studio/rodajes')).toBe('/(app)/field');
  });

  it('ignores a query string and a trailing slash', () => {
    expect(phoneRoute('/studio/vuelos/?desde=2026-01-01')).toBe('/(app)/flights');
    expect(phoneRoute('/studio/vuelos#tabla')).toBe('/(app)/flights');
  });

  it('refuses everything else, which is most of the studio', () => {
    // Refusing is the POINT: a tap that navigates nowhere is worse than one that
    // says «esto vive en el estudio» and offers the address.
    for (const href of [
      '/studio/notificaciones',
      '/studio/documentos/1',
      '/studio/bolsa',
      // A specific shoot: `/(app)/field` shows TODAY's, so this would land on the
      // wrong list, which is a link to nowhere with an extra step.
      '/studio/rodajes/0198f2aa-0000-7000-8000-000000000002',
      null,
      undefined,
      '',
    ]) {
      expect(phoneRoute(href)).toBeNull();
    }
  });
});

describe('the studio’s address', () => {
  const declared = process.env.EXPO_PUBLIC_STUDIO_URL;
  afterEach(() => {
    if (declared === undefined) delete process.env.EXPO_PUBLIC_STUDIO_URL;
    else process.env.EXPO_PUBLIC_STUDIO_URL = declared;
  });

  it('is empty when nobody said, so no button is offered', () => {
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
    expect(studioUrl('/studio/documentos')).toBe('');
  });

  it('joins the base and the path without doubling the slash', () => {
    process.env.EXPO_PUBLIC_STUDIO_URL = 'https://aerset.test/';
    expect(studioUrl('/studio/documentos')).toBe('https://aerset.test/studio/documentos');
    expect(studioUrl('studio/documentos')).toBe('https://aerset.test/studio/documentos');
  });
});

describe('what the phone never draws', () => {
  // Build 5: a notice about PAYING carries a price and points at the billing
  // page — App Store 3.1.1 / Google Play payments keep both out of an app.
  it('recognises the two notices about money, and only those', () => {
    expect(isBillingNotice('TRIAL_ENDING')).toBe(true);
    expect(isBillingNotice('PAYMENT_FAILED')).toBe(true);
    for (const kind of Object.keys(KINDS).filter(
      (k) => k !== 'TRIAL_ENDING' && k !== 'PAYMENT_FAILED',
    )) {
      expect(isBillingNotice(kind)).toBe(false);
    }
    expect(isBillingNotice('SOMETHING_NEW')).toBe(false);
  });
});
