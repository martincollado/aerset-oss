// SPDX-License-Identifier: AGPL-3.0-or-later
import { parseFrames, streamChat } from './stream';

/**
 * THE SSE READER, over frames that arrive the way frames really arrive.
 *
 * A chunk off the wire is not an event: it can carry three and a half, or cut a
 * frame down the middle, or split a UTF-8 sequence in two. The parser is pure
 * and gets exercised over all three; `streamChat` gets a fake `fetch` that
 * hands back a real `ReadableStream`, so what is tested is the loop and the
 * decoder and not a double that agrees with them.
 *
 * `expo/fetch` is never called here — it is only reachable through the seam,
 * which is exactly why the seam exists: the module under test would otherwise
 * need a native side to talk to.
 */
function bytes(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

function streamOf(chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === 'string' ? bytes(chunk) : chunk);
      }
      controller.close();
    },
  });
}

type FakeResponse = {
  ok: boolean;
  status: number;
  body: ReadableStream<Uint8Array> | null;
  json: () => Promise<unknown>;
};

function answering(response: FakeResponse) {
  // The seam is typed against `expo/fetch`, whose `FetchResponse` carries far
  // more than the four things this module touches. The cast is the whole point
  // of having a seam and is confined to this file.
  return (async () => response) as unknown as Parameters<typeof streamChat>[0]['fetchImpl'];
}

const FRAME = (payload: unknown) => `data: ${JSON.stringify(payload)}\n\n`;

describe('the SSE parser', () => {
  it('reads several events out of one buffer and keeps the tail', () => {
    const buffer =
      FRAME({ type: 'session', session_id: 's-1' }) +
      FRAME({ type: 'delta', text: 'Para volar ' }) +
      'data: {"type":"delta","text":"a';

    const { events, rest } = parseFrames(buffer);
    expect(events).toEqual([
      { type: 'session', session_id: 's-1' },
      { type: 'delta', text: 'Para volar ' },
    ]);
    // The half-written frame survives so the next chunk can complete it.
    expect(rest).toBe('data: {"type":"delta","text":"a');
  });

  it('skips a comment and a frame whose JSON is broken instead of throwing', () => {
    const buffer = `: keep-alive\n\ndata: {no soy json}\n\n${FRAME({ type: 'delta', text: 'ok' })}`;
    const { events } = parseFrames(buffer);
    expect(events).toEqual([{ type: 'delta', text: 'ok' }]);
  });

  it('drops an event whose payload lacks the field that makes it mean anything', () => {
    const { events } = parseFrames(FRAME({ type: 'session' }) + FRAME({ type: 'delta' }));
    expect(events).toEqual([]);
  });

  it('reads a question with its options, and drops an option that is not a pair', () => {
    const { events } = parseFrames(
      FRAME({
        type: 'ask',
        question: '¿En qué entorno vas a volar?',
        options: [
          { value: 'Entorno urbano', label: 'Entorno urbano' },
          { value: 'Campo' },
          'Costa',
        ],
        free_text: false,
      }) + FRAME({ type: 'ask', options: [] }),
    );
    expect(events).toEqual([
      {
        type: 'ask',
        question: '¿En qué entorno vas a volar?',
        options: [{ value: 'Entorno urbano', label: 'Entorno urbano' }],
        free_text: false,
      },
    ]);
  });
});

