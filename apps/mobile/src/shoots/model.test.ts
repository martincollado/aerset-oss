// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import {
  briefingBlocks,
  citationMeta,
  daysBetween,
  equipmentName,
  numeral,
  permitSummary,
  pilotsWithoutCompetency,
  type Shoot,
  signer,
  splitDiary,
  statusTone,
} from './model';

/**
 * The diary's arithmetic, with no React and no wire.
 *
 * Everything here is pure and takes «today» as an argument, so the split is
 * measured against a FIXED date instead of against the clock — a test that reads
 * `new Date()` passes today and goes red on some future morning for a reason
 * nobody can reproduce.
 *
 * The fixtures are typed against the GENERATED client and never cast: the contract
 * guard (`apps/api/tests/test_mobile_openapi_client.py`) watches the operations and
 * `tsc` is what watches the SHAPE, so a fixture that lied about `ShootDetailOut`
 * would keep these tests green through a field rename.
 */
type Permit = components['schemas']['PermitRequestOut'];
type Equipment = components['schemas']['EquipmentOut'];
type Crew = components['schemas']['ShootCrewOut'];

const DRONE: Equipment = {
  id: 'eq-1',
  category: 'DRONE_STAB',
  brand: 'DJI',
  model: 'Mavic 3 Pro',
  status: 'OPERATIONAL',
  specs_source: 'CATALOG',
  class_label_confirmed_at: '2026-01-01T00:00:00Z',
  code: '7K2P9QX',
  open_repairs: 0,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  weight_g: 958,
};

function shoot(over: Partial<Shoot> = {}): Shoot {
  return {
    id: 'sh-1',
    project_id: 'pr-1',
    location_id: 'lo-1',
    project_title: 'Santander ciudad',
    location_name: 'La Magdalena',
    scheduled_date: '2026-09-12',
    is_night: false,
    status: 'PLANNED',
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
    unverified_specs: [],
    crew: [],
    permit_requests: [],
    checklist_items: [],
    created_at: '2026-09-01T00:00:00Z',
    updated_at: '2026-09-01T00:00:00Z',
    ...over,
  };
}

function permit(over: Partial<Permit> = {}): Permit {
  return {
    id: 'pe-1',
    rule_code: 'CTR_COORDINATION',
    title: 'Coordinación en CTR',
    authority: 'ENAIRE',
    status: 'PENDING',
    deadline: null,
    submitted_at: null,
    reference: null,
    notes: null,
    unverified_inputs: [],
    ...over,
  };
}

function crew(over: Partial<Crew> = {}): Crew {
  return {
    id: 'cr-1',
    crew_member_id: 'cm-1',
    name: 'Ana Ruiz',
    first_name: 'Ana',
    role: 'PILOT',
    signs: false,
    ...over,
  };
}

describe('splitting the diary at today', () => {
  const today = '2026-09-10';

  it('files today under «Próximos», because that shoot has not happened yet', () => {
    const { upcoming, past } = splitDiary([shoot({ scheduled_date: today })], today);
    expect(upcoming).toHaveLength(1);
    expect(past).toHaveLength(0);
  });

  it('orders what is coming soonest first and what happened most recent first', () => {
    const diary = [
      shoot({ id: 'far', scheduled_date: '2026-10-01' }),
      shoot({ id: 'soon', scheduled_date: '2026-09-12' }),
      shoot({ id: 'old', scheduled_date: '2026-05-01' }),
      shoot({ id: 'recent', scheduled_date: '2026-08-30' }),
    ];
    const { upcoming, past } = splitDiary(diary, today);
    expect(upcoming.map((each) => each.id)).toEqual(['soon', 'far']);
    expect(past.map((each) => each.id)).toEqual(['recent', 'old']);
  });

  it('inside one day the earliest hour wins and a shoot with no hour goes last', () => {
    const diary = [
      shoot({ id: 'none', scheduled_date: today, start_time: null }),
      shoot({ id: 'late', scheduled_date: today, start_time: '18:00:00' }),
      shoot({ id: 'early', scheduled_date: today, start_time: '09:00:00' }),
    ];
    // The SAME order `@/field/today.todaysShoots` chooses, so «Hoy» and this
    // screen cannot disagree about which of two shoots is the first.
    expect(splitDiary(diary, today).upcoming.map((each) => each.id)).toEqual([
      'early',
      'late',
      'none',
    ]);
  });

  it('does not build a Date out of a bare date, so the boundary cannot slip a day', () => {
    // 31 December is the case a `new Date('2026-12-31')` in a zone west of UTC
    // reads as the 30th.
    const { upcoming } = splitDiary([shoot({ scheduled_date: '2026-12-31' })], '2026-12-31');
    expect(upcoming).toHaveLength(1);
  });
});

