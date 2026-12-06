// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Rodando's TOWER (#372): the wire of the crew's channel, and the one place the browser
 * asks it.
 *
 * Like `lib/live.ts` beside it, a browser island cannot import `api.ts` (it opens with
 * `astro:env/server`), so the channel's reader lives here, mirroring
 * `apps/api/src/aerset_api/routes/live_channel.py` — `SessionMessageOut`, `ChannelOut`,
 * `PresenceOut`, `TranscriptOut` — and the live socket's `TowerPushOut`
 * (`routes/live_socket.py`), paired in `test_wire_field_names.py` with `WEB_TOWER`. It
 * imports TYPES only.
 *
 * ## The doors, all on our own origin
 *
 * - `/studio/api/torre` — the log (`GET`), a call or a chat line (`POST send`), a shared
 *   «Preguntar» answer (`POST share`), and presence (`POST presence`, also by
 *   `sendBeacon` when the page goes);
 * - `/studio/api/torre/nota` — a voice note up (`POST` multipart) and its audio down.
 *
 * ## How the news arrives: the live socket, and polling only while it is down
 *
 * Since ADR-059 the tower's news rides «Rodando»'s live WebSocket like everything else
 * of the shoot (`useLiveSocket`, a `tower` push): while it is connected NOTHING here
 * polls. While it is down or reconnecting, `openTowerPoller` reads the same log with
 * `?after=` every `POLL_MS`, with a growing pause on failures, and refreshes this
 * person's presence — the same rows in the same order, a few seconds later — and the
 * screen stops it the moment the socket says `hello` again. The tower's own SSE stream
 * (`…/channel`) still exists on the API for the phone builds already published; this
 * browser no longer opens it (the owner's rule: WebSocket first, polling as the only
 * fallback).
 */

import type { ChannelMessage } from '../../../../packages/live-core/crew.ts';

// --- the wire ----------------------------------------------------------------------------

export type CrewRole = 'pilot' | 'observer' | 'crew';
export type CrewAlertType = 'stop' | 'land' | 'hold' | 'traffic' | 'people' | 'battery' | 'custom';
export type Sector = 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw';

export interface CrewFacts {
  crew_role: string;
  sector: string | null;
  text: string | null;
}

export interface TowerMessage extends ChannelMessage {
  id: string;
  session_id: string;
  /** `ask`: a «Preguntar» answer its asker SHARED with the crew (migration 0160). */
  kind: 'alert' | 'text' | 'voice' | 'ask';
  created_at: string;
  by_me: boolean;
  /** `null` once the account is gone. */
  sender_name: string | null;
  crew_role: CrewRole | string;
  alert_type: CrewAlertType | null;
  sector: Sector | null;
  severity: string | null;
  reason: string | null;
  facts: CrewFacts | null;
  /** The call as a screen prints it, in the reader's language. */
  message: string | null;
  text: string | null;
  audio_ms: number | null;
  audio_mime: string | null;
  audio_available: boolean;
  audio_expires_at: string | null;
  transcript_status: 'pending' | 'done' | 'none' | 'failed' | null;
  transcript: string | null;
  /** A shared answer (`ask`): the question as asked, without Rodando's live context. */
  question: string | null;
  /** The assistant's words, plain text, as the asker's card painted them. */
  answer: string | null;
  /** When the assistant answered (not when it was shared). */
  answered_at: string | null;
  /** The assistant's tools that answer consulted, labelled like the streamed card. */
  consulted: string[] | null;
  /** The assistant turn it was copied from: the asker's card knows it is shared. */
  answer_message_id: string | null;
}

export interface TowerPresence {
  user_name: string | null;
  crew_role: CrewRole | string;
  me: boolean;
  since: string;
}

export interface TowerTranscript {
  id: string;
  transcript_status: string;
  transcript: string | null;
}

export interface TowerLog {
  session_id: string;
  open: boolean;
  messages: TowerMessage[];
  presence: TowerPresence[];
  transcribes: boolean;
  /** `not_configured` | `not_in_plan` | `quota_exhausted` | `null`. */
  transcription_reason: string | null;
  alert_types: string[];
  sectors: string[];
  max_text_chars: number;
  max_custom_alert_chars: number;
  max_voice_note_ms: number;
  voice_note_retention_days: number;
  window_s: number;
  heartbeat_s: number;
  presence_ttl_s: number;
}

export interface TowerMessageIn {
  kind: 'alert' | 'text';
  alert_type?: CrewAlertType;
  sector?: Sector;
  text?: string;
}

