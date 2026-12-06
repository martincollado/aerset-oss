// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  aerodromeOf,
  dayOf,
  distributionBars,
  isFlewOn,
  judgedAtHeight,
  labelled,
  photoUrl,
  protectedAreasOf,
  reasonsOf,
  stars,
  videoUrl,
  zonesOf,
} from './sheet';

/**
 * The pure half of the sheet, measured.
 *
 * What this file is FOR, beyond «it returns something»: that a classification bag
 * the API never promised a shape for cannot make a reader throw, that a video
 * address is the WATCH page and not the embed one, and that the histogram is
 * normalised by the tallest bucket — which is the decision that keeps a spot with
 * three reviews from painting three identical slivers.
 */
describe('what a classification says', () => {
  const bag = {
    reasons: ['Zona UAS sobre el punto', '   ', 42],
    zones: [
      {
        name: 'CTR SANTANDER',
        lower: 0,
        lower_reference: 'AGL',
        applies_at_height: true,
      },
      { identifier: 'ES-TMA-01', lower: 305, lower_reference: 'AGL', applies_at_height: false },
      { lower: null, applies_at_height: null },
    ],
    protected_areas: [{ name: 'Marismas de Santoña' }, { name: '' }, 'no-soy-un-objeto'],
    nearest_aerodrome: { name: 'LEXJ', distance_km: 4.2 },
    judged_at_height_m: 120,
  };

  it('keeps the sentences the engine wrote and drops the blanks', () => {
    // A number is a legible reason and an empty string is not one.
    expect(reasonsOf(bag)).toEqual(['Zona UAS sobre el punto', '42']);
  });

  it('falls back to the identifier and leaves a nameless zone NAMELESS', () => {
    const zones = zonesOf(bag);
    expect(zones.map((zone) => zone.name)).toEqual(['CTR SANTANDER', 'ES-TMA-01', '']);
    // The em dash is the screen's job, not this module's: it has a word for it.
    expect(zones[2]?.lower).toBeNull();
  });

  it('tells «checked and ruled out» from «undecidable»', () => {
    // `false` is a FACT — the zone was measured against the open category's
    // ceiling — and `null` is a gap. Folding them would print «fuera de tu
    // alcance legal» over a zone nobody could judge.
    expect(zonesOf(bag).map((zone) => zone.appliesAtHeight)).toEqual([true, false, null]);
  });

  it('reads the aerodrome and its distance, and refuses one with no name', () => {
    expect(aerodromeOf(bag)).toEqual({ name: 'LEXJ', km: 4.2 });
    expect(aerodromeOf({ nearest_aerodrome: { distance_km: 3 } })).toBeNull();
    expect(aerodromeOf({ nearest_aerodrome: { name: 'LEXJ' } })).toEqual({
      name: 'LEXJ',
      km: null,
    });
  });

  it('names the protected areas and skips what is not one', () => {
    expect(protectedAreasOf(bag)).toEqual(['Marismas de Santoña']);
  });

  it('reads the judgement height', () => {
    expect(judgedAtHeight(bag)).toBe(120);
    expect(judgedAtHeight({ judged_at_height_m: 'ciento veinte' })).toBeNull();
  });

  it('answers the EMPTY shape for a bag that is missing or malformed', () => {
    // A spot whose classification failed is the ordinary case, not an error path.
    for (const nothing of [undefined, null, {}, [], 'no', 7]) {
      expect(reasonsOf(nothing)).toEqual([]);
      expect(zonesOf(nothing)).toEqual([]);
      expect(protectedAreasOf(nothing)).toEqual([]);
      expect(aerodromeOf(nothing)).toBeNull();
      expect(judgedAtHeight(nothing)).toBeNull();
    }
  });
});

