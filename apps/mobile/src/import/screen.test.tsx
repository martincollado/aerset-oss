// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import ImportScreen from '../../app/(app)/flights/import';
import { PENDING_KEY } from './pending';

/**
 * THE IMPORT SCREEN, rendered.
 *
 * ## Where this file lives, and why it is not next to the screen
 *
 * `jest.config.js` matches `src/**` only, and `src/ui/safe-area.test.ts` walks
 * every `.tsx` under `app/` demanding it import `Screen` from the kit — so a test
 * file placed beside the screen would be read as a screen and go red. Same reason
 * `src/flights/screens.test.tsx` lives where it does; the screen is imported by
 * relative path, which is the same tree either way.
 *
 * ## What is faked, and it is three seams
 *
 * `@/api/client`, so the typed client answers from a table — the shape the logbook
 * screens already use. `expo-document-picker`, because a system view cannot be
 * driven. And `@react-native-async-storage/async-storage`, with the vendor's own
 * jest double, which is what makes the RESUME path testable: the pending list is
 * written and read through it.
 *
 * Everything else is real: the real `SessionProvider` (so the credential and the
 * studio's name behave as on a phone), the real catalogue, the real kit, the real
 * `src/import/*`.
 */
type Job = components['schemas']['FlightImportJobOut'];
type Equipment = components['schemas']['EquipmentOut'];
type Flight = components['schemas']['FlightOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockPick = jest.fn();
/** Path → what the client answers. A path with no entry rejects, i.e. no line. */
const mockGet: Record<string, () => Promise<Answer>> = {};
const mockPost: Record<string, (init: unknown) => Promise<Answer>> = {};
/** Every POST the screen made, so a body can be asserted rather than a call count. */
const posted: { path: string; init: unknown }[] = [];

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
  };
});

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: (...args: unknown[]) => mockPick(...args),
}));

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
  refusalText: (error: unknown, fallback: string) => {
    if (error && typeof error === 'object' && 'detail' in error) {
      const detail = (error as { detail?: unknown }).detail;
      if (typeof detail === 'string' && detail) return detail;
    }
    return fallback;
  },
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockGet[path];
      // No entry means a TRANSPORT failure, which is what `openapi-fetch` does
      // with no line: it REJECTS. A resolved «empty» answer would be a friendlier
      // client than the real one, and that is how a screen ships untested.
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    POST: (path: string, init: unknown) => {
      posted.push({ path, init });
      const answer = mockPost[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(init);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

/** The confirm's own `init`, asserted to exist: a body read off `undefined` would
 *  fail with the wrong sentence, and «no confirm was sent» is its own finding. */
function confirmCall(): unknown {
  const call = posted.find((entry) => entry.path === '/v1/flights/import/{job_id}/confirm');
  expect(call).toBeDefined();
  return (call as { init: unknown }).init;
}

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

const DRONE: Equipment = {
  id: 'eq-1',
  category: 'DRONE_STAB',
  brand: 'DJI',
  model: 'Mini 3 Pro',
  status: 'OPERATIONAL',
  specs_source: 'CATALOG',
  class_label_confirmed_at: '2026-01-01T00:00:00Z',
  code: '7K2P9QX',
  open_repairs: 0,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

/** A battery, so the fleet filter has something legitimate to leave out. */
const BATTERY: Equipment = { ...DRONE, id: 'eq-2', category: 'BATTERY', model: 'Intelligent Pack' };

const PROPOSAL = {
  source: 'DJI',
  flown_on: '2026-05-31',
  start_time: '12:30:00',
  end_time: '12:48:00',
  duration_min: 18,
  place: 'Santander (Cantabria)',
  times_zone: 'Europe/Madrid',
  aircraft_name: 'Mini 3 Pro',
  equipment_id: 'eq-1',
  track_points: 118,
  polyline: 'abc',
};

function job(over: Partial<Job> = {}): Job {
  return { job_id: 'job-1', status: 'queued', battery_in_inventory: false, ...over };
}

function flight(): Flight {
  return {
    id: 'fl-9',
    equipment_id: 'eq-1',
    flown_on: '2026-05-31',
    duration_min: 18,
    activity: null,
    created_at: '2026-06-01T00:00:00Z',
    end_time: null,
    has_telemetry: true,
    location_id: null,
    notes: null,
    pilot_name: null,
    place: 'Santander (Cantabria)',
    shoot_id: null,
    start_time: null,
  };
}

/** The 393 pt phone this kit is composed for, so the header can ask for insets. */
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

/** What the picker answers when somebody chooses these files. */
function picks(...files: { name: string; size?: number }[]) {
  mockPick.mockResolvedValueOnce({
    canceled: false,
    assets: files.map((file) => ({
      uri: `file:///cache/${file.name}`,
      name: file.name,
      size: file.size,
      mimeType: 'text/plain',
    })),
  });
}

beforeEach(async () => {
  const AsyncStorage = require('@react-native-async-storage/async-storage');
  await AsyncStorage.clear();
  for (const key of Object.keys(mockGet)) delete mockGet[key];
  for (const key of Object.keys(mockPost)) delete mockPost[key];
  posted.length = 0;
  mockGet['/v1/tenant'] = ok(STUDIO);
  mockGet['/v1/equipment'] = ok([DRONE, BATTERY]);
  mockPick.mockReset();
  mockRouter.push.mockClear();
});

describe('choosing the files', () => {
  it('lists what was picked with its size, and sends NOTHING yet', async () => {
    picks({ name: 'DJIFlightRecord_2026-05-31.txt', size: 41_000 });
    await paint(<ImportScreen />);

    await waitFor(() => expect(screen.getByText('Importar un registro')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /elegir ficheros/i }));

    await waitFor(() => expect(screen.getByText('DJIFlightRecord_2026-05-31.txt')).toBeTruthy());
    expect(screen.getByText('41,0 kB')).toBeTruthy();
    expect(screen.getByText(/1 registro elegido/)).toBeTruthy();
    // «Elegir no es mandar» (DESIGN.md): the upload is a second gesture.
    expect(posted).toHaveLength(0);
    expect(screen.getByRole('button', { name: /subir el registro/i })).toBeTruthy();
  });

  it('takes a file off the list without touching the others', async () => {
    picks({ name: 'uno.txt', size: 1000 }, { name: 'dos.txt', size: 2000 });
    await paint(<ImportScreen />);
    await userEvent.press(screen.getByRole('button', { name: /elegir ficheros/i }));
    await waitFor(() => expect(screen.getByText(/2 registros elegidos/)).toBeTruthy());

    // `noUncheckedIndexedAccess`, so the first row is asserted before it is used
    // — a test that pressed `undefined` would fail with the wrong sentence.
    const removals = screen.getAllByRole('button', { name: /quitar/i });
    expect(removals).toHaveLength(2);
    await userEvent.press(removals[0] as Parameters<typeof userEvent.press>[0]);

    await waitFor(() => expect(screen.queryByText('uno.txt')).toBeNull());
    expect(screen.getByText('dos.txt')).toBeTruthy();
  });

  it('says how to reach the folder on THIS phone, under the picker', async () => {
    await paint(<ImportScreen />);
    await waitFor(() =>
      expect(screen.getByText('Cómo llegar al registro en este teléfono')).toBeTruthy(),
    );
    // `jest-expo` reports ios for this project, and the door there is the picker
    // opened on the Files app's own DJI Fly folder.
    expect(screen.getByText(/FlightRecords/)).toBeTruthy();
  });
});

describe('uploading and reading', () => {
  it('turns the batch into one card per job and starts polling', async () => {
    picks({ name: 'uno.txt', size: 1000 });
    mockPost['/v1/flights/import/batch'] = ok({
      results: [{ filename: 'uno.txt', kind: 'queued', job: job() }],
      queued: 1,
      proposals: 0,
      refused: 0,
    });
    mockGet['/v1/flights/import'] = ok({ jobs: [job({ status: 'running' })] });

    await paint(<ImportScreen />);
    await userEvent.press(screen.getByRole('button', { name: /elegir ficheros/i }));
    await waitFor(() => expect(screen.getByText('uno.txt')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /subir el registro/i }));

    await waitFor(() => expect(screen.getByText('en cola')).toBeTruthy());
    // The file leaves the picked list once it has a verdict: «lo publicado y lo
    // que estoy a punto de mandar van en columnas distintas».
    expect(screen.queryByRole('button', { name: /subir el registro/i })).toBeNull();
    expect(screen.getByText(/Puedes salir/)).toBeTruthy();
  });

  it('reaches «propuesta lista» and shows what the record measured', async () => {
    mockGet['/v1/flights/import'] = ok({ jobs: [job({ status: 'done', proposal: PROPOSAL })] });
    const AsyncStorage = require('@react-native-async-storage/async-storage');
    await AsyncStorage.setItem(
      PENDING_KEY,
      JSON.stringify([{ jobId: 'job-1', filename: 'uno.txt', at: '2026-09-10T09:00:00.000Z' }]),
    );

    await paint(<ImportScreen />);

    await waitFor(() => expect(screen.getByText('propuesta lista')).toBeTruthy());
    expect(screen.getByText('31 may 2026')).toBeTruthy();
    expect(screen.getByText('12:30 – 12:48')).toBeTruthy();
    expect(screen.getByText('18 min')).toBeTruthy();
    expect(screen.getByText('Santander (Cantabria)')).toBeTruthy();
    expect(screen.getByText('118')).toBeTruthy();
    // The aircraft came matched by serial, so it is SAID and never re-asked.
    expect(screen.getByText('Encontrada por su número de serie')).toBeTruthy();
    expect(screen.queryByText('Elige la aeronave')).toBeNull();
    expect(screen.getByText(/hora local del despegue \(Europe\/Madrid/)).toBeTruthy();
  });

  it('resumes from storage and counts what is waiting to be confirmed', async () => {
    const AsyncStorage = require('@react-native-async-storage/async-storage');
    await AsyncStorage.setItem(
      PENDING_KEY,
      JSON.stringify([
        { jobId: 'job-1', filename: 'uno.txt', at: '2026-09-10T09:00:00.000Z' },
        { jobId: 'job-2', filename: 'dos.txt', at: '2026-09-10T09:01:00.000Z' },
      ]),
    );
    mockGet['/v1/flights/import'] = ok({
      jobs: [
        job({ job_id: 'job-1', status: 'done', proposal: PROPOSAL }),
        job({ job_id: 'job-2', status: 'done', proposal: PROPOSAL }),
      ],
    });

    await paint(<ImportScreen />);

    // Reopening the screen is what this whole storage exists for: the proposals
    // are on the server and nothing on the phone was holding their ids.
    await waitFor(() => expect(screen.getByText(/2 propuestas sin confirmar/)).toBeTruthy());
    expect(screen.getByText('uno.txt')).toBeTruthy();
    expect(screen.getByText('dos.txt')).toBeTruthy();
  });

  it('shows the API’s own sentence when a read failed', async () => {
    const AsyncStorage = require('@react-native-async-storage/async-storage');
    await AsyncStorage.setItem(
      PENDING_KEY,
      JSON.stringify([{ jobId: 'job-1', filename: 'roto.txt', at: '2026-09-10T09:00:00.000Z' }]),
    );
    mockGet['/v1/flights/import'] = ok({
      jobs: [
        job({
          status: 'failed',
          error_code: 'dji.unsupported_version',
          error_message: 'Este registro es de una versión del formato de DJI que no sabemos leer.',
        }),
      ],
    });

    await paint(<ImportScreen />);

    await waitFor(() => expect(screen.getByText('no se ha podido leer')).toBeTruthy());
    // Composed by the API in the reader's language; the phone SHOWS it.
    expect(
      screen.getByText('Este registro es de una versión del formato de DJI que no sabemos leer.'),
    ).toBeTruthy();
  });

  it('links a duplicate to the flight it already became', async () => {
    const AsyncStorage = require('@react-native-async-storage/async-storage');
    await AsyncStorage.setItem(
      PENDING_KEY,
      JSON.stringify([
        { jobId: 'job-1', filename: 'otra-vez.txt', at: '2026-09-10T09:00:00.000Z' },
      ]),
    );
    mockGet['/v1/flights/import'] = ok({
      jobs: [job({ status: 'duplicate', flight_id: 'fl-7' })],
    });

    await paint(<ImportScreen />);

    await waitFor(() => expect(screen.getByText('ya estaba importado')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /ver el vuelo/i }));
    // A link and never a dead end, which is the whole reason 0106 publishes it.
    expect(mockRouter.push).toHaveBeenCalledWith('/(app)/flights/fl-7');
  });

  it('says a per-file refusal without sinking the rest of the batch', async () => {
    picks({ name: 'bueno.txt', size: 1000 }, { name: 'malo.csv', size: 30 });
    mockPost['/v1/flights/import/batch'] = ok({
      results: [
        { filename: 'bueno.txt', kind: 'queued', job: job() },
        {
          filename: 'malo.csv',
          kind: 'refused',
          error_code: 'flight_log.unreadable',
          error_message: 'No reconocemos las columnas de este CSV.',
        },
      ],
      queued: 1,
      proposals: 0,
      refused: 1,
    });
    mockGet['/v1/flights/import'] = ok({ jobs: [job()] });

    await paint(<ImportScreen />);
    await userEvent.press(screen.getByRole('button', { name: /elegir ficheros/i }));
    await waitFor(() => expect(screen.getByText(/2 registros elegidos/)).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /subir los registros/i }));

    await waitFor(() =>
      expect(screen.getByText('No reconocemos las columnas de este CSV.')).toBeTruthy(),
    );
    // The good one is queued and nobody has to upload it again.
    expect(screen.getByText('en cola')).toBeTruthy();
  });

  it('with no line at all keeps the files somebody just picked', async () => {
    picks({ name: 'uno.txt', size: 1000 });
    // No entry for the batch route: the client rejects, which is what no line
    // looks like out of `openapi-fetch`.
    await paint(<ImportScreen />);
    await userEvent.press(screen.getByRole('button', { name: /elegir ficheros/i }));
    await waitFor(() => expect(screen.getByText('uno.txt')).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /subir el registro/i }));

    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
    // Losing them would mean walking back into the Files app for nothing.
    expect(screen.getByText('uno.txt')).toBeTruthy();
    expect(screen.getByRole('button', { name: /subir el registro/i })).toBeTruthy();
  });
});

