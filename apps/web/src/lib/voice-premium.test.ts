// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The premium voice never decides whether an alert is said (#341, wave D).
 *
 * Driven with a fake `fetch` and a fake audio element: whatever the server or the
 * device answers, the pilot hears the phrase — through ElevenLabs when it can, with
 * the system voice and the SAME words when it cannot.
 */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type PlayableAudio,
  type PremiumSpokenAlert,
  premiumVoice,
  VOICE_PHRASE_URL,
  type Voice,
  type VoiceStatus,
} from './voice-premium.ts';

const STATUS: VoiceStatus = {
  premium: true,
  reason: null,
  plan: 'PRO',
  minutes_limit: 60,
  minutes_used: 3,
  seconds_remaining: 3400,
  alerts_model: 'eleven_v4',
  answers_model: 'eleven_v4',
  transcription_model: 'scribe_v2',
  preferences: { style: 'natural', report_every_min: 15, premium: true, voice_gender: 'm' },
  styles: ['natural', 'aeronautical'],
  report_every_options: [0, 10, 15, 30],
  genders: ['m', 'f'],
  reasons: ['live.wind.now', 'live.report.periodic'],
  plan_minutes: [0, 15, 60, 240],
  renews_on: '2026-11-01',
  assistant_left: 120,
  assistant_upgradable: true,
};

const WIND: PremiumSpokenAlert = {
  key: 'wind.now',
  reason: 'live.wind.now',
  facts: { factor: 'GUSTS', measured_ms: 12.4, limit_ms: 10, own_limit: true },
  message: 'Rachas de 12,4 m/s.',
};

function harness(answer: () => Promise<Response>, status: VoiceStatus | null = STATUS) {
  const said: string[] = [];
  const played: Blob[] = [];
  const requests: { url: string; body: unknown }[] = [];
  let closedWith: string | null | undefined;
  let remaining: number | undefined;
  const fallback: Voice = {
    id: 'system',
    available: () => true,
    speak: (text) => said.push(text),
    cancel: () => {},
  };
  const voice = premiumVoice({
    fallback,
    status: () => status,
    style: () => 'natural',
    onClosed: (code) => {
      closedWith = code;
    },
    onSpent: (s) => {
      remaining = s;
    },
    deps: {
      fetch: async (url, init) => {
        requests.push({ url: String(url), body: JSON.parse(String(init?.body)) });
        return answer();
      },
      audio(blob): PlayableAudio {
        played.push(blob);
        return { play: async () => {}, pause: () => {}, onended: null };
      },
      online: () => true,
    },
  });
  return {
    voice,
    said,
    played,
    requests,
    closed: () => closedWith,
    remaining: () => remaining,
  };
}

const settle = () => new Promise((r) => setTimeout(r, 10));

test('a structured alert is sent as reason and facts, never as text, and plays', async () => {
  const h = harness(
    async () =>
      new Response(new Uint8Array([0xff, 0xfb]), {
        headers: { 'content-type': 'audio/mpeg', 'x-voice-remaining-s': '3396' },
      }),
  );
  h.voice.speak('Viento previsto ahora: rachas…', 'es', WIND);
  await settle();
  assert.equal(h.requests[0].url, VOICE_PHRASE_URL);
  assert.deepEqual(h.requests[0].body, {
    reason: 'live.wind.now',
    facts: WIND.facts,
    locale: 'es',
    style: 'natural',
    // The pilot's GENDER picks one of our voices; the voice itself is never named.
    gender: 'm',
  });
  assert.equal(h.played.length, 1);
  assert.deepEqual(h.said, []);
  assert.equal(h.remaining(), 3396);
});

for (const status of [402, 429, 500, 503]) {
  test(`a ${status} says the same words with the system voice`, async () => {
    const h = harness(async () =>
      Response.json({ code: status === 402 ? 'voice.quota_exhausted' : 'x' }, { status }),
    );
    h.voice.speak('Las palabras.', 'es', WIND);
    await settle();
    assert.deepEqual(h.said, ['Las palabras.']);
    assert.equal(h.played.length, 0);
    if (status === 402) {
      assert.equal(h.closed(), 'voice.quota_exhausted');
      h.voice.speak('Otra.', 'es', WIND);
      assert.equal(h.requests.length, 1, 'after a 402 the server is not asked again');
      assert.deepEqual(h.said, ['Las palabras.', 'Otra.']);
    }
  });
}

