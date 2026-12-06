// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import { refusalText } from '@/api/client';
import { xhrTransport } from '@/import/api';
import { type AskStreamEvent, parseAskFrames } from './core';
import type {
  AirspaceLookup,
  LiveChecklist,
  LiveChecklistItem,
  LiveTraffic,
  ScannedPiece,
  SessionEventIn,
  ShootLive,
  ShootSession,
  VoiceAnswer,
  VoicePreferences,
  VoiceStatus,
} from './model';

/**
 * «Rodando» (#341) on the phone: every call the command post makes, and the ONE
 * shape every answer comes back in.
 *
 * A refusal and «no line» are two different things on this screen and are never
 * folded: `status: null` is the transport failing (the valley ate the signal), and
 * it is what the offline band, the queue and the system-voice fallback key on; a
 * number is the API answering, with its sentence and its stable `code`
 * (`live.not_enabled` is how the screen learns the switch is off).
 */
export type Reply<T> =
  | { ok: true; data: T }
  | { ok: false; status: number | null; detail: string | null; code: string | null };

function refused(error: unknown, status: number | null): Reply<never> {
  const code =
    error && typeof error === 'object' && 'code' in error
      ? String((error as { code?: unknown }).code ?? '') || null
      : null;
  const detail = refusalText(error, '') || null;
  return { ok: false, status, detail, code };
}

const NO_LINE: Reply<never> = { ok: false, status: null, detail: null, code: null };

/** Every typed call, folded into a `Reply`. Exported for the tower's calls (`tower.ts`). */
export async function call<T>(
  run: () => Promise<{ data?: T; error?: unknown; response?: Response }>,
): Promise<Reply<T>> {
  try {
    const answer = await run();
    if (answer.error !== undefined || answer.data === undefined) {
      return refused(answer.error, answer.response?.status ?? null);
    }
    return { ok: true, data: answer.data };
  } catch {
    return NO_LINE;
  }
}

export function readLive(client: AersetClient, shootId: string): Promise<Reply<ShootLive>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/live', { params: { path: { shoot_id: shootId } } }),
  );
}

export function readChecklist(
  client: AersetClient,
  shootId: string,
): Promise<Reply<LiveChecklist>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/live/checklist', {
      params: { path: { shoot_id: shootId } },
    }),
  );
}

export function readTraffic(client: AersetClient, shootId: string): Promise<Reply<LiveTraffic>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/traffic', { params: { path: { shoot_id: shootId } } }),
  );
}

/** The zones over the point WITH their rings, read once when the screen opens. */
export function readZones(
  client: AersetClient,
  at: { lat: number; lon: number; heightM: number | null; date: string | null },
): Promise<Reply<AirspaceLookup>> {
  return call(() =>
    client.GET('/v1/geo/airspace', {
      params: {
        query: {
          lat: at.lat,
          lon: at.lon,
          geometry: true,
          ...(at.heightM !== null ? { height_m: at.heightM } : {}),
          ...(at.date ? { date: at.date } : {}),
        },
      },
    }),
  );
}

export function startSession(client: AersetClient, shootId: string): Promise<Reply<ShootSession>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions', { params: { path: { shoot_id: shootId } } }),
  );
}

export async function activeSession(
  client: AersetClient,
  shootId: string,
): Promise<Reply<ShootSession | null>> {
  const r = await call(() =>
    client.GET('/v1/shoots/{shoot_id}/sessions/active', {
      params: { path: { shoot_id: shootId } },
    }),
  );
  return r.ok ? { ok: true, data: r.data.session ?? null } : r;
}

export function sendEvent(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  event: SessionEventIn,
): Promise<Reply<unknown>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/events', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
      body: event,
    }),
  );
}

/** One session by id: the proposal of one that ended while the live socket was down. */
export function readSession(
  client: AersetClient,
  shootId: string,
  sessionId: string,
): Promise<Reply<ShootSession>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/sessions/{session_id}', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
    }),
  );
}

/**
 * ADR-059: a one-minute TICKET for «Rodando»'s live WebSocket, through the typed client
 * — so the credential that signs it is the one every call presents, renewed by the
 * same pre-flight — and the socket's path on this API's own host.
 */
export function socketTicket(
  client: AersetClient,
  shootId: string,
  device: 'phone' | 'tablet',
): Promise<Reply<{ ticket: string; path: string; heartbeat_s: number }>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/live/socket', {
      params: { path: { shoot_id: shootId } },
      body: { device },
    }),
  );
}

