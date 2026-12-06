// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import CrewScreen from '../../app/(app)/studio/tripulacion';

/**
 * TRIPULACIÓN, rendered.
 *
 * ## Where this file lives, and why it is not next to the screen
 *
 * `jest.config.js` matches `src/**` only, and that is not an oversight to route
 * around: `src/ui/safe-area.test.ts` walks every `.tsx` under `app/` and demands it
 * import `Screen` from the kit, so a test file placed beside a screen would be read
 * as a screen and go red. The screen is imported by relative path from here, which
 * is the same tree either way.
 *
 * ## What is faked, and it is ONE seam
 *
 * `@/api/client`, so `createApiClient` hands back a client whose `GET` answers from
 * a table. Everything else is the real thing: the real `SessionProvider`, the real
 * catalogue, the real kit, the real `src/papers/model.ts` thresholds behind the
 * insurance chip. A path with no entry REJECTS, because that is what `openapi-fetch`
 * does with no line — a resolved «empty» answer would be a friendlier client than
 * the real one, and that is how a screen ships untested.
 */

type CrewMember = components['schemas']['CrewMemberOut'];
type FlightOperator = components['schemas']['FlightOperatorOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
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

/**
 * A ficha typed against the generated client and NOT cast.
 *
 * A cast here would be the one thing this file cannot afford: the contract guard
 * watches the operations and `tsc` is what watches the SHAPE, so a fixture that lied
 * about `CrewMemberOut` would keep these tests green through a field rename.
 */
function person(over: Partial<CrewMember> = {}): CrewMember {
  return {
    id: 'cm-1',
    first_name: 'Ana',
    first_surname: 'Pérez',
    display_name: 'Ana Pérez',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    document_count: 0,
    repair_count: 0,
    shoot_count: 0,
    documents_expired: 0,
    documents_unverified: 0,
    next_document_expiry_on: null,
    warnings: [],
    ...over,
  };
}

function operator(over: Partial<FlightOperator> = {}): FlightOperator {
  return {
    id: 'op-1',
    legal_name: 'Aerocántabra SL',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    warnings: [],
    ...over,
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

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  jest.useFakeTimers();
  // ONE clock for the whole suite, so the insurance chips are arithmetic and not
  // a race against the day the runner happens to execute them.
  jest.setSystemTime(new Date('2026-05-01T09:00:00Z'));
});

afterEach(() => {
  jest.useRealTimers();
});

describe('the crew register', () => {
  it('paints one card per person with the document in mono and the count of both', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({ id: 'cm-1', doc_type: 'DNI', doc_number: '12345678Z' }),
      person({
        id: 'cm-2',
        display_name: 'Bruno Sáez',
        competency_cert: 'A2-ES-000123',
        shoot_count: 3,
        document_count: 2,
      }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Tripulación')).toBeTruthy());
    expect(screen.getByText('Ana Pérez')).toBeTruthy();
    expect(screen.getByText('Bruno Sáez')).toBeTruthy();
    // The document is the type and the number joined, which is what goes on the form.
    expect(screen.getByText('DNI 12345678Z')).toBeTruthy();
    expect(screen.getByText('A2-ES-000123')).toBeTruthy();
    // The header's own line: how many, and that no plan caps it.
    expect(screen.getByText(/2 personas · Sin tope en ningún plan/)).toBeTruthy();
    // What hangs off the ficha, under its own label and in the studio's own
    // abbreviations — the figure bare, so no plural gets invented for it.
    expect(screen.getByText('3 · 2 doc.')).toBeTruthy();
    expect(screen.getAllByText('rodajes').length).toBeGreaterThan(0);
  });

  it('writes the singular for one person', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText(/1 persona · Sin tope/)).toBeTruthy());
  });

  it('says a ficha with no document has none instead of drawing a dash', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('sin documento anotado')).toBeTruthy());
  });

  it('counts who cannot be declared as a pilot, with the sentence that says why', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({ id: 'cm-1' }),
      person({ id: 'cm-2', display_name: 'Bruno Sáez' }),
      person({ id: 'cm-3', display_name: 'Carla Ruiz', competency_cert: 'A2-ES-9' }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() =>
      expect(screen.getByText(/2 personas no tienen certificado de competencia/)).toBeTruthy(),
    );
    // A count with a sentence and never a chip on a row: the form does not ask for
    // it for an observer.
    expect(screen.getByText(/el formulario no lo pide para un observador/)).toBeTruthy();
  });

  it('paints the advisory the API composed and never one of its own', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({
        doc_type: 'DNI',
        doc_number: '12345678A',
        warnings: [{ campo: 'doc_number', mensaje: 'La letra del DNI no cuadra con el número.' }],
      }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() =>
      expect(screen.getByText('La letra del DNI no cuadra con el número.')).toBeTruthy(),
    );
  });

  it('says nothing about a ROLE, because the ficha carries none', async () => {
    // With a certificate, so the «no puede declararse como piloto» sentence — which
    // is a COUNT and not a role — is not on screen to be mistaken for one.
    mockAnswers['/v1/crew'] = ok([person({ competency_cert: 'A2-ES-9' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // A role lives in the assignment (`shoot_crew.role`), so a chip here would be
    // this app asserting something about every future shoot out of a row that says
    // nothing about any of them.
    expect(screen.queryByText(/piloto/i)).toBeNull();
    expect(screen.queryByText(/observador/i)).toBeNull();
  });
});

describe('the insurance chip', () => {
  it('is `en vigor` beyond the ninety days of the paperwork screen', async () => {
    mockAnswers['/v1/crew'] = ok([person({ insurance_valid_until: '2026-12-31' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('Seguro en vigor')).toBeTruthy());
  });

  it('counts the days left INSIDE that horizon, which is the studio´s own', async () => {
    // 2026-05-01 + 44 days: inside ninety, so `warn` and a figure.
    mockAnswers['/v1/crew'] = ok([person({ insurance_valid_until: '2026-06-14' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('Pierde la vigencia en 44 días')).toBeTruthy());
  });

  it('writes the singular for a policy that lapses tomorrow', async () => {
    mockAnswers['/v1/crew'] = ok([person({ insurance_valid_until: '2026-05-02' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('Pierde la vigencia en 1 día')).toBeTruthy());
  });

  it('says `caducado` once the date has gone', async () => {
    mockAnswers['/v1/crew'] = ok([person({ insurance_valid_until: '2026-04-01' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('Seguro caducado')).toBeTruthy());
  });

  it('draws NO chip at all when the ficha has no insurance date', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // Twelve fichas out of thirteen never fill it in, so «sin fecha» on every card
    // would be a chip that says nothing.
    expect(screen.queryByText(/Seguro/)).toBeNull();
    expect(screen.queryByText('Sin fecha de seguro')).toBeNull();
  });
});

describe('the paperwork of a ficha', () => {
  it('counts what has expired and what is unverified, and says NOTHING about the person', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({ documents_expired: 2, documents_unverified: 1, next_document_expiry_on: null }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('2 papeles caducados')).toBeTruthy());
    expect(screen.getByText('un papel sin verificar')).toBeTruthy();
    // #223: the card carries FACTS about paper and never a verdict about somebody.
    // Whoever reads «dos papeles caducados» concludes; a sentence that concluded
    // for them would be this app taking a decision the row does not carry.
    expect(screen.queryByText(/no puede volar/i)).toBeNull();
    expect(screen.queryByText(/no está al día/i)).toBeNull();
    expect(screen.queryByText(/al día/i)).toBeNull();
  });

  it('writes the singular for one expired paper', async () => {
    mockAnswers['/v1/crew'] = ok([person({ documents_expired: 1 })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('un papel caducado')).toBeTruthy());
  });

  it('prints the next expiry as a DATE and nothing else', async () => {
    mockAnswers['/v1/crew'] = ok([person({ next_document_expiry_on: '2027-03-03' })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText(/siguiente caducidad: /)).toBeTruthy());
    expect(screen.getByText(/2027/)).toBeTruthy();
  });

  it('draws NO chip on a ficha whose paperwork has nothing to say', async () => {
    // Three chips reading «0» is three chips saying nothing, which is the shape
    // the insurance chip already refuses.
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    expect(screen.queryByText(/caducad/)).toBeNull();
    expect(screen.queryByText(/sin verificar/)).toBeNull();
    expect(screen.queryByText(/siguiente caducidad/)).toBeNull();
  });

  it('counts the fichas with an expired paper UNDER the list, and points at Papeles', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({ id: 'cm-1', documents_expired: 1 }),
      person({ id: 'cm-2', display_name: 'Luis Gil', documents_expired: 3 }),
      person({ id: 'cm-3', display_name: 'Eva Ruiz' }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() =>
      expect(screen.getByText(/2 personas tienen.*algún papel caducado/s)).toBeTruthy(),
    );
  });

  it('does NOT read a null next expiry as «nothing to worry about»', async () => {
    // `next_document_expiry_on` in `null` means two things and the counts are what
    // separate them: nothing archived, or what is archived has no date or has
    // already expired. So the chips are drawn from the counts first.
    mockAnswers['/v1/crew'] = ok([person({ documents_expired: 2, next_document_expiry_on: null })]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('2 papeles caducados')).toBeTruthy());
    expect(screen.queryByText(/siguiente caducidad/)).toBeNull();
  });
});

describe('the ficha that folds open', () => {
  it('shows the rest of the row with no second read', async () => {
    mockAnswers['/v1/crew'] = ok([
      person({
        phone: '600111222',
        email: 'ana@example.com',
        province: 'Cantabria',
        insurance_policy: 'POL-9912',
        insurer: 'Mapfre',
        insurance_valid_until: '2026-12-31',
        training_accreditation: 'STS-01',
        notes: 'Disponible fines de semana',
      }),
    ]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    const user = userEvent.setup();
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    expect(screen.queryByText('600111222')).toBeNull();

    await user.press(screen.getByText('Ver la ficha'));

    expect(screen.getByText('600111222')).toBeTruthy();
    expect(screen.getByText('ana@example.com')).toBeTruthy();
    expect(screen.getByText('Cantabria')).toBeTruthy();
    expect(screen.getByText('POL-9912')).toBeTruthy();
    expect(screen.getByText('Mapfre')).toBeTruthy();
    expect(screen.getByText('STS-01')).toBeTruthy();
    expect(screen.getByText('Disponible fines de semana')).toBeTruthy();
    // The date is painted in the reader's language, not as the ISO it arrived as.
    expect(screen.getByText('31 dic 2026')).toBeTruthy();
    // No navigation: everything came with the list.
    expect(mockRouter.push).not.toHaveBeenCalled();
    expect(screen.getByText('Cerrar la ficha')).toBeTruthy();
  });

  it('says a field nobody filled in is unfilled, in grey and never in red', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    const user = userEvent.setup();
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    await user.press(screen.getByText('Ver la ficha'));
    expect(screen.getAllByText('sin rellenar').length).toBeGreaterThan(0);
  });
});

describe('the operators one flies under', () => {
  it('paints the registration in mono and says the frontier it moves', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([
      operator({ registration_number: 'ESP-OP-123456', doc_type: 'NIF', doc_number: 'B39123456' }),
    ]);
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Aerocántabra SL')).toBeTruthy());
    expect(screen.getByText('ESP-OP-123456')).toBeTruthy();
    expect(screen.getByText('NIF B39123456')).toBeTruthy();
    expect(screen.getByText(/cambia quién responde ante la autoridad/)).toBeTruthy();
  });

  it('says every shoot goes under your own registration when there are none', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);
    await waitFor(() =>
      expect(
        screen.getByText('Ninguno. Todos tus rodajes van bajo tu propio registro.'),
      ).toBeTruthy(),
    );
  });

  it('losing the operators does NOT take the register of people down', async () => {
    mockAnswers['/v1/crew'] = ok([person()]);
    // No entry: that read rejects, which is what no line looks like.
    await paint(<CrewScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // «we could not read them» and never «you have none».
    expect(screen.getByText(/No se han podido leer los operadores/)).toBeTruthy();
    expect(screen.queryByText(/Todos tus rodajes van bajo tu propio registro/)).toBeNull();
  });
});

describe('when it cannot be read', () => {
  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/crew'] = refused();
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se ha podido leer la tripulación.')).toBeTruthy(),
    );
    expect(screen.getByText(/Volver a intentarlo/)).toBeTruthy();
    // A bad notice announces itself; `ui.test.tsx` pins the role on the kit.
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    await paint(<CrewScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
    expect(screen.getByText(/Este es el padrón tal y como se leyó la última vez/)).toBeTruthy();
  });

  it('says what is missing and where a ficha comes from, with no way out', async () => {
    mockAnswers['/v1/crew'] = ok([]);
    mockAnswers['/v1/flight-operators'] = ok([]);
    await paint(<CrewScreen />);

    await waitFor(() =>
      expect(screen.getByText('Todavía no has dado de alta a nadie')).toBeTruthy(),
    );
    expect(screen.getByText(/no gastan ningún hueco de tu equipo/)).toBeTruthy();
    // Nothing on this phone can add a ficha, so no action.
    expect(screen.queryByText(/Nueva persona/i)).toBeNull();
    // And it says where they ARE added, once.
    expect(screen.getByText(/se dan de alta y se corrigen desde el ordenador/)).toBeTruthy();
  });
});