describe('confirming a proposal', () => {
  async function paintDone(proposal: Record<string, unknown>) {
    const AsyncStorage = require('@react-native-async-storage/async-storage');
    await AsyncStorage.setItem(
      PENDING_KEY,
      JSON.stringify([{ jobId: 'job-1', filename: 'uno.txt', at: '2026-09-10T09:00:00.000Z' }]),
    );
    mockGet['/v1/flights/import'] = ok({ jobs: [job({ status: 'done', proposal })] });
    mockPost['/v1/flights/import/{job_id}/confirm'] = ok(flight());
    await paint(<ImportScreen />);
  }

  it('posts the proposal’s own values and goes to the flight', async () => {
    await paintDone(PROPOSAL);
    await waitFor(() => expect(screen.getByText('propuesta lista')).toBeTruthy());

    await userEvent.press(screen.getByRole('button', { name: /confirmar y anotar/i }));

    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledWith('/(app)/flights/fl-9'));
    const call = confirmCall();
    expect((call as { params: { path: { job_id: string } } }).params.path.job_id).toBe('job-1');
    expect((call as { body: unknown }).body).toEqual({
      equipment_id: 'eq-1',
      flown_on: '2026-05-31',
      start_time: '12:30:00',
      end_time: '12:48:00',
      duration_min: 18,
      place: 'Santander (Cantabria)',
    });
  });

  it('asks for the aircraft ONLY when the record’s serial was not in the inventory', async () => {
    await paintDone({ ...PROPOSAL, equipment_id: null });
    await waitFor(() => expect(screen.getByText('Elige la aeronave')).toBeTruthy());

    // Until one is chosen there is nothing to confirm, and the button says so.
    const confirm = screen.getByRole('button', { name: /confirmar y anotar/i });
    expect(confirm.props.accessibilityState?.disabled).toBe(true);
    // The chooser is the fleet narrowed to what FLIES: the battery is not there.
    expect(screen.queryByRole('button', { name: /intelligent pack/i })).toBeNull();

    await userEvent.press(screen.getByRole('button', { name: /dji mini 3 pro/i }));
    await userEvent.press(screen.getByRole('button', { name: /confirmar y anotar/i }));

    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledWith('/(app)/flights/fl-9'));
    expect((confirmCall() as { body: { equipment_id: string } }).body.equipment_id).toBe('eq-1');
  });
});
