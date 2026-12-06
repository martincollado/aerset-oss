// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { formatDate } from '@/format';
import type { Shoot } from '@/shoots/model';
import {
  calendarDay,
  clientOnProject,
  type Frame,
  frameMeta,
  frameNumeral,
  type Project,
  shootsOfProject,
  statusTone,
} from './model';

/**
 * The two joins and the two derivations, without a screen.
 *
 * Nothing here is cast: a fixture that lied about `ProjectOut` or `FrameOut`
 * would keep this file green through a field rename, and `tsc` is the only thing
 * watching that shape — the contract guard watches the addresses.
 */

function project(over: Partial<Project> = {}): Project {
  return {
    id: 'p-1',
    slug: 'santander-ciudad',
    title: 'Santander ciudad',
    status: 'PREPRO',
    client_confidential: false,
    created_at: '2026-07-24T08:31:01Z',
    updated_at: '2026-09-09T16:51:31Z',
    ...over,
  };
}

function shoot(over: Partial<Shoot> = {}): Shoot {
  return {
    id: 's-1',
    project_id: 'p-1',
    project_title: 'Santander ciudad',
    location_id: 'loc-1',
    location_name: 'Faro de Cabo Mayor',
    scheduled_date: '2026-09-20',
    status: 'PLANNED',
    is_night: false,
    checklist_items: [],
    crew: [],
    equipment: [],
    equipment_warnings: [],
    connectivity_needs: [],
    mobile_coverage_map: {
      links: [],
      centred: false,
      name: 'Mapa de Servicios de Banda Ancha Móvil 2024',
      publisher: 'Ministerio para la Transformación Digital y de la Función Pública',
      data_as_of: '2024-06-30',
      source_page: 'https://digital.gob.es/',
      measured_on: '2026-09-23',
    },
    permit_requests: [],
    unverified_specs: [],
    created_at: '2026-08-01T00:00:00Z',
    updated_at: '2026-08-01T00:00:00Z',
    ...over,
  };
}

function frame(over: Partial<Frame> = {}): Frame {
  return {
    id: 'f-1',
    position: 1,
    description: 'Plano de apertura sobre la bahía',
    notes: null,
    shot_source: null,
    shot_type: null,
    camera_move: null,
    time_of_day: null,
    altitude_m: null,
    shoot_id: null,
    equipment_id: null,
    has_sketch: false,
    sketch_generated_at: null,
    ...over,
  };
}

describe('a project status', () => {
  it('is NEUTRAL for every one of the six, which is the studio own decision', () => {
    const statuses: components['schemas']['ProjectStatus'][] = [
      'IDEA',
      'PREPRO',
      'SHOOT',
      'POST',
      'DELIVERED',
      'PUBLISHED',
    ];
    for (const status of statuses) {
      expect(statusTone()).toBe('neutral');
      expect(project({ status }).status).toBe(status);
    }
  });
});

describe('who the client of a project is', () => {
  it('is a RECORD when there is an id and a resolved name', () => {
    const answer = clientOnProject(
      project({ client_id: 'c-1', client_name: 'Ayuntamiento de Santander' }),
    );
    expect(answer).toEqual({ kind: 'record', id: 'c-1', name: 'Ayuntamiento de Santander' });
  });

  it('is TEXT for the free text from before migration 0065', () => {
    // Measured as zero rows in local, stg and production on 2026-08-12, which is
    // why this branch is almost never painted — and why it has to exist.
    expect(clientOnProject(project({ client: 'Ayto. Santander' }))).toEqual({
      kind: 'text',
      name: 'Ayto. Santander',
    });
  });

  it('is NONE with nothing written down, which is a legitimate state', () => {
    expect(clientOnProject(project())).toEqual({ kind: 'none' });
  });

  it('does not read a stale name when the id is gone', () => {
    // A row with a name and no id cannot be opened, so it is not a record.
    expect(clientOnProject(project({ client_name: 'Fantasma' }))).toEqual({ kind: 'none' });
  });
});

