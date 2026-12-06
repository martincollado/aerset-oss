// SPDX-License-Identifier: AGPL-3.0-or-later
import { fetch as expoFetch } from 'expo/fetch';
import { refusalText } from '@/api/client';
import type { components } from '@/api/schema';

/**
 * ONE TURN OF THE ASSISTANT, READ AS IT IS WRITTEN.
 *
 * ## THE MEASUREMENT, on 2026-09-10, against `POST /v1/agent/chat/stream`
 *
 * The question this file had to answer before it could be written is whether a
 * phone can read a body incrementally at all. React Native's historical `fetch`
 * is the whatwg-fetch polyfill over `XMLHttpRequest`, whose `response.body` is
 * **`null`**: with that runtime there is no reader, so `/chat` would have been
 * the only address this app could call and the words would land in one lump.
 *
 * **It streams.** Two findings, and the second is the one that decided the
 * import at the top:
 *
 * 1. `expo/fetch` resolves to `expo/src/winter/fetch`, whose `FetchResponse`
 *    exposes `body` as a real `ReadableStream<Uint8Array>` fed by the native
 *    side chunk by chunk (`FetchResponse.ts`, SDK 57). `getReader()` is there,
 *    `TextDecoder` is installed by the same runtime, and the frames arrive as
 *    the API writes them.
 * 2. **In Expo SDK 57 the GLOBAL `fetch` is already that one**, unless
 *    `EXPO_PUBLIC_USE_RN_FETCH` is set: `expo/src/winter/runtime.native.ts`
 *    ends with `install('fetch', () => require('./fetch').fetch)`. So the
 *    streaming would work through the ambient `fetch` too — and this module
 *    imports it EXPLICITLY all the same, because a capability that depends on
 *    somebody not setting an environment variable is a capability that
 *    disappears without an error. It is also the same file whose FormData
 *    conversion refuses a `uri` part, which is the trap `src/import/api.ts`
 *    already writes down: one runtime, two consequences.
 *
 * **What could NOT be measured is a streamed ANSWER, and saying so is the
 * honest half.** The studio of this laptop is on the FREE plan, whose cap is
 * ten assistant queries a month, and the ten were spent: measured against the
 * local API on 2026-09-10, `POST /v1/agent/chat/stream` answers **402 `Plan
 * limit reached`** with its counter inside `detail` and `upgradable: true`,
 * before the stream opens. That is a real screen state and the one this app
 * paints in grey. So the two halves of this file were checked by two different
 * means: the refusal against the API for real, and the delta path against
 * frames written by hand in `stream.test.ts` — including a frame boundary
 * inside a chunk and a two-byte character cut in half, which are the two ways
 * a reader like this one breaks. The findings above about `expo/fetch` come
 * from READING the installed SDK, not from watching a live answer arrive.
 *
 * There is no local knob for that cap: it is `limits_for(plan)` in
 * `aerset_domain/entitlements.py` and nothing there reads an environment
 * variable, so lifting it means moving the tenant's plan or deleting its usage
 * rows — data three other lanes are looking at this same wave. Reported instead
 * of done.
 *
 * ## Why not `openapi-fetch`
 *
 * Same split `documentFile` and `spotTrackDownload` already made: a body that
 * is `text/event-stream` is not JSON, so the typed client has nothing to type.
 * The operation is declared in `src/api/operations.ts` all the same, so the
 * contract guard watches the address this file really opens.
 *
 * ## The frames
 *
 * `routes/agent.py` writes `data: <json>\n\n` per event, and the event kinds are
 * its own: `session` first (so the thread can be pinned before a single word
 * arrives), `call` while a tool runs, `sources` BEFORE the text that cites them,
 * `delta` for each chunk, `ask` when the assistant puts a question with options
 * to the reader (wave 92 — the chips), `done` with the row id a thumb hangs off,
 * and `error` for a failure that happened after the 200 was already on the wire.
 */
export type Cite = components['schemas']['TranscriptCitation'];

/** One answer the assistant offers as a chip; `value` is what is sent back. */
export type AskOption = { value: string; label: string };

export type ChatEvent =
  | { type: 'session'; session_id: string }
  | { type: 'call'; name: string; shared?: boolean }
  | { type: 'sources'; sources: Cite[] }
  | { type: 'delta'; text: string }
  | { type: 'ask'; question: string; options: AskOption[]; free_text: boolean }
  | {
      type: 'done';
      session_id?: string;
      message_id?: string;
      truncated?: boolean;
      calls?: { name: string; shared: boolean }[];
    }
  | { type: 'error'; message: string };

/**
 * A refusal that arrived BEFORE the stream opened, i.e. a plain HTTP status.
 *
 * `detail` is written by whoever refused and is printed exactly as it arrives —
 * the plan cap's counter rides inside it, composed by the same function that
 * says no (`tenancy.py`), so a copy on this screen would drift from the number
 * that rejects. `upgradable` is the API's own answer to «is there a rung above»
 * and absent is read as `true`, which is what happened before it existed.
 */
export type StreamRefusal = { status: number; detail: string; upgradable: boolean };

