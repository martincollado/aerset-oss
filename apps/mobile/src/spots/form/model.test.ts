// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { components } from '@/api/schema';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import {
  ACCESS_MINUTES_MAX,
  draftFromSpot,
  emptyDraft,
  isRetryable,
  readNumber,
  SPOT_PROBLEMS,
  type SpotDraft,
  spotBody,
  toggleTerm,
  VOCABULARY_FIELDS,
  validate,
  videoUrl,
} from './model';

/**
 * THE FORM'S MODEL, with no screen and no client.
 *
 * What this file is FOR, beyond «it composes an object»: that an EDIT cannot
 * null a field it is not looking at, that a video travels as a URL and never as
 * a bare id, that a comma is a decimal separator, and that the body carries
 * every field the generated contract declares — that last one is the guard, and
 * it is the reason the check reads `schema.ts` instead of a list written here.
 */
type Detail = components['schemas']['SpotDetail'];

function spot(overrides: Partial<Detail> = {}): Detail {
  return {
    id: 'sp-1',
    slug: 'mirador-de-liencres',
    name: 'Mirador de Liencres',
    lat: 43.4322,
    lon: -3.9611,
    description: 'Acantilado con vistas',
    notes: 'Aparcar arriba',
    takeoff_lat: 43.4325,
    takeoff_lon: -3.9615,
    takeoff_flags: ['landing_pad'],
    takeoff_notes: 'Explanada de tierra',
    environment: ['costa', 'acantilado'],
    drone_types: ['estabilizado'],
    obstacles: ['ninguno'],
    cautions: ['muy_ventosa'],
    best_time: ['puesta_sol'],
    access_modes: ['coche_y_caminata'],
    access_minutes: 12,
    access_difficulty: 2,
    access_notes: 'Sendero claro',
    video_provider: 'youtube',
    video_id: 'dQw4w9WgXcQ',
    classification: {},
    classified_at: '2026-09-01T10:00:00Z',
    created_at: '2026-09-01T10:00:00Z',
    difficulty: 'libre',
    mine: true,
    rating_avg: 4,
    rating_count: 3,
    verification: 'unverified',
    ...overrides,
  };
}

/** A draft that `validate` clears, so a test can change one thing at a time. */
function ready(overrides: Partial<SpotDraft> = {}): SpotDraft {
  return {
    ...emptyDraft({ lat: 43.4322, lon: -3.9611 }),
    name: 'Mirador de Liencres',
    ...overrides,
  };
}

describe('the body carries the WHOLE model', () => {
  /**
   * The guard of the PUT, and it reads the generated client rather than a list.
   *
   * `SpotIn` is the whole body and not a patch, so a field this composer forgets
   * is a field an edit sets to null — silently, on a row somebody was only
   * fixing a typo in. A hand-written list of keys here would age exactly as
   * quietly as the composer it is meant to watch, so the names come out of
   * `schema.ts`, which is generated from the contract.
   */
  const SCHEMA = join(__dirname, '..', '..', 'api', 'schema.ts');

  function declaredFields(): string[] {
    const source = readFileSync(SCHEMA, 'utf8');
    const start = source.indexOf('        SpotIn: {');
    expect(start).toBeGreaterThan(-1);
    const end = source.indexOf('\n        };', start);
    const block = source.slice(start, end);
    return [...new Set([...block.matchAll(/^\s{12}([a-z_]+)\??:/gm)].map((m) => m[1] as string))];
  }

  it('finds the model at all, because a reader that finds none always passes', () => {
    expect(declaredFields().length).toBeGreaterThan(15);
  });

  it('sends every field SpotIn declares', () => {
    const body = spotBody(draftFromSpot(spot())) as Record<string, unknown>;
    const missing = declaredFields().filter((field) => !(field in body));
    expect(missing).toEqual([]);
  });

  it('invents no field the contract does not declare', () => {
    const declared = new Set(declaredFields());
    const body = spotBody(draftFromSpot(spot())) as Record<string, unknown>;
    expect(Object.keys(body).filter((key) => !declared.has(key))).toEqual([]);
  });
});

