// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import * as WebBrowser from 'expo-web-browser';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import AssistantScreen from '../../app/(app)/studio/asistente';
import type { ChatEvent } from './stream';

/**
 * THE ASSISTANT, RENDERED.
 *
 * ## Two seams, and only two
 *
 * `@/api/client`, so the typed client answers from a table — the shape
 * `src/flights/screens.test.tsx` uses one floor up; and `@/assistant/stream`,
 * whose `streamChat` is replaced by a function that plays a script of events.
 * That second one is not laziness: the reader itself is measured over real
 * chunked frames in `stream.test.ts`, and what is left to prove HERE is that
 * the screen wires those events to the right bubble — that a `delta` lands on
 * the answer being written and not on the question above it, and that a 402
 * comes out grey.
 *
 * Everything else is the real thing: the real `SessionProvider` (so the
 * credential behaves as it does on a phone), the real catalogue, the real kit
 * and the real `briefingBlocks`.
 */
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockAnswers: Record<string, () => Promise<Answer>> = {};
/**
 * What the fake stream plays, in order, before it resolves. The `mock` prefix is
 * jest's own escape hatch: a module factory may not reach for an outer variable
 * unless its name says it is one of these.
 */
let mockScript: { events: ChatEvent[]; outcome: unknown } = {
  events: [],
  outcome: { ok: true },
};
const mockSent: { message: string; sessionId: string | null }[] = [];

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    // A getter: the factory runs while this file's imports are hoisted, before
    // `mockRouter` has been assigned.
    get router() {
      return mockRouter;
    },
    // On a phone this fires when the screen comes back; here mounting IS focus.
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
jest.mock('expo-web-browser', () => ({ openBrowserAsync: jest.fn(async () => undefined) }));

jest.mock('@/assistant/stream', () => ({
  streamChat: jest.fn(
    async ({
      message,
      sessionId,
      onEvent,
    }: {
      message: string;
      sessionId: string | null;
      onEvent: (event: ChatEvent) => void;
    }) => {
      mockSent.push({ message, sessionId });
      for (const event of mockScript.events) onEvent(event);
      return mockScript.outcome;
    },
  ),
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => mockAnswerFor(path),
    POST: (path: string) => mockAnswerFor(path),
    PATCH: (path: string) => mockAnswerFor(path),
    DELETE: (path: string) => mockAnswerFor(path),
  }),
}));

function mockAnswerFor(path: string) {
  const answer = mockAnswers[path];
  // No entry means a TRANSPORT failure, which is what `openapi-fetch` does with
  // no line: it REJECTS. A resolved «empty» answer would be a friendlier client
  // than the real one, and that is how a screen ships untested.
  if (!answer) return Promise.reject(new Error('no line'));
  return answer();
}

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

const MINE = {
  id: '01a08747-f97b-74d0-a48f-d92ed47b0307',
  title: '¿Qué altura máxima permite la A2?',
  updated_at: '2026-09-08T17:47:16.202708Z',
  mine: true,
  shared_at: null,
  author: 'Lucia Ortega',
};

const A_COLLEAGUES = {
  id: '01a08747-a832-7ad0-a6b1-735d7b61b6ab',
  title: 'Cómo se tramita un vuelo en CTR',
  updated_at: '2026-09-07T10:00:00Z',
  mine: false,
  shared_at: '2026-09-07T11:00:00Z',
  author: 'Ana Pérez',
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
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/agent/sessions'] = ok([]);
  mockScript = { events: [], outcome: { ok: true } };
  mockSent.length = 0;
  mockRouter.push.mockClear();
  (WebBrowser.openBrowserAsync as jest.Mock).mockClear();
});

