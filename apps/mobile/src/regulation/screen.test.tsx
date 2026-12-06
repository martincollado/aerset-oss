// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { boldSegments } from '@/regulation/model';
import RegulationScreen from '../../app/(app)/studio/normativa';

/**
 * NORMATIVA, rendered — plus the pure half of `boldSegments`, which is what stops
 * sixty-eight raw asterisks reaching the one screen that explains to a customer
 * which paperwork applies to them.
 *
 * One seam (`@/api/client`), the safe-area guard's reason for the file's location,
 * and `expo-web-browser` faked so «Abrir la fuente» can be measured against the
 * `source_url` the CATALOGUE carries — the whole point of this screen's sources is
 * that they are data and not a table somebody typed here.
 */

type PermitRule = components['schemas']['PermitRuleOut'];
type ChecklistTemplate = components['schemas']['ChecklistTemplateOut'];
type ChecklistItem = components['schemas']['ChecklistTemplateItemOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockAnswers: Record<string, () => Promise<Answer>> = {};
const mockOpenBrowser = jest.fn(async (_url: string) => ({ type: 'opened' }));

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
  };
});

jest.mock('expo-web-browser', () => ({
  openBrowserAsync: (url: string) => mockOpenBrowser(url),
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

/**
 * The first match, or a failure that NAMES what was missing.
 *
 * `noUncheckedIndexedAccess` types `getAllByText(...)[0]` as possibly `undefined`,
 * and the cast that silences it is what turns «there was nothing to press» into a
 * null dereference three frames down, with the assertion below blamed for it.
 */
function first<T>(matches: readonly T[], label: string): T {
  const match = matches[0];
  if (match === undefined) throw new Error(`nothing on screen to press for ${label}`);
  return match;
}
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };
const RULES = '/v1/permit-rules';
const TEMPLATES = '/v1/checklist-templates';

function rule(over: Partial<PermitRule> = {}): PermitRule {
  return {
    id: 'pr-1',
    code: 'CTR_COORDINATION',
    title: 'Coordinación con la torre',
    authority: 'ENAIRE',
    checklist_label: 'Coordinar con la torre',
    conditions: {},
    country: 'ES',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    active: true,
    disabled_by_tenant: false,
    is_global: true,
    lead_time_verified: false,
    reviewed_at: null,
    source_url: null,
    ...over,
  };
}

function item(over: Partial<ChecklistItem> = {}): ChecklistItem {
  return {
    key: 'preflight.viento',
    label: 'Viento por debajo del límite del fabricante',
    section: 'Meteorología',
    backing: 'OPERATIONAL',
    disabled_by_tenant: false,
    sort: 0,
    ...over,
  };
}

function template(over: Partial<ChecklistTemplate> = {}): ChecklistTemplate {
  return {
    id: 'ct-1',
    title: 'Antes de despegar',
    description: 'Lo que se repasa con el dron en el suelo.',
    is_global: true,
    kind: 'PREFLIGHT',
    items: [item()],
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
  mockOpenBrowser.mockClear();
});

describe('the emphasis the catalogue really writes', () => {
  it('splits on `**` pairs and never emits markup', () => {
    expect(boldSegments('El dron consta **sin marcado de clase** hoy')).toEqual([
      { text: 'El dron consta ', bold: false },
      { text: 'sin marcado de clase', bold: true },
      { text: ' hoy', bold: false },
    ]);
  });

  it('leaves an UNCLOSED pair exactly as it was typed', () => {
    // Half a sentence turning bold because somebody forgot two characters is worse
    // than the asterisks they can see and fix.
    expect(boldSegments('consta **sin cerrar')).toEqual([
      { text: 'consta **sin cerrar', bold: false },
    ]);
  });

  it('emits no empty run for `****`', () => {
    expect(boldSegments('a****b')).toEqual([
      { text: 'a', bold: false },
      { text: 'b', bold: false },
    ]);
  });

  it('carries plain text through untouched', () => {
    expect(boldSegments('sin nada que marcar')).toEqual([
      { text: 'sin nada que marcar', bold: false },
    ]);
  });
});

describe('the house catalogue', () => {
  it('paints the safety copy VERBATIM, its emphasis included', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Normativa')).toBeTruthy());
    expect(screen.getByText(' Esto no es asesoramiento legal')).toBeTruthy();
    expect(screen.getByText(/AESA, ENAIRE y el organismo que corresponda/)).toBeTruthy();
    expect(screen.getByText(/los plazos son valores de referencia/)).toBeTruthy();
  });

  it('paints an entry with its code, its authority and when it applies', async () => {
    mockAnswers[RULES] = ok([
      rule({
        conditions: { environment: ['URBAN'], in_ctr: true, min_weight_g: 250 },
      }),
    ]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Coordinación con la torre')).toBeTruthy());
    expect(screen.getByText('CTR_COORDINATION')).toBeTruthy();
    expect(screen.getByText('ENAIRE')).toBeTruthy();
    // The stored enum painted with the studio's own word, and the two other shapes.
    expect(
      screen.getByText('Entorno: Urbano · Dentro de CTR · Peso mínimo (g) ≥ 250'),
    ).toBeTruthy();
  });

  it('says a rule with no conditions ALWAYS applies', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText('Siempre aplica')).toBeTruthy());
  });

  it('prints an unknown condition key RAW instead of leaving a blank', async () => {
    // A blank is what somebody cannot transcribe when they come to ask about it.
    mockAnswers[RULES] = ok([rule({ conditions: { una_clave_nueva: true } })]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText('una_clave_nueva')).toBeTruthy());
  });
});

