// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import type { Shoot } from '@/shoots/model';
import ProjectScreen from '../../app/(app)/studio/proyectos/[id]';
import ProjectsScreen from '../../app/(app)/studio/proyectos/index';

/**
 * PROYECTOS, rendered: the list, the sheet and the storyboard strip.
 *
 * ## Where this file lives, and why it is not next to the screens
 *
 * `jest.config.js` matches `src/**` only, and `src/ui/safe-area.test.ts` walks
 * every `.tsx` under `app/` demanding it import `Screen` — so a test file placed
 * beside a screen would be read as a screen and go red. The screens are imported
 * by relative path from here, which is the same tree either way.
 *
 * ## What is faked, and it is TWO seams
 *
 * `@/api/client`, so `GET` answers from a table — the shape `src/flights` uses.
 * And `@/projects/sketch`, because the third seam of this screen is the file
 * system: the sketch is downloaded with the credential to the cache and handed to
 * `<Image>` as a `file://`, which needs a native side there is none of under
 * Node. Faking the module rather than `expo-file-system` is what lets the two
 * answers this screen tells apart — a uri and a `null` — be driven by the test.
 * Everything else is the real thing: the real `SessionProvider`, the real
 * catalogue, the real kit and the real `@/shoots/model`.
 */

type Project = components['schemas']['ProjectOut'];
type Frame = components['schemas']['FrameOut'];
type Client = components['schemas']['ClientOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockParams: { id?: string } = {};
/** Path → what the client answers. A path with no entry rejects, i.e. no line. */
const mockAnswers: Record<string, () => Promise<Answer>> = {};
/** Frame id → the local uri its sketch resolved to, or `null` for «could not». */
const mockSketches: Record<string, string | null> = {};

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

jest.mock('@/projects/sketch', () => ({
  fetchSketch: ({ frameId }: { frameId: string }) => Promise.resolve(mockSketches[frameId] ?? null),
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      // No entry means a TRANSPORT failure, which is what `openapi-fetch` does
      // with no line: it REJECTS.
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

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

function client(over: Partial<Client> = {}): Client {
  return {
    id: 'c-1',
    name: 'Ayuntamiento de Santander',
    show_in_portfolio: false,
    project_count: 1,
    warnings: [],
    created_at: '2026-09-09T15:52:37Z',
    updated_at: '2026-09-09T16:51:31Z',
    ...over,
  };
}

const VOCABULARIES = {
  shot_sources: { dron: 'Dron' },
  shot_types: { general: 'Plano general' },
  camera_moves: { orbita: 'Órbita' },
  times_of_day: { hora_dorada: 'Hora dorada' },
};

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

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  for (const key of Object.keys(mockSketches)) delete mockSketches[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockParams.id = undefined;
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
});

describe('the list of projects', () => {
  it('paints one card per project with its client and its status', async () => {
    mockAnswers['/v1/projects'] = ok([
      project({ id: 'p-1', client_id: 'c-1', client_name: 'Ayuntamiento de Santander' }),
      project({ id: 'p-2', title: 'Spot de invierno', status: 'DELIVERED' }),
    ]);
    mockAnswers['/v1/shoots'] = ok([]);
    await paint(<ProjectsScreen />);

    await waitFor(() => expect(screen.getByText('Proyectos')).toBeTruthy());
    expect(screen.getByText('2 proyectos')).toBeTruthy();
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
    expect(screen.getByText('Ayuntamiento de Santander')).toBeTruthy();
    // The status chip carries the studio's own vocabulary.
    expect(screen.getByText('Preproducción')).toBeTruthy();
    expect(screen.getByText('Entregado')).toBeTruthy();
    // No client is a legitimate state and is said out loud, never left blank.
    expect(screen.getByText('Sin cliente')).toBeTruthy();
  });

  it('tags the free text from before 0065 instead of printing it plain', async () => {
    mockAnswers['/v1/projects'] = ok([project({ client: 'Ayto. Santander' })]);
    mockAnswers['/v1/shoots'] = ok([]);
    await paint(<ProjectsScreen />);
    await waitFor(() => expect(screen.getByText(/Ayto\. Santander · sin ficha/)).toBeTruthy());
  });

  it('counts the shoots of each project from ONE read of the diary', async () => {
    mockAnswers['/v1/projects'] = ok([project({ id: 'p-1' }), project({ id: 'p-2' })]);
    mockAnswers['/v1/shoots'] = ok([
      shoot({ id: 's-1', project_id: 'p-1' }),
      shoot({ id: 's-2', project_id: 'p-1' }),
      shoot({ id: 's-3', project_id: 'p-9' }),
    ]);
    await paint(<ProjectsScreen />);

    await waitFor(() => expect(screen.getByText('2 rodajes')).toBeTruthy());
    // A project with none says so; it does not print «0 rodajes».
    expect(screen.getByText('sin rodajes')).toBeTruthy();
  });

  it('prints NO count at all when the diary could not be read', async () => {
    // «Este proyecto no tiene rodajes» and «no pudimos preguntarlo» are two
    // different sentences and only one of them is about the project.
    mockAnswers['/v1/projects'] = ok([project()]);
    await paint(<ProjectsScreen />);

    await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
    expect(screen.queryByText('sin rodajes')).toBeNull();
    expect(screen.queryByText(/rodajes$/)).toBeNull();
  });

  it('writes the singular with one project', async () => {
    mockAnswers['/v1/projects'] = ok([project()]);
    mockAnswers['/v1/shoots'] = ok([]);
    await paint(<ProjectsScreen />);
    await waitFor(() => expect(screen.getByText('1 proyecto')).toBeTruthy());
  });

  it('says where a project is created rather than offering a form', async () => {
    mockAnswers['/v1/projects'] = ok([]);
    mockAnswers['/v1/shoots'] = ok([]);
    await paint(<ProjectsScreen />);
    await waitFor(() => expect(screen.getByText('Aún no hay proyectos')).toBeTruthy());
    expect(screen.getByText(/Se dan de alta en el estudio/)).toBeTruthy();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/projects'] = refused();
    mockAnswers['/v1/shoots'] = ok([]);
    await paint(<ProjectsScreen />);
    await waitFor(() =>
      expect(screen.getByText('No se han podido leer los proyectos.')).toBeTruthy(),
    );
    expect(screen.getByText('Volver a intentarlo')).toBeTruthy();
  });

  it('raises the band and keeps nothing when there is no line at all', async () => {
    // Neither path has an entry, so both reject: that is «no tienes cobertura».
    await paint(<ProjectsScreen />);
    // The band's title and its body both open with those words, so there are two.
    await waitFor(() => expect(screen.getAllByText(/Sin conexión/).length).toBeGreaterThan(0));
  });
});

describe('the sheet of one project', () => {
  beforeEach(() => {
    mockParams.id = 'p-1';
  });

  it('paints the record, its client, its shoots and its storyboard', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(
      project({ client_id: 'c-1', client_name: 'Ayuntamiento de Santander', logline: 'Una bahía' }),
    );
    mockAnswers['/v1/shoots'] = ok([shoot()]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(client());
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [frame()],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);

    await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
    expect(screen.getByText('Preproducción')).toBeTruthy();
    expect(screen.getByText('Una bahía')).toBeTruthy();
    // Twice on purpose: the record's `cliente` row says WHO, and the ficha below
    // it is the door to that client's own sheet.
    expect(screen.getAllByText('Ayuntamiento de Santander')).toHaveLength(2);
    expect(screen.getByText('Faro de Cabo Mayor')).toBeTruthy();
    expect(screen.getByText('Plano de apertura sobre la bahía')).toBeTruthy();
    // The closed door says it is closed.
    expect(screen.getByText(/se escriben en el estudio/)).toBeTruthy();
  });

  it('paints the storyboard in the API order, numbered by its stored position', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [
        frame({ id: 'f-1', position: 1, description: 'Uno' }),
        frame({ id: 'f-2', position: 2, description: 'Dos' }),
        frame({ id: 'f-3', position: 3, description: 'Tres' }),
      ],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);

    await waitFor(() => expect(screen.getByText('Uno')).toBeTruthy());
    // The numerals come from `position` and nothing is re-sorted on the phone.
    expect(screen.getByText('01')).toBeTruthy();
    expect(screen.getByText('02')).toBeTruthy();
    expect(screen.getByText('03')).toBeTruthy();

    const painted = screen
      .getAllByText(/^(Uno|Dos|Tres)$/)
      .map((node) => node.props.children as string);
    expect(painted).toEqual(['Uno', 'Dos', 'Tres']);
  });

  it('labels a frame with the vocabulary the API served', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [frame({ shot_source: 'dron', time_of_day: 'hora_dorada', altitude_m: 120 })],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() => expect(screen.getByText('Dron · 120 m · Hora dorada')).toBeTruthy());
  });

  it('says «sin boceto» for a frame nobody has drawn', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [frame({ has_sketch: false })],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() => expect(screen.getByText('sin boceto')).toBeTruthy());
    expect(screen.queryByText('boceto en el estudio')).toBeNull();
  });

  it('says «boceto en el estudio» when the bytes could NOT be fetched', async () => {
    // The other sentence: there IS a sketch and this phone could not get it.
    // Drawing a broken frame instead is what the catalogue refused to do.
    mockSketches['f-1'] = null;
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [frame({ has_sketch: true })],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() => expect(screen.getByText('boceto en el estudio')).toBeTruthy());
    expect(screen.queryByText('sin boceto')).toBeNull();
  });

  it('paints the picture when the bytes DID arrive', async () => {
    mockSketches['f-1'] = 'file:///cache/sketches/f-1.jpg';
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [frame({ has_sketch: true })],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);

    await waitFor(() => expect(screen.getByLabelText('Boceto de la viñeta 01')).toBeTruthy());
    expect(screen.queryByText('boceto en el estudio')).toBeNull();
  });

  it('keeps the record when only the STORYBOARD refused', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = refused();
    await paint(<ProjectScreen />);

    await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
    expect(screen.getByText('No se ha podido leer el storyboard.')).toBeTruthy();
  });

  it('says WHICH switch is missing on the portfolio, never just «no se nombra»', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project({ client_confidential: true }));
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(client({ show_in_portfolio: true }));
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() =>
      expect(
        screen.getByText(/marcado como confidencial, así que el cliente no se nombra/),
      ).toBeTruthy(),
    );
  });

  it('names the client when BOTH switches are in favour', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(client({ show_in_portfolio: true }));
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() =>
      expect(screen.getByText(/se nombra a Ayuntamiento de Santander/)).toBeTruthy(),
    );
  });

  it('treats a client of `null` as an answer and not as a failure', async () => {
    mockAnswers['/v1/projects/{project_id}'] = ok(project());
    mockAnswers['/v1/shoots'] = ok([]);
    mockAnswers['/v1/projects/{project_id}/client'] = ok(null);
    mockAnswers['/v1/projects/{project_id}/storyboard'] = ok({
      frames: [],
      vocabularies: VOCABULARIES,
    });
    await paint(<ProjectScreen />);
    await waitFor(() => expect(screen.getByText(/no tiene cliente asociado/)).toBeTruthy());
  });
});