test('a network failure says it with the system voice', async () => {
  const h = harness(async () => {
    throw new TypeError('offline');
  });
  h.voice.speak('Sin red.', 'es', WIND);
  await settle();
  assert.deepEqual(h.said, ['Sin red.']);
});

test('no alert, an unknown reason, or no premium go straight to the system voice', async () => {
  const h = harness(async () => new Response(null, { status: 200 }));
  h.voice.speak('El parte que compuso el cliente.', 'es');
  h.voice.speak('Otra razón.', 'es', { ...WIND, reason: 'live.kp.storm' });
  await settle();
  assert.equal(h.requests.length, 0);
  assert.deepEqual(h.said, ['El parte que compuso el cliente.', 'Otra razón.']);

  const free = harness(async () => new Response(null), { ...STATUS, premium: false });
  assert.equal(free.voice.available(), false);
  free.voice.speak('Gratis.', 'es', WIND);
  assert.equal(free.requests.length, 0);
  assert.deepEqual(free.said, ['Gratis.']);
});

test('an answer without audio is read aloud by the system voice', () => {
  const h = harness(async () => new Response(null));
  h.voice.playAnswer(
    {
      question: '¿Viento?',
      answer: 'Rachas de 9 m/s según la previsión.',
      conversation_id: 'c',
      message_id: 'm',
      truncated: false,
      audio_b64: null,
      audio_mime: null,
      voice_reason: 'not_in_plan',
      seconds_remaining: 0,
    },
    'es',
  );
  assert.deepEqual(h.said, ['Rachas de 9 m/s según la previsión.']);
});

test('nothing is HEARD before the earcon ends, and a fallback hands it on (one chime)', async () => {
  const order: string[] = [];
  let ring!: () => void;
  const after = new Promise<void>((resolve) => {
    ring = () => {
      order.push('earcon ended');
      resolve();
    };
  });
  const played: string[] = [];
  const handed: (Promise<void> | undefined)[] = [];
  const outcomes: boolean[] = [];
  const voice = premiumVoice({
    fallback: {
      id: 'system',
      available: () => true,
      speak: (_text, _locale, _alert, given) => {
        handed.push(given);
      },
      cancel: () => {},
    },
    status: () => STATUS,
    style: () => 'natural',
    onOutcome: (ok) => outcomes.push(ok),
    deps: {
      fetch: async () =>
        new Response(new Uint8Array([0xff, 0xfb]), { headers: { 'content-type': 'audio/mpeg' } }),
      audio: (): PlayableAudio => ({
        play: async () => {
          order.push('voice');
          played.push('voice');
        },
        pause: () => {},
        onended: null,
      }),
      online: () => true,
    },
  });
  voice.speak('Rachas.', 'es', WIND, after);
  await settle();
  assert.deepEqual(played, [], 'the voice started before the earcon ended');
  ring();
  await settle();
  assert.deepEqual(order, ['earcon ended', 'voice']);
  assert.deepEqual(outcomes, [true]);

  // A failure: the SAME earcon promise goes to the system voice — it rings once.
  const failing = premiumVoice({
    fallback: {
      id: 'system',
      available: () => true,
      speak: (_t, _l, _a, given) => handed.push(given),
      cancel: () => {},
    },
    status: () => STATUS,
    style: () => 'natural',
    onOutcome: (ok) => outcomes.push(ok),
    deps: {
      fetch: async () => new Response('x', { status: 503 }),
      audio: (): PlayableAudio => ({ play: async () => {}, pause: () => {}, onended: null }),
      online: () => true,
    },
  });
  const chime = Promise.resolve();
  failing.speak('Rachas.', 'es', WIND, chime);
  await settle();
  assert.equal(handed.at(-1), chime);
  assert.deepEqual(outcomes, [true, false], 'a premium failure is told to the indicator');
});
