// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the queue of alerts, and WHEN each one is said.
 *
 * The API decides the alerts (keys, priority, severity, sentence — `live_alerts.py`)
 * and serves the policy that says when a key may be announced again
 * (`alert_policy`). What it cannot decide is what THIS screen has already said,
 * because that is a fact of one screen: two tablets on the same shoot each
 * announce what they see. So the memory of «said at» lives here, and it is PURE —
 * `now` is an input — so `node --test` pins the policy the backend documents:
 *
 * - a key is announced the first time it appears;
 * - while it stays present it is announced again only after `repeat_after_s` of
 *   its type (`null` = once per session), or at once when its severity RISES;
 * - a key that disappears and comes back AFTER that cooldown is new; before it,
 *   it is the same alert and says nothing (a flickering source must not chatter);
 * - the loss of our own data (`data.connection_lost`) is decided by the CLIENT,
 *   since a server that cannot be reached cannot say so.
 *
 * The ACTIVE alert is the one that commands the screen: lowest priority number
 * (the owner's order: traffic, wind, NOTAM, light, Kp, data), then the worst
 * severity, then the key — a total order, the same one `live_alerts.order` uses.
 *
 * Nothing here ever reads as «all clear»: an empty queue is the absence of an
 * alert, and the screen says what the engine keeps watching instead (#223).
 */

/**
 * The shape this module reads of an alert, and NOTHING more. Each client has its
 * own wire type for the whole alert (`apps/web/src/lib/api.ts::LiveAlert`, the
 * phone's generated `LiveAlertOut`), paired with the API by its own guard; this
 * structural floor is what lets one queue serve both without a third copy of the
 * wire. Every function below is generic on it and hands back the caller's type.
 */
export interface QueueAlert {
  key: string;
  /** `traffic` | `wind` | `notam` | `light` | `kp` | `data`, as it arrives (a string). */
  type: string;
  priority: number;
  /** `advisory` | `caution` | `warning`, as it arrives (a string). */
  severity: string;
}

/**
 * `crew` | `traffic` | `wind` | `notam` | `light` | `kp` | `data` — the owner's order.
 * `crew` is a person of the shoot calling from Rodando's tower (#372, `crew.ts`).
 */
export type AlertType = 'crew' | 'traffic' | 'wind' | 'notam' | 'light' | 'kp' | 'data';
/** There is no «all clear» rung, on purpose (#223). */
export type AlertSeverity = 'advisory' | 'caution' | 'warning';

export interface AlertPolicy {
  type: AlertType;
  priority: number;
  /** Seconds before a still-present key may be announced again; `null` = once per session. */
  repeat_after_s: number | null;
}

export const SEVERITY_RANK: Record<AlertSeverity, number> = {
  advisory: 1,
  caution: 2,
  warning: 3,
};

/** The rank of a severity as it arrives (a string); an unknown one ranks lowest. */
export function rankOf(severity: string): number {
  return SEVERITY_RANK[severity as AlertSeverity] ?? 0;
}

/** The key the client raises when the API cannot be reached (`live_alerts.CONNECTION_LOST_KEY`). */
export const CONNECTION_LOST_KEY = 'data.connection_lost';

/** The owner's order, used when an answer comes without its policy (an old package). */
export const DEFAULT_POLICY: AlertPolicy[] = [
  // A crew call (#372): on top, said ONCE — the server's policy has no `crew` row,
  // so every queue falls back to this one for it (`crew.ts`).
  { type: 'crew', priority: 0, repeat_after_s: null },
  { type: 'traffic', priority: 1, repeat_after_s: 60 },
  { type: 'wind', priority: 2, repeat_after_s: 15 * 60 },
  { type: 'notam', priority: 3, repeat_after_s: null },
  { type: 'light', priority: 4, repeat_after_s: null },
  { type: 'kp', priority: 5, repeat_after_s: 3 * 3600 },
  { type: 'data', priority: 6, repeat_after_s: 5 * 60 },
];

export interface Memory {
  /** When THIS screen last announced the key (ms), and at what severity; `null` = never. */
  saidAt: number | null;
  saidRank: number;
  /** When it was first seen in this stretch of presence — the card's clock. */
  seenAt: number;
  present: boolean;
  /** When it stopped being present, if it did. */
  goneAt: number | null;
  /** Announced once already under a «once per session» policy. */
  onceDone: boolean;
}

export type Memories = Record<string, Memory>;

export interface QueueEntry<A extends QueueAlert = QueueAlert> {
  alert: A;
  /** When this stretch of the alert began (ms) — what the card prints as its hour. */
  seenAt: number;
}

export interface Reconciled<A extends QueueAlert = QueueAlert> {
  memories: Memories;
  /** The alerts to SAY now, in queue order. Each is also written to the session. */
  announce: A[];
  /** Every present alert, in queue order; the first one is the active one. */
  queue: QueueEntry<A>[];
}

function repeatFor(type: AlertType, policy: readonly AlertPolicy[]): number | null {
  const found = policy.find((p) => p.type === type);
  if (found) return found.repeat_after_s;
  return DEFAULT_POLICY.find((p) => p.type === type)?.repeat_after_s ?? null;
}

/** The total order of the queue: priority, worse severity first, then the key. */
export function byQueueOrder(a: QueueAlert, b: QueueAlert): number {
  if (a.priority !== b.priority) return a.priority - b.priority;
  const rank = rankOf(b.severity) - rankOf(a.severity);
  if (rank !== 0) return rank;
  return a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
}

/**
 * Merge the lists of one moment by KEY (`/live` carries types 2-6, `/traffic` the
 * traffic one, the client the connection one). A key in two lists keeps the worse.
 */
export function mergeAlerts<A extends QueueAlert>(
  ...lists: (readonly A[] | null | undefined)[]
): A[] {
  const byKey = new Map<string, A>();
  for (const list of lists) {
    for (const alert of list ?? []) {
      const held = byKey.get(alert.key);
      if (!held || rankOf(alert.severity) > rankOf(held.severity)) {
        byKey.set(alert.key, alert);
      }
    }
  }
  return [...byKey.values()].sort(byQueueOrder);
}

/**
 * One tick of the queue: what is present now, against what this screen remembers.
 *
 * `announcing` is false before the session starts: nothing is said AND nothing is
 * remembered as said, so the first tick of the session announces what is present
 * then — the pilot hears the state of the sky at the moment they start.
 */
export function reconcile<A extends QueueAlert>(
  present: readonly A[],
  memories: Memories,
  policy: readonly AlertPolicy[],
  now: number,
  announcing = true,
): Reconciled<A> {
  const next: Memories = {};
  const announce: A[] = [];
  const queue: QueueEntry<A>[] = [];
  const ordered = [...present].sort(byQueueOrder);
  const presentKeys = new Set(ordered.map((a) => a.key));

  for (const alert of ordered) {
    const held = memories[alert.key];
    const repeat = repeatFor(alert.type as AlertType, policy);
    const cooldown = (repeat ?? 0) * 1000;
    const rank = rankOf(alert.severity);
    let memory: Memory;

    if (!held) {
      memory = {
        saidAt: null,
        saidRank: 0,
        seenAt: now,
        present: true,
        goneAt: null,
        onceDone: false,
      };
    } else if (!held.present) {
      // It came back. After the cooldown it is new; before it, the same alert.
      const isNew = repeat !== null && held.goneAt !== null && now - held.goneAt >= cooldown;
      memory = isNew
        ? { saidAt: null, saidRank: 0, seenAt: now, present: true, goneAt: null, onceDone: false }
        : { ...held, present: true, goneAt: null };
    } else {
      memory = { ...held };
    }

    let say = false;
    if (announcing) {
      if (memory.saidAt === null && !memory.onceDone) say = true;
      else if (rank > memory.saidRank) say = true;
      else if (repeat !== null && memory.saidAt !== null && now - memory.saidAt >= cooldown)
        say = true;
    }
    if (say) {
      announce.push(alert);
      memory.saidAt = now;
      memory.saidRank = rank;
      if (repeat === null) memory.onceDone = true;
    }
    next[alert.key] = memory;
    queue.push({ alert, seenAt: memory.seenAt });
  }

  // What left is remembered with WHEN it left, so a flicker is not a new alert.
  for (const [key, held] of Object.entries(memories)) {
    if (presentKeys.has(key)) continue;
    next[key] = held.present ? { ...held, present: false, goneAt: now } : held;
  }

  return { memories: next, announce, queue };
}

/**
 * The connection alert the client raises, built from the sentence the API served
 * ahead of time (`client_alerts`). Without one (a package from before), none.
 */
export function connectionLost<A extends QueueAlert>(
  served: readonly A[] | null | undefined,
): A | null {
  return served?.find((a) => a.key === CONNECTION_LOST_KEY) ?? null;
}

/**
 * How an alert is painted (DESIGN: `--warn` applies and does not prevent; ink is the
 * state of our own data; `--destructive` only when the datum ALREADY exceeds the
 * aircraft's limit — the backend's `wind.now` at `warning`, this hour's forecast).
 */
export type AlertTone = 'warn' | 'ink' | 'destructive';

export function toneOf(alert: Pick<QueueAlert, 'type' | 'severity'>): AlertTone {
  if (alert.type === 'data') return 'ink';
  if (alert.type === 'wind' && alert.severity === 'warning') return 'destructive';
  return 'warn';
}

/**
 * The card's title and description out of the ONE sentence the API composes.
 *
 * The API says an alert as a single sentence that may be read aloud («Tráfico
 * visible a 3 km al norte, 1.500 pies, acercándose. No todo el tráfico emite su
 * posición.»). The card shows its first sentence big and the rest below. A split
 * only on «. » followed by a capital, so «1.500» and «Kp 6,5» stay whole.
 */
export function splitSentence(message: string): { title: string; body: string } {
  const match = /^(.+?[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])/u.exec(message);
  if (!match?.[1]) return { title: message, body: '' };
  return { title: match[1], body: message.slice(match[0].length).trim() };
}