describe('an edit does not rewrite what it is not looking at', () => {
  it('seeds every value of the sheet into the draft, so nothing starts empty', () => {
    const body = spotBody(draftFromSpot(spot()));
    expect(body.name).toBe('Mirador de Liencres');
    expect(body.lat).toBe(43.4322);
    expect(body.takeoff_lat).toBe(43.4325);
    expect(body.takeoff_lon).toBe(-3.9615);
    expect(body.takeoff_flags).toEqual(['landing_pad']);
    expect(body.access_minutes).toBe(12);
    expect(body.access_difficulty).toBe(2);
    expect(body.environment).toEqual(['costa', 'acantilado']);
  });

  it('sends the video BACK as a canonical URL and never as the bare id', () => {
    // Eleven characters is YouTube and digits only is Vimeo, so `parse_video`
    // would change the platform of an eleven-digit id sent back naked.
    expect(spotBody(draftFromSpot(spot())).video).toBe(
      'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    );
    expect(videoUrl('vimeo', '12345678901')).toBe('https://vimeo.com/12345678901');
    expect(videoUrl('youtube', '12345678901')).toBe('https://www.youtube.com/watch?v=12345678901');
  });

  it('carries no video when the spot has none, without inventing an address', () => {
    expect(videoUrl(null, null)).toBeNull();
    expect(
      spotBody(draftFromSpot(spot({ video_provider: null, video_id: null }))).video,
    ).toBeNull();
  });

  it('copies the lists instead of aliasing the sheet', () => {
    const sheet = spot();
    const draft = toggleTerm(draftFromSpot(sheet), 'environment', 'playa');
    expect(draft.terms.environment).toEqual(['costa', 'acantilado', 'playa']);
    expect(sheet.environment).toEqual(['costa', 'acantilado']);
  });

  it('reads a spot with no take-off point as having none, never as (0, 0)', () => {
    const draft = draftFromSpot(spot({ takeoff_lat: null, takeoff_lon: null }));
    expect(draft.takeoff).toBeNull();
    const body = spotBody(draft);
    expect(body.takeoff_lat).toBeNull();
    expect(body.takeoff_lon).toBeNull();
  });
});

describe('a typed figure', () => {
  it('accepts the COMMA the Spanish number pad offers', () => {
    expect(readNumber('12,5')).toEqual({ kind: 'number', value: 12.5 });
    expect(readNumber('12.5')).toEqual({ kind: 'number', value: 12.5 });
  });

  it('tells BLANK apart from unreadable, because an optional field may be empty', () => {
    expect(readNumber('')).toEqual({ kind: 'blank' });
    expect(readNumber('   ')).toEqual({ kind: 'blank' });
    expect(readNumber('abc')).toEqual({ kind: 'unreadable' });
  });

  it('leaves the field out of the body when it is blank', () => {
    expect(spotBody(ready()).access_minutes).toBeNull();
  });
});

describe('what the phone refuses without asking', () => {
  it('clears a complete draft', () => {
    expect(validate(ready())).toEqual([]);
  });

  it('needs a name of at least three characters, trimmed', () => {
    expect(validate(ready({ name: '  ab  ' }))).toEqual(['nameTooShort']);
    expect(validate(ready({ name: 'x'.repeat(121) }))).toEqual(['nameTooLong']);
    expect(validate(ready({ name: 'x'.repeat(120) }))).toEqual([]);
  });

  it('needs the POINT, which is the one field the screen exists for', () => {
    expect(validate(ready({ point: null }))).toEqual(['pointRequired']);
  });

  it('refuses an impossible coordinate rather than clamping it', () => {
    expect(validate(ready({ point: { lat: 91, lon: 0 } }))).toEqual(['pointOutOfRange']);
    expect(validate(ready({ takeoff: { lat: 0, lon: 181 } }))).toEqual(['takeoffOutOfRange']);
  });

  it('mirrors the ranges of SpotIn for the two figures', () => {
    expect(validate(ready({ accessMinutes: 'abc' }))).toEqual(['minutesUnreadable']);
    expect(validate(ready({ accessMinutes: '601' }))).toEqual(['minutesOutOfRange']);
    expect(validate(ready({ accessMinutes: '-1' }))).toEqual(['minutesOutOfRange']);
    expect(validate(ready({ accessMinutes: '12,5' }))).toEqual(['minutesOutOfRange']);
    expect(validate(ready({ accessMinutes: String(ACCESS_MINUTES_MAX) }))).toEqual([]);
    expect(validate(ready({ accessDifficulty: 6 }))).toEqual(['difficultyOutOfRange']);
    expect(validate(ready({ accessDifficulty: null }))).toEqual([]);
  });

  it('reports every problem at once, so a form is not fixed one round trip at a time', () => {
    expect(validate(ready({ name: '', point: null, accessMinutes: 'x' }))).toEqual([
      'nameTooShort',
      'pointRequired',
      'minutesUnreadable',
    ]);
  });
});

describe('the seven vocabularies', () => {
  it('names the lists the contract names, and all of them', () => {
    expect([...VOCABULARY_FIELDS].sort()).toEqual([
      'access_modes',
      'best_time',
      'cautions',
      'drone_types',
      'environment',
      'obstacles',
      'takeoff_flags',
    ]);
  });

  it('ticks and un-ticks without touching the other six', () => {
    const one = toggleTerm(emptyDraft(), 'cautions', 'aves');
    expect(one.terms.cautions).toEqual(['aves']);
    expect(one.terms.obstacles).toEqual([]);
    expect(toggleTerm(one, 'cautions', 'aves').terms.cautions).toEqual([]);
  });
});

describe('every problem this model can name has a sentence in both languages', () => {
  // The model answers with KEYS and the catalogue holds the words, so the two
  // can part company with nothing failing: the screen would print nothing where
  // it meant to say what is missing. The cross is over `SPOT_PROBLEMS` rather
  // than over a list written here, so a problem added to the model is what goes
  // red.
  it.each([
    ['es', es],
    ['en', en],
  ])('covers all of them in %s', (_locale, catalogue) => {
    const written = Object.keys(catalogue.spotForm.problems).sort();
    expect(written).toEqual([...SPOT_PROBLEMS].sort());
  });

  it('paints the five rungs of the access scale, in both languages', () => {
    expect(es.spotForm.scale).toHaveLength(5);
    expect(en.spotForm.scale).toHaveLength(5);
  });
});

describe('offering «Reintentar» is a decision and not a reflex', () => {
  // A dead line deserves another attempt by definition; a refusal about the
  // BODY never does — the same body produces the same sentence for as long as
  // somebody keeps pressing.
  it('never offers it over a refusal it can NAME', () => {
    expect(isRetryable('spot.unknown_values')).toBe(false);
    expect(isRetryable('image.only_youtube_or_vimeo')).toBe(false);
    expect(isRetryable('image.video_link_unreadable')).toBe(false);
  });

  it('keeps offering it when there is no key, and when the key is somebody else’s', () => {
    expect(isRetryable(null)).toBe(true);
    expect(isRetryable('quota.exceeded')).toBe(true);
  });
});
