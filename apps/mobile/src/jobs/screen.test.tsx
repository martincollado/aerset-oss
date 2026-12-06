// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import JobBoardScreen from '../../app/(app)/studio/bolsa';

/**
 * BOLSA, rendered.
 *
 * Lives here and not beside the screen for the reason `src/crew/screen.test.tsx`
 * writes down: `src/ui/safe-area.test.ts` walks every `.tsx` under `app/` and
 * would read a test file there as a screen.
 *
 * The whole point of this file is the two shapes the board can take: the ordinary
 * one, where applying is free and the projection is served, and the GATED one,
 * where the plan closes publishing and the API's own 402 sentence is what gets
 * painted — in grey, with no fill and no `destructive`, because nothing is broken
 * and there is a closed door.
 */
type Posting = components['schemas']['PostingOut'];
type Projection = components['schemas']['Projection'];
type Application = components['schemas']['ApplicationOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockGet: Record<string, () => Promise<Answer>> = {};
const mockPost: Record<string, () => Promise<Answer>> = {};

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
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    POST: (path: string) => {
      const answer = mockPost[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = (status: number, detail?: string) => () =>
  Promise.resolve({ error: detail ? { detail } : {}, response: { status } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

/** The sentence `enforce_job_posting` really answers, measured against the dev
 *  studio on 2026-09-10 with plan `FREE`. It names the plans that open the door,
 *  which is why the phone does NOT paint it since build 5. */
const PLAN_402 =
  'Publicar en la bolsa entra en los planes Estudio y Productora. ' +
  'Postularte a cualquier anuncio es gratis en los cuatro planes, incluido Gratis.';

function posting(over: Partial<Posting> = {}): Posting {
  return {
    id: 'p-1',
    status: 'published',
    flight_date: '2026-11-20',
    work_hours: 3,
    at_night: false,
    operation_type: 'VLOS',
    max_height_m: 60,
    region: 'Cantabria',
    environment: null,
    required_slots: ['PILOT:PILOT_TRAINING_A1_A3'],
    required_labels: ['Formación A1/A3'],
    operated_by: 'PRODUCTORA',
    description: 'Tercer anuncio, para ejercitar el rechazo.',
    published_at: '2026-08-25T08:46:43Z',
    closed_at: null,
    expires_on: '2026-10-24',
    created_at: '2026-08-25T08:46:43Z',
    ...over,
  };
}

function projection(over: Partial<Projection> = {}): Projection {
  return {
    display_name: 'Lucia Ortega Sanz',
    credentials: [
      {
        slot: 'PILOT:PILOT_TRAINING_A1_A3',
        label: 'Formación A1/A3',
        present: false,
        expires_on: null,
        provenance: null,
        sentence: 'No aporta ningún documento archivado en la ranura Formación A1/A3',
      },
    ],
    declared_hours: 'más de 500 horas (declaradas por quien se postula, no verificadas)',
    consent_text: 'Al enviar esta candidatura, el estudio que publica verá tu nombre y apellidos.',
    ...over,
  };
}

function application(over: Partial<Application> = {}): Application {
  return {
    id: 'a-1',
    posting_id: 'p-1',
    state: 'sent',
    created_at: '2026-08-25T08:44:33Z',
    reveal_purged: false,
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
  for (const table of [mockGet, mockPost]) {
    for (const key of Object.keys(table)) delete table[key];
  }
  mockGet['/v1/tenant'] = ok(STUDIO);
});

describe('the board', () => {
  it('paints one card per posting with the web own facts', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/anuncios'] = ok([]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('Bolsa')).toBeTruthy());
    expect(screen.getByText('20 nov 2026')).toBeTruthy();
    // The region is a VALUE and is never translated; the operation type travels
    // as its code, which is what an operator transcribes.
    expect(screen.getByText('Cantabria')).toBeTruthy();
    expect(screen.getByText('VLOS')).toBeTruthy();
    expect(screen.getByText('De día')).toBeTruthy();
    expect(screen.getByText('3 h de trabajo · hasta 60 m')).toBeTruthy();
    expect(screen.getByText('Pide: Formación A1/A3')).toBeTruthy();
    expect(screen.getByText('1 anuncio')).toBeTruthy();
  });

  it('says what there is when nothing is published, without blaming the plan', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([]);
    mockGet['/v1/bolsa/anuncios'] = ok([]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('No hay anuncios publicados')).toBeTruthy());
    // `DESIGN.md`: the board carries NO plan mark — what a plan closes is
    // publishing, and applying is free on all four plans.
    expect(screen.queryByText(/no incluido en tu plan/i)).toBeNull();
  });

  it('asks for the projection only when the card is opened, and prints the served consent', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/anuncios'] = ok([]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    mockGet['/v1/bolsa/tablon/{posting_id}/proyeccion'] = jest.fn(ok(projection()));
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('20 nov 2026')).toBeTruthy());
    expect(mockGet['/v1/bolsa/tablon/{posting_id}/proyeccion']).not.toHaveBeenCalled();

    await userEvent.press(screen.getByText('ver qué verían de ti'));

    await waitFor(() => expect(screen.getByText('Lucia Ortega Sanz')).toBeTruthy());
    // Every line describes an ARCHIVE and never judges it, and the consent
    // sentence is stored byte for byte — both are served, never written here.
    expect(
      screen.getByText('No aporta ningún documento archivado en la ranura Formación A1/A3'),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Al enviar esta candidatura, el estudio que publica verá tu nombre y apellidos.',
      ),
    ).toBeTruthy();
  });

  it('does not offer to apply again on a posting already sent', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/anuncios'] = ok([]);
    mockGet['/v1/bolsa/postulaciones'] = ok([application({ state: 'seen' })]);
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('Vista')).toBeTruthy());
    expect(screen.getByText('Ya te has postulado')).toBeTruthy();
    expect(screen.queryByText('Enviar mi candidatura')).toBeNull();
  });

  it('prints the API sentence when applying is refused, and never one of its own', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/anuncios'] = ok([]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    mockGet['/v1/bolsa/tablon/{posting_id}/proyeccion'] = ok(projection());
    mockPost['/v1/bolsa/tablon/{posting_id}/postulacion'] = refused(
      409,
      'Este anuncio lo publica tu propio estudio, así que no hay a quién avisar.',
    );
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('20 nov 2026')).toBeTruthy());
    await userEvent.press(screen.getByText('ver qué verían de ti'));
    await waitFor(() => expect(screen.getByText('Enviar mi candidatura')).toBeTruthy());
    await userEvent.press(screen.getByText('Enviar mi candidatura'));

    await waitFor(() => expect(screen.getByText(/lo publica tu propio estudio/)).toBeTruthy());
  });
});

