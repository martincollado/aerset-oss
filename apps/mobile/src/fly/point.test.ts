// SPDX-License-Identifier: AGPL-3.0-or-later
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import {
  type AirspaceZone,
  formatPoint,
  hourKey,
  hourNow,
  parsePoint,
  plainText,
  type WeatherForecast,
  weatherSentence,
  weatherTone,
  type ZonesInBox,
  zoneBox,
  zoneClassesByName,
  zoneKindLabel,
  zoneLimits,
  zoneTone,
} from './point';

/**
 * THE PURE HALF OF «VOLAR AQUÍ».
 *
 * The fixtures are the shapes MEASURED against the local API for Santander
 * (43.4623, −3.8100) on 2026-09-10 — four zones on the point, five in the box, and
 * ENAIRE's `message` arriving as HTML — because a fixture invented from the
 * OpenAPI document would have been valid and would not have carried the two things
 * that decided this module's design: the class code missing from the point lookup,
 * and the markup.
 */
function zone(over: Partial<AirspaceZone> = {}): AirspaceZone {
  return {
    name: 'CTR SANTANDER',
    identifier: 'LEXJ_CT',
    kind: 'CTR',
    reasons: 'AIR_TRAFFIC',
    message: null,
    lower: 60,
    lower_reference: 'AGL',
    upper: 305,
    upper_reference: 'AGL',
    ...over,
  };
}

function box(entries: Array<{ name: string; kind: string | null }>): ZonesInBox {
  return {
    available: true,
    truncated: false,
    zones: entries.map((entry) => ({
      name: entry.name,
      rings: [],
      kind: entry.kind,
    })),
    attribution: 'Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial.',
    viewer_url: 'https://drones.enaire.es/',
  };
}

describe('the severity of a zone', () => {
  it('comes from the CLASS of the box answer and not from the point’s `kind`', () => {
    // Measured: the point lookup answers `kind: 'CTR'`, an airspace TYPE. Reading
    // that as a class would tone every zone in Spain grey.
    const classes = zoneClassesByName(box([{ name: 'CTR SANTANDER', kind: 'REQ_AUTHORIZATION' }]));
    expect(zoneTone(zone(), classes)).toBe('bad');
  });

  it('is the web’s own table, class by class', () => {
    const table: Array<[string, string]> = [
      ['PROHIBITED', 'bad'],
      ['REQ_AUTHORIZATION', 'bad'],
      ['RESTRICTED', 'warn'],
      ['REQ_NOTIFICATION', 'warn'],
      ['CONDITIONAL', 'warn'],
      ['INFORMATION', 'info'],
    ];
    for (const [code, tone] of table) {
      const classes = zoneClassesByName(box([{ name: 'Z', kind: code }]));
      expect(zoneTone(zone({ name: 'Z' }), classes)).toBe(tone);
    }
  });

  it('stays NEUTRAL for a class it cannot establish, and never guesses', () => {
    // Not in the box answer at all.
    expect(zoneTone(zone({ name: 'Z' }), zoneClassesByName(null))).toBe('neutral');
    // A class servAIS does not publish today: grey, never one of the three.
    const unknown = zoneClassesByName(box([{ name: 'Z', kind: 'SOMETHING_NEW' }]));
    expect(zoneTone(zone({ name: 'Z' }), unknown)).toBe('neutral');
    // Two polygons of the same name that DISAGREE: no single chip describes both.
    const split = zoneClassesByName(
      box([
        { name: 'Z', kind: 'REQ_AUTHORIZATION' },
        { name: 'Z', kind: 'INFORMATION' },
      ]),
    );
    expect(zoneTone(zone({ name: 'Z' }), split)).toBe('neutral');
  });

  it('folds two polygons that agree, which is the ordinary case', () => {
    // Santander's aerodrome zone comes back twice, one from 0 m and one from 45 m.
    const classes = zoneClassesByName(
      box([
        { name: 'SANTANDER/Seve Ballesteros-Santander', kind: 'REQ_AUTHORIZATION' },
        { name: 'SANTANDER/Seve Ballesteros-Santander', kind: 'REQ_AUTHORIZATION' },
      ]),
    );
    expect(classes.get('SANTANDER/Seve Ballesteros-Santander')).toBe('REQ_AUTHORIZATION');
  });
});

describe('a zone’s limits', () => {
  it('are written the way the studio writes them', () => {
    expect(zoneLimits(zone())).toBe('60–305 m AGL');
  });

  it('are dropped whole with no vertical reference, because they would mean nothing', () => {
    expect(zoneLimits(zone({ lower_reference: null }))).toBeNull();
    expect(zoneLimits(zone({ lower: null }))).toBeNull();
    expect(zoneLimits(zone({ upper: null }))).toBeNull();
  });
});

describe('what a zone demands', () => {
  it('arrives as HTML and is printed with the markup gone and the words intact', () => {
    // Verbatim from the live service for Santander, cut to the first two blocks.
    const message =
      'Se encuentra en la Zona Geográfica de UAS General por razón de la seguridad ' +
      'operacional de <elem>SANTANDER/Seve Ballesteros-Santander</elem>, LEXJ.' +
      '<p><font color="#dc143c">NO permitido el vuelo a drones excepto coordinación.' +
      '</font></p><p>Realice su solicitud a través del contacto indicado.</p>';
    const text = plainText(message);

    // The sentences survive, word for word.
    expect(text).toContain('NO permitido el vuelo a drones excepto coordinación.');
    expect(text).toContain('Realice su solicitud a través del contacto indicado.');
    expect(text).toContain('SANTANDER/Seve Ballesteros-Santander, LEXJ.');
    // And not one tag reaches a `<Text>`.
    expect(text).not.toMatch(/[<>]/);
    // The blocks become the reading order they were.
    expect(text.split('\n')).toHaveLength(3);
  });

  it('decodes the entities this source uses and leaves the rest alone', () => {
    expect(plainText('a&nbsp;b &amp; c &#183; d')).toBe('a b & c · d');
    expect(plainText('<p>&unknownentity;</p>')).toBe('&unknownentity;');
  });

  it('is empty for an empty field, so nothing is painted', () => {
    expect(plainText(null)).toBe('');
    expect(plainText('<p></p>')).toBe('');
  });
});

