// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react-native';
import createClient from 'openapi-fetch';
import type { paths } from '@/api/schema';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { askQuestionStreamed } from './api';
import { applyAskEvent, startProgress } from './core';
import { AnswerPanel } from './parts';

/**
 * «Preguntar» streamed on the phone (the owner, 2026-10-01: no dead «pensando»).
 *
 * The transport is React Native's XHR, whose `responseText` grows as the body
 * arrives; the fake below delivers the body in awkward pieces with `onprogress`,
 * the way the native side does, so the reader is measured on split frames.
 */
type Script = { status: number; pieces: string[] } | 'offline';

function fakeXhr(scripts: Script[], urls: string[]) {
  class FakeXhr {
    status = 0;
    readyState = 0;
    responseText = '';
    responseType = '';
    onprogress: (() => void) | null = null;
    onreadystatechange: (() => void) | null = null;
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    ontimeout: (() => void) | null = null;
    private url = '';
    open(_method: string, url: string) {
      this.url = url;
    }
    setRequestHeader() {}
    getAllResponseHeaders() {
      return 'content-type: text/event-stream';
    }
    get response() {
      return this.responseText;
    }
    send() {
      urls.push(this.url);
      const script = scripts.shift();
      setTimeout(() => {
        if (!script || script === 'offline') {
          this.onerror?.();
          return;
        }
        this.status = script.status;
        for (const piece of script.pieces) {
          this.responseText += piece;
          this.readyState = 3;
          this.onreadystatechange?.();
          this.onprogress?.();
        }
        this.readyState = 4;
        this.onload?.();
      }, 0);
    }
  }
  (globalThis as unknown as { XMLHttpRequest: unknown }).XMLHttpRequest = FakeXhr;
}

const frame = (payload: object) => `data: ${JSON.stringify(payload)}\n\n`;
const DONE = {
  type: 'done',
  question: '¿Qué viento hay?',
  answer: 'Unos cinco metros por segundo, según la previsión de Open-Meteo.',
  conversation_id: 'c',
  message_id: 'm',
  truncated: false,
  audio_b64: null,
  audio_mime: null,
  voice_reason: null,
  seconds_remaining: 120,
};
const ASK = {
  shootId: 's',
  sessionId: null,
  conversationId: null,
  audio: null,
  question: '¿Qué viento hay?',
};

function cut(text: string, size: number): string[] {
  const out: string[] = [];
  for (let i = 0; i < text.length; i += size) out.push(text.slice(i, i + size));
  return out;
}

describe('the streamed question', () => {
  const client = createClient<paths>({ baseUrl: 'http://api.test' });

  it('hands each step on as it arrives and ends with the answer', async () => {
    const urls: string[] = [];
    const body =
      frame({ type: 'heard', question: '¿Qué viento hay?' }) +
      frame({ type: 'call', name: 'flight_requirements', id: 'a', state: 'running', ms: 0 }) +
      frame({ type: 'call', name: 'flight_requirements', id: 'a', state: 'done', ms: 900 }) +
      frame({ type: 'answer', answer: DONE.answer }) +
      frame(DONE);
    fakeXhr([{ status: 200, pieces: cut(body, 13) }], urls);
    const seen: string[] = [];
    const reply = await askQuestionStreamed(client, ASK, (e) =>
      seen.push(e.type === 'call' ? `call:${e.state}` : e.type),
    );
    expect(urls).toEqual(['http://api.test/v1/live/voice/ask/stream']);
    expect(seen).toEqual(['heard', 'call:running', 'call:done', 'answer']);
    expect(reply).toEqual({ ok: true, data: expect.objectContaining({ answer: DONE.answer }) });
  });

  it('an error frame is a refusal with its code', async () => {
    fakeXhr(
      [
        {
          status: 200,
          pieces: [
            frame({ type: 'heard', question: 'x' }),
            frame({ type: 'error', message: 'No.', code: 'voice.answer_failed', status: 503 }),
          ],
        },
      ],
      [],
    );
    const reply = await askQuestionStreamed(client, ASK, () => {});
    expect(reply).toEqual({ ok: false, status: 503, detail: 'No.', code: 'voice.answer_failed' });
  });

  it('falls back to the JSON route when the API has no stream, or no line opened', async () => {
    const urls: string[] = [];
    fakeXhr(
      [
        { status: 404, pieces: ['{"detail":"Not Found"}'] },
        { status: 200, pieces: [JSON.stringify({ ...DONE, type: undefined })] },
        'offline',
        { status: 200, pieces: [JSON.stringify({ ...DONE, type: undefined })] },
      ],
      urls,
    );
    expect((await askQuestionStreamed(client, ASK, () => {})).ok).toBe(true);
    expect((await askQuestionStreamed(client, ASK, () => {})).ok).toBe(true);
    expect(urls).toEqual([
      'http://api.test/v1/live/voice/ask/stream',
      'http://api.test/v1/live/voice/ask',
      'http://api.test/v1/live/voice/ask/stream',
      'http://api.test/v1/live/voice/ask',
    ]);
  });
});

describe('the card while the answer is being made', () => {
  it('names the step under way and ticks the ones that ended', async () => {
    let progress = startProgress(Date.now() - 4000, true);
    progress = applyAskEvent(progress, { type: 'heard', question: '¿Qué viento hay?' });
    progress = applyAskEvent(progress, {
      type: 'call',
      id: 'a',
      name: 'search_regulation',
      state: 'done',
      ms: 640,
      shared: true,
    });
    progress = applyAskEvent(progress, {
      type: 'call',
      id: 'b',
      name: 'flight_requirements',
      state: 'running',
      ms: 0,
      shared: false,
    });
    await render(
      <AnswerPanel
        phase={{ kind: 'thinking', progress }}
        words={es.live}
        upgradable
        onClose={jest.fn()}
        onSubmit={jest.fn()}
        onReplay={jest.fn()}
        onSupport={jest.fn()}
      />,
    );
    // The headline and the running row both say it; the finished ones are ticked.
    expect(screen.getAllByText(es.live.answer.steps.sky).length).toBe(2);
    expect(screen.getByTestId('live-ask-step-transcribing-done')).toBeTruthy();
    expect(screen.getByTestId('live-ask-step-lawCatalogue-done')).toBeTruthy();
    expect(screen.getByTestId('live-ask-step-sky-running')).toBeTruthy();
    expect(screen.getByText('640 ms')).toBeTruthy();
    expect(screen.getByText('¿Qué viento hay?')).toBeTruthy();
  });

  it('says it in English too, and a bare «thinking» before the first frame', async () => {
    await render(
      <AnswerPanel
        phase={{ kind: 'thinking', progress: startProgress(Date.now(), false) }}
        words={en.live}
        upgradable
        onClose={jest.fn()}
        onSubmit={jest.fn()}
        onReplay={jest.fn()}
        onSupport={jest.fn()}
      />,
    );
    expect(screen.getByText(en.live.answer.steps.thinking)).toBeTruthy();
  });
});
