// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import PapersScreen from '../../app/(app)/studio/papeles';

/**
 * PAPELES, RENDERED.
 *
 * Where this file lives and what is faked is `src/flights/screens.test.tsx`'s
 * arrangement, verbatim, and for its reasons: `jest.config.js` matches `src/**`
 * only, and `src/ui/safe-area.test.ts` walks every `.tsx` under `app/` demanding
 * it import `Screen` — so a test placed beside a screen would be READ as a screen
 * and go red.
 *
 * One seam is faked, `@/api/client`, so the client answers from a table. Everything
 * else is real: the real `SessionProvider` (so the credential and the studio's name
 * behave as they do on a phone), the real catalogue, the real kit, the real
 * grouping. `expo-router` is faked because a screen outside a navigator has no
 * navigation object to ask, and the two native modules the «Ver» button reaches
 * are faked because there is no simulator behind this process — what the fake
 * asserts is the CALL, which is the half this repository can check without a
 * device. What only a simulator can answer (that the share sheet opens over a
 * `file://` path from the cache) is in the wave's report, measured.
 */

type Document = components['schemas']['DocumentOut'];
type ExpiringDocument = components['schemas']['ExpiringDocument'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
/** Path → what the client answers. A path with no entry rejects, i.e. no line. */
const mockAnswers: Record<string, () => Promise<Answer>> = {};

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

const mockShare = jest.fn(async () => undefined);
const mockSharingAvailable = jest.fn(async () => true);
const mockDownload = jest.fn(async () => ({ uri: 'file:///cache/papers/doc-1-seguro.pdf' }));

jest.mock('expo-sharing', () => ({
  isAvailableAsync: () => mockSharingAvailable(),
  shareAsync: (...args: unknown[]) => mockShare(...(args as [])),
}));

jest.mock('expo-file-system', () => ({
  Paths: { cache: { uri: 'file:///cache/' } },
  Directory: class {
    exists = true;
    create() {}
  },
  File: class {
    uri = 'file:///cache/papers/doc-1-seguro.pdf';
    // A static METHOD and not a property: an initialiser here is inferred from an
    // expression that names the very property being declared, which `tsc` refuses
    // (TS7022).
    static downloadFileAsync(...args: unknown[]): Promise<{ uri: string }> {
      return mockDownload(...(args as []));
    }
  },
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

const STUDIO = {
  tenant_id: 't',
  name: 'Estudio de pruebas',
  slug: 'pruebas',
  role: 'owner',
  operator: {},
};

/**
 * The papers, typed against the generated client and NOT cast.
 *
 * A cast here would be the one thing this file cannot afford: the contract guard
 * watches the operations and `tsc` is what watches the SHAPE, so a fixture that
 * lied about `DocumentOut` would keep these tests green through a field rename.
 */
function paper(over: Partial<Document> = {}): Document {
  return {
    id: 'doc-1',
    category: 'PILOT',
    kind: 'INSURANCE',
    title: 'Póliza RC 2026',
    crew_member_id: null,
    holder: null,
    issuer: null,
    doc_number: null,
    issued_on: null,
    expires_on: null,
    filename: 'seguro.pdf',
    content_type: 'application/pdf',
    size_bytes: 2189,
    ocr_status: 'SKIPPED',
    ocr_extracted: null,
    confirmed: true,
    notes: null,
    created_at: '2026-08-10T22:02:34.282420Z',
    covered_equipment_ids: [],
    ...over,
  };
}

/** A date `n` days from now, as the API writes one. */
function inDays(days: number): string {
  const when = new Date();
  when.setDate(when.getDate() + days);
  return `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, '0')}-${String(
    when.getDate(),
  ).padStart(2, '0')}`;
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

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/documents/expiring'] = ok([] as ExpiringDocument[]);
  mockRouter.push.mockClear();
  mockShare.mockClear();
  mockDownload.mockClear();
  mockSharingAvailable.mockReset();
  mockSharingAvailable.mockResolvedValue(true);
});

describe('the paperwork', () => {
  it('groups the papers the way the studio groups them, empty folders included', async () => {
    mockAnswers['/v1/documents'] = ok([
      paper({ id: 'a', category: 'PILOT', kind: 'INSURANCE', title: 'Póliza RC 2026' }),
      paper({
        id: 'b',
        category: 'PILOT',
        kind: 'OPERATOR_REGISTRATION',
        title: 'Registro AESA',
      }),
    ]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('Papeles')).toBeTruthy());
    expect(screen.getByText('Documentos del piloto')).toBeTruthy();
    // The second folder comes out even with nothing in it: an empty folder is a
    // gap in a shoot's paperwork and not merely an empty list.
    expect(screen.getByText('Permisos de vuelo')).toBeTruthy();
    expect(screen.getByText('Sin papeles en esta carpeta')).toBeTruthy();
    // The kinds are labelled with the studio's own words. «Registro de operador»
    // is a KIND of paper and it must stay distinguishable from the block of the
    // studio's own identity fields, which is why that block is not called this.
    expect(screen.getByText('Seguro')).toBeTruthy();
    expect(screen.getByText('Registro de operador')).toBeTruthy();
    // The two are on this screen at once and must not be the same words: one is
    // the KIND of an archived paper, the other the block of the studio's own
    // identity fields.
    expect(screen.getByText('Los datos del operador')).toBeTruthy();
    expect(screen.getAllByText('Registro de operador')).toHaveLength(1);
    expect(screen.getByText('2 papeles')).toBeTruthy();
  });

  it('paints the four validity chips, and «sin caducidad» is not «en vigor»', async () => {
    mockAnswers['/v1/documents'] = ok([
      paper({ id: 'a', title: 'EARO viejo', expires_on: inDays(-252) }),
      paper({ id: 'b', title: 'Competencia A2', expires_on: inDays(12) }),
      paper({ id: 'c', title: 'Póliza RC', expires_on: inDays(200) }),
      paper({ id: 'd', title: 'Manual de operaciones', expires_on: null }),
    ]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('Caducado')).toBeTruthy());
    expect(screen.getByText('Caduca en 12 días')).toBeTruthy();
    expect(screen.getByText('En vigor')).toBeTruthy();
    expect(screen.getByText('Sin caducidad')).toBeTruthy();
  });

  it('writes the singular of a day, which a phone shows often enough to be read', async () => {
    mockAnswers['/v1/documents'] = ok([paper({ expires_on: inDays(1) })]);
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('Caduca en 1 día')).toBeTruthy());
  });

  it('sums the summary with the WORST tone and says where the figures come from', async () => {
    mockAnswers['/v1/documents'] = ok([
      paper({ id: 'a', expires_on: inDays(-10) }),
      paper({ id: 'b', expires_on: inDays(-2) }),
      paper({ id: 'c', expires_on: inDays(30) }),
    ]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('2 caducados · 1 caduca pronto')).toBeTruthy());
    // A `bad` notice announces itself; `ui.test.tsx` pins the role on the kit.
    expect(screen.getByRole('alert')).toBeTruthy();
    // A count with no provenance reads as a verdict.
    expect(screen.getByText(/Según los papeles archivados en tu estudio/)).toBeTruthy();
  });

  it('says «todo en vigor» as a STATE and not as a warning', async () => {
    mockAnswers['/v1/documents'] = ok([paper({ expires_on: inDays(200) })]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('Todo en vigor.')).toBeTruthy());
    // Nothing is expiring, so nothing interrupts a screen reader.
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('names the shoot an expiry does not cover, which only the API can answer', async () => {
    mockAnswers['/v1/documents'] = ok([paper({ id: 'a', expires_on: '2025-12-31' })]);
    mockAnswers['/v1/documents/expiring'] = ok([
      {
        id: 'a',
        title: 'Póliza RC 2026',
        kind: 'INSURANCE',
        expires_on: '2025-12-31',
        days_left: -252,
        confirmed: true,
        blocks_shoot_on: '2026-09-10',
      },
    ]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText(/No cubre el rodaje del/)).toBeTruthy());
  });

  it('puts the operator’s registration first, and names what is not filled in', async () => {
    mockAnswers['/v1/documents'] = ok([paper()]);
    mockAnswers['/v1/tenant'] = ok({
      ...STUDIO,
      operator: {
        op_registration_number: 'ESP-OP-123456',
        pil_insurance_policy: null,
        pil_insurer: 'AXA',
        pil_insurance_valid_until: '2027-03-31',
      },
    });
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('ESP-OP-123456')).toBeTruthy());
    expect(screen.getByText('AXA')).toBeTruthy();
    // Grey and never `destructive`: nothing is broken, something is missing.
    expect(screen.getByText('sin rellenar')).toBeTruthy();
  });

  it('shows a paper filed OUTSIDE the vocabulary instead of hiding it', async () => {
    mockAnswers['/v1/documents'] = ok([
      paper({ id: 'x', category: 'OPERADOR', title: 'Algo archivado a mano' }),
    ]);
    await paint(<PapersScreen />);

    await waitFor(() => expect(screen.getByText('Algo archivado a mano')).toBeTruthy());
    expect(screen.getByText('Fuera de nuestras carpetas')).toBeTruthy();
    // The raw value in mono, which is what somebody transcribes to find the row.
    expect(screen.getByText('OPERADOR')).toBeTruthy();
  });

  it('shows a kind the union does not know as its own value and not as a blank', async () => {
    // `documents.kind` is a `varchar` on the wire, so a row written before 0066
    // can carry a value no label covers.
    mockAnswers['/v1/documents'] = ok([paper({ kind: 'LICENCIA' as Document['kind'] })]);
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('LICENCIA')).toBeTruthy());
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/documents'] = refused();
    await paint(<PapersScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se han podido leer los papeles.')).toBeTruthy(),
    );
    expect(screen.getByText(/Volver a intentarlo/)).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    // No entry for `/v1/documents`: the client rejects, which is what no line
    // looks like out of `openapi-fetch`.
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
    expect(screen.getByText(/Esto es lo último que se leyó/)).toBeTruthy();
  });

  it('keeps the papers on screen when the line drops over a page already read', async () => {
    mockAnswers['/v1/documents'] = ok([paper({ title: 'Póliza RC 2026' })]);
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('Póliza RC 2026')).toBeTruthy());

    // The aerial drops and the tab comes back: the band goes up and the page
    // STAYS. Somebody who opened their paperwork in a field does not stop being
    // able to read it.
    delete mockAnswers['/v1/documents'];
    await waitFor(() => expect(screen.getByText('Póliza RC 2026')).toBeTruthy());
  });

  it('says the file cannot be opened rather than throwing out of the press', async () => {
    mockAnswers['/v1/documents'] = ok([paper()]);
    mockSharingAvailable.mockResolvedValue(false);
    const { userEvent } = require('@testing-library/react-native');
    const user = userEvent.setup();
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('Póliza RC 2026')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /ver/i }));
    await waitFor(() =>
      expect(
        screen.getByText('Este teléfono no puede abrir el fichero desde la app.'),
      ).toBeTruthy(),
    );
    // Nothing was downloaded: the sheet does not exist, so there is nothing to
    // hand a file to and no reason to spend the bytes.
    expect(mockDownload).not.toHaveBeenCalled();
  });

  it('downloads WITH the credential and hands the local file to the share sheet', async () => {
    mockAnswers['/v1/documents'] = ok([paper()]);
    const { userEvent } = require('@testing-library/react-native');
    const user = userEvent.setup();
    await paint(<PapersScreen />);
    await waitFor(() => expect(screen.getByText('Póliza RC 2026')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /ver/i }));

    await waitFor(() => expect(mockDownload).toHaveBeenCalled());
    const [url, , options] = mockDownload.mock.calls[0] as unknown as [
      string,
      unknown,
      { headers: Record<string, string> },
    ];
    // The bytes travel through the session and never from a public URL.
    expect(url).toBe('http://api.test/v1/documents/doc-1/file');
    expect(options.headers.Authorization).toBe('Bearer aex_test');
    // And what is opened is the LOCAL file: `SFSafariViewController` takes
    // http/https only, so a remote URL could not be shown at all.
    await waitFor(() => expect(mockShare).toHaveBeenCalled());
    const [uri, shareOptions] = mockShare.mock.calls[0] as unknown as [
      string,
      { mimeType?: string },
    ];
    expect(uri).toMatch(/^file:\/\//);
    expect(shareOptions.mimeType).toBe('application/pdf');
  });
});