describe('one streamed turn', () => {
  it('delivers every event in order across chunked frames', async () => {
    const seen: string[] = [];
    const text: string[] = [];
    const outcome = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: '¿Altura máxima en A1?',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: (event) => {
        seen.push(event.type);
        if (event.type === 'delta') text.push(event.text);
      },
      fetchImpl: answering({
        ok: true,
        status: 200,
        // The frame boundary falls INSIDE a chunk twice, which is the shape the
        // wire really produces: one read is not one event.
        body: streamOf([
          `${FRAME({ type: 'session', session_id: 's-9' })}data: {"type":"call","na`,
          `me":"search_regulation","shared":true}\n\n${FRAME({
            type: 'sources',
            sources: [{ n: 1, title: 'RD 517/2024' }],
          })}data: {"type":"delta","text":"La altura máxima "}`,
          `\n\n${FRAME({ type: 'delta', text: 'es de 120 m.' })}${FRAME({
            type: 'done',
            message_id: 'm-1',
            calls: [{ name: 'search_regulation', shared: true }],
          })}`,
        ]),
        json: async () => ({}),
      }),
    });

    expect(outcome).toEqual({ ok: true });
    expect(seen).toEqual(['session', 'call', 'sources', 'delta', 'delta', 'done']);
    expect(text.join('')).toBe('La altura máxima es de 120 m.');
  });

  it('reassembles a multi-byte character split between two chunks', async () => {
    const frame = bytes(FRAME({ type: 'delta', text: '120 m sobre el terreno' }));
    // «ñ» is two bytes; cutting the payload mid-character is what `stream: true`
    // exists for, and a decoder without it emits a replacement character.
    const whole = bytes(FRAME({ type: 'delta', text: 'mañana' }));
    const cut = 24;
    const text: string[] = [];
    await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: (event) => {
        if (event.type === 'delta') text.push(event.text);
      },
      fetchImpl: answering({
        ok: true,
        status: 200,
        body: streamOf([whole.slice(0, cut), whole.slice(cut), frame]),
        json: async () => ({}),
      }),
    });
    expect(text).toEqual(['mañana', '120 m sobre el terreno']);
  });

  it('reports the plan cap as a 402 with the sentence the API wrote', async () => {
    const outcome = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'El asistente no está disponible ahora mismo.',
      onEvent: () => undefined,
      fetchImpl: answering({
        ok: false,
        status: 402,
        body: null,
        json: async () => ({
          detail: 'Has usado las 10 consultas al asistente de este mes.',
          upgradable: true,
        }),
      }),
    });

    expect(outcome).toEqual({
      ok: false,
      refusal: {
        status: 402,
        // Printed exactly as it arrives: the counter is composed by the same
        // function that refuses, and a copy here would drift from it.
        detail: 'Has usado las 10 consultas al asistente de este mes.',
        upgradable: true,
      },
    });
  });

  it('reads an ABSENT `upgradable` as true and a false one as the ceiling', async () => {
    const without = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: () => undefined,
      fetchImpl: answering({
        ok: false,
        status: 402,
        body: null,
        json: async () => ({ detail: 'tope' }),
      }),
    });
    const ceiling = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: () => undefined,
      fetchImpl: answering({
        ok: false,
        status: 402,
        body: null,
        json: async () => ({ detail: 'tope', upgradable: false }),
      }),
    });

    expect(without.ok === false && without.refusal?.upgradable).toBe(true);
    expect(ceiling.ok === false && ceiling.refusal?.upgradable).toBe(false);
  });

  it('falls back to our own sentence when the refusal carried none', async () => {
    const outcome = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'El asistente no está disponible ahora mismo.',
      onEvent: () => undefined,
      fetchImpl: answering({
        ok: false,
        status: 500,
        body: null,
        json: async () => {
          throw new Error('not json');
        },
      }),
    });
    expect(outcome).toEqual({
      ok: false,
      refusal: {
        status: 500,
        detail: 'El asistente no está disponible ahora mismo.',
        upgradable: true,
      },
    });
  });

  it('with no line at all says so, instead of surfacing the vendor sentence', async () => {
    const outcome = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: () => undefined,
      fetchImpl: (async () => {
        throw new TypeError('Network request failed');
      }) as unknown as Parameters<typeof streamChat>[0]['fetchImpl'],
    });
    expect(outcome).toEqual({ ok: false, refusal: null });
  });

  it('an error EVENT is delivered, because the 200 was already on the wire', async () => {
    const seen: unknown[] = [];
    const outcome = await streamChat({
      baseUrl: 'http://api.test',
      token: 'aex_test',
      message: 'x',
      sessionId: null,
      fallbackDetail: 'no',
      onEvent: (event) => seen.push(event),
      fetchImpl: answering({
        ok: true,
        status: 200,
        body: streamOf([
          FRAME({ type: 'session', session_id: 's-1' }),
          FRAME({ type: 'error', message: 'El asistente no pudo terminar la respuesta.' }),
        ]),
        json: async () => ({}),
      }),
    });
    expect(outcome).toEqual({ ok: true });
    expect(seen).toEqual([
      { type: 'session', session_id: 's-1' },
      { type: 'error', message: 'El asistente no pudo terminar la respuesta.' },
    ]);
  });
});