describe('the shoots of one project', () => {
  const today = '2026-09-10';

  it('keeps only its own and puts what is COMING first', () => {
    const mine = shootsOfProject(
      [
        shoot({ id: 'past', scheduled_date: '2026-05-01' }),
        shoot({ id: 'other', project_id: 'p-2', scheduled_date: '2026-09-20' }),
        shoot({ id: 'soon', scheduled_date: '2026-09-20' }),
        shoot({ id: 'today', scheduled_date: today }),
      ],
      'p-1',
      today,
    );
    // Today belongs to «upcoming»: a shoot on today's date has not happened yet.
    expect(mine.map((row) => row.id)).toEqual(['today', 'soon', 'past']);
  });

  it('orders the past most recent first, which is the diary own direction', () => {
    const mine = shootsOfProject(
      [
        shoot({ id: 'old', scheduled_date: '2026-01-10' }),
        shoot({ id: 'recent', scheduled_date: '2026-08-30' }),
      ],
      'p-1',
      today,
    );
    expect(mine.map((row) => row.id)).toEqual(['recent', 'old']);
  });

  it('answers an empty list for a project with none', () => {
    expect(shootsOfProject([shoot({ project_id: 'p-9' })], 'p-1', today)).toEqual([]);
  });
});

// `projectsOfClient` was tested here and is GONE: `GET /v1/clients/{id}/projects`
// answers `ClientProjectOut` since contract 1.9.0, so `clientes/[id].tsx` asks the
// route instead of filtering the studio's whole register on the phone. Its test
// went with the function rather than being left asserting a join nobody makes.

describe('the meta line of a frame', () => {
  const vocabularies = {
    shot_sources: { dron: 'Dron' },
    shot_types: { general: 'Plano general' },
    camera_moves: { orbita: 'Órbita' },
    times_of_day: { hora_dorada: 'Hora dorada' },
  };
  const metres = (value: number) => `${value} m`;

  it('labels each slug off the WIRE and in the web own order', () => {
    const meta = frameMeta(
      frame({
        shot_source: 'dron',
        shot_type: 'general',
        camera_move: 'orbita',
        altitude_m: 120,
        time_of_day: 'hora_dorada',
      }),
      vocabularies,
      metres,
    );
    expect(meta).toEqual(['Dron', 'Plano general', 'Órbita', '120 m', 'Hora dorada']);
  });

  it('paints a retired slug as ITSELF rather than dropping it', () => {
    // A frame stored with a term that has since been withdrawn is a frame whose
    // point of view somebody still needs to read.
    expect(frameMeta(frame({ shot_type: 'inventado' }), vocabularies, metres)).toEqual([
      'inventado',
    ]);
  });

  it('is empty when the frame says nothing about its shot', () => {
    expect(frameMeta(frame(), vocabularies, metres)).toEqual([]);
  });

  it('keeps a zero altitude, which is a figure and not an absence', () => {
    expect(frameMeta(frame({ altitude_m: 0 }), vocabularies, metres)).toEqual(['0 m']);
  });
});

describe('the calendar day of a timestamp', () => {
  it('cuts an INSTANT down to the day `formatDate` can read', () => {
    // Measured on the simulator on 2026-09-10: without this the card printed
    // `2026-07-24T08:31:01.991383Z` verbatim, because `formatDate` reads three
    // numbers off a `YYYY-MM-DD` and the third came out `NaN`.
    expect(calendarDay('2026-07-24T08:31:01.991383Z')).toBe('2026-07-24');
    expect(formatDate(calendarDay('2026-07-24T08:31:01.991383Z'), 'es')).toBe('24 jul 2026');
  });

  it('leaves a calendar date alone, so one function serves both', () => {
    expect(calendarDay('2026-09-20')).toBe('2026-09-20');
  });

  it('hands back what it cannot read rather than inventing a day', () => {
    expect(calendarDay('mañana')).toBe('mañana');
  });
});

describe('the numeral of a frame', () => {
  it('comes from the stored POSITION and is two digits', () => {
    expect(frameNumeral(1)).toBe('01');
    expect(frameNumeral(7)).toBe('07');
    expect(frameNumeral(12)).toBe('12');
  });
});