describe('the three states of a lead time', () => {
  it('accents a VERIFIED figure and carries no warning', async () => {
    mockAnswers[RULES] = ok([rule({ lead_time_days: 30, lead_time_verified: true })]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('30 días antes')).toBeTruthy());
    expect(screen.queryByText('plazo sin verificar')).toBeNull();
  });

  it('puts its warning beside a figure nobody has checked', async () => {
    mockAnswers[RULES] = ok([rule({ lead_time_days: 30, lead_time_verified: false })]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('30 días antes')).toBeTruthy());
    expect(screen.getByText('plazo sin verificar')).toBeTruthy();
  });

  it('gives an absence VERIFIED as absent its own tag, which had none', async () => {
    // Verifying an absence is verifying (migration 0064): on the row it used to look
    // identical to the rules nobody has checked.
    mockAnswers[RULES] = ok([rule({ lead_time_days: null, lead_time_verified: true })]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText('sin plazo · comprobado')).toBeTruthy());
  });

  it('marks a rule this studio switched off, without offering to switch it back', async () => {
    mockAnswers[RULES] = ok([rule({ disabled_by_tenant: true })]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Desactivada')).toBeTruthy());
    // Switching a rule changes what the engine applies to EVERY future shoot, so
    // there is no BUTTON — asserted by role, because the notice that explains where
    // it IS switched necessarily contains the word.
    expect(screen.queryByRole('button', { name: /activar/i })).toBeNull();
    expect(screen.getByText(/Activar o desactivar una regla/)).toBeTruthy();
  });
});

describe('the detail of an entry', () => {
  it('renders its markdown emphasis as nodes and opens its OWN source', async () => {
    mockAnswers[RULES] = ok([
      rule({
        description_md: 'El dron asignado consta **sin marcado de clase**.',
        lead_time_days: 15,
        lead_time_verified: false,
        lead_time_note: 'El 15 no está en ninguna norma: el RD 517/2024 da un mes.',
        source_url: 'https://www.boe.es/eli/es/rd/2024/517',
        reviewed_at: '2026-08-12',
      }),
    ]);
    mockAnswers[TEMPLATES] = ok([]);
    const user = userEvent.setup();
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('revisado 2026-08-12')).toBeTruthy());
    expect(screen.queryByText('sin marcado de clase')).toBeNull();

    await user.press(first(screen.getAllByText('Detalle'), 'Detalle'));

    // The bold run is its own node, so the asterisks never reach the screen.
    expect(screen.getByText('sin marcado de clase')).toBeTruthy();
    expect(screen.getByText('El dron asignado consta ')).toBeTruthy();
    // The note that explains an unverified deadline is why the figure is not accented.
    expect(screen.getByText(/el RD 517\/2024 da un mes/)).toBeTruthy();

    await user.press(screen.getByText('Abrir la fuente'));
    expect(mockOpenBrowser).toHaveBeenCalledWith('https://www.boe.es/eli/es/rd/2024/517');
  });

  it('offers no detail on an entry that carries none', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Coordinación con la torre')).toBeTruthy());
    // `Detalle` is the label of the button, so with no `description_md` there is no
    // button — a closed door that says it is closed rather than one that opens empty.
    expect(screen.queryByText('Detalle')).toBeNull();
  });
});