export type StreamOutcome =
  | { ok: true }
  | { ok: false; refusal: StreamRefusal }
  /** No line at all: `fetch` REJECTED, so there was never a response to read. */
  | { ok: false; refusal: null };

/**
 * The frames complete in `buffer`, plus whatever tail is still half-written.
 *
 * A chunk off the wire is not a frame: it can carry three events and a half, or
 * cut a UTF-8 sequence in two. The decoder handles the second (`stream: true`)
 * and this handles the first — the caller keeps `rest` and prepends it to what
 * comes next, which is what makes «one event split across two reads» a
 * non-event rather than a dropped answer.
 *
 * A line that is not `data:` is skipped rather than refused: SSE allows
 * comments (`: keep-alive`) and `event:` lines, and none of them mean anything
 * here. So is a `data:` whose JSON does not parse — dropping one malformed
 * frame costs a few words; throwing costs the whole turn.
 */
export function parseFrames(buffer: string): { events: ChatEvent[]; rest: string } {
  const chunks = buffer.split('\n\n');
  // The LAST piece is whatever came after the final separator, which is either
  // the empty string or a frame that has not finished arriving.
  const rest = chunks.pop() ?? '';
  const events: ChatEvent[] = [];

  for (const raw of chunks) {
    for (const line of raw.split('\n')) {
      const trimmed = line.trim();
      if (!trimmed.startsWith('data:')) continue;
      const event = readEvent(trimmed.slice(5));
      if (event) events.push(event);
    }
  }
  return { events, rest };
}

function readEvent(payload: string): ChatEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(payload);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object') return null;
  const event = parsed as Record<string, unknown>;
  switch (event.type) {
    case 'session':
      return typeof event.session_id === 'string'
        ? { type: 'session', session_id: event.session_id }
        : null;
    case 'call':
      return typeof event.name === 'string'
        ? { type: 'call', name: event.name, shared: event.shared === true }
        : null;
    case 'sources':
      return Array.isArray(event.sources)
        ? { type: 'sources', sources: event.sources as Cite[] }
        : null;
    case 'delta':
      return typeof event.text === 'string' ? { type: 'delta', text: event.text } : null;
    case 'ask': {
      if (typeof event.question !== 'string' || !Array.isArray(event.options)) return null;
      const options = (event.options as unknown[]).flatMap((o) => {
        const row = o as { value?: unknown; label?: unknown };
        return typeof row?.value === 'string' && typeof row?.label === 'string'
          ? [{ value: row.value, label: row.label }]
          : [];
      });
      return {
        type: 'ask',
        question: event.question,
        options,
        free_text: event.free_text === true,
      };
    }
    case 'done':
      return {
        type: 'done',
        session_id: typeof event.session_id === 'string' ? event.session_id : undefined,
        message_id: typeof event.message_id === 'string' ? event.message_id : undefined,
        truncated: event.truncated === true,
        calls: Array.isArray(event.calls)
          ? (event.calls as { name: string; shared: boolean }[])
          : [],
      };
    case 'error':
      return {
        type: 'error',
        message: typeof event.message === 'string' ? event.message : '',
      };
    default:
      return null;
  }
}

/** The seam the test replaces. In the app it is always `expo/fetch`'s. */
export type StreamFetch = typeof expoFetch;

export async function streamChat({
  baseUrl,
  token,
  message,
  sessionId,
  onEvent,
  fallbackDetail,
  fetchImpl,
}: {
  baseUrl: string;
  token: string;
  message: string;
  sessionId: string | null;
  onEvent: (event: ChatEvent) => void;
  /** What to say when a refusal carried no sentence of its own. */
  fallbackDetail: string;
  fetchImpl?: StreamFetch;
}): Promise<StreamOutcome> {
  const call = fetchImpl ?? expoFetch;
  let response: Awaited<ReturnType<StreamFetch>>;
  try {
    response = await call(`${baseUrl}/v1/agent/chat/stream`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify({ message, session_id: sessionId }),
    });
  } catch {
    // `fetch` rejects when there is no line at all, and the rejection carries a
    // vendor sentence («Network request failed») that means nothing to a pilot
    // in a field. `null` is «there was no response», which the screen already
    // knows how to say — the rule `src/api/client.ts` writes down.
    return { ok: false, refusal: null };
  }

  if (!response.ok || !response.body) {
    return { ok: false, refusal: await readRefusal(response, fallbackDetail) };
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { events, rest } = parseFrames(buffer);
      buffer = rest;
      for (const event of events) onEvent(event);
    }
  } catch {
    // The line died with the 200 already on the wire. There is no status to
    // report, so it travels as the same shape the API uses for exactly this.
    return { ok: false, refusal: null };
  }
  return { ok: true };
}

async function readRefusal(
  response: Awaited<ReturnType<StreamFetch>>,
  fallback: string,
): Promise<StreamRefusal> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  const upgradable =
    body && typeof body === 'object' && 'upgradable' in body
      ? (body as { upgradable?: unknown }).upgradable !== false
      : true;
  return {
    status: response.status,
    detail: refusalText(body, fallback),
    upgradable,
  };
}
