// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import EquipmentSheetScreen from '../../app/(app)/studio/equipo/[id]';
import FleetScreen from '../../app/(app)/studio/equipo/index';

/**
 * EQUIPO AND ITS SHEET, rendered.
 *
 * The seam is the same one `src/flights/screens.test.tsx` opens and it is the only
 * one: `@/api/client`, so the client answers from a table keyed by path. Everything
 * else is real — the real `SessionProvider` (so the credential and the studio's
 * name behave as they do on a phone), the real catalogue, the real kit, the real
 * `equipment/model`. `expo-router` is faked because a screen outside a navigator
 * has no navigation object to ask.
 *
 * A path with NO entry in the table REJECTS, which is what `openapi-fetch` does
 * with no line. A resolved «empty» answer would be a friendlier client than the
 * real one, and that is how a screen ships untested.
 */

type Equipment = components['schemas']['EquipmentOut'];
type Detail = components['schemas']['EquipmentDetailOut'];
type Repair = components['schemas']['RepairOut'];
type Health = components['schemas']['BatteryHealthOut'];
type Hours = components['schemas']['AircraftHours'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockParams: { id?: string } = {};
const mockAnswers: Record<string, () => Promise<Answer>> = {};
/** Every write the screens made: path, and the body they sent. */
const posted: { path: string; body: unknown }[] = [];

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => mockParams,
  };
});

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    POST: (path: string, options?: { body?: unknown }) => {
      posted.push({ path, body: options?.body });
      const answer = mockAnswers[`POST ${path}`];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

/**
 * The fixtures are TYPED against the generated client and never cast: `tsc` is
 * what watches the shape here, so a fixture that lied about `EquipmentOut` would
 * keep these tests green through a field rename.
 */
function kit(over: Partial<Equipment> = {}): Equipment {
  return {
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
    ...over,
  };
}

function detail(over: Partial<Detail> = {}): Detail {
  // `coverage` (issue #281) is what the policies on file say about the unit;
  // this screen does not paint it yet, so the fixture carries the empty answer.
  return {
    ...kit(),
    coverage: { state: 'NONE', as_of: '2026-01-01', policies: [] },
    firmware_seen: [],
    last_firmware: null,
    ...over,
  };
}

function repair(over: Partial<Repair> = {}): Repair {
  return {
    id: 'rp-1',
    equipment_id: 'eq-1',
    reported_on: '2026-05-31',
    failure: 'Hélice partida al aterrizar',
    repaired_by: 'OPERATOR',
    affects_specs: false,
    open: true,
    parts: [],
    created_at: '2026-05-31T10:00:00Z',
    updated_at: '2026-05-31T10:00:00Z',
    ...over,
  };
}

function health(over: Partial<Health> = {}): Health {
  return {
    equipment_id: 'eq-2',
    model: 'Intelligent Flight Battery',
    flights: 12,
    total_minutes: 240,
    cell_deviation_alert: false,
    health_alert: false,
    cell_deviation_threshold_v: 0.09,
    health_threshold_pct: 80,
    series: [],
    ...over,
  };
}

function hours(over: Partial<Hours> = {}): Hours {
  return {
    equipment_id: 'eq-1',
    total_minutes: 125,
    flights: 7,
    from_log_min: 100,
    from_log_flights: 5,
    typed_min: 25,
    service_due: false,
    firmware_seen: [],
    ...over,
  };
}

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  posted.length = 0;
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockParams.id = undefined;
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
});

