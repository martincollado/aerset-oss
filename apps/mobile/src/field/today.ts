// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { PendingTick, TickState } from '@/offline/queue';
import { tickKey } from '@/offline/queue';

export type Shoot = components['schemas']['ShootDetailOut'];
export type ChecklistItem = components['schemas']['OperationalItemOut'];

/**
 * Today, as the API writes a date: `YYYY-MM-DD`, in the phone's OWN time zone.
 *
 * `toISOString()` is deliberately not used: it converts to UTC, so at 01:00 in
 * Madrid it answers yesterday, and «el rodaje de hoy» would be empty for an hour
 * every night in summer. The shoot's `scheduled_date` is a calendar date with no
 * zone, so the comparison has to be made in the calendar the pilot is standing
 * in.
 */
export function todayIso(now: Date = new Date()): string {
  const month = `${now.getMonth() + 1}`.padStart(2, '0');
  const day = `${now.getDate()}`.padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

/**
 * The shoot of the day.
 *
 * `GET /v1/shoots` publishes NO date filter (checked in `routes/shoots.py`: the
 * list takes no query parameters at all), so the narrowing happens here. With
 * two shoots on the same day the earliest by `start_time` wins, and a shoot with
 * no time is taken as the later one — a shoot with an hour written down is the
 * one somebody is about to fly.
 */
export function pickTodaysShoot(shoots: Shoot[], today: string): Shoot | null {
  return todaysShoots(shoots, today)[0] ?? null;
}

/**
 * EVERY shoot of the day, in the order the screen offers them.
 *
 * `pickTodaysShoot` answers «which one» and this answers «are there others» —
 * two questions, because a studio with two units out on the same morning had no
 * way of reaching the second one: the screen picked the earliest and the other
 * checklist was unreachable from the phone. The order is the one that was
 * already written down (earliest by `start_time`, a shoot with no hour last),
 * so the one the chooser preselects is the one the screen used to show.
 */
export function todaysShoots(shoots: Shoot[], today: string): Shoot[] {
  return shoots
    .filter((shoot) => shoot.scheduled_date === today)
    .sort((left, right) => (left.start_time ?? '99:99').localeCompare(right.start_time ?? '99:99'));
}

/** A section of the checklist, with the lines that belong to it. */
export type Section = { section: string; items: MergedItem[] };

/**
 * The list, in blocks, in the order the API returned it.
 *
 * The same grouping `/studio/rodajes/[id]/checklists` does, and for the same
 * reason: `sort` is the order the pilot runs the list in, so a block is a RUN of
 * consecutive lines and never a `Map` keyed by name. Sorting by section name, or
 * merging two runs that happen to share a heading, would put «Meteorología» of
 * the preflight list inside the one of the day before.
 */
export function groupBySection(items: MergedItem[]): Section[] {
  const blocks: Section[] = [];
  for (const item of items) {
    const last = blocks.at(-1);
    if (last && last.section === item.section) last.items.push(item);
    else blocks.push({ section: item.section, items: [item] });
  }
  return blocks;
}

/**
 * `02`, `03`, … — a section's numeral, two digits, continuing the screen's own.
 *
 * `PageHeader` is `01` and the sections follow in render order, which on a phone
 * is reading order (`DESIGN.md`, issue #204). It is computed and not written
 * down because the number of sections is the API's, not ours.
 */
export function sectionNumeral(index: number): string {
  return `${index + 2}`.padStart(2, '0');
}

/**
 * The window a shoot is flown in, as the studio writes it: `09:00 – 11:00`.
 *
 * `start_time` and `end_time` are both nullable in the contract and the API
 * publishes seconds (`09:00:00`), which nobody reads on a phone. With no hour at
 * all the caller shows what it does not know instead of an empty line.
 */
export function timeWindow(shoot: Pick<Shoot, 'start_time' | 'end_time'>): string | null {
  const from = trimSeconds(shoot.start_time);
  const to = trimSeconds(shoot.end_time);
  if (!from && !to) return null;
  if (from && to) return `${from} – ${to}`;
  return (from ?? to) as string;
}

function trimSeconds(value: string | null | undefined): string | null {
  if (!value) return null;
  const match = /^(\d{2}:\d{2})/.exec(value);
  return match ? (match[1] as string) : value;
}

/**
 * What the screen paints: the server's list with the unsent intents laid over it.
 *
 * The pilot has to see their own tick immediately and has to keep seeing it after
 * the app is reopened in the middle of a field with no signal. So the queue is
 * not a side effect of the list — it is part of what the list MEANS until it
 * drains.
 */
export type MergedItem = ChecklistItem & { queued: boolean };

export function mergeQueue(
  items: ChecklistItem[],
  pending: PendingTick[],
  shootId: string,
): MergedItem[] {
  const byKey = new Map(
    pending.filter((tick) => tick.shootId === shootId).map((tick) => [tickKey(tick), tick]),
  );
  return items.map((item) => {
    const tick = byKey.get(`${shootId}:${item.id}`);
    return tick
      ? { ...item, state: tick.state as TickState, queued: true }
      : { ...item, queued: false };
  });
}

/** Done over total, for the header. Counts what the pilot SEES, queue included. */
export function progress(items: MergedItem[]): { done: number; total: number } {
  return { done: items.filter((item) => item.state === 'DONE').length, total: items.length };
}

/**
 * The server's list, with intents that ALREADY reached the API folded in.
 *
 * Called after a flush: those intents leave the queue, so without this the
 * screen would fall back to the list it read before the pilot ticked anything
 * and the progress counter would go backwards at the exact moment the work
 * arrived. Folding is not a guess — the API answered 200 to that very state.
 */
export function applySent(items: ChecklistItem[], sent: PendingTick[]): ChecklistItem[] {
  if (sent.length === 0) return items;
  const byItem = new Map(sent.map((tick) => [tick.itemId, tick.state]));
  return items.map((item) => {
    const state = byItem.get(item.id);
    return state ? { ...item, state } : item;
  });
}
