// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando»'s TOWER (#372): the crew's channel, and how its calls join the alert queue.
 *
 * The API decides what a message IS (`routes/live_channel.py`): its kind, the
 * announcer reason of a crew call, its rank, its sentence. What it cannot decide is
 * what THIS screen does with it — whether the call is still on top of the queue,
 * whether it is said aloud, which voice note plays next — because that is a fact of
 * one screen, like `alerts.ts`'s memory of what was said. So it lives here, PURE
 * (`now` is an input), shared by the web and the phone, pinned by `node --test` and
 * jest.
 *
 * ## The owner's two rules, written where both clients read them
 *
 * - **A crew call is said in ANY phase of the day** — before take-off and after
 *   landing too — unless the person muted the voice. The system's alerts and the
 *   periodic report wait for the flight (`speech.ts`); a person calling «para» does
 *   not. Muted, it is still shown big (and buzzes on a phone): `speaks`.
 * - **A call goes to the TOP of the queue** (`CREW_PRIORITY` 0, above traffic's 1),
 *   said once (`alerts.ts::DEFAULT_POLICY`, `repeat_after_s: null` — the server's
 *   policy has no `crew` row, so the queue falls back to it), and stays there `CREW_HOLD_MS` so the screen
 *   that looked away still sees it. Only OTHER people's calls enter MY queue: my own
 *   call is in the log, and saying it back to me is noise.
 *
 * Nothing here ever reads as «all clear» (#223): an empty channel is just quiet.
 */

import type { QueueAlert } from './alerts.ts';

export const CREW_TYPE = 'crew';
/** Above traffic (1): a person on the field calling is the most urgent thing on screen. */
export const CREW_PRIORITY = 0;
/** How long a call stays in the queue after it arrived (ms). */
export const CREW_HOLD_MS = 3 * 60_000;

/** What this module reads of a channel message, and NOTHING more (each client has its wire). */
export interface ChannelMessage {
  id: string;
  kind: string;
  created_at: string;
  by_me: boolean;
  alert_type?: string | null;
  severity?: string | null;
  reason?: string | null;
  facts?: object | null;
  message?: string | null;
  audio_available?: boolean;
  transcript_status?: string | null;
  transcript?: string | null;
  /** A shared «Preguntar» answer (`ask`): the assistant turn it was copied from. */
  answer_message_id?: string | null;
}

/** A crew call as the alert queue reads it (structurally a `QueueAlert` + speaker fields). */
export interface CrewQueueAlert extends QueueAlert {
  source: string;
  reason: string | null;
  facts: object;
  message: string;
  /** The message's id, so the card can find the sender. */
  messageId: string;
}

/** The queue key of a call: one per message, so two «para» are two alerts. */
export function crewKey(messageId: string): string {
  return `crew.${messageId}`;
}

/**
 * The calls still on top of the queue: other people's, within `CREW_HOLD_MS`.
 *
 * `arrivedAt` (ms, this screen's clock) wins over `created_at` when given: a device
 * whose clock runs behind the server's would otherwise drop a call the moment it
 * arrived.
 */
export function crewAlertsOf(
  messages: readonly ChannelMessage[],
  now: number,
  arrivedAt: Readonly<Record<string, number>> = {},
): CrewQueueAlert[] {
  const out: CrewQueueAlert[] = [];
  for (const m of messages) {
    if (m.kind !== 'alert' || m.by_me) continue;
    const at = arrivedAt[m.id] ?? Date.parse(m.created_at);
    if (!Number.isFinite(at) || now - at > CREW_HOLD_MS || now - at < -60_000) continue;
    out.push({
      key: crewKey(m.id),
      type: CREW_TYPE,
      priority: CREW_PRIORITY,
      severity: m.severity ?? 'caution',
      source: 'crew',
      reason: m.reason ?? null,
      facts: m.facts ?? {},
      message: m.message ?? '',
      messageId: m.id,
    });
  }
  return out;
}

/** Whether an alert is SAID now: crew calls in any phase, the rest only in flight. */
export function speaks(
  alert: { type: string },
  state: { muted: boolean; voice: string },
): boolean {
  if (state.muted) return false;
  return alert.type === CREW_TYPE || state.voice === 'flying';
}

/** The total order of the log: `(created_at, id)` — the API's own (`now()` ties). */
export function byLogOrder(a: ChannelMessage, b: ChannelMessage): number {
  if (a.created_at !== b.created_at) return a.created_at < b.created_at ? -1 : 1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

/**
 * Fold new messages into the log: by id (a message read twice — the catch-up and
 * the stream — is ONE message, and the later copy wins), in log order.
 */
export function mergeMessages<M extends ChannelMessage>(
  log: readonly M[],
  incoming: readonly M[],
): M[] {
  if (incoming.length === 0) return log as M[];
  const byId = new Map<string, M>();
  for (const m of log) byId.set(m.id, m);
  for (const m of incoming) byId.set(m.id, m);
  return [...byId.values()].sort(byLogOrder);
}

/** A transcript arrived (or will not): the note's row, updated in place. */
export function applyTranscript<M extends ChannelMessage>(
  log: readonly M[],
  t: { id: string; transcript_status: string; transcript: string | null },
): M[] {
  return log.map((m) =>
    m.id === t.id ? { ...m, transcript_status: t.transcript_status, transcript: t.transcript } : m,
  );
}

/** The newest id in the log: what a reconnect resumes from. */
export function lastId(log: readonly ChannelMessage[]): string | null {
  return log.length ? (log[log.length - 1]?.id ?? null) : null;
}

/**
 * The next voice note to PLAY, or null. Only notes that arrived LIVE are queued (an
 * old note in the history is not played at somebody who just opened the screen),
 * never my own, never one already played, never while muted or while another voice
 * speaks — the note waits for the alert to finish (the walkie does not talk over
 * the tower).
 */
export function nextNote(
  queued: readonly string[],
  played: ReadonlySet<string>,
  state: { muted: boolean; busy: boolean },
): string | null {
  if (state.muted || state.busy) return null;
  return queued.find((id) => !played.has(id)) ?? null;
}

/** How many messages arrived since the person last looked at the tower. */
export function unreadCount(
  log: readonly ChannelMessage[],
  seenUpTo: string | null,
): number {
  let count = 0;
  let after = seenUpTo === null;
  for (const m of log) {
    if (after && !m.by_me) count += 1;
    if (m.id === seenUpTo) after = true;
  }
  return count;
}

// ---- a «Preguntar» answer shared with the crew (migration 0160) -------------------------

/** The kind of a shared answer in the log: shown, never queued and never spoken. */
export const SHARED_ANSWER_KIND = 'ask';

/**
 * The row this answer was shared as, if it is in the log, or null. The owner's rule
 * (2026-10-02): an answer is private to whoever asked until they share it on purpose,
 * and sharing is per ANSWER — the asker's card says «Compartida» once the log holds a
 * share of THIS answer by me, whichever device pressed the button. An `ask` row from
 * somebody else naming the same id cannot exist (the API reads the words from the
 * asker's own conversation), so only `by_me` rows count — a belt, not a rule.
 */
export function sharedAnswerOf<M extends ChannelMessage>(
  log: readonly M[],
  answerMessageId: string | null | undefined,
): M | null {
  if (!answerMessageId) return null;
  return (
    log.find(
      (m) =>
        m.kind === SHARED_ANSWER_KIND && m.by_me && m.answer_message_id === answerMessageId,
    ) ?? null
  );
}

/** `pending` that never finished (a pod died mid-transcription) reads as failed. */
export const PENDING_GIVES_UP_MS = 60_000;

export type TranscriptState = 'pending' | 'done' | 'empty' | 'none' | 'failed';

/** What the note's transcript line says, from the row (the words are each client's). */
export function transcriptState(m: ChannelMessage, now: number): TranscriptState {
  const status = m.transcript_status ?? 'none';
  if (status === 'pending') {
    return now - Date.parse(m.created_at) > PENDING_GIVES_UP_MS ? 'failed' : 'pending';
  }
  if (status === 'done') return m.transcript ? 'done' : 'empty';
  if (status === 'failed') return 'failed';
  return 'none';
}

// ---- the call the person just tapped ----------------------------------------------------

/**
 * The tower's calls answer ONE tap with ONE button (owner, 2026-10-02, build 7: «cuando
 * en torre le doy a alguna acción marca todo el bloque … parece que no funciona o he
 * pulsado todo»). The cause was a SHARED busy flag: every call was disabled — and
 * dimmed — while any one was in flight, and the pressed fill of an ink call was the
 * same ink, so the only visible change was the whole grid fading at once.
 *
 * So the state is kept PER KEY — the call in flight, or just confirmed — and
 * `callStatus` answers `idle` for every other key, which is the property both clients
 * pin. The other calls stay live while one is sending — «para» right after «espera»
 * must not wait for the network. Only the call in flight refuses a second tap (that is
 * the double send), and the confirmation stays on it `CALL_SENT_SHOW_MS`.
 */
export interface CallPress {
  /** `callKey(type, sector)`: a traffic call from the north is not one from the south. */
  key: string;
  phase: 'sending' | 'sent';
  /** When it entered this phase (ms). */
  at: number;
}

/** How long «Enviado» stays on the call that was sent. */
export const CALL_SENT_SHOW_MS = 2_500;

export type CallStatus = 'idle' | 'sending' | 'sent';

/** One key per button: the call, and for traffic its sector. */
export function callKey(type: string, sector?: string | null): string {
  return sector ? `${type}:${sector}` : type;
}

/** What ONE button paints: only the key that was tapped ever leaves `idle`. */
export function callStatus(press: CallPress | null, key: string, now: number): CallStatus {
  if (!press || press.key !== key) return 'idle';
  if (press.phase === 'sending') return 'sending';
  return now - press.at < CALL_SENT_SHOW_MS ? 'sent' : 'idle';
}

/**
 * The group a sector belongs to: while a traffic call is in flight its «Tráfico»
 * button is the one that says so, whichever sector was picked. `sending` wins over
 * `sent`, so a second sector in flight is never drawn as already confirmed.
 */
export function callGroupStatus(
  presses: readonly CallPress[],
  type: string,
  now: number,
): CallStatus {
  let status: CallStatus = 'idle';
  for (const p of presses) {
    if (p.key !== type && !p.key.startsWith(`${type}:`)) continue;
    const s = callStatus(p, p.key, now);
    if (s === 'sending') return 'sending';
    if (s === 'sent') status = 'sent';
  }
  return status;
}

/** The calls in flight or just confirmed, by key: what each client keeps in its state. */
export type CallPresses = Readonly<Record<string, CallPress>>;

/** A tap: this key — and only this key — is now sending. */
export function pressBegin(presses: CallPresses, key: string, now: number): CallPresses {
  return { ...presses, [key]: { key, phase: 'sending', at: now } };
}

/**
 * The answer came: a sent call keeps its confirmation for `CALL_SENT_SHOW_MS`; a
 * refused one goes back to rest (the error is said under the grid, never as «sent»).
 */
export function pressDone(
  presses: CallPresses,
  key: string,
  ok: boolean,
  now: number,
): CallPresses {
  const { [key]: _gone, ...rest } = presses;
  return ok ? { ...rest, [key]: { key, phase: 'sent', at: now } } : rest;
}

/** Drops the confirmations that already had their time; the same object when nothing went. */
export function pressPrune(presses: CallPresses, now: number): CallPresses {
  const kept = Object.values(presses).filter((p) => callStatus(p, p.key, now) !== 'idle');
  return kept.length === Object.keys(presses).length
    ? presses
    : Object.fromEntries(kept.map((p) => [p.key, p]));
}

/** When the next confirmation runs out (ms from `now`), or `null` with none showing. */
export function nextPruneIn(presses: CallPresses, now: number): number | null {
  let soonest: number | null = null;
  for (const p of Object.values(presses)) {
    if (p.phase !== 'sent') continue;
    const left = Math.max(0, p.at + CALL_SENT_SHOW_MS - now);
    soonest = soonest === null ? left : Math.min(soonest, left);
  }
  return soonest;
}
