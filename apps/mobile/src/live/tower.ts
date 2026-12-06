// SPDX-License-Identifier: AGPL-3.0-or-later
import { Directory, File, Paths } from 'expo-file-system';
import type { AersetClient } from '@/api/client';
import { xhrTransport } from '@/import/api';
import { call, type Reply } from './api';
import type { TowerChannel, TowerMessage, TowerMessageIn, TowerPresence } from './model';

/**
 * «Rodando»'s TOWER (#372) on the phone: the crew channel's calls, and its FALLBACK.
 *
 * Everything the API decides about a message — its kind, the announcer reason of a
 * crew call, its sentence, who is here — arrives ready (`routes/live_channel.py`);
 * this file only carries it.
 *
 * ## How the news arrives: the live socket, and polling only while it is down
 *
 * Since ADR-059 the tower's news rides «Rodando»'s live WebSocket like everything else
 * of the shoot (`useLiveSocket.ts`, a `tower` push handed to `useTower.ts`): while it
 * is connected NOTHING here runs. While it is down or reconnecting, `runTowerPoller`
 * reads the log with `GET …/messages?after=<last>` every `POLL_EVERY_MS` and says
 * «here» every `HERE_EVERY_MS` — the same rows in the same order — and the hook stops
 * it the moment the socket says `hello` again. The tower's SSE stream (`…/channel`)
 * still exists on the API for the builds already published (5 and 6); this build no
 * longer opens it (the owner's rule: WebSocket first, polling as the only fallback).
 *
 * ## When it stops, and when it only waits
 *
 * It STOPS on an ended session, on the refusals that asking again cannot change
 * (`stopsTheChannel`: 403 `live.not_enabled`, 409/410 the session is over, 400/422 a
 * malformed address) and when the hook stops it. Everything else is a FAILURE and is
 * retried with a growing pause (5 s, 10 s, 20 s… up to 30 s, with a little jitter so a
 * whole crew does not knock at once): a 5xx, no line at all, a 401 (the typed client
 * has renewed the credential by the time the retry goes out) — and a **404**: build 6
 * measured that a route mid-deploy answers 404 for a minute, and a deploy is not a
 * verdict. Any poll that answers resets the pause.
 *
 * Nothing here ever reads as «all clear» (#223): a quiet channel is just quiet.
 */

/** The fallback's pace while the live socket is down: prudent, and it backs off. */
export const POLL_EVERY_MS = 5_000;
export const HERE_EVERY_MS = 20_000;
/** The longest pause between two attempts after failures in a row. */
export const BACKOFF_CAP_MS = 30_000;

/**
 * The pause before attempt `failures + 1`: 1 s, 2 s, 4 s… capped at `BACKOFF_CAP_MS`,
 * times a jitter of ±20 % (`random` is `Math.random` in the app, fixed in the tests).
 */
export function backoffMs(failures: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_CAP_MS, 1_000 * 2 ** Math.max(0, failures - 1));
  const jitter = 0.8 + 0.4 * Math.min(1, Math.max(0, random()));
  return Math.min(BACKOFF_CAP_MS, Math.round(base * jitter));
}

/** The fallback's pause after `failures` in a row: 5 s, 10 s, 20 s, ≤ 30 s (±20 %). */
export function fallbackPauseMs(failures: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_CAP_MS, POLL_EVERY_MS * 2 ** Math.max(0, failures - 1));
  const jitter = 0.8 + 0.4 * Math.min(1, Math.max(0, random()));
  return Math.max(POLL_EVERY_MS, Math.min(BACKOFF_CAP_MS, Math.round(base * jitter)));
}

export type TowerConnection = 'live' | 'reconnecting' | 'polling' | 'off';

/**
 * A refusal that stops the channel: the API said no and asking again will not change
 * it. Deliberately NOT 404 (a route mid-deploy, see the header), nor 401/408/429.
 */
export const PERMANENT_REFUSALS: ReadonlySet<number> = new Set([400, 403, 409, 410, 422]);

export function stopsTheChannel(status: number): boolean {
  return PERMANENT_REFUSALS.has(status);
}

export type PollerDeps = {
  /** `GET …/messages?after=`. */
  poll(after: string | null): Promise<Reply<TowerChannel>>;
  /** `POST …/presence` «here». */
  here(): Promise<unknown>;
  /** Where a poll reads from (the log's last id, or before a note still transcribing). */
  pollAfter(): string | null;
  onMessages(messages: TowerMessage[]): void;
  onPresence(presence: TowerPresence[]): void;
  onEnded(): void;
  onConnection(connection: TowerConnection): void;
  /** A 4xx that stops the channel (the session may have ended elsewhere). */
  onRefused?(status: number, code: string | null): void;
  /** Injectable for the tests. */
  sleep?(ms: number, signal: AbortSignal): Promise<void>;
  now?(): number;
  random?(): number;
};

function codeOf(error: unknown): string | null {
  return error && typeof error === 'object' && 'code' in error
    ? String((error as { code?: unknown }).code ?? '') || null
    : null;
}

function defaultSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(done, ms);
    function done() {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    }
    signal.addEventListener('abort', done);
  });
}