describe('the weather verdict', () => {
  it('reads the API’s `worst` and never re-derives it', () => {
    const words = { stop: 'STOP', caution: 'CAUTION', clear: 'CLEAR' };
    expect(weatherSentence('STOP', words)).toBe('STOP');
    expect(weatherSentence('CAUTION', words)).toBe('CAUTION');
    // `null` means nothing crossed a threshold — NOT that the flight is safe.
    expect(weatherSentence(null, words)).toBe('CLEAR');
  });

  it('tones a stop `bad`, a caution `warn` and a clear window `ok`', () => {
    expect(weatherTone('STOP')).toBe('bad');
    expect(weatherTone('CAUTION')).toBe('warn');
    expect(weatherTone(null)).toBe('ok');
    // A severity the engine grows tomorrow must not come out as a stop.
    expect(weatherTone('INFO')).toBe('ok');
  });
});

describe('the hour that is asked for and read back', () => {
  it('is the phone’s own local date and hour', () => {
    // Local, deliberately: `timezone=auto` answers in the coordinate's zone, and
    // for a point in Spain that is the phone's. Built with local parts so the test
    // does not depend on the runner's zone.
    const now = new Date(2026, 8, 10, 7, 42, 0);
    expect(hourKey(now)).toEqual({ date: '2026-09-10', hour: '07:00' });
  });

  it('finds that hour’s row, and answers null when the series does not reach it', () => {
    const forecast = {
      available: true,
      lat: 43.4623,
      lon: -3.81,
      days: [],
      hours: [
        {
          time: '2026-09-10T07:00',
          date: '2026-09-10',
          hour: '07:00',
          wind_ms: 1.08,
          gusts_ms: 1.9,
          precipitation_probability: 0,
          visibility_m: 33580,
          temperature_c: 18.3,
          worst: null,
          daylight: false,
        },
      ],
    } as unknown as WeatherForecast;
    expect(hourNow(forecast, { date: '2026-09-10', hour: '07:00' })?.wind_ms).toBe(1.08);
    expect(hourNow(forecast, { date: '2026-09-10', hour: '23:00' })).toBeNull();
    expect(hourNow(null, { date: '2026-09-10', hour: '07:00' })).toBeNull();
  });
});

describe('the coordinates', () => {
  it('are printed with a POINT, because they are transcribed and not read', () => {
    expect(formatPoint(43.4623, -3.81)).toBe('43.46230, -3.81000');
  });

  it('are read whichever way somebody writes them', () => {
    expect(parsePoint('43.4623, -3.8100')).toEqual({ lat: 43.4623, lon: -3.81 });
    expect(parsePoint('43.4623 -3.8100')).toEqual({ lat: 43.4623, lon: -3.81 });
    expect(parsePoint('43.4623; -3.8100')).toEqual({ lat: 43.4623, lon: -3.81 });
    // The Spanish decimal separator, where it cannot be the pair separator.
    expect(parsePoint('43,4623 -3,8100')).toEqual({ lat: 43.4623, lon: -3.81 });
  });

  it('are refused rather than clamped when they are not on the globe', () => {
    // A latitude of 91 is a typo, and a point that is not where somebody stands is
    // the one answer this field must not produce.
    expect(parsePoint('91, -3.81')).toBeNull();
    expect(parsePoint('43.46, 181')).toBeNull();
    expect(parsePoint('43.46')).toBeNull();
    expect(parsePoint('aquí mismo')).toBeNull();
    expect(parsePoint('')).toBeNull();
  });
});

describe('the box the zone lookup is asked for', () => {
  it('is small, centred and far under the route’s own cap', () => {
    const at = zoneBox(43.4623, -3.81);
    expect(at.north - at.south).toBeCloseTo(0.05, 10);
    expect(at.east - at.west).toBeCloseTo(0.05, 10);
    expect(at.north).toBeGreaterThan(43.4623);
    expect(at.south).toBeLessThan(43.4623);
  });

  it('is clamped at the poles, because the route validates the range', () => {
    expect(zoneBox(89.99, 179.99).north).toBe(90);
    expect(zoneBox(-89.99, -179.99).south).toBe(-90);
  });
});

describe("zoneKindLabel · ENAIRE's zone type in the reader's language", () => {
  it('names «Aeródromo» from the catalogue, in both languages', () => {
    expect(zoneKindLabel('Aeródromo', en.fly)).toBe('Aerodrome');
    expect(zoneKindLabel('Aeródromo', es.fly)).toBe('Aeródromo');
    expect(zoneKindLabel(' AERÓDROMO ', en.fly)).toBe('Aerodrome');
  });

  it('lets an acronym or an unknown type through as ENAIRE wrote it', () => {
    for (const kind of ['CTR', 'TMA', 'ATZ', 'Helipuerto']) {
      expect(zoneKindLabel(kind, en.fly)).toBe(kind);
    }
  });

  it("keeps the airspace source line in the reader's language", () => {
    expect(en.fly.airspaceSource).not.toMatch(/[áéíóúñ]|Zonas|palabra/i);
    expect(es.fly.airspaceSource).toBe(
      'Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial.',
    );
  });
});