/** A `tower` push of the live socket (`TowerPushOut`): news since the last one, or a page. */
export interface SocketTowerPush {
  type: 'tower';
  /** The OPEN session the tower follows; `null` = no session, the tower is closed. */
  session_id: string | null;
  open: boolean;
  /** `true`: these arrived while connected (play, buzz); `false`: history. */
  live: boolean;
  messages: TowerMessage[];
  transcripts: TowerTranscript[];
  presence: TowerPresence[];
  /** Only on a page (a `hello` or a new session); `null` on news. */
  transcribes: boolean | null;
  transcription_reason: string | null;
}

// --- the calls ----------------------------------------------------------------------------

export const TOWER_ROUTE = '/studio/api/torre';
/** The fallback's pace while the live socket is down: prudent, and it backs off. */
export const POLL_MS = 5_000;
export const PRESENCE_EVERY_MS = 20_000;

export type TowerAnswer<T> =
  | { ok: true; body: T }
  | { ok: false; status: number; detail: string | null; code: string | null };

async function call<T>(input: string, init?: RequestInit): Promise<TowerAnswer<T>> {
  let res: Response;
  try {
    res = await fetch(input, { credentials: 'same-origin', cache: 'no-store', ...init });
  } catch {
    return { ok: false, status: 0, detail: null, code: null };
  }
  if (res.ok) {
    if (res.status === 204) return { ok: true, body: undefined as T };
    try {
      return { ok: true, body: (await res.json()) as T };
    } catch {
      return { ok: false, status: res.status, detail: null, code: null };
    }
  }
  const problem = (await res.json().catch(() => null)) as {
    detail?: string;
    code?: string;
  } | null;
  return {
    ok: false,
    status: res.status,
    detail: typeof problem?.detail === 'string' ? problem.detail : null,
    code: problem?.code ?? null,
  };
}

/** The tower's calls for ONE session of ONE shoot. */
export function towerClient(shootId: string, sessionId: string) {
  const ids = `shoot=${encodeURIComponent(shootId)}&session=${encodeURIComponent(sessionId)}`;
  const post = <T>(body: Record<string, unknown>) =>
    call<T>(TOWER_ROUTE, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shoot: shootId, session: sessionId, ...body }),
    });
  return {
    log: (after?: string | null) =>
      call<TowerLog>(`${TOWER_ROUTE}?${ids}${after ? `&after=${encodeURIComponent(after)}` : ''}`),
    send: (message: TowerMessageIn) => post<TowerMessage>({ action: 'send', message }),
    /**
     * Share ONE «Preguntar» answer of mine with the crew (`AskOut.message_id`). The API
     * reads the words from my own conversation; sharing it again answers the same row.
     */
    share: (answerMessageId: string) =>
      post<TowerMessage>({ action: 'share', message_id: answerMessageId }),
    presence: (state: 'here' | 'left') => post<void>({ action: 'presence', state }),
    /** «I'm leaving», from a page that is going away: a beacon survives the unload. */
    leave(): boolean {
      if (typeof navigator === 'undefined' || !navigator.sendBeacon) return false;
      const blob = new Blob(
        [JSON.stringify({ action: 'presence', state: 'left', shoot: shootId, session: sessionId })],
        { type: 'application/json' },
      );
      return navigator.sendBeacon(TOWER_ROUTE, blob);
    },
    async note(blob: Blob, durationMs: number): Promise<TowerAnswer<TowerMessage>> {
      const form = new FormData();
      const ext = blob.type.includes('mp4') ? 'm4a' : blob.type.includes('ogg') ? 'ogg' : 'webm';
      form.append('audio', blob, `nota.${ext}`);
      form.append('duration_ms', String(Math.max(1, Math.round(durationMs))));
      return call<TowerMessage>(`${TOWER_ROUTE}/nota?${ids}`, { method: 'POST', body: form });
    },
    audioUrl: (messageId: string) =>
      `${TOWER_ROUTE}/nota?${ids}&id=${encodeURIComponent(messageId)}`,
  };
}

export type TowerClient = ReturnType<typeof towerClient>;

// --- the fallback: polling while the live socket is down ---------------------------------

export type TowerConnection = 'connecting' | 'live' | 'reconnecting' | 'polling' | 'off';

export interface PollHandlers {
  message(m: TowerMessage): void;
  presence(p: TowerPresence[]): void;
  ended(): void;
  connection(state: TowerConnection): void;
}