export function endSession(
  client: AersetClient,
  shootId: string,
  sessionId: string,
): Promise<Reply<ShootSession>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/end', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
    }),
  );
}

/**
 * #371: one «está aquí» line per piece assigned to the shoot (idempotent), answering
 * the checklist — so a scanned label finds its line on the device, offline too.
 */
export function ensureKit(client: AersetClient, shootId: string): Promise<Reply<LiveChecklist>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/live/checklist/kit', {
      params: { path: { shoot_id: shootId } },
    }),
  );
}

/**
 * #371: the piece a scanned code names, to say WHICH is not assigned to the shoot.
 * An unknown code and another studio's code are the same 404.
 */
export function pieceByCode(client: AersetClient, code: string): Promise<Reply<ScannedPiece>> {
  return call(() => client.GET('/v1/equipment/by-code/{code}', { params: { path: { code } } }));
}

/** A mark with NO session open: the same absolute write the shoot sheet makes. */
export function tickItem(
  client: AersetClient,
  shootId: string,
  itemId: string,
  state: LiveChecklistItem['state'],
): Promise<Reply<unknown>> {
  return call(() =>
    client.PATCH('/v1/shoots/{shoot_id}/operational-checklist/items/{item_id}', {
      params: { path: { shoot_id: shootId, item_id: itemId }, query: { state } },
    }),
  );
}

export function readVoice(client: AersetClient): Promise<Reply<VoiceStatus>> {
  return call(() => client.GET('/v1/live/voice'));
}

export function saveVoicePreferences(
  client: AersetClient,
  prefs: VoicePreferences,
): Promise<Reply<VoicePreferences>> {
  return call(() => client.PUT('/v1/live/voice/preferences', { body: prefs as never }));
}

/**
 * One announcer phrase in the premium voice, as mp3 bytes, with the seconds left.
 * The body is a reason and typed facts — never text: the API speaks only what its
 * own announcer composes. `signal` is the 3 s ceiling: a phrase that arrives late
 * is a warning said late, and the system voice is never late.
 */
export async function speakPhrase(
  client: AersetClient,
  body: {
    reason: string;
    facts: object;
    locale: 'es' | 'en';
    style: string;
    /** One of OUR voices, by the pilot's gender; the voice itself is never named. */
    gender?: 'm' | 'f';
  },
  signal: AbortSignal,
): Promise<
  | { ok: true; audio: ArrayBuffer; remaining: number | null }
  | { ok: false; status: number | null; code: string | null }
> {
  try {
    const answer = await client.POST('/v1/live/voice/speak', {
      body: body as never,
      parseAs: 'arrayBuffer',
      signal,
    });
    if (answer.error !== undefined || !answer.data) {
      const code =
        answer.error && typeof answer.error === 'object' && 'code' in answer.error
          ? String((answer.error as { code?: unknown }).code ?? '') || null
          : null;
      return { ok: false, status: answer.response?.status ?? null, code };
    }
    const remaining = Number(answer.response.headers.get('x-voice-remaining-s'));
    return {
      ok: true,
      audio: answer.data as unknown as ArrayBuffer,
      remaining: Number.isFinite(remaining) ? remaining : null,
    };
  } catch {
    return { ok: false, status: null, code: null };
  }
}

/**
 * «Preguntar»: a recorded question (the premium path) or a typed one. Multipart, so
 * it goes through the per-call `XMLHttpRequest` transport `src/import/api.ts`
 * measured: Expo's `fetch` cannot stream a `{uri, name, type}` part.
 */
export type AskInput = {
  shootId: string;
  sessionId: string | null;
  conversationId: string | null;
  audio: { uri: string; durationMs: number } | null;
  question: string | null;
};

export async function askQuestion(
  client: AersetClient,
  ask: AskInput,
): Promise<Reply<VoiceAnswer>> {
  const form = askForm(ask);
  return call(() =>
    client.POST('/v1/live/voice/ask', {
      body: form as never,
      bodySerializer: (b: unknown) => b as FormData,
      fetch: xhrTransport(form),
    }),
  );
}