describe('the assistant', () => {
  it('opens on an empty thread that says what can be asked, with the legal line under it', async () => {
    await paint(<AssistantScreen />);

    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());
    expect(
      screen.getByText(
        'Pregunta por tus rodajes, tu equipo, tus documentos o por la normativa española.',
      ),
    ).toBeTruthy();
    // Verbatim from the web's catalogue, printed where the web prints it.
    expect(
      screen.getByText(
        'No es asesoramiento legal. El operador es responsable de verificar la normativa vigente.',
      ),
    ).toBeTruthy();
  });

  it('appends the question and grows the answer as the deltas arrive', async () => {
    mockScript = {
      events: [
        { type: 'session', session_id: 's-1' },
        { type: 'call', name: 'search_regulation', shared: true },
        {
          type: 'sources',
          sources: [
            { n: 1, title: 'RD 517/2024', source: 'BOE', doc_type: 'Reglamento', vintage: '2024' },
          ],
        },
        { type: 'delta', text: '**La altura máxima** es de 120 m ' },
        { type: 'delta', text: 'sobre el terreno [1].' },
        { type: 'done', message_id: 'm-1', calls: [{ name: 'search_regulation', shared: true }] },
      ],
      outcome: { ok: true },
    };
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.paste(screen.getByLabelText('Pregunta al asistente'), '¿Altura máxima en A1?');
    await user.press(screen.getByRole('button', { name: /enviar/i }));

    await waitFor(() => expect(screen.getByText('¿Altura máxima en A1?')).toBeTruthy());
    // The two deltas are ONE answer, with the emphasis markers removed by
    // `briefingBlocks` and the citation marker kept exactly as the model wrote it.
    expect(screen.getByText('La altura máxima es de 120 m sobre el terreno [1].')).toBeTruthy();
    expect(screen.getByText('[1] RD 517/2024')).toBeTruthy();
    // `doc_type` LEADS the attribution: it is the coarsest thing about a citation
    // and tells a reader whether they are looking at a regulation, a guide or a
    // form before they read the name. It is the API's field and never the
    // model's — the same rule that keeps a link the model wrote unpressable.
    expect(screen.getByText('Reglamento · BOE · 2024')).toBeTruthy();
    // The tool it consulted, named by the catalogue and not by its API id.
    expect(screen.getByText('normativa')).toBeTruthy();
    // A first question opens the thread, so nothing was continued.
    expect(mockSent).toEqual([{ message: '¿Altura máxima en A1?', sessionId: null }]);
  });

  it('paints a question as buttons and sends the pressed option as the next message', async () => {
    mockScript = {
      events: [
        { type: 'session', session_id: 's-1' },
        {
          type: 'ask',
          question: '¿En qué entorno vas a volar?',
          options: [
            { value: 'Entorno urbano', label: 'Entorno urbano' },
            { value: 'Campo', label: 'Campo' },
          ],
          free_text: false,
        },
        { type: 'delta', text: '¿En qué entorno vas a volar?' },
        { type: 'done', message_id: 'm-1', calls: [] },
      ],
      outcome: { ok: true },
    };
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.paste(screen.getByLabelText('Pregunta al asistente'), '¿Puedo volar en Santander?');
    await user.press(screen.getByRole('button', { name: /enviar/i }));
    await waitFor(() => expect(screen.getByText('¿En qué entorno vas a volar?')).toBeTruthy());
    // The caption says the options are the whole vocabulary (`free_text: false`).
    expect(screen.getByText('Elige una opción')).toBeTruthy();

    // Pressing a chip SENDS its label through the same path the keyboard uses,
    // continuing the thread pinned by the `session` event. The second turn is a
    // plain answer: the script is what the fake stream replays, and replaying
    // the question would paint fresh chips on the NEW bubble — correct, and not
    // what this assertion is about.
    mockScript = {
      events: [
        { type: 'session', session_id: 's-1' },
        { type: 'delta', text: 'En campo, el régimen que aplica es A3.' },
        { type: 'done', message_id: 'm-2', calls: [] },
      ],
      outcome: { ok: true },
    };
    await user.press(screen.getByRole('button', { name: 'Campo' }));
    await waitFor(() =>
      expect(mockSent).toEqual([
        { message: '¿Puedo volar en Santander?', sessionId: null },
        { message: 'Campo', sessionId: 's-1' },
      ]),
    );
    // And the question is no longer the last bubble, so its buttons are gone:
    // the answer to it is the message just sent.
    expect(screen.queryByRole('button', { name: 'Campo' })).toBeNull();
  });

  it('paints the plan cap GREY, in its OWN words, with no failure frame and no way to buy', async () => {
    mockScript = {
      events: [],
      outcome: {
        ok: false,
        refusal: {
          status: 402,
          detail:
            'Has usado las 10 consultas al asistente de este mes. El contador se reinicia el día 1.',
          upgradable: true,
        },
      },
    };
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.type(screen.getByLabelText('Pregunta al asistente'), '¿Y de noche?');
    await user.press(screen.getByRole('button', { name: /enviar/i }));

    await waitFor(() => expect(screen.getByText('Tope de tu plan')).toBeTruthy());
    // The app's sentence, never the API's: the API's names the plans above, and
    // App Store 3.1.1 / Google Play payments keep that out of an app (build 5).
    expect(
      screen.getByText(
        'Has llegado al tope de tu plan este mes. Las consultas se renuevan el día 1.',
      ),
    ).toBeTruthy();
    // `DESIGN.md`: a plan cap is NOT an outage, so it must not announce itself
    // like one — only a `bad` notice carries the alert role.
    expect(screen.queryByRole('alert')).toBeNull();
    // And NO way to a plan: no «ver planes», no button, no browser.
    expect(screen.queryByText(/planes/i)).toBeNull();
    expect(screen.queryByText('Escríbenos')).toBeNull();
    expect(WebBrowser.openBrowserAsync).not.toHaveBeenCalled();
  });

  it('offers support, in the app, only at the very top where there is no plan above', async () => {
    mockScript = {
      events: [],
      outcome: {
        ok: false,
        refusal: { status: 402, detail: 'techo del plan Experto', upgradable: false },
      },
    };
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.type(screen.getByLabelText('Pregunta al asistente'), '¿Y de noche?');
    await user.press(screen.getByRole('button', { name: /enviar/i }));

    await waitFor(() => expect(screen.getByText('Tope de tu plan')).toBeTruthy());
    expect(screen.queryByText(/Experto/)).toBeNull();
    await user.press(screen.getByText('Escríbenos'));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/soporte');
    expect(WebBrowser.openBrowserAsync).not.toHaveBeenCalled();
  });

  it('a broken stream wears the failure frame and invites a retry', async () => {
    mockScript = {
      events: [],
      outcome: { ok: false, refusal: null },
    };
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.type(screen.getByLabelText('Pregunta al asistente'), 'x');
    await user.press(screen.getByRole('button', { name: /enviar/i }));

    await waitFor(() =>
      expect(
        screen.getByText('Se cortó la conexión con el asistente. Vuelve a intentarlo.'),
      ).toBeTruthy(),
    );
    expect(screen.getByRole('alert')).toBeTruthy();
  });
});