describe('the fleet', () => {
  it('groups by category in the studio order and counts what is on screen', async () => {
    mockAnswers['/v1/equipment'] = ok([
      // Deliberately out of order: the API sorts by the ENUM and the screen has
      // to put the aircraft first all the same.
      kit({ id: 'eq-2', category: 'BATTERY', brand: 'DJI', model: 'BWX260', serial: 'BAT-9' }),
      kit({ id: 'eq-1', category: 'DRONE_STAB', serial: 'SN-1' }),
      kit({ id: 'eq-3', category: 'CAMERA', brand: 'Sony', model: 'A7S III' }),
    ]);
    await paint(<FleetScreen />);

    await waitFor(() => expect(screen.getByText('Equipo')).toBeTruthy());
    expect(screen.getByText('3 aparatos')).toBeTruthy();
    // Every group's own heading, by the studio's word for it.
    expect(screen.getByText('Dron estabilizado')).toBeTruthy();
    expect(screen.getByText('Batería')).toBeTruthy();
    expect(screen.getByText('Cámara')).toBeTruthy();
    // The serial is on the card because it is what somebody transcribes.
    expect(screen.getByText('SN-1')).toBeTruthy();
    expect(screen.getByText('BAT-9')).toBeTruthy();
    // A category with nothing in it is not painted at all.
    expect(screen.queryByText('Filtro')).toBeNull();
  });

  it('paints the two claims as TWO chips, and never as one', async () => {
    mockAnswers['/v1/equipment'] = ok([kit({ status: 'OPERATIONAL', open_repairs: 1 })]);
    await paint(<FleetScreen />);

    // The status is DECLARED by the operator; the fault is told by the register.
    await waitFor(() => expect(screen.getByText('Operativo')).toBeTruthy());
    expect(screen.getByText('Reparación sin cerrar')).toBeTruthy();
  });

  it('counts the faults in the plural and says the maintenance state apart', async () => {
    mockAnswers['/v1/equipment'] = ok([kit({ status: 'MAINTENANCE', open_repairs: 3 })]);
    await paint(<FleetScreen />);

    await waitFor(() => expect(screen.getByText('Mantenimiento')).toBeTruthy());
    expect(screen.getByText('3 reparaciones sin cerrar')).toBeTruthy();
  });

  it('says the class marking of an aircraft, and asks in grey when nobody confirmed it', async () => {
    mockAnswers['/v1/equipment'] = ok([
      kit({ id: 'eq-1', eas_class: 'C1', class_label_confirmed_at: null }),
      kit({ id: 'eq-2', eas_class: 'C0', class_label_confirmed_at: '2026-02-02T00:00:00Z' }),
      kit({ id: 'eq-3', eas_class: 'LEGACY', class_label_confirmed_at: null }),
    ]);
    await paint(<FleetScreen />);

    await waitFor(() =>
      expect(screen.getByText('marcado C1 · etiqueta sin confirmar')).toBeTruthy(),
    );
    expect(screen.getByText('marcado C0 · etiqueta física confirmada')).toBeTruthy();
    expect(screen.getByText('sin marcado de clase · régimen transitorio')).toBeTruthy();
    // The question only lands on the one that claims a class nobody confirmed.
    expect(screen.getAllByText(/¿Lleva este aparato la etiqueta de clase pegada\?/)).toHaveLength(
      1,
    );
  });

  it('does not talk about a class on something that is not an aircraft', async () => {
    mockAnswers['/v1/equipment'] = ok([kit({ category: 'BATTERY', model: 'BWX260' })]);
    await paint(<FleetScreen />);

    // The brand rides INSIDE the headline, in grey, which is the studio's own
    // treatment of that cell — so what is on screen is the whole name.
    await waitFor(() => expect(screen.getByText('DJI BWX260')).toBeTruthy());
    expect(screen.queryByText(/marcado/)).toBeNull();
  });

  it('says what is missing and where the fleet is registered, with no way out', async () => {
    mockAnswers['/v1/equipment'] = ok([]);
    await paint(<FleetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Todavía no hay ningún aparato dado de alta')).toBeTruthy(),
    );
    // Nothing on this phone can register a piece of kit, so there is no action.
    expect(screen.queryByRole('button', { name: /dar de alta un aparato/i })).toBeNull();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/equipment'] = refused();
    await paint(<FleetScreen />);

    await waitFor(() => expect(screen.getByText('No se ha podido leer el equipo.')).toBeTruthy());
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    await paint(<FleetScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
  });
});

describe('the sheet of one item', () => {
  it('reads the record, the hours and the faults of an aircraft', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(
      detail({ serial: 'SN-1', weight_g: 958, eas_class: 'C1', last_firmware: '01.00.0400' }),
    );
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() => expect(screen.getByText('DJI Mavic 3 Pro')).toBeTruthy());
    // 02 · la ficha
    expect(screen.getByText('SN-1')).toBeTruthy();
    expect(screen.getByText('958 g')).toBeTruthy();
    expect(screen.getByText('Dron estabilizado')).toBeTruthy();
    // 03 · las horas: the total, the flights and the two provenances.
    expect(screen.getByText('2 h 5 min')).toBeTruthy();
    expect(screen.getByText('7')).toBeTruthy();
    expect(screen.getByText('01.00.0400')).toBeTruthy();
    // The numerals continue the screen's own `01` and are computed, not typed.
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 03/)).toBeTruthy();
  });

  it('paints the pending service in RED and the question about it in grey', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail());
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([
      repair({ id: 'rp-9', open: false, closed_on: '2026-06-10' }),
    ]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours({ service_due: true }));
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([
      {
        id: 'mt-1',
        equipment_id: 'eq-1',
        performed_on: '2026-01-15',
        total_minutes_at: 60,
        created_at: '2026-01-15T00:00:00Z',
      },
    ]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Este aparato tiene la revisión pendiente.')).toBeTruthy(),
    );
    // The impediment announces itself; the question does not — it is a question.
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByText(/¿Alguna de esas reparaciones incluyó la revisión\?/)).toBeTruthy();
    expect(screen.getByText('15 ene 2026')).toBeTruthy();
  });

  it('does not ask about the service when every fault predates the last one', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail());
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([
      repair({ id: 'rp-8', open: false, closed_on: '2026-01-02' }),
    ]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours({ service_due: true }));
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([
      {
        id: 'mt-1',
        equipment_id: 'eq-1',
        performed_on: '2026-03-01',
        total_minutes_at: 60,
        created_at: '2026-03-01T00:00:00Z',
      },
    ]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Este aparato tiene la revisión pendiente.')).toBeTruthy(),
    );
    expect(screen.queryByText(/¿Alguna de esas reparaciones incluyó la revisión\?/)).toBeNull();
  });

  it("reads a battery's figures with the two thresholds beside them", async () => {
    mockParams.id = 'eq-2';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(
      detail({ id: 'eq-2', category: 'BATTERY', model: 'BWX260', serial: 'BAT-9' }),
    );
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/battery-health'] = ok(
      health({
        cycles: 143,
        full_capacity_mah: 4_720,
        designed_capacity_mah: 5_000,
        health_pct: 94.4,
        cell_deviation_last_v: 0.052,
        cell_deviation_worst_v: 0.081,
        cell_deviation_trend_v: 0.019,
        max_temperature_c: 41.5,
      }),
    );
    await paint(<EquipmentSheetScreen />);

    await waitFor(() => expect(screen.getByText('143')).toBeTruthy());
    // No thousands separator, and that is Spanish and not a bug: CLDR's
    // `minimumGroupingDigits` for es-ES is 2, so four digits are not grouped.
    // Measured through the real `Intl`, which is the point of not writing the
    // separator by hand.
    expect(screen.getByText('4720 / 5000 mAh')).toBeTruthy();
    expect(screen.getByText('94,4 %')).toBeTruthy();
    // Three decimals, because the threshold is 0,090 V and two would round onto it.
    expect(screen.getByText('0,052 V')).toBeTruthy();
    expect(screen.getByText('0,081 V')).toBeTruthy();
    // The thresholds TRAVEL: the phone carries no copy of either number.
    expect(screen.getByText('umbral: 0,090 V')).toBeTruthy();
    expect(screen.getByText('umbral: 80,0 %')).toBeTruthy();
    // A battery has no hours block and no class marking.
    expect(screen.queryByText('las horas y la revisión')).toBeNull();
  });

  it('warns about a worn pack without forbidding anything', async () => {
    mockParams.id = 'eq-2';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(
      detail({ id: 'eq-2', category: 'BATTERY', model: 'BWX260' }),
    );
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/battery-health'] = ok(
      health({ cycles: 400, health_pct: 71.2, health_alert: true, cell_deviation_alert: true }),
    );
    await paint(<EquipmentSheetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Esta batería ha bajado del umbral de salud.')).toBeTruthy(),
    );
    expect(screen.getByText('La desviación entre celdas ha pasado del umbral.')).toBeTruthy();
    // `warn` and never `bad`: nothing here announces itself as an alert.
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('says a pack has no figures yet instead of painting zeros', async () => {
    mockParams.id = 'eq-2';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(
      detail({ id: 'eq-2', category: 'BATTERY', model: 'BWX260' }),
    );
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/battery-health'] = ok(health());
    await paint(<EquipmentSheetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Todavía no hay cifras de esta batería')).toBeTruthy(),
    );
  });

  it('lists the faults with their state and what was done', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail({ open_repairs: 1 }));
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([
      repair({ id: 'rp-1', open: true, failure: 'Hélice partida al aterrizar' }),
      repair({
        id: 'rp-2',
        open: false,
        closed_on: '2026-04-02',
        reported_on: '2026-04-01',
        failure: 'Gimbal desviado',
        work_done: 'Recalibrado',
        repaired_by: 'WORKSHOP',
        workshop: 'Taller del norte',
        parts: [{ id: 'pt-1', description: 'Cinta plana del gimbal' }],
      }),
    ]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() => expect(screen.getByText('2 averías')).toBeTruthy());
    expect(screen.getByText('Hélice partida al aterrizar')).toBeTruthy();
    expect(screen.getByText('Sin cerrar')).toBeTruthy();
    expect(screen.getByText('Cerrada')).toBeTruthy();
    expect(screen.getByText('Recalibrado')).toBeTruthy();
    expect(screen.getByText('Cinta plana del gimbal')).toBeTruthy();
    expect(screen.getByText('quién: Taller del norte')).toBeTruthy();
  });

  it('says there is no fault on record without calling that a verdict', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail());
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() => expect(screen.getByText('Ninguna avería anotada')).toBeTruthy());
  });

  it('says an item is gone rather than reporting a failure of ours', async () => {
    mockParams.id = 'eq-x';
    mockAnswers['/v1/equipment/{equipment_id}'] = () =>
      Promise.resolve({ error: { detail: 'no' }, response: { status: 404 } });
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() =>
      expect(screen.getByText('Este aparato ya no está en la flota')).toBeTruthy(),
    );
    expect(screen.queryByText('No se ha podido leer la ficha del aparato.')).toBeNull();
  });
});