/**
 * The per-call `XMLHttpRequest` transport of `src/import/api.ts`, READ AS IT ARRIVES.
 *
 * React Native's XHR delivers a text body incrementally — `responseText` grows and
 * `onprogress` fires with each chunk the native side receives — and it is the only
 * transport here that can send a `{uri}` part (Expo's `fetch` refuses it). So the
 * streamed «Preguntar» rides it: `onText` gets each new piece of the body as it
 * comes, and the promise resolves with the whole response at the end, so the typed
 * client and its credential middleware stay in the path. A build whose XHR does not
 * report progress still works: every frame arrives at once, at the end.
 */
export function xhrStreamTransport(
  form: FormData,
  onText: (piece: string) => void,
): (request: Request) => Promise<Response> {
  return (request) =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(request.method, request.url);
      xhr.responseType = 'text';
      request.headers.forEach((value, key) => {
        if (key.toLowerCase() !== 'content-type') xhr.setRequestHeader(key, value);
      });
      let seen = 0;
      const drain = () => {
        const text = xhr.responseText ?? '';
        if (xhr.status === 200 && text.length > seen) {
          const piece = text.slice(seen);
          seen = text.length;
          onText(piece);
        }
      };
      xhr.onprogress = drain;
      xhr.onreadystatechange = () => {
        if (xhr.readyState === 3) drain();
      };
      xhr.onload = () => {
        drain();
        const headers = new Headers();
        for (const line of (xhr.getAllResponseHeaders() || '').trim().split(/[\r\n]+/)) {
          const at = line.indexOf(':');
          if (at > 0) headers.append(line.slice(0, at).trim(), line.slice(at + 1).trim());
        }
        resolve(new Response(xhr.responseText ?? '', { status: xhr.status, headers }));
      };
      xhr.onerror = () => reject(new TypeError('Network request failed'));
      xhr.ontimeout = () => reject(new TypeError('Network request timed out'));
      xhr.send(form as unknown as Document);
    });
}

/**
 * «Preguntar» told AS IT HAPPENS (`/v1/live/voice/ask/stream`): each frame but the
 * last goes to `onStep` — the transcription, each of the assistant's consultations,
 * the answer's text, the voice being made — and the result is the SAME `Reply` as
 * `askQuestion`, so the screen reads both with one set of rules.
 *
 * **It falls back to the JSON route** when the stream cannot be had at all: an API
 * that does not know the address yet (404/405), or a transport that failed before a
 * single frame arrived. After a frame, a dead line is a failure said in words and
 * NOT a second question: the first may already have been transcribed.
 */
export async function askQuestionStreamed(
  client: AersetClient,
  ask: AskInput,
  onStep: (event: AskStreamEvent) => void,
): Promise<Reply<VoiceAnswer>> {
  let buffer = '';
  let frames = 0;
  let last: Reply<VoiceAnswer> | null = null;
  const onText = (piece: string) => {
    buffer += piece;
    const { events, rest } = parseAskFrames(buffer);
    buffer = rest;
    for (const event of events) {
      frames += 1;
      if (last) continue;
      if (event.type === 'done') last = { ok: true, data: event.result };
      else if (event.type === 'error') {
        last = { ok: false, status: event.status, detail: event.message || null, code: event.code };
      } else onStep(event);
    }
  };
  const form = askForm(ask);
  let answer: { error?: unknown; response?: Response };
  try {
    answer = await client.POST('/v1/live/voice/ask/stream', {
      body: form as never,
      bodySerializer: (b: unknown) => b as FormData,
      parseAs: 'text',
      fetch: xhrStreamTransport(form, onText),
    });
  } catch {
    return frames === 0 ? askQuestion(client, ask) : NO_LINE;
  }
  const status = answer.response?.status ?? null;
  if (status === 404 || status === 405) return askQuestion(client, ask);
  if (answer.error !== undefined || status !== 200) return refused(answer.error, status);
  if (buffer.trim()) onText('\n\n'); // a last frame the server did not close
  return last ?? { ok: false, status: 502, detail: null, code: null };
}

function askForm(ask: AskInput): FormData {
  const form = new FormData();
  form.append('shoot_id', ask.shootId);
  if (ask.sessionId) form.append('session_id', ask.sessionId);
  if (ask.conversationId) form.append('conversation_id', ask.conversationId);
  if (ask.audio) {
    form.append('audio', {
      uri: ask.audio.uri,
      name: 'question.m4a',
      type: 'audio/mp4',
    } as unknown as Blob);
    form.append('duration_ms', String(Math.round(ask.audio.durationMs)));
  }
  if (ask.question) form.append('question', ask.question);
  return form;
}
