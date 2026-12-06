// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import SupportScreen from '../../app/(app)/studio/soporte';

/**
 * SOPORTE, rendered.
 *
 * Lives here and not beside the screen for the reason `src/crew/screen.test.tsx`
 * writes down. What this file pins is the property the whole screen exists for:
 * the SEND says what travels with it, and a refusal prints the API's own sentence
 * — `clean_ticket` writes «Hace falta un asunto», which is worth more than «no se
 * ha podido enviar».
 */
type Ticket = components['schemas']['TicketOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockGet: Record<string, () => Promise<Answer>> = {};
const mockPost: Record<string, (body: unknown) => Promise<Answer>> = {};
const mockSentBodies: unknown[] = [];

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
    POST: (path: string, options?: { body?: unknown }) => {
      const answer = mockPost[path];
      if (!answer) return Promise.reject(new Error('no line'));
      mockSentBodies.push(options?.body);
      return answer(options?.body);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = (status: number, detail?: string) => () =>
  Promise.resolve({ error: detail ? { detail } : {}, response: { status } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

function ticket(over: Partial<Ticket> = {}): Ticket {
  return {
    id: 'tk-1',
    subject: 'No puedo guardar el rodaje del jueves',
    kind: 'problema',
    status: 'in_progress',
    plan: 'FREE',
    path: '/studio/rodajes/abc',
    created_at: '2026-08-11T08:49:59Z',
    last_activity: '2026-08-11T08:50:00Z',
    messages: 2,
    answered: true,
    ...over,
  };
}

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/**
 * Press «Escribirnos», which the screen paints TWICE when the list is empty —
 * once in its own section and once inside the empty state, so the two triggers
 * of one panel read as one thing (the web's issue #255). Either opens it.
 */
async function pressWrite() {
  const [write] = screen.getAllByRole('button', { name: 'Escribirnos' });
  if (!write) throw new Error('the screen offers no way to write to us');
  await userEvent.press(write);
}

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const key of Object.keys(mockGet)) delete mockGet[key];
  for (const key of Object.keys(mockPost)) delete mockPost[key];
  mockSentBodies.length = 0;
  mockGet['/v1/tenant'] = ok(STUDIO);
});

describe('the support threads', () => {
  it('lists a thread with its kind, its state and whether we answered', async () => {
    mockGet['/v1/support/tickets'] = ok([ticket()]);
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('Soporte')).toBeTruthy());
    expect(screen.getByText('No puedo guardar el rodaje del jueves')).toBeTruthy();
    expect(screen.getByText('Algo no funciona · 11 ago 2026')).toBeTruthy();
    expect(screen.getByText('En marcha')).toBeTruthy();
    // «Te hemos contestado» is NOT deduced from the state: a ticket in progress
    // may be waiting on us or waiting on you.
    expect(screen.getByText('Te hemos contestado')).toBeTruthy();
    expect(screen.getByText(/2 mensajes · última actividad el 11 ago 2026/)).toBeTruthy();
  });

  it('resolved threads are NOT hidden', async () => {
    mockGet['/v1/support/tickets'] = ok([ticket({ status: 'resolved', answered: false })]);
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('Resuelto')).toBeTruthy());
    expect(screen.queryByText('Te hemos contestado')).toBeNull();
  });

  it('says the whole thread is read in the studio instead of pretending to open it', async () => {
    mockGet['/v1/support/tickets'] = ok([ticket()]);
    await paint(<SupportScreen />);

    await waitFor(() =>
      expect(screen.getByText(/El hilo entero se lee en el estudio/)).toBeTruthy(),
    );
  });

  it('offers to write from the empty state', async () => {
    mockGet['/v1/support/tickets'] = ok([]);
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('No nos has escrito todavía')).toBeTruthy());
    expect(screen.getAllByText('Escribirnos').length).toBeGreaterThan(0);
  });
});

describe('writing to us', () => {
  it('will not send an empty form, and says what travels with it', async () => {
    mockGet['/v1/support/tickets'] = ok([]);
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('Soporte')).toBeTruthy());
    await pressWrite();

    await waitFor(() => expect(screen.getByText('Asunto')).toBeTruthy());
    // Collecting context in silence is what stops a support form from being used.
    expect(screen.getByText(/Va con tu plan, el entorno y la pantalla/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeDisabled();
  });

  it('sends the kind, the subject, the body and the screen it was written from', async () => {
    mockGet['/v1/support/tickets'] = ok([]);
    mockPost['/v1/support/tickets'] = ok(ticket());
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('Soporte')).toBeTruthy());
    await pressWrite();
    await waitFor(() => expect(screen.getByText('Asunto')).toBeTruthy());

    await userEvent.press(screen.getByRole('button', { name: 'Una pregunta' }));
    // `paste` and not `type` (#302): what is asserted is what is SENT, and typing
    // it key by key re-renders the whole form per character — measured on the
    // report form with the machine loaded, 1.3 s → 0.5 s per test.
    await userEvent.paste(screen.getByLabelText('Asunto'), 'La bolsa no me deja publicar');
    await userEvent.paste(screen.getByLabelText('Cuéntanoslo'), 'Pulso publicar y no pasa nada.');
    await userEvent.press(screen.getByRole('button', { name: 'Enviar' }));

    await waitFor(() => expect(mockSentBodies).toHaveLength(1));
    expect(mockSentBodies[0]).toEqual({
      kind: 'pregunta',
      subject: 'La bolsa no me deja publicar',
      body: 'Pulso publicar y no pasa nada.',
      // The ONE piece of context this client contributes, spelled with the app's
      // own prefix so an inbox row says where it happened.
      path: 'app:/studio/soporte',
    });
    await waitFor(() => expect(screen.getByText('Enviado. Te contestamos por aquí.')).toBeTruthy());
  });

  it('prints the API refusal and keeps what was typed', async () => {
    mockGet['/v1/support/tickets'] = ok([]);
    // The 409 of the unique index on `status = 'new'`, written by the API in
    // words a person can read. A second wording here would be this screen
    // becoming a second authority on what happened.
    mockPost['/v1/support/tickets'] = refused(
      409,
      'Ya nos has escrito sobre eso y todavía no lo hemos mirado. Vamos a ello.',
    );
    await paint(<SupportScreen />);

    await waitFor(() => expect(screen.getByText('Soporte')).toBeTruthy());
    await pressWrite();
    await waitFor(() => expect(screen.getByText('Asunto')).toBeTruthy());

    await userEvent.paste(screen.getByLabelText('Asunto'), 'Ya lo conté ayer');
    await userEvent.paste(screen.getByLabelText('Cuéntanoslo'), 'Ocho líneas de contexto.');
    await userEvent.press(screen.getByRole('button', { name: 'Enviar' }));

    await waitFor(() => expect(screen.getByText(/Ya nos has escrito sobre eso/)).toBeTruthy());
    // The eight lines are still there: a refusal that empties the form charges
    // somebody for the favour of telling us.
    expect(screen.getByDisplayValue('Ocho líneas de contexto.')).toBeTruthy();
  });
});