describe('the studio´s own rules', () => {
  it('splits them from the house catalogue by `is_global`', async () => {
    mockAnswers[RULES] = ok([
      rule({ id: 'pr-1', code: 'CTR_COORDINATION', is_global: true }),
      rule({ id: 'pr-2', code: 'SEGURO_CLIENTE', title: 'Seguro del cliente', is_global: false }),
    ]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    // A regex and not the literal: `Kicker` puts the numeral and the label in the
    // SAME `<Text>`, because the caps come from `textTransform` and not the string.
    await waitFor(() => expect(screen.getByText(/Catálogo mantenido por Aerset/)).toBeTruthy());
    expect(screen.getByText(/Tus reglas/)).toBeTruthy();
    expect(screen.getByText('SEGURO_CLIENTE')).toBeTruthy();
    expect(screen.queryByText(/No tienes reglas propias/)).toBeNull();
  });

  it('says the common catalogue already covers it when there are none', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText(/No tienes reglas propias/)).toBeTruthy());
  });
});

describe('the operational checklists', () => {
  it('says out loud that they are NOT regulation, verbatim', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([template()]);
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Criterio operativo, no normativa')).toBeTruthy());
    expect(screen.getByText(' no son trámites')).toBeTruthy();
    expect(screen.getByText(/ningún organismo los exige/)).toBeTruthy();
  });

  it('counts its points and the ones this studio switched off', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([
      template({
        items: [
          item({ key: 'preflight.a' }),
          item({ key: 'preflight.b', label: 'Rachas revisadas', disabled_by_tenant: true }),
        ],
      }),
    ]);
    await paint(<RegulationScreen />);

    await waitFor(() =>
      expect(screen.getByText('Antes de despegar · 2 puntos · 1 desactivados')).toBeTruthy(),
    );
  });

  it('marks only a point that CITES a published text, and opens its source', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([
      template({
        items: [
          item({ key: 'preflight.criterio' }),
          item({
            key: 'preflight.fuente',
            label: 'Zona UAS comprobada en ENAIRE Drones',
            backing: 'SOURCED',
            source_url: 'https://drones.enaire.es',
            reviewed_at: '2026-08-01',
          }),
        ],
      }),
    ]);
    const user = userEvent.setup();
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Antes de despegar')).toBeTruthy());
    await user.press(first(screen.getAllByText('Detalle'), 'Detalle'));

    // One point out of two, which is the whole point of the column.
    expect(screen.getAllByText('Con fuente')).toHaveLength(1);
    expect(screen.getByText('revisado 2026-08-01')).toBeTruthy();

    await user.press(screen.getByText('Abrir la fuente'));
    expect(mockOpenBrowser).toHaveBeenCalledWith('https://drones.enaire.es');
  });

  it('offers no way to switch a point off', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([template()]);
    const user = userEvent.setup();
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Antes de despegar')).toBeTruthy());
    await user.press(first(screen.getAllByText('Detalle'), 'Detalle'));
    expect(screen.getByText('Viento por debajo del límite del fabricante')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /desactivar/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /borrar/i })).toBeNull();
  });

  it('says the three of the house already cover it when there are no own ones', async () => {
    mockAnswers[RULES] = ok([rule()]);
    mockAnswers[TEMPLATES] = ok([template()]);
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText(/No tienes checklists propias/)).toBeTruthy());
  });
});

describe('when it cannot be read', () => {
  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers[RULES] = refused();
    mockAnswers[TEMPLATES] = ok([]);
    await paint(<RegulationScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se ha podido leer el catálogo de normativa.')).toBeTruthy(),
    );
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    await paint(<RegulationScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
  });

  it('losing the checklists does NOT take the catalogue down', async () => {
    mockAnswers[RULES] = ok([rule()]);
    // No entry: that read rejects on its own.
    await paint(<RegulationScreen />);

    await waitFor(() => expect(screen.getByText('Coordinación con la torre')).toBeTruthy());
    expect(screen.getByText(/No tienes checklists propias/)).toBeTruthy();
  });
});