describe('where the video lives', () => {
  it('builds the WATCH page and never the embed one', () => {
    // An embed URL opened in a system browser is a bare player with no title,
    // no channel and no way back.
    expect(videoUrl('youtube', 'dQw4w9WgXcQ')).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
    expect(videoUrl('vimeo', '76979871')).toBe('https://vimeo.com/76979871');
  });

  it('treats anything that is not vimeo as YouTube, like the web does', () => {
    expect(videoUrl(null, 'abc')).toBe('https://www.youtube.com/watch?v=abc');
  });

  it('answers null with no id, which is the ordinary case', () => {
    expect(videoUrl('youtube', null)).toBeNull();
    expect(videoUrl('youtube', '   ')).toBeNull();
    expect(videoUrl(null, undefined)).toBeNull();
  });
});

describe('the photograph bytes', () => {
  it('is the public address and carries NO size query', () => {
    // `photo_bytes` takes no query parameter at all and always serves the
    // derived WebP, so there is nothing to ask for.
    expect(photoUrl('http://api.test', 'ph-1')).toBe('http://api.test/v1/public/spots/photos/ph-1');
    expect(photoUrl('http://api.test/', 'ph-1')).toBe(
      'http://api.test/v1/public/spots/photos/ph-1',
    );
  });
});

describe('the spread of the reviews', () => {
  it('normalises by the TALLEST bucket and not by the total', () => {
    // Two fives and a three is not the same 4,0 as four fours, and dividing by
    // the total flattens every histogram of a small spot into slivers.
    const bars = distributionBars([
      { stars: 5, count: 2 },
      { stars: 4, count: 0 },
      { stars: 3, count: 1 },
      { stars: 2, count: 0 },
      { stars: 1, count: 0 },
    ]);
    expect(bars.map((bar) => bar.ratio)).toEqual([1, 0, 0.5, 0, 0]);
    expect(bars.map((bar) => bar.stars)).toEqual([5, 4, 3, 2, 1]);
  });

  it('answers an empty list for an empty distribution, never five zeroes', () => {
    // A histogram of nothing is not a histogram: the section says so instead.
    expect(distributionBars([])).toEqual([]);
    expect(distributionBars(null)).toEqual([]);
    expect(distributionBars(undefined)).toEqual([]);
  });

  it('never divides by zero', () => {
    expect(distributionBars([{ stars: 5, count: 0 }])).toEqual([{ stars: 5, count: 0, ratio: 0 }]);
  });

  it('draws the stars and clamps what is out of range', () => {
    expect(stars(3)).toBe('★★★☆☆');
    expect(stars(0)).toBe('☆☆☆☆☆');
    expect(stars(9)).toBe('★★★★★');
  });
});

describe('the day somebody flew', () => {
  it('cuts the tail off an instant', () => {
    expect(dayOf('2026-08-30T10:11:12.000Z')).toBe('2026-08-30');
    expect(dayOf('2026-08-30')).toBe('2026-08-30');
    expect(dayOf(null)).toBeNull();
  });

  it('accepts an EMPTY date, because saying when is optional', () => {
    expect(isFlewOn('')).toBe(true);
    expect(isFlewOn('   ')).toBe(true);
  });

  it('refuses a half-typed date rather than sending it', () => {
    expect(isFlewOn('2026-08')).toBe(false);
    expect(isFlewOn('30/08/2026')).toBe(false);
    expect(isFlewOn('ayer')).toBe(false);
  });

  it('checks the CALENDAR and not only the shape', () => {
    // `2026-02-31` matches the pattern and is not a day.
    expect(isFlewOn('2026-02-31')).toBe(false);
    expect(isFlewOn('2026-13-01')).toBe(false);
    expect(isFlewOn('2026-02-28')).toBe(true);
    expect(isFlewOn('2024-02-29')).toBe(true);
  });
});

describe('the vocabulary labels', () => {
  it('prefers what the panel already translated', () => {
    expect(labelled(['Ideal para puesta de sol'], ['puesta_sol'])).toEqual([
      'Ideal para puesta de sol',
    ]);
  });

  it('falls back to the raw values with their underscores opened', () => {
    // Ugly and legible, which is what the web falls back to as well.
    expect(labelled(undefined, ['puesta_sol', 'dron_estabilizado'])).toEqual([
      'puesta sol',
      'dron estabilizado',
    ]);
    expect(labelled([], ['puesta_sol'])).toEqual(['puesta sol']);
  });
});
