// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What the pilot ticked with no signal, and how it gets to the API afterwards.
 *
 * ## The whole design rests on ONE property of the route
 *
 * `PATCH /v1/shoots/{shoot_id}/operational-checklist/items/{item_id}?state=…`
 * writes an ABSOLUTE state; it does not toggle. So replaying an intent is
 * harmless, replaying it twice is harmless, and replaying it out of order with
 * respect to another item is harmless. That is what makes a queue safe here and
 * it is why the queue stores a STATE and never an action — an offline queue of
 * «toggle» would land on the opposite of what somebody chose the moment one
 * request was retried.
 *
 * ## One entry per line, not per tap
 *
 * The key is `shootId:itemId`, so ticking and un-ticking the same line while the
 * lift goes down leaves ONE intent: the last one. A log of taps would send three
 * requests to arrive at what one says, and the intermediate states would show up
 * to anyone watching the shoot from the studio.
 *
 * ## What is dropped and what is kept, on a failure
 *
 * - A network error keeps the entry and STOPS the flush: the next one would fail
 *   the same way, and emptying the queue against a dead connection is how a
 *   queue loses work.
 * - A **404** drops the entry, with no retry: the line was deleted in the studio
 *   while the phone was in a field. Retrying that forever wedges everything
 *   behind it, and there is nothing a person could do about it.
 * - A **401** stops the flush and does NOT drop anything: the credential died,
 *   the session is about to be dropped, and what was ticked has to survive the
 *   next link.
 * - Any other status keeps the entry and stops, which errs towards keeping work.
 */
/** The values `ChecklistState` publishes in the contract, verbatim. */
export type TickState = 'TODO' | 'DONE' | 'N_A';

export type PendingTick = {
  shootId: string;
  itemId: string;
  state: TickState;
  /** When the person ticked it, ISO-8601. Not sent: it is for showing «queued». */
  at: string;
};

export type QueueStorage = {
  read(key: string): Promise<string | null>;
  write(key: string, value: string): Promise<void>;
};

export type SendOutcome = { ok: true } | { ok: false; status: number | null };

export const QUEUE_KEY = 'aerset.checklist-queue';

/** `shootId:itemId`. The reason there is one entry per line and not per tap. */
export function tickKey(tick: Pick<PendingTick, 'shootId' | 'itemId'>): string {
  return `${tick.shootId}:${tick.itemId}`;
}

export async function readQueue(storage: QueueStorage): Promise<PendingTick[]> {
  const raw = await storage.read(QUEUE_KEY);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isTick);
  } catch {
    // Unreadable is empty. The alternative is an app that cannot start because
    // of a half-written file, and the cost of the wrong answer here is a tick
    // the pilot can make again.
    return [];
  }
}

export async function writeQueue(storage: QueueStorage, ticks: PendingTick[]): Promise<void> {
  await storage.write(QUEUE_KEY, JSON.stringify(ticks));
}

/** The intent, recorded. Replaces whatever was pending for that same line. */
export async function enqueueTick(
  storage: QueueStorage,
  tick: PendingTick,
): Promise<PendingTick[]> {
  const pending = await readQueue(storage);
  const next = [...pending.filter((each) => tickKey(each) !== tickKey(tick)), tick];
  await writeQueue(storage, next);
  return next;
}

export type FlushReport = {
  /**
   * The intents that DID reach the API, and not a count of them.
   *
   * The screen needs the entries themselves: once an intent leaves the queue it
   * stops being laid over the server's list, and the list in memory is still the
   * one that was read before the tick. Returning a number made the progress
   * counter go «2/22 sin enviar» → «0/22» the moment the queue drained — the
   * work had arrived and the screen said it had not. Found by driving the app
   * with the line down and then bringing it back.
   */
  sent: PendingTick[];
  dropped: number;
  remaining: PendingTick[];
  /** Set when the flush stopped early. `401` is the one the session reads. */
  stoppedAt: number | null;
};

export async function flushQueue(
  storage: QueueStorage,
  send: (tick: PendingTick) => Promise<SendOutcome>,
): Promise<FlushReport> {
  const pending = await readQueue(storage);
  const sent: PendingTick[] = [];
  let dropped = 0;
  let stoppedAt: number | null = null;

  let index = 0;
  for (; index < pending.length; index += 1) {
    const tick = pending[index] as PendingTick;
    const outcome = await send(tick);
    if (outcome.ok) {
      sent.push(tick);
      continue;
    }
    if (outcome.status === 404) {
      dropped += 1;
      continue;
    }
    stoppedAt = outcome.status;
    break;
  }

  const remaining = pending.slice(index);
  await writeQueue(storage, remaining);
  return { sent, dropped, remaining, stoppedAt };
}

function isTick(value: unknown): value is PendingTick {
  if (!value || typeof value !== 'object') return false;
  const tick = value as Record<string, unknown>;
  return (
    typeof tick.shootId === 'string' &&
    typeof tick.itemId === 'string' &&
    typeof tick.at === 'string' &&
    (tick.state === 'TODO' || tick.state === 'DONE' || tick.state === 'N_A')
  );
}
