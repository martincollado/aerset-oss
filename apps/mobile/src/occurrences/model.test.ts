// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Occurrence, Term } from './model';
import {
  draftIsComplete,
  emptyDraft,
  linkedFlightLine,
  occurrenceClassTone,
  occurrenceStatusTone,
  reportBody,
  termLabel,
} from './model';
import { nameFor } from './photos';

/**
 * WHAT A REPORT IS, without a screen.
 *
 * The body is the piece that has to be right: `apps/web`'s own form records that
 * its first version invented field names — `occurred_on`, `category`, `severity` —
 * and was a guaranteed 422 with nothing anywhere going red. So the body is
 * measured against `OccurrenceIn`'s names field for field here, where a rename in
 * the contract shows up as a `tsc` error rather than as a refusal in somebody's
 * hand.
 */

function report(over: Partial<Occurrence> = {}): Occurrence {
  return {
    id: 'occ-1',
    identified: true,
    occurred_at: '2026-09-05T18:20:00Z',
    place: 'Playa de Comillas',
    section: 'AIR_OPS',
    section_label: 'Operaciones aéreas',
    occurrence_code: null,
    occurrence_code_text: null,
    occurrence_class: 'INCIDENT',
    flight_phase: null,
    flight_area: null,
    probable_cause: null,
    aircraft_damage: null,
    weather_relevant: null,
    vlos: null,
    operation_category: null,
    status: 'DRAFT',
    narrative_public: null,
    flight_date: null,
    flight_place: null,
    created_at: '2026-09-05T18:25:00Z',
    updated_at: '2026-09-05T18:25:00Z',
    // Both carry a default in Python and neither is optional on the wire, so the
    // fixture states them: a cast to paper over that is exactly what would keep
    // these tests green through a field rename.
    available_acts: [],
    transitions: [],
    ...over,
  };
}

const SECTIONS: Term[] = [
  { value: 'AIR_OPS', label: 'Operaciones aéreas' },
  { value: 'TECHNICAL', label: 'Técnico' },
];

describe('a served vocabulary', () => {
  it('labels a value it knows', () => {
    expect(termLabel(SECTIONS, 'TECHNICAL')).toBe('Técnico');
  });

  it('answers with the RAW value for one it does not, and never a blank', () => {
    // A section this build does not recognise is a list that grew, not a hole —
    // and `INFOSEC` is what somebody transcribes to come and ask about it.
    expect(termLabel(SECTIONS, 'INFOSEC')).toBe('INFOSEC');
  });

  it('tells «the API sent nothing» from «we do not know this value»', () => {
    // `null` in, `null` out: the screen prints its own dash, so a phase the report
    // does not carry does not come out looking like an unrecognised one.
    expect(termLabel(SECTIONS, null)).toBeNull();
    expect(termLabel(undefined, 'AIR_OPS')).toBe('AIR_OPS');
  });
});

describe('the chip tones', () => {
  it('gives `bad` to the two classes the regulation escalates and to no others', () => {
    expect(occurrenceClassTone('ACCIDENT')).toBe('bad');
    expect(occurrenceClassTone('SERIOUS_INCIDENT')).toBe('bad');
    // A wall of coloured pills is how a colour stops meaning one thing.
    expect(occurrenceClassTone('INCIDENT')).toBe('warn');
    expect(occurrenceClassTone('MAJOR_INCIDENT')).toBe('warn');
    expect(occurrenceClassTone('NO_SAFETY_EFFECT')).toBe('ok');
    // «Sin determinar» is the API's own default and a good answer.
    expect(occurrenceClassTone('NOT_DETERMINED')).toBe('neutral');
    expect(occurrenceClassTone(null)).toBe('neutral');
  });

  it('never paints a STATUS as `bad`, because a status is not a verdict', () => {
    expect(occurrenceStatusTone('DRAFT')).toBe('neutral');
    expect(occurrenceStatusTone('OPEN')).toBe('info');
    expect(occurrenceStatusTone('UNDER_REVIEW')).toBe('info');
    expect(occurrenceStatusTone('CLOSED')).toBe('ok');
  });
});