/** The longest pause between two polls after failures in a row. */
export const BACKOFF_CAP_MS = 30_000;

/**
 * The refusals that stop the channel: asking again cannot change them. 401 is the
 * studio session gone (the page has to sign in again), 403 `live.not_enabled`, 409/410
 * the session is over, 400/422 a malformed address. NOT 404: during the #375 deploy the
 * route answered 404 for a minute and the tower said «Sin conexión» until the page was
 * reloaded (build 6 smoke). A route that is not there yet is a deploy, not a verdict.
 */
export const PERMANENT_REFUSALS: ReadonlySet<number> = new Set([400, 401, 403, 409, 410, 422]);

export function stopsTheChannel(status: number): boolean {
  return PERMANENT_REFUSALS.has(status);
}

/** The pause before attempt `failures + 1`: 1 s, 2 s, 4 s… ≤ 30 s, ±20 % of jitter. */
export function backoffMs(failures: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_CAP_MS, 1_000 * 2 ** Math.max(0, failures - 1));
  const jitter = 0.8 + 0.4 * Math.min(1, Math.max(0, random()));
  return Math.min(BACKOFF_CAP_MS, Math.round(base * jitter));
}

/** The fallback's pause after `failures` in a row: 5 s, 10 s, 20 s, ≤ 30 s (±20 %). */
export function fallbackPauseMs(failures: number, random: () => number = Math.random): number {
  const base = Math.min(BACKOFF_CAP_MS, POLL_MS * 2 ** Math.max(0, failures - 1));
  const jitter = 0.8 + 0.4 * Math.min(1, Math.max(0, random()));
  return Math.max(POLL_MS, Math.min(BACKOFF_CAP_MS, Math.round(base * jitter)));
}

/** What the poller needs from the world; the browser's by default. */
export interface PollEnvironment {
  setTimeout(fn: () => void, ms: number): number;
  clearTimeout(id: number): void;
  setInterval(fn: () => void, ms: number): number;
  clearInterval(id: number): void;
  random(): number;
}

function browserEnvironment(): PollEnvironment {
  return {
    setTimeout: (fn, ms) => window.setTimeout(fn, ms),
    clearTimeout: (id) => window.clearTimeout(id),
    setInterval: (fn, ms) => window.setInterval(fn, ms),
    clearInterval: (id) => window.clearInterval(id),
    random: () => Math.random(),
  };
}

/**
 * Poll the log while the live socket is down; returns its stop. NEVER gives up on a
 * failure that can get better — a 5xx, no line, a 404 while the API deploys: the pause
 * grows from `POLL_MS` to 30 s. Only `stopsTheChannel` and an ended session stop it.
 * `after` is the last id the screen already holds.
 */
export function openTowerPoller(
  client: Pick<TowerClient, 'log' | 'presence'>,
  after: () => string | null,
  on: PollHandlers,
  env: PollEnvironment = browserEnvironment(),
): () => void {
  let stopped = false;
  let pollTimer = 0;
  let failuresInARow = 0;
  let polls = 0;

  const presenceTimer = env.setInterval(() => void client.presence('here'), PRESENCE_EVERY_MS);
  void client.presence('here');

  const stop = () => {
    stopped = true;
    env.clearTimeout(pollTimer);
    env.clearInterval(presenceTimer);
  };

  const poll = async () => {
    if (stopped) return;
    // Every fifth poll reads the newest page whole instead of «after»: a transcript
    // that arrived for a note already held is an UPDATE, which `after` cannot see.
    polls += 1;
    const r = await client.log(polls % 5 === 0 ? null : after());
    if (stopped) return;
    let pause = POLL_MS;
    if (r.ok) {
      failuresInARow = 0;
      for (const m of r.body.messages) on.message(m);
      on.presence(r.body.presence);
      if (!r.body.open) {
        on.ended();
        stop();
        return;
      }
      on.connection('polling');
    } else if (r.status === 409 || r.status === 410) {
      on.ended();
      stop();
      return;
    } else if (stopsTheChannel(r.status)) {
      on.connection('off');
      stop();
      return;
    } else {
      // A 404 mid-deploy, a 5xx, no line: keep knocking, a little further apart.
      failuresInARow += 1;
      on.connection('reconnecting');
      pause = fallbackPauseMs(failuresInARow, env.random);
    }
    pollTimer = env.setTimeout(() => void poll(), pause);
  };

  void poll();
  return stop;
}