describe('the two chips of a card', () => {
  const today = '2026-09-10';

  it('paints the five statuses NEUTRAL, which is the register’s own decision', () => {
    expect(statusTone()).toBe('neutral');
  });

  it('says «al día» when the engine calculated no paperwork at all', () => {
    expect(permitSummary(shoot(), today)).toEqual({ kind: 'upToDate', count: 0, tone: 'ok' });
  });

  it('counts what is pending, and «info» is the phone’s word for the web’s accent', () => {
    const summary = permitSummary(
      shoot({ permit_requests: [permit(), permit({ id: 'pe-2' })] }),
      today,
    );
    expect(summary).toEqual({ kind: 'pending', count: 2, tone: 'info' });
  });

  it('an overdue deadline outranks the pending count and turns warn', () => {
    const summary = permitSummary(
      shoot({
        permit_requests: [
          permit({ deadline: '2026-09-01' }),
          permit({ id: 'pe-2', deadline: '2026-12-01' }),
        ],
      }),
      today,
    );
    expect(summary).toEqual({ kind: 'overdue', count: 1, tone: 'warn' });
  });

  it('a submitted request is not pending any more, deadline or no deadline', () => {
    const summary = permitSummary(
      shoot({ permit_requests: [permit({ status: 'SUBMITTED', deadline: '2026-01-01' })] }),
      today,
    );
    expect(summary.kind).toBe('upToDate');
  });
});

describe('the small answers', () => {
  it('numbers a block with two digits, written and not derived from an index', () => {
    expect(numeral(2)).toBe('02');
    expect(numeral(11)).toBe('11');
  });

  it('subtracts calendar positions and never instants', () => {
    expect(daysBetween('2026-09-10', '2026-09-12')).toBe(2);
    expect(daysBetween('2026-09-10', '2026-09-10')).toBe(0);
    expect(daysBetween('2026-09-10', '2026-08-30')).toBe(-11);
    // Across a daylight-saving change: 25 October 2026 in Madrid.
    expect(daysBetween('2026-10-24', '2026-10-26')).toBe(2);
  });

  it('joins brand and model, and a nameless brand leaves no space in front', () => {
    expect(equipmentName(DRONE)).toBe('DJI Mavic 3 Pro');
    expect(equipmentName({ ...DRONE, brand: null })).toBe('Mavic 3 Pro');
  });

  it('finds who signs, and the pilots with no competency on file', () => {
    const roster = [
      crew({ id: 'a', name: 'Ana Ruiz', competency_cert: 'A2-123' }),
      crew({ id: 'b', name: 'Bruno Gil', signs: true }),
      crew({ id: 'c', name: 'Carla Sanz', role: 'OBSERVER' }),
    ];
    expect(signer(roster)?.name).toBe('Bruno Gil');
    expect(pilotsWithoutCompetency(roster).map((each) => each.name)).toEqual(['Bruno Gil']);
  });
});

describe('rendering the briefing without a markdown library', () => {
  it('strips the emphasis markers and keeps the citation markers', () => {
    const blocks = briefingBlocks(
      'Para el vuelo del **2026-09-12** aplica el régimen A3 [5].\n\n' +
        '- **Seguro:** hace falta póliza de RC [3].\n' +
        '- Coordinación con `ENAIRE` [6].',
    );
    expect(blocks.map((block) => block.kind)).toEqual(['paragraph', 'bullet', 'bullet']);
    expect(blocks[0]?.text).toBe('Para el vuelo del 2026-09-12 aplica el régimen A3 [5].');
    expect(blocks[1]?.text).toBe('Seguro: hace falta póliza de RC [3].');
    expect(blocks[2]?.text).toBe('Coordinación con ENAIRE [6].');
  });

  it('reads a heading and a numbered item as what they are', () => {
    const blocks = briefingBlocks('## Requisitos\n1. Registro de operador\n2) Formación A2');
    expect(blocks.map((block) => block.kind)).toEqual(['paragraph', 'bullet', 'bullet']);
    expect(blocks[0]?.text).toBe('Requisitos');
    expect(blocks[1]?.text).toBe('Registro de operador');
  });

  it('leaves an unmatched marker ALONE instead of eating the sentence', () => {
    // A stray asterisk is a cosmetic defect; a regulatory claim altered on its
    // way to the screen is not.
    expect(briefingBlocks('El límite es 120 m ** sobre el terreno')[0]?.text).toBe(
      'El límite es 120 m ** sobre el terreno',
    );
  });

  it('gives every block its own id so the renderer never touches an index', () => {
    // Two paragraphs of a generated answer can repeat word for word.
    const blocks = briefingBlocks('Consulta a ENAIRE.\nConsulta a ENAIRE.');
    expect(blocks).toHaveLength(2);
    expect(new Set(blocks.map((block) => block.id)).size).toBe(2);
  });

  it('drops nothing but blank lines', () => {
    expect(briefingBlocks('\n\n  \n')).toEqual([]);
  });

  it('writes a source line only out of what the citation carries', () => {
    expect(
      citationMeta({
        n: 1,
        source: 'BOE',
        title: 'RD 517/2024',
        url: null,
        doc_type: 'real_decreto',
        vintage: '2024',
      }),
    ).toBe('BOE · real_decreto · 2024');
    expect(
      citationMeta({
        n: 2,
        source: 'AESA',
        title: 'Guía',
        url: null,
        doc_type: null,
        vintage: null,
      }),
    ).toBe('AESA');
  });
});