describe('the form', () => {
  const NOW = new Date('2026-09-10T09:15:00.000Z');

  it('starts with the instant of the phone and «sin determinar»', () => {
    const draft = emptyDraft(NOW);
    expect(draft.occurredAt).toBe('2026-09-10T09:15:00.000Z');
    expect(draft.occurrenceClass).toBe('NOT_DETERMINED');
    expect(draft.lat).toBeNull();
    expect(draft.lon).toBeNull();
  });

  it('refuses to send before the four fields the API demands are there', () => {
    const draft = emptyDraft(NOW);
    expect(draftIsComplete(draft)).toBe(false);
    const filled = {
      ...draft,
      place: 'Playa de Comillas',
      title: 'Enlace perdido',
      section: 'AIR_OPS',
      narrativePrivate: 'Se cortó el vídeo dos veces.',
    };
    expect(draftIsComplete(filled)).toBe(true);
    // Whitespace is not a narrative.
    expect(draftIsComplete({ ...filled, narrativePrivate: '   ' })).toBe(false);
    expect(draftIsComplete({ ...filled, section: '' })).toBe(false);
  });

  it('builds the body with the API’s own field names, position included', () => {
    const body = reportBody({
      ...emptyDraft(NOW),
      place: '  Playa de Comillas  ',
      title: 'Enlace perdido',
      section: 'AIR_OPS',
      occurrenceClass: 'INCIDENT',
      narrativePrivate: 'Se cortó el vídeo dos veces.  ',
      narrativePublic: 'Corte de enlace.',
      lat: 43.3861,
      lon: -4.2891,
    });

    expect(body).toMatchObject({
      occurred_at: '2026-09-10T09:15:00.000Z',
      place: 'Playa de Comillas',
      title: 'Enlace perdido',
      section: 'AIR_OPS',
      occurrence_class: 'INCIDENT',
      narrative_private: 'Se cortó el vídeo dos veces.',
      narrative_public: 'Corte de enlace.',
      lat: 43.3861,
      lon: -4.2891,
      // Sending a report is a SECOND gesture with its own transition: a phone that
      // submitted straight to OPEN would ring the handler's bell for something its
      // author has not finished writing.
      status: 'DRAFT',
      reported_to_authority: 'NOT_REPORTED',
      injuries_fatal: 0,
    });
  });

  it('sends an empty shared narrative as NULL and not as an empty string', () => {
    // Those are two different statements. The API's own comment: left empty, the
    // rest of the studio reads NO narrative, which is the correct outcome and not
    // a gap — nothing derives one half from the other.
    const body = reportBody({ ...emptyDraft(NOW), narrativePublic: '   ' });
    expect(body.narrative_public).toBeNull();
  });

  it('omits the position and the flight when there is none, instead of sending nulls', () => {
    const body = reportBody(emptyDraft(NOW));
    expect('lat' in body).toBe(false);
    expect('flight_id' in body).toBe(false);
  });

  it('sends the position only when BOTH halves are there', () => {
    // A latitude with no longitude is not a position, and `OccurrenceIn` validates
    // each one apart — so half of one would be stored as half a fact.
    const body = reportBody({ ...emptyDraft(NOW), lat: 43.3861, lon: null });
    expect('lat' in body).toBe(false);
  });
});

describe('the linked flight on a row', () => {
  it('carries the date and the place, which is the de-identified half', () => {
    expect(
      linkedFlightLine(
        report({ flight_date: '2026-09-05', flight_place: 'Playa de Comillas' }),
        'Vuelo del ',
      ),
    ).toBe('Vuelo del 2026-09-05 · Playa de Comillas');
  });

  it('is null with no flight, so the card paints no line at all', () => {
    expect(linkedFlightLine(report(), 'Vuelo del ')).toBeNull();
  });
});

describe('the name of a picked photograph', () => {
  it('keeps the picker’s stem and gives it the extension of what is SENT', () => {
    // Measured on the simulator: the picker answers with the LIBRARY asset's name
    // (`IMG_0111.heic`) and the phone converts to JPEG before sending, so keeping
    // that extension would put `.heic` on a JPEG — a file the studio would hand to
    // a viewer that then refuses to open it.
    expect(nameFor(0, 'image/jpeg', 'IMG_0042.HEIC')).toBe('IMG_0042.jpg');
    expect(nameFor(0, 'image/png', 'captura.png')).toBe('captura.png');
  });

  it('derives one entirely when the camera gave no name', () => {
    // `expo-image-picker` leaves `fileName` null for an asset straight off the
    // camera, and the API stores whatever arrives — so «adjunto» with no extension
    // would reach the studio as a file nobody can open.
    expect(nameFor(0, 'image/png', null)).toBe('foto-1.png');
    expect(nameFor(2, undefined, null)).toBe('foto-3.jpg');
  });

  it('caps the name at what the column takes', () => {
    expect(nameFor(0, 'image/jpeg', 'x'.repeat(400))).toHaveLength(255);
  });
});
