// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  alertedAircraft,
  buzzes,
  connectionAlert,
  currentPhase,
  frequencyView,
  type LiveChecklist,
  type LiveTraffic,
  outsideFrame,
  packedZones,
  phaseTabs,
  phaseView,
  plainAnswer,
  ringAround,
  type ShootLive,
  withMark,
} from './model';

/**
 * The arithmetic «Rodando» does over the wire on the phone (#341). The decisions —
 * the queue, the speech rule, the announcer — are `packages/live-core`'s and are
 * pinned on the web side; what is pinned here is what only the phone computes.
 */

const sample = require('./fixture-sample.json');

const item = (id: string, phase: string, state: 'TODO' | 'DONE') => ({
  id,
  label: id,
  section: 'PREFLIGHT',
  state,
  sort: 1,
  origin: 'OPERATIONAL',
  backing: 'OPERATIONAL',
  source_url: null,
  reviewed_at: null,
  item_key: null,
  moment: null,
  phase,
});

function checklist(rows: { phase: string; items: ReturnType<typeof item>[] }[]): LiveChecklist {
  const all = rows.flatMap((r) => r.items);
  return {
    sentence: '',
    total: all.length,
    ticked: all.filter((i) => i.state === 'DONE').length,
    phases: rows.map((r) => ({
      phase: r.phase,
      items: r.items,
      total: r.items.length,
      ticked: r.items.filter((i) => i.state === 'DONE').length,
    })),
  } as unknown as LiveChecklist;
}

describe('the phase the column opens on', () => {
  const list = checklist([
    { phase: 'before_takeoff', items: [item('a', 'before_takeoff', 'DONE')] },
    { phase: 'in_flight', items: [item('b', 'in_flight', 'TODO')] },
    { phase: 'after_landing', items: [item('c', 'after_landing', 'TODO')] },
  ]);

  it('is the pre-flight before the session starts', () => {
    expect(currentPhase(list, false, null)).toBe('before_takeoff');
  });

  it('is the first phase with something left once it runs', () => {
    expect(currentPhase(list, true, null)).toBe('in_flight');
  });

  it('is the one the pilot chose, whatever is left', () => {
    expect(currentPhase(list, true, 'after_landing')).toBe('after_landing');
  });

  it('lands on «after landing» when everything is done', () => {
    const done = withMark(withMark(list, 'b', 'DONE'), 'c', 'DONE');
    expect(currentPhase(done, true, null)).toBe('after_landing');
  });
});

describe('a phase as the column draws it', () => {
  const list = checklist([
    {
      phase: 'before_takeoff',
      items: [item('a', 'before_takeoff', 'DONE'), item('b', 'before_takeoff', 'TODO')],
    },
  ]);

  it('counts the ticks and names the next item and phase', () => {
    const view = phaseView(list, 'before_takeoff');
    expect(view.ticked).toBe(1);
    expect(view.next?.id).toBe('b');
    expect(view.following).toBe('in_flight');
  });

  it('moves the phase count with a mark', () => {
    const marked = withMark(list, 'b', 'DONE');
    expect(phaseView(marked, 'before_takeoff').ticked).toBe(2);
    expect(marked?.phases[0]?.ticked).toBe(2);
  });

  it('shows «Otras» only when it holds something', () => {
    expect(phaseTabs(list)).toEqual(['before_takeoff', 'in_flight', 'after_landing']);
    const other = checklist([{ phase: 'other', items: [item('z', 'other', 'TODO')] }]);
    expect(phaseTabs(other)).toContain('other');
  });
});

describe('the frequencies', () => {
  it('reads the nearest aerodrome, the tower first, and the VOLMET last', () => {
    const view = frequencyView(sample.live as ShootLive);
    expect(view.icao).toBeTruthy();
    expect(view.rows.length).toBeGreaterThan(0);
    expect(view.rows[view.rows.length - 1]?.label).toBe('VOLMET');
  });

  it('says nothing rather than inventing a row with no answer', () => {
    expect(frequencyView(null)).toEqual({ aerodrome: null, icao: null, tower: null, rows: [] });
  });
});

describe('the alert the client raises when the line goes', () => {
  it('uses the sentence the API served ahead of time', () => {
    const live = {
      ...sample.live,
      client_alerts: [
        {
          key: 'data.connection_lost',
          type: 'data',
          priority: 6,
          severity: 'caution',
          source: 'device',
          message: 'servida',
          reason: 'live.data.connection_lost',
          facts: {},
        },
      ],
    } as ShootLive;
    expect(connectionAlert(live, 'nuestra').message).toBe('servida');
  });

  it('falls back to ours with the same key', () => {
    const own = connectionAlert(null, 'nuestra');
    expect(own.key).toBe('data.connection_lost');
    expect(own.message).toBe('nuestra');
  });
});

describe('traffic on the map', () => {
  const traffic = sample.traffic as LiveTraffic;

  it('finds the aircraft the traffic alert is about', () => {
    const plane = alertedAircraft(traffic, sample.trafficAlert);
    expect(plane?.distance_km).toBe(3);
  });

  it('marks none when the alert is about something else', () => {
    expect(alertedAircraft(traffic, { ...sample.trafficAlert, type: 'wind' })).toBeNull();
  });

  it('counts what falls outside a frame', () => {
    expect(outsideFrame(traffic, 0)).toBe(traffic.aircraft.length);
    expect(outsideFrame(null, 5)).toBe(0);
  });

  it('buzzes for traffic and for wind past advisory, never for light', () => {
    expect(buzzes({ type: 'traffic', severity: 'advisory' })).toBe(true);
    expect(buzzes({ type: 'wind', severity: 'caution' })).toBe(true);
    expect(buzzes({ type: 'wind', severity: 'advisory' })).toBe(false);
    expect(buzzes({ type: 'light', severity: 'warning' })).toBe(false);
  });
});

describe('the reading rings', () => {
  it('closes, and sits at the asked distance', () => {
    const ring = ringAround(43.4686, -3.7656, 5);
    expect(ring[0]).toEqual(ring[ring.length - 1]);
    const north = ring[0] as number[];
    // 5 km north is ~0.045° of latitude.
    expect((north[1] as number) - 43.4686).toBeCloseTo(0.045, 2);
  });
});

describe('the zones the map draws', () => {
  it('keeps only zones with an outline', () => {
    const zones = packedZones({
      zones: [
        { name: 'A', identifier: 'a', kind: 'X', rings: [[[0, 0]]] },
        { name: 'B', identifier: 'b', kind: 'X', rings: [] },
      ],
    } as never);
    expect(zones.map((z) => z.name)).toEqual(['A']);
  });
});

describe('an answer read as text and aloud', () => {
  it('drops Markdown and keeps the words', () => {
    expect(plainAnswer('**8,6 m/s** a 120 m. Ver [ENAIRE](https://x).\n\n- uno\n- dos')).toBe(
      '8,6 m/s a 120 m. Ver ENAIRE.\n\n· uno\n· dos',
    );
  });

  it('leaves a sentence with no Markdown untouched', () => {
    expect(plainAnswer('Rachas de 7,5 m/s.')).toBe('Rachas de 7,5 m/s.');
  });
});

describe('the map frame', () => {
  const { zoomToFit } = require('./LiveMap');
  it('holds the 5 km ring on a phone and zooms in on a tablet', () => {
    expect(zoomToFit(43.47, 210)).toBeLessThan(10.5);
    expect(zoomToFit(43.47, 560)).toBeGreaterThan(11);
  });
});
