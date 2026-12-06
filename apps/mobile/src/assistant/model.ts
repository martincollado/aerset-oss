// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { AssistantToolLabels } from '@/i18n/messages';
import type { AskOption, Cite } from './stream';

/**
 * THE THREAD, as a phone holds it, and the API's own vocabulary translated once.
 *
 * Mirrors the state of `apps/web/src/components/agent/AgentPanel.tsx`: a list of
 * bubbles, a session id that is `null` until the first `session` event pins it,
 * and the two frames a system bubble can wear. What differs is nothing of
 * substance — the panel is one island with everything inside; here the same
 * shapes live in a module so the reducer can be exercised without rendering a
 * screen.
 *
 * **The markdown-lite renderer is NOT here.** The assistant's answer is painted
 * with `briefingBlocks` of `@/shoots/model`, the one this app already has, and
 * that reuse is the decision: a second renderer for the same six characters of
 * syntax is a second place to keep safe on the two screens that print text
 * somebody else generated. The citation markers the model wrote — `[5]` — stay
 * exactly as they are, because they point at the sources block underneath and
 * renumbering or dropping them breaks the only thread between a claim and where
 * it came from.
 */
export type SessionRow = components['schemas']['SessionSummary'];
export type TranscriptRow = components['schemas']['TranscriptMessage'];

/**
 * The two frames a system bubble can wear, and the difference is what the
 * message MEANS (`DESIGN.md`, «El tope del plan no lleva el marco de una
 * avería»).
 *
 * `failure` is a breakdown — the assistant is down, the line broke — and
 * retrying is the answer. `planCap` is the 402: nothing is broken, the plan's
 * monthly allowance ran out, and it is painted like the studio's plan notice,
 * grey and with no fill. They travelled the same path on the web until #163 and
 * a plan limit was framed in red like an outage.
 */
export type BubbleTone = 'failure' | 'planCap';

export type Bubble = {
  /**
   * The bubble's identity, minted HERE and never an array index.
   *
   * A thread is appended to while it is being read, and two questions can be
   * identical word for word, so neither the text nor the position alone is
   * unique. The pair is, and composing it in this module is what keeps the
   * screen from reaching for an index — the shape that reads as a bug wherever
   * a list CAN be reordered.
   */
  id: string;
  role: 'user' | 'model' | 'system';
  text: string;
  /**
   * The `agent_messages` row, which is what gets voted on. It arrives with the
   * streaming `done` and with the transcript on reopening; while it is not
   * there, voting is not offered — a thumb with no destination is a button that
   * does nothing.
   */
  messageId?: string;
  /** `true` useful, `false` not useful, `null`/absent not voted. */
  feedback?: boolean | null;
  citations: Cite[];
  /** Which tools that turn consulted, by their API name. */
  calls: string[];
  tone?: BubbleTone;
  /** Only a `planCap` carries it: a 402 with a rung above links to the plans. */
  upgradable?: boolean;
  /**
   * The question with options the assistant ended the turn on (the `ask` event,
   * wave 92). Painted as buttons under the LAST assistant bubble only: the answer
   * is the next message, so an older question has nothing to answer any more. A
   * thread reopened from the transcript has the question in its text and no
   * chips — there is no second channel, and it loses nothing but the buttons.
   */
  ask?: { question: string; options: AskOption[]; freeText: boolean };
};

let seq = 0;

/** A fresh id. Monotonic within a session, which is all a key needs to be. */
function mintId(prefix: string): string {
  seq += 1;
  return `${prefix}:${seq}`;
}

export function personBubble(text: string): Bubble {
  return { id: mintId('you'), role: 'user', text, citations: [], calls: [] };
}

/** The empty bubble the answer streams into. */
export function pendingBubble(): Bubble {
  return { id: mintId('assistant'), role: 'model', text: '', citations: [], calls: [] };
}

export function appendText(bubble: Bubble, text: string): Bubble {
  return { ...bubble, text: bubble.text + text };
}

/**
 * The sources of a turn, merged BY NUMBER.
 *
 * They arrive before the text that cites them — the API sends them as soon as
 * the tool answers — so a `[2]` already finds its 2 the moment it is painted.
 * Two searches in the same turn EXTEND the list rather than replacing it, and a
 * number already known is dropped: the same passage retrieved twice is one
 * source, and renumbering it would break the marker in the text above.
 */
export function mergeSources(bubble: Bubble, incoming: Cite[]): Bubble {
  const known = new Set(bubble.citations.map((cite) => cite.n));
  const added = incoming.filter((cite) => !known.has(cite.n));
  if (added.length === 0) return bubble;
  return { ...bubble, citations: [...bubble.citations, ...added] };
}

/** The turn ended without an answer. `tone` is not cosmetic — see `BubbleTone`. */
export function systemBubble(text: string, tone: BubbleTone, upgradable = false): Bubble {
  return {
    id: mintId('system'),
    role: 'system',
    text,
    citations: [],
    calls: [],
    tone,
    upgradable,
  };
}

/**
 * A conversation reopened, oldest first — the order the API already returns.
 *
 * The `system` role exists in the contract and is not painted as a bubble of its
 * own here: nothing in this product writes one today, and inventing a frame for
 * a role with no producer is a frame nobody has ever seen. It lands as an
 * assistant bubble, which is where its text belongs.
 */
export function fromTranscript(rows: TranscriptRow[]): Bubble[] {
  return rows.map((row) => ({
    id: `${row.id}`,
    role: row.role === 'user' ? ('user' as const) : ('model' as const),
    text: row.content,
    messageId: row.id,
    feedback: row.feedback ?? null,
    citations: row.citations ?? [],
    calls: (row.calls ?? []).map((call) => call.name),
  }));
}

/**
 * The API's tool name → what the catalogue calls it.
 *
 * The table is the web's (`AgentPanel.tsx::TOOL_KEYS`) and it stays here while
 * the WORDING lives in the catalogue — the same split that file made, and it
 * could not have gone the other way: `search_regulation` names a normative
 * surface, so its row is keyed `lawCatalogue` exactly as the studio's map keys
 * the same word.
 */
const TOOL_KEYS: Record<string, keyof AssistantToolLabels> = {
  list_projects: 'projects',
  list_shoots: 'shoots',
  list_equipment: 'equipment',
  expiring_documents: 'documents',
  flight_hours: 'flightLog',
  search_regulation: 'lawCatalogue',
  find_aerodromes: 'aerodromes',
  drone_specs: 'droneCatalogue',
};

/**
 * What a tool is called, and what is shown when the table does not know it.
 *
 * The two callers answer that last question differently and both already did on
 * the web: the chip under an answer prints the RAW name — it is an id we have
 * not named yet, and inventing a label would hide that — and the line read
 * WHILE the turn runs prints an ellipsis, because a bare identifier mid-sentence
 * reads like a bug. Hence the fallback is a parameter and not a decision here.
 */
export function toolLabel(
  name: string,
  labels: AssistantToolLabels,
  unknown: string = name,
): string {
  const key = TOOL_KEYS[name];
  return key ? labels[key] : unknown;
}
