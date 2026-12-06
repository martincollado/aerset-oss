// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Preguntar» STREAMED: what Rodando shows while the answer is being made.
 *
 * The owner, 2026-10-01: «cuando se pone en pensando e igual no da respuesta en
 * segundos es una ux horrible … que por streaming te diga qué está haciendo en ese
 * momento como lo hace el asistente». `POST /v1/live/voice/ask/stream` says each step
 * as it happens (`aerset_domain/voice_ask_events.py`); this file READS those frames
 * and folds them into what the card paints — for the web's island and for the phone,
 * which is why it lives here: two readers of one wire would be two clients that
 * disagree about what the assistant is doing.
 *
 * ## The steps ARE the assistant's
 *
 * A tool call is the studio assistant's own `call` frame and it is folded by the
 * studio assistant's own reducer, `applyCall` (`packages/agent-ui/activity-core.ts`:
 * by `id`, never by name — one turn can search the corpus three times). Around them
 * this adds the two steps that are Rodando's: the transcription before the turn and
 * the premium voice after it. The stopwatch is the CLIENT's (the panel's rule: the
 * server would need a heartbeat to say what the device already knows).
 *
 * ## Nothing here is SPOKEN
 *
 * The steps are painted, never said: in flight a voice reading «consultando la
 * meteo» over the pilot's radio is noise. The answer is what the voice says.
 *
 * No React, no DOM, no SDK: `node --test` (web) and jest (phone) take it as it is.
 */

import { applyCall, type Step } from '../agent-ui/activity-core.ts';

export type { Step };

/** The answer as both routes give it (`routes/live_voice.py::AskOut`). */
export interface AskStreamAnswer {
  question: string;
  answer: string;
  conversation_id: string;
  message_id: string;
  truncated: boolean;
  audio_b64: string | null;
  audio_mime: string | null;
  voice_reason: string | null;
  seconds_remaining: number;
}

/** The frames of `/v1/live/voice/ask/stream`, as this reader hands them on. */
export type AskStreamEvent =
  | { type: 'transcribing' }
  | { type: 'heard'; question: string }
  | { type: 'call'; id: string; name: string; state: string; ms: number; shared: boolean }
  | { type: 'answer'; answer: string }
  | { type: 'synthesising' }
  | { type: 'done'; result: AskStreamAnswer }
  | { type: 'error'; message: string; code: string | null; status: number };

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function textOrNull(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

/**
 * One frame's `data`, read field by field; `null` for what is not ours. A frame
 * that does not parse is dropped rather than thrown: losing one step costs a line
 * of the card, throwing costs the whole answer.
 */
export function readAskFrame(payload: string): AskStreamEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(payload);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object') return null;
  const event = parsed as Record<string, unknown>;
  switch (event.type) {
    case 'transcribing':
      return { type: 'transcribing' };
    case 'heard':
      return { type: 'heard', question: text(event.question) };
    case 'call':
      return typeof event.name === 'string'
        ? {
            type: 'call',
            id: text(event.id),
            name: event.name,
            state: text(event.state),
            ms: typeof event.ms === 'number' ? event.ms : 0,
            shared: event.shared === true,
          }
        : null;
    case 'answer':
      return { type: 'answer', answer: text(event.answer) };
    case 'synthesising':
      return { type: 'synthesising' };
    case 'done':
      return {
        type: 'done',
        result: {
          question: text(event.question),
          answer: text(event.answer),
          conversation_id: text(event.conversation_id),
          message_id: text(event.message_id),
          truncated: event.truncated === true,
          audio_b64: textOrNull(event.audio_b64),
          audio_mime: textOrNull(event.audio_mime),
          voice_reason: textOrNull(event.voice_reason),
          seconds_remaining:
            typeof event.seconds_remaining === 'number' ? event.seconds_remaining : 0,
        },
      };
    case 'error':
      return {
        type: 'error',
        message: text(event.message),
        code: textOrNull(event.code),
        status: typeof event.status === 'number' ? event.status : 500,
      };
    default:
      return null;
  }
}

/**
 * The frames complete in `buffer`, and the tail still half-written. A chunk off the
 * wire is not a frame: it can carry three and a half, so the caller keeps `rest` and
 * prepends it to the next chunk. Lines that are not `data:` (comments, `event:`) are
 * skipped, as SSE allows.
 */
export function parseAskFrames(buffer: string): { events: AskStreamEvent[]; rest: string } {
  const chunks = buffer.split('\n\n');
  const rest = chunks.pop() ?? '';
  const events: AskStreamEvent[] = [];
  for (const raw of chunks) {
    for (const line of raw.split('\n')) {
      const trimmed = line.trim();
      if (!trimmed.startsWith('data:')) continue;
      const event = readAskFrame(trimmed.slice(5));
      if (event) events.push(event);
    }
  }
  return { events, rest };
}

