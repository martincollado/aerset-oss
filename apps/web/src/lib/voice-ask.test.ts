// SPDX-License-Identifier: AGPL-3.0-or-later
/** «Preguntar» sends what it has and never throws (#341, wave D). */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { reportAlert, reportFacts } from './live-announcer.ts';
import { ask, askStreamed } from './voice-ask.ts';

test('a recorded question travels as audio with its duration', async () => {
  let sent: FormData | undefined;
  const result = await ask(
    {
      shootId: 's',
      sessionId: 'x',
      recording: {
        blob: new Blob(['a'], { type: 'audio/webm' }),
        mime: 'audio/webm',
        durationMs: 2100,
      },
    },
    async (_url, init) => {
      sent = init?.body as FormData;
      return Response.json({ answer: 'Hola', audio_b64: null });
    },
  );
  assert.equal(result.ok, true);
  assert.equal(sent?.get('shoot_id'), 's');
  assert.equal(sent?.get('session_id'), 'x');
  assert.equal(sent?.get('duration_ms'), '2100');
  assert.ok(sent?.get('audio') instanceof Blob);
});

test('a refusal is a result with its code, and a dead network is status 0', async () => {
  const refused = await ask({ shootId: 's', question: '¿?' }, async () =>
    Response.json({ code: 'voice.nothing_heard', detail: 'No hemos entendido' }, { status: 422 }),
  );
  assert.deepEqual(refused, {
    ok: false,
    status: 422,
    code: 'voice.nothing_heard',
    detail: 'No hemos entendido',
    upgradable: null,
  });
  const dead = await ask({ shootId: 's', question: 'x' }, async () => {
    throw new TypeError('offline');
  });
  assert.deepEqual(dead, {
    ok: false,
    status: 0,
    code: null,
    detail: null,
    upgradable: null,
    cancelled: false,
  });
  // The assistant's quota travels with whether a plan above lifts it.
  const spent = await ask({ shootId: 's', question: 'x' }, async () =>
    Response.json({ detail: 'Sin consultas', upgradable: true }, { status: 402 }),
  );
  assert.equal(spent.ok, false);
  assert.equal(!spent.ok && spent.upgradable, true);
  // A question cancelled from the panel is not a failure to say.
  const controller = new AbortController();
  controller.abort();
  const cancelled = await ask(
    { shootId: 's', question: 'x', signal: controller.signal },
    async () => {
      throw new DOMException('aborted', 'AbortError');
    },
  );
  assert.equal(!cancelled.ok && cancelled.cancelled, true);
});

test('the report facts name the light left, the wind and the traffic', () => {
  const facts = reportFacts({
    sunsetInS: 2700,
    civilDuskInS: 4500,
    windMs: 6,
    gustsMs: 9.2,
    limitMs: 10,
    trafficCount: 0,
    nearestKm: null,
  });
  assert.deepEqual(facts, {
    light_event: 'sunset',
    light_minutes: 45,
    wind_ms: 6,
    gusts_ms: 9.2,
    limit_ms: 10,
    traffic_count: 0,
  });
  const alert = reportAlert(facts, 'es', 'natural');
  assert.equal(alert.reason, 'live.report.periodic');
  assert.match(alert.message, /no todo el tráfico la emite/);
  assert.equal(
    reportFacts({
      ...{ sunsetInS: -60, civilDuskInS: -10 },
      windMs: null,
      gustsMs: null,
      limitMs: null,
      trafficCount: null,
      nearestKm: null,
    }).light_event,
    'dark',
  );
});

// --- «Preguntar» streamed (the owner, 2026-10-01: no dead «pensando») ---------------

function sseResponse(frames: object[], cut = 11): Response {
  // Chunked at an awkward size on purpose: frames and UTF-8 characters split in two.
  const bytes = new TextEncoder().encode(
    frames.map((f) => `data: ${JSON.stringify(f)}\n\n`).join(''),
  );
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += cut) controller.enqueue(bytes.slice(i, i + cut));
      controller.close();
    },
  });
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } });
}

const DONE = {
  type: 'done',
  question: '¿Qué viento hay?',
  answer: 'Unos cinco metros por segundo, según la previsión de Open-Meteo. Mañana.',
  conversation_id: 'c',
  message_id: 'm',
  truncated: false,
  audio_b64: null,
  audio_mime: null,
  voice_reason: 'not_in_plan',
  seconds_remaining: 0,
};

test('the stream hands each step on and ends with the same answer as the JSON route', async () => {
  const seen: string[] = [];
  let url = '';
  const result = await askStreamed(
    { shootId: 's', question: '¿Qué viento hay?' },
    (event) => seen.push(event.type === 'call' ? `call:${event.name}:${event.state}` : event.type),
    async (u) => {
      url = String(u);
      return sseResponse([
        { type: 'heard', question: '¿Qué viento hay?' },
        { type: 'call', name: 'flight_requirements', id: 'a', state: 'running', ms: 0 },
        { type: 'call', name: 'flight_requirements', id: 'a', state: 'done', ms: 900 },
        { type: 'answer', answer: DONE.answer },
        DONE,
      ]);
    },
  );
  assert.equal(url, '/studio/api/voz/pregunta/stream');
  assert.deepEqual(seen, [
    'heard',
    'call:flight_requirements:running',
    'call:flight_requirements:done',
    'answer',
  ]);
  assert.equal(result.ok, true);
  assert.equal(result.ok && result.answer.voice_reason, 'not_in_plan');
  assert.equal(result.ok && result.answer.answer, DONE.answer);
});

test('an error frame is a refusal with its code and status, like an HTTP one', async () => {
  const result = await askStreamed(
    { shootId: 's', question: 'x' },
    () => {},
    async () =>
      sseResponse([
        { type: 'heard', question: 'x' },
        {
          type: 'error',
          message: 'No hemos entendido ninguna palabra.',
          code: 'voice.nothing_heard',
          status: 422,
        },
      ]),
  );
  assert.deepEqual(result, {
    ok: false,
    status: 422,
    code: 'voice.nothing_heard',
    detail: 'No hemos entendido ninguna palabra.',
    upgradable: null,
  });
});

test('an API without the stream is asked the old way; a refusal before it opens is kept', async () => {
  const urls: string[] = [];
  const fallback = await askStreamed(
    { shootId: 's', question: 'x' },
    () => {},
    async (u) => {
      urls.push(String(u));
      return String(u).endsWith('/stream')
        ? new Response(null, { status: 404 })
        : Response.json({ ...DONE, type: undefined });
    },
  );
  assert.deepEqual(urls, ['/studio/api/voz/pregunta/stream', '/studio/api/voz/pregunta']);
  assert.equal(fallback.ok, true);
  const spent = await askStreamed(
    { shootId: 's', question: 'x' },
    () => {},
    async () => Response.json({ detail: 'Sin consultas', upgradable: false }, { status: 402 }),
  );
  assert.equal(!spent.ok && spent.status, 402);
  assert.equal(!spent.ok && spent.upgradable, false);
});

test('a stream that ends without its last word is a failure, never a hang', async () => {
  const result = await askStreamed(
    { shootId: 's', question: 'x' },
    () => {},
    async () => sseResponse([{ type: 'heard', question: 'x' }]),
  );
  assert.equal(result.ok, false);
  assert.equal(!result.ok && result.status, 502);
});