describe('recording a fault from the field', () => {
  const openTheSheet = async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail());
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    await paint(<EquipmentSheetScreen />);
    await waitFor(() => expect(screen.getByText('Ninguna avería anotada')).toBeTruthy());
  };

  it('posts the body the API demands, and nothing it does not', async () => {
    const user = userEvent.setup();
    await openTheSheet();
    mockAnswers['POST /v1/repairs'] = ok(repair({ id: 'rp-new' }));

    await user.press(screen.getByRole('button', { name: 'dar de alta una avería' }));
    await user.paste(screen.getByLabelText('qué ha fallado'), 'Se ha soltado un brazo');
    await user.press(screen.getByRole('button', { name: 'dar de alta la avería' }));

    await waitFor(() => expect(posted).toHaveLength(1));
    const sent = posted[0];
    if (!sent) throw new Error('nothing was posted');
    const body = sent.body as components['schemas']['RepairIn'];
    expect(sent.path).toBe('/v1/repairs');
    expect(body.equipment_id).toBe('eq-1');
    expect(body.failure).toBe('Se ha soltado un brazo');
    // Empty notes travel as `null` and never as `''`: two different statements.
    expect(body.notes).toBeNull();
    // The two figures the permit engine reads are NOT claimed from here.
    expect(body.affects_specs).toBe(false);
    expect(body.repaired_by).toBe('OPERATOR');
    // Today, off the device's clock.
    expect(body.reported_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('says what is missing before spending a round trip', async () => {
    const user = userEvent.setup();
    await openTheSheet();

    await user.press(screen.getByRole('button', { name: 'dar de alta una avería' }));
    await user.press(screen.getByRole('button', { name: 'dar de alta la avería' }));

    await waitFor(() =>
      expect(screen.getByText('Escribe qué ha fallado antes de darla de alta.')).toBeTruthy(),
    );
    expect(posted).toHaveLength(0);
  });

  it('keeps what was typed when the API refuses it', async () => {
    const user = userEvent.setup();
    await openTheSheet();
    mockAnswers['POST /v1/repairs'] = refused();

    await user.press(screen.getByRole('button', { name: 'dar de alta una avería' }));
    await user.paste(screen.getByLabelText('qué ha fallado'), 'Motor trasero ruidoso');
    await user.press(screen.getByRole('button', { name: 'dar de alta la avería' }));

    await waitFor(() =>
      expect(screen.getByText('No se ha podido dar de alta la avería.')).toBeTruthy(),
    );
    // The form stays open with the text in it: losing it is losing the report.
    expect(screen.getByDisplayValue('Motor trasero ruidoso')).toBeTruthy();
  });

  it('closes a fault only after the question, and cancel comes first', async () => {
    const user = userEvent.setup();
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail({ open_repairs: 1 }));
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([repair({ id: 'rp-1', open: true })]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    mockAnswers['POST /v1/repairs/{repair_id}/close'] = ok(
      repair({ id: 'rp-1', open: false, closed_on: '2026-06-01' }),
    );
    await paint(<EquipmentSheetScreen />);
    await waitFor(() => expect(screen.getByText('Sin cerrar')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: 'cerrar' }));
    // Nothing has been written by asking the question.
    expect(posted).toHaveLength(0);
    expect(screen.getByText(/¿Cerrarla con la fecha de hoy\?/)).toBeTruthy();
    // «Cancelar» is what occupies the place «cerrar» was in.
    expect(screen.getByRole('button', { name: 'cancelar' })).toBeTruthy();

    await user.press(screen.getByRole('button', { name: 'sí, cerrarla' }));
    await waitFor(() => expect(posted).toHaveLength(1));
    const closed = posted[0];
    if (!closed) throw new Error('nothing was posted');
    expect(closed.path).toBe('/v1/repairs/{repair_id}/close');
    expect((closed.body as { closed_on: string }).closed_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('offers no way to close a fault that is already closed', async () => {
    mockParams.id = 'eq-1';
    mockAnswers['/v1/equipment/{equipment_id}'] = ok(detail());
    mockAnswers['/v1/equipment/{equipment_id}/repairs'] = ok([
      repair({ id: 'rp-2', open: false, closed_on: '2026-04-02' }),
    ]);
    mockAnswers['/v1/equipment/{equipment_id}/hours'] = ok(hours());
    mockAnswers['/v1/equipment/{equipment_id}/maintenance'] = ok([]);
    await paint(<EquipmentSheetScreen />);

    await waitFor(() => expect(screen.getByText('Cerrada')).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'cerrar' })).toBeNull();
  });
});