/** Where a step of Rodando's own is: not yet, under way, or over. */
export type OwnStep = 'running' | 'done' | null;

/** What the card paints while «Preguntar» waits. */
export interface AskProgress {
  /** `Date.now()` when the question left: the stopwatch counts from here. */
  startedAt: number;
  /** The transcription (`scribe_v2`); `null` for a typed or locally heard question. */
  transcribing: OwnStep;
  /** The question as the assistant got it, once known. */
  heard: string | null;
  /** The assistant's tool calls, folded by its own reducer. */
  steps: Step[];
  /** The answer's text, as soon as the turn ended. */
  answer: string | null;
  /** The premium voice being made; `null` when it will not be. */
  synthesising: OwnStep;
}

/** A question just sent. `recording` says whether the API will transcribe it. */
export function startProgress(startedAt: number, recording: boolean): AskProgress {
  return {
    startedAt,
    transcribing: recording ? 'running' : null,
    heard: null,
    steps: [],
    answer: null,
    synthesising: null,
  };
}

/** A step that is no longer the current one is over: the turn moved past it. */
function settle(steps: Step[]): Step[] {
  return steps.some((s) => s.state === 'running')
    ? steps.map((s) => (s.state === 'running' ? { ...s, state: 'done' as const } : s))
    : steps;
}

/** One frame applied. `done` and `error` end the wait and are the caller's to read. */
export function applyAskEvent(progress: AskProgress, event: AskStreamEvent): AskProgress {
  switch (event.type) {
    case 'transcribing':
      return { ...progress, transcribing: 'running' };
    case 'heard':
      return {
        ...progress,
        heard: event.question || progress.heard,
        transcribing: progress.transcribing === null ? null : 'done',
      };
    case 'call':
      return { ...progress, steps: applyCall(progress.steps, event) };
    case 'answer':
      return { ...progress, answer: event.answer, steps: settle(progress.steps) };
    case 'synthesising':
      return { ...progress, synthesising: 'running', steps: settle(progress.steps) };
    default:
      return progress;
  }
}

/**
 * The tool → the catalogue key of its step label. The table lives HERE because two
 * clients paint it; the WORDS live in each client's catalogue (es/en), like the
 * chat panel's `TOOL_KEYS`. A tool this table does not know yet is a `lookup`
 * («Consultando datos»): never the raw identifier, which mid-flight reads as a bug.
 *
 * `search_regulation` is keyed `lawCatalogue`, as the chat panel keys it: a
 * catalogue key may not name a normative surface (`test_i18n_frontier.py`).
 */
export const STEP_KEYS = {
  list_projects: 'projects',
  list_shoots: 'shoots',
  operator_profile: 'operator',
  list_equipment: 'equipment',
  expiring_documents: 'documents',
  flight_hours: 'flightHours',
  flight_lookup: 'flight',
  search_regulation: 'lawCatalogue',
  find_aerodromes: 'aerodromes',
  drone_specs: 'droneCatalogue',
  flight_requirements: 'sky',
} as const;

export type ToolStepKey = (typeof STEP_KEYS)[keyof typeof STEP_KEYS] | 'lookup';

/** The label key of a tool; `lookup` for one this table has not named. */
export function toolStepKey(name: string): ToolStepKey {
  return (STEP_KEYS as Record<string, ToolStepKey>)[name] ?? 'lookup';
}

/** Rodando's own steps, beside the tools. */
export type OwnStepKey = 'transcribing' | 'thinking' | 'writing' | 'voicing';

/** One row of the card's list: Rodando's step or a tool's, with its state. */
export interface ProgressRow {
  id: string;
  key: OwnStepKey | ToolStepKey;
  state: Step['state'];
  ms: number;
}

/**
 * The rows the card lists, in the order they happened: the transcription, the
 * tools, the voice. «Pensando» is not a row — it is what the HEADLINE says while no
 * step is under way.
 */
export function progressRows(progress: AskProgress): ProgressRow[] {
  const rows: ProgressRow[] = [];
  if (progress.transcribing) {
    rows.push({ id: 'transcribing', key: 'transcribing', state: progress.transcribing, ms: 0 });
  }
  for (const step of progress.steps) {
    rows.push({ id: step.id, key: toolStepKey(step.name), state: step.state, ms: step.ms });
  }
  if (progress.synthesising) {
    rows.push({ id: 'voicing', key: 'voicing', state: progress.synthesising, ms: 0 });
  }
  return rows;
}

/**
 * What the headline says NOW: the step under way, or — between steps — that the
 * assistant is thinking, or writing once the tools are done and the text is not.
 */
export function currentStep(progress: AskProgress): OwnStepKey | ToolStepKey {
  const running = progressRows(progress).filter((row) => row.state === 'running');
  const last = running[running.length - 1];
  if (last) return last.key;
  if (progress.answer !== null) return 'voicing';
  return progress.steps.length ? 'writing' : 'thinking';
}
