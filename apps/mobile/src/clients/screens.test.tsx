// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import ClientScreen from '../../app/(app)/studio/clientes/[id]';
import ClientsScreen from '../../app/(app)/studio/clientes/index';
import { contactLine, portfolioTone, projectCountLabel } from './model';

/**
 * CLIENTES, rendered: the book and one record with its work.
 *
 * Same two rules as `src/projects/screens.test.tsx` — the file lives under
 * `src/` because `src/ui/safe-area.test.ts` reads every `.tsx` under `app/` as a
 * screen, and the ONE faked seam is `@/api/client`. There is no second seam
 * here: nothing on these two screens touches the file system.
 */

type Client = components['schemas']['ClientOut'];
/**
 * The work of one client, as `GET /v1/clients/{id}/projects` answers it since
 * contract 1.9.0: SIX keys and `status` as the union of the six values.
 *
 * It used to be `ProjectOut`, because the sheet read the studio's whole register
 * and filtered it here — that route answered `list[dict]` and every field would
 * have been a cast. Typing the fixture against the projection is what makes this
 * file fail if the route ever goes back to being untyped.
 */
type ClientProject = components['schemas']['ClientProjectOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockParams: { id?: string } = {};
const mockAnswers: Record<string, () => Promise<Answer>> = {};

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
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

function client(over: Partial<Client> = {}): Client {
  return {
    id: 'c-1',
    name: 'Ayuntamiento de Santander',
    show_in_portfolio: false,
    project_count: 0,
    warnings: [],
    created_at: '2026-09-09T15:52:37Z',
    updated_at: '2026-09-09T16:51:31Z',
    ...over,
  };
}

function project(over: Partial<ClientProject> = {}): ClientProject {
  return {
    id: 'p-1',
    slug: 'santander-ciudad',
    title: 'Santander ciudad',
    status: 'PREPRO',
    client_confidential: false,
    created_at: '2026-07-24T08:31:01Z',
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
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockParams.id = undefined;
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
});

describe('the client model', () => {
  it('leaves the contact line OUT rather than drawing a dash', () => {
    expect(contactLine(client())).toBeNull();
    expect(contactLine(client({ contact_name: '   ' }))).toBeNull();
    expect(contactLine(client({ contact_name: 'Ana Ruiz' }))).toBe('Ana Ruiz');
  });

  it('answers zero projects with a WORD and not a numeral', () => {
    const words = {
      projectCount: 'proyectos',
      projectCountOne: 'proyecto',
      noProjects: 'sin proyectos',
    };
    expect(projectCountLabel(0, words)).toBe('sin proyectos');
    expect(projectCountLabel(1, words)).toBe('1 proyecto');
    expect(projectCountLabel(4, words)).toBe('4 proyectos');
  });

  it('never paints a nameable client GREEN, because green is operational', () => {
    expect(portfolioTone(client({ show_in_portfolio: true }))).toBe('info');
    expect(portfolioTone(client({ show_in_portfolio: false }))).toBe('neutral');
  });
});

describe('the book of clients', () => {
  it('paints one card per record with its contact and its count', async () => {
    mockAnswers['/v1/clients'] = ok([
      client({ id: 'c-1', contact_name: 'Ana Ruiz', tax_id: 'P3907500B', project_count: 2 }),
      client({ id: 'c-2', name: 'Productora del Norte', show_in_portfolio: true }),
    ]);
    await paint(<ClientsScreen />);

    await waitFor(() => expect(screen.getByText('Clientes')).toBeTruthy());
    expect(screen.getByText('2 clientes')).toBeTruthy();
    expect(screen.getByText('Ayuntamiento de Santander')).toBeTruthy();
    expect(screen.getByText('Ana Ruiz')).toBeTruthy();
    // The tax id is what somebody transcribes, so it keeps its own typeface.
    expect(screen.getByText('P3907500B')).toBeTruthy();
    expect(screen.getByText('2 proyectos')).toBeTruthy();
    expect(screen.getByText('sin proyectos')).toBeTruthy();
    expect(screen.getByText('Se nombra')).toBeTruthy();
    expect(screen.getByText('No se nombra')).toBeTruthy();
  });

  it('writes the singular with one client', async () => {
    mockAnswers['/v1/clients'] = ok([client()]);
    await paint(<ClientsScreen />);
    await waitFor(() => expect(screen.getByText('1 cliente')).toBeTruthy());
  });

  it('says where a record is created rather than offering a form', async () => {
    mockAnswers['/v1/clients'] = ok([]);
    await paint(<ClientsScreen />);
    await waitFor(() => expect(screen.getByText('Aún no hay clientes')).toBeTruthy());
    expect(screen.getByText(/Se dan de alta en el estudio/)).toBeTruthy();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/clients'] = refused();
    await paint(<ClientsScreen />);
    await waitFor(() =>
      expect(screen.getByText('No se han podido leer los clientes.')).toBeTruthy(),
    );
    expect(screen.getByText('Volver a intentarlo')).toBeTruthy();
  });

  it('raises the band with no line at all', async () => {
    await paint(<ClientsScreen />);
    // The band's title and its body both open with those words, so there are two.
    await waitFor(() => expect(screen.getAllByText(/Sin conexión/).length).toBeGreaterThan(0));
  });
});

describe('the sheet of one client', () => {
  beforeEach(() => {
    mockParams.id = 'c-1';
  });

  it('paints the record and the work that hangs off it', async () => {
    mockAnswers['/v1/clients/{client_id}'] = ok(
      client({
        tax_id: 'P3907500B',
        contact_name: 'Ana Ruiz',
        contact_email: 'ana@example.com',
        contact_phone: '942000000',
        project_count: 1,
      }),
    );
    // The ROUTE answers only this client's work now, so there is nothing to
    // filter here — and nothing of another client's to read at all.
    mockAnswers['/v1/clients/{client_id}/projects'] = ok([project({ id: 'p-1' })]);
    await paint(<ClientScreen />);

    await waitFor(() => expect(screen.getByText('Ayuntamiento de Santander')).toBeTruthy());
    expect(screen.getByText('P3907500B')).toBeTruthy();
    expect(screen.getByText('ana@example.com')).toBeTruthy();
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
    // The handle, which is what the projection carries in place of a logline.
    expect(screen.getByText('santander-ciudad')).toBeTruthy();
    expect(screen.getByText('Preproducción')).toBeTruthy();
    // The closed door says it is closed.
    expect(screen.getByText(/se escriben en el estudio/)).toBeTruthy();
  });

  it('paints the CIF warning as the API wrote it, and it blocks nothing', async () => {
    mockAnswers['/v1/clients/{client_id}'] = ok(
      client({
        tax_id: 'P3907500X',
        warnings: [
          {
            campo: 'tax_id',
            mensaje: 'El carácter de control no corresponde a estas cifras.',
          },
        ],
      }),
    );
    mockAnswers['/v1/clients/{client_id}/projects'] = ok([]);
    await paint(<ClientScreen />);

    await waitFor(() =>
      expect(
        screen.getByText('El carácter de control no corresponde a estas cifras.'),
      ).toBeTruthy(),
    );
    // The record is still painted whole: a warning is not a validation error.
    expect(screen.getByText('P3907500X')).toBeTruthy();
  });

  it('tags a piece that is under NDA', async () => {
    mockAnswers['/v1/clients/{client_id}'] = ok(client());
    mockAnswers['/v1/clients/{client_id}/projects'] = ok([
      project({ id: 'p-1', client_confidential: true }),
    ]);
    await paint(<ClientScreen />);
    await waitFor(() => expect(screen.getByText('confidencial')).toBeTruthy());
  });

  it('keeps the record when only the WORK could not be read', async () => {
    // No line for `/v1/clients/{client_id}/projects`, so that reader REJECTS —
    // which is what `openapi-fetch` does with no line — and the record stands.
    mockAnswers['/v1/clients/{client_id}'] = ok(client());
    await paint(<ClientScreen />);

    await waitFor(() => expect(screen.getByText('Ayuntamiento de Santander')).toBeTruthy());
    expect(screen.getByText('Todavía no hay proyectos')).toBeTruthy();
  });

  it('turns a refused record into a notice with the way back', async () => {
    mockAnswers['/v1/clients/{client_id}'] = refused();
    mockAnswers['/v1/clients/{client_id}/projects'] = ok([]);
    await paint(<ClientScreen />);
    await waitFor(() =>
      expect(screen.getByText('No se han podido leer los clientes.')).toBeTruthy(),
    );
  });
});