/** Poll the log until `stop()` (the socket is back) or the session ends. */
export function runTowerPoller(deps: PollerDeps): { stop(): void } {
  const life = new AbortController();
  const sleep = deps.sleep ?? defaultSleep;
  const now = deps.now ?? Date.now;
  const random = deps.random ?? Math.random;
  let connection: TowerConnection | null = null;
  let failuresInARow = 0;
  const say = (c: TowerConnection) => {
    if (c === connection) return;
    connection = c;
    deps.onConnection(c);
  };

  void (async () => {
    let lastHere = Number.NEGATIVE_INFINITY;
    while (!life.signal.aborted) {
      if (now() - lastHere >= HERE_EVERY_MS) {
        lastHere = now();
        void Promise.resolve(deps.here()).catch(() => undefined);
      }
      const r = await deps.poll(deps.pollAfter());
      if (life.signal.aborted) return;
      let pause = POLL_EVERY_MS;
      if (r.ok) {
        failuresInARow = 0;
        say('polling');
        deps.onMessages(r.data.messages);
        deps.onPresence(r.data.presence);
        if (!r.data.open) {
          deps.onEnded();
          say('off');
          return;
        }
      } else if (r.status !== null && stopsTheChannel(r.status)) {
        say('off');
        deps.onRefused?.(r.status, r.code);
        return;
      } else {
        // No line, a 5xx, a route mid-deploy: keep trying, a little further apart each time.
        failuresInARow += 1;
        say('reconnecting');
        pause = fallbackPauseMs(failuresInARow, random);
      }
      await sleep(pause, life.signal);
    }
  })();

  return {
    stop() {
      life.abort();
    },
  };
}

// ---- the calls ----------------------------------------------------------------------

/** The log (the newest messages, or those after `after`), who is here, and the notes' fate. */
export function readChannel(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  after: string | null = null,
): Promise<Reply<TowerChannel>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/sessions/{session_id}/messages', {
      params: {
        path: { shoot_id: shootId, session_id: sessionId },
        query: after ? { after } : {},
      },
    }),
  );
}

/** A crew call or a chat line. */
export function sendTowerMessage(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  body: TowerMessageIn,
): Promise<Reply<TowerMessage>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/messages', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
      body,
    }),
  );
}

/**
 * Share ONE «Preguntar» answer of mine with the crew (`AskOut.message_id`, migration
 * 0160). The API reads the question and the answer from MY conversation — the phone
 * sends no words — and answers the same row (200) if it was already shared.
 */
export function shareAnswer(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  answerMessageId: string,
): Promise<Reply<TowerMessage>> {
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/shared-answers', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
      body: { message_id: answerMessageId },
    }),
  );
}

/** «I'm here» / «I'm leaving». A 204, so it answers whether it went through. */
export async function markPresence(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  state: 'here' | 'left',
): Promise<boolean> {
  try {
    const r = await client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/presence', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
      body: { state },
    });
    return r.response.ok;
  } catch {
    return false;
  }
}

/**
 * A push-to-talk note, multipart through the per-call `XMLHttpRequest` transport
 * (`src/import/api.ts`: Expo's `fetch` cannot stream a `{uri}` part). The recorder
 * writes AAC in an MP4 container (`ask.ts`), declared as `audio/mp4`.
 */
export function uploadVoiceNote(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  note: { uri: string; durationMs: number },
): Promise<Reply<TowerMessage>> {
  const form = new FormData();
  form.append('audio', { uri: note.uri, name: 'note.m4a', type: 'audio/mp4' } as unknown as Blob);
  form.append('duration_ms', String(Math.round(note.durationMs)));
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/voice-notes', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
      body: form as never,
      bodySerializer: (b: unknown) => b as FormData,
      fetch: xhrTransport(form),
    }),
  );
}

const NOTE_FOLDER = 'rodando-tower';

const SUFFIX: Record<string, string> = {
  'audio/mp4': '.m4a',
  'audio/x-m4a': '.m4a',
  'audio/aac': '.aac',
  'audio/mpeg': '.mp3',
  'audio/wav': '.wav',
  'audio/webm': '.webm',
  'audio/ogg': '.ogg',
};

/**
 * A note's audio as a file in the cache, read once (a note never changes). 410 is
 * «deleted after 30 days» (`shoot_session.voice_note_expired`).
 */
export async function noteFile(
  client: AersetClient,
  shootId: string,
  sessionId: string,
  message: Pick<TowerMessage, 'id' | 'audio_mime'>,
): Promise<{ ok: true; uri: string } | { ok: false; status: number | null; code: string | null }> {
  try {
    const folder = new Directory(Paths.cache, NOTE_FOLDER);
    if (!folder.exists) folder.create({ idempotent: true, intermediates: true });
    const file = new File(
      folder,
      `note-${message.id}${SUFFIX[message.audio_mime ?? ''] ?? '.m4a'}`,
    );
    if (file.exists && (file.size ?? 0) > 0) return { ok: true, uri: file.uri };
    const answer = await client.GET(
      '/v1/shoots/{shoot_id}/sessions/{session_id}/messages/{message_id}/audio',
      {
        params: { path: { shoot_id: shootId, session_id: sessionId, message_id: message.id } },
        parseAs: 'arrayBuffer',
      },
    );
    if (answer.error !== undefined || !answer.data) {
      return { ok: false, status: answer.response?.status ?? null, code: codeOf(answer.error) };
    }
    file.write(new Uint8Array(answer.data as unknown as ArrayBuffer));
    return { ok: true, uri: file.uri };
  } catch {
    return { ok: false, status: null, code: null };
  }
}