describe('my postings', () => {
  it('offers publish on a draft and close on an open one', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([]);
    mockGet['/v1/bolsa/anuncios'] = ok([
      posting({ id: 'p-draft', status: 'draft', published_at: null, expires_on: null }),
      posting({
        id: 'p-filled',
        status: 'filled',
        closed_at: '2026-08-25T08:42:47Z',
        // `applications` rides only on the studio's OWN listing — the board
        // leaves it `None` — so it is set here and nowhere else.
        applications: 1,
      }),
    ]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('Borrador')).toBeTruthy());
    expect(screen.getByText('Cubierto')).toBeTruthy();
    expect(screen.getByText('Publicar')).toBeTruthy();
    expect(screen.getByText('Cerrar el anuncio')).toBeTruthy();
    // «1 candidatura» and never «1 candidaturas»: the plural is the studio's and
    // this app does not invent one (seen on the simulator, 2026-09-10).
    expect(screen.getAllByText('1 candidatura').length).toBeGreaterThan(0);
    // A filled posting is neither published nor closed: it found a pilot, so it
    // offers nothing.
    expect(screen.getAllByText('Cerrar el anuncio')).toHaveLength(1);
    // Writing a new posting is a screen with decisions, and it is not this one.
    expect(screen.getByText(/Escribir un anuncio nuevo se hace en el estudio/)).toBeTruthy();
  });

  it('paints the 402 in GREY in its OWN words, naming no plan, and leaves the board alone', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/anuncios'] = ok([
      posting({ id: 'p-draft', status: 'draft', published_at: null }),
    ]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    mockPost['/v1/bolsa/anuncios/{posting_id}/publicacion'] = refused(402, PLAN_402);
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('Publicar')).toBeTruthy());
    await userEvent.press(screen.getByText('Publicar'));

    // The app's sentence and not the API's, which names the plans that open the
    // door — a sales line the stores keep out of an app (build 5).
    await waitFor(() =>
      expect(
        screen.getByText('Publicar anuncios no entra en tu plan. Postularte sigue siendo gratis.'),
      ).toBeTruthy(),
    );
    expect(screen.queryByText(PLAN_402)).toBeNull();
    expect(screen.queryByText(/Estudio y Productora/)).toBeNull();
    // The kicker is the plan's and the tone is neutral: no fill, no
    // `destructive`. Nothing is broken; there is a closed door.
    expect(screen.getByText('no incluido en tu plan')).toBeTruthy();
    // And the board is untouched: applying is free on all four plans.
    expect(screen.getByText('1 anuncio')).toBeTruthy();
    expect(screen.getByText('ver qué verían de ti')).toBeTruthy();
  });

  it('keeps the board readable when only the studio own postings could not be read', async () => {
    mockGet['/v1/bolsa/tablon'] = ok([posting()]);
    mockGet['/v1/bolsa/postulaciones'] = ok([]);
    // No line for `/anuncios`: `null` is «we could not read them», which is not
    // «your studio has published nothing».
    await paint(<JobBoardScreen />);

    await waitFor(() => expect(screen.getByText('20 nov 2026')).toBeTruthy());
    expect(screen.getByText('No se ha podido leer la bolsa.')).toBeTruthy();
    expect(screen.queryByText('Tu estudio no ha publicado nada')).toBeNull();
  });
});