describe('the conversations', () => {
  it('lists them with their date and says whose each one is', async () => {
    mockAnswers['/v1/agent/sessions'] = ok([MINE, A_COLLEAGUES]);
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /conversaciones/i }));

    await waitFor(() => expect(screen.getByText('¿Qué altura máxima permite la A2?')).toBeTruthy());
    expect(screen.getByText('Cómo se tramita un vuelo en CTR')).toBeTruthy();
    // The list mixes one's own with what a colleague shared, so every row says
    // whose it is: a label that only appears sometimes reads as a bug.
    expect(screen.getByText(/de Ana Pérez/)).toBeTruthy();
    expect(screen.getByText('Compartida')).toBeTruthy();
    expect(screen.getByText('Solo lectura')).toBeTruthy();
    // The promise, written where the list is read.
    expect(
      screen.getByText(
        'Tus conversaciones son privadas. Solo las verá el resto del estudio si tú las compartes.',
      ),
    ).toBeTruthy();
  });

  it('offers rename and delete on one’s OWN and neither on a shared one', async () => {
    mockAnswers['/v1/agent/sessions'] = ok([MINE, A_COLLEAGUES]);
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());
    await user.press(screen.getByRole('button', { name: /conversaciones/i }));

    // Sharing grants reading, not the pen (#197): exactly one row has each.
    await waitFor(() =>
      expect(screen.getAllByRole('button', { name: /renombrar/i })).toHaveLength(1),
    );
    expect(screen.getAllByRole('button', { name: /^borrar$/i })).toHaveLength(1);
  });

  it('deleting confirms in the row and asks the SERVER for the list again', async () => {
    mockAnswers['/v1/agent/sessions'] = ok([MINE]);
    mockAnswers['/v1/agent/sessions/{session_id}'] = () =>
      Promise.resolve({ data: undefined, response: { status: 204 } });
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());
    await user.press(screen.getByRole('button', { name: /conversaciones/i }));
    await waitFor(() => expect(screen.getByText('¿Qué altura máxima permite la A2?')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /^borrar$/i }));
    // The confirmation lives in the row and the destructive button is NOT where
    // the finger just was — `DESIGN.md`.
    await waitFor(() => expect(screen.getByText(/Borrar del todo/)).toBeTruthy());
    expect(screen.getByRole('button', { name: /cancelar/i })).toBeTruthy();

    mockAnswers['/v1/agent/sessions'] = ok([]);
    await user.press(screen.getByRole('button', { name: /borrar del todo/i }));

    await waitFor(() => expect(screen.getByText('Todavía no hay conversaciones.')).toBeTruthy());
  });

  it('opening one restores what was said, thumbs included', async () => {
    mockAnswers['/v1/agent/sessions'] = ok([MINE]);
    mockAnswers['/v1/agent/sessions/{session_id}/messages'] = ok([
      {
        id: 'm-1',
        role: 'user',
        content: '¿Qué altura máxima permite la A2?',
        feedback: null,
        calls: [],
        citations: [],
        created_at: '2026-09-08T17:47:00Z',
      },
      {
        id: 'm-2',
        role: 'model',
        content: 'La A2 permite 120 m sobre el terreno [1].',
        feedback: null,
        calls: [],
        // `doc_type` is `null` on EVERY transcript written before contract 1.9.0
        // and is not backfilled, so an old thread keeps the two-part line it has
        // always had rather than wearing a placeholder for a field nobody stored.
        citations: [{ n: 1, title: 'RD 517/2024', source: 'BOE', doc_type: null }],
        created_at: '2026-09-08T17:47:16Z',
      },
    ]);
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());
    await user.press(screen.getByRole('button', { name: /conversaciones/i }));
    await waitFor(() => expect(screen.getByText('¿Qué altura máxima permite la A2?')).toBeTruthy());

    await user.press(screen.getByLabelText('¿Qué altura máxima permite la A2?'));

    await waitFor(() =>
      expect(screen.getByText('La A2 permite 120 m sobre el terreno [1].')).toBeTruthy(),
    );
    // Nothing where the type would be, and no separator left hanging.
    expect(screen.getByText('BOE')).toBeTruthy();
    // The row exists, so the answer can be voted on — and the thumb carries no
    // colour, only its own shape and its accessible name.
    expect(screen.getByLabelText('Respuesta útil')).toBeTruthy();
    expect(screen.getByLabelText('Respuesta no útil')).toBeTruthy();
  });

  it('says the list could not be read instead of showing an empty one', async () => {
    delete mockAnswers['/v1/agent/sessions'];
    const user = userEvent.setup();
    await paint(<AssistantScreen />);
    await waitFor(() => expect(screen.getByText('Asistente')).toBeTruthy());
    await user.press(screen.getByRole('button', { name: /conversaciones/i }));

    await waitFor(() =>
      expect(screen.getByText('No se han podido leer las conversaciones.')).toBeTruthy(),
    );
    expect(screen.queryByText('Todavía no hay conversaciones.')).toBeNull();
  });
});
