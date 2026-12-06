// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { ChipTone } from '@/ui';

/**
 * The diary, as a phone reads it: what is coming and what already happened.
 *
 * ## What is the studio's and what is this screen's
 *
 * The VOCABULARY is the studio's — the five states of `SHOOT_STATUSES` and the
 * permit reading of `/studio/rodajes` (overdue → pending → up to date), copied
 * decision for decision so a shoot cannot wear one badge on the computer and
 * another in the van.
 *
 * The GROUPING is this screen's, and it is the one thing the web does not do: its
 * table is one list ordered by nothing in particular, which is readable at 1.400
 * px with five columns and a header row. On a 393 pt phone a single stream of
 * cards buries tomorrow's shoot under last spring's, so the list splits in two —
 * «Próximos» soonest first, «Pasados» most recent first — and today belongs to
 * the first, because a shoot on today's date has not happened yet.
 *
 * Every function here is pure and takes «today» as an argument. The phone's own
 * calendar is what decides, and the reason it is not `new Date()` inside is
 * written in `@/field/today`: `scheduled_date` is a calendar date with no zone,
 * so the comparison has to be made in the calendar the pilot is standing in.
 */
export type Shoot = components['schemas']['ShootDetailOut'];
export type ShootStatus = components['schemas']['ShootStatus'];
export type ShootCrew = components['schemas']['ShootCrewOut'];
export type ShootEquipment = components['schemas']['EquipmentOut'];
export type PermitRequest = components['schemas']['PermitRequestOut'];
export type Briefing = components['schemas']['BriefingResponse'];
export type Citation = components['schemas']['Citation'];

/** The two groups, each already in the order the screen paints them. */
export type Diary = { upcoming: Shoot[]; past: Shoot[] };

/**
 * The diary split at today, each half in its own direction.
 *
 * `>= today` is upcoming ON PURPOSE: the shoot of today is the one somebody is
 * about to drive to, and filing it under «Pasados» at 08:00 would hide the only
 * card that matters that morning. Inside a day the earliest hour comes first and
 * a shoot with no hour written down goes last — the same order
 * `@/field/today.todaysShoots` already chose, so the two screens cannot disagree
 * about which of two shoots on one morning is «the first».
 *
 * The comparison is on the ISO string and never on a `Date`: `YYYY-MM-DD` sorts
 * lexicographically, and building a `Date` out of a bare date string is how the
 * boundary silently moves by a day in a zone west of UTC.
 */
export function splitDiary(shoots: Shoot[], today: string): Diary {
  const upcoming = shoots.filter((shoot) => shoot.scheduled_date >= today).sort(soonestFirst);
  const past = shoots
    .filter((shoot) => shoot.scheduled_date < today)
    .sort(soonestFirst)
    .reverse();
  return { upcoming, past };
}

function soonestFirst(left: Shoot, right: Shoot): number {
  if (left.scheduled_date !== right.scheduled_date) {
    return left.scheduled_date < right.scheduled_date ? -1 : 1;
  }
  return (left.start_time ?? '99:99').localeCompare(right.start_time ?? '99:99');
}

/**
 * `01`, `02`, … — a block's numeral, two digits.
 *
 * Written as a NUMBER at each call site and not derived from an array index,
 * because this screen's blocks are fixed and known: the checklist is the fifth
 * thing on it whether or not the shoot has any equipment. An index would
 * renumber the whole sheet the day a block is hidden, and `DESIGN.md` allows a
 * section that is not painted to leave its gap.
 */
export function numeral(n: number): string {
  return `${n}`.padStart(2, '0');
}

/**
 * How many whole days from `from` to `to`, both `YYYY-MM-DD`.
 *
 * Mirrors `daysUntil` of `apps/web/src/lib/forms.ts`, which is what decides
 * whether a permit's deadline has passed. Built through `Date.UTC` from the three
 * numbers so no zone and no daylight saving can enter: what is being subtracted
 * is two positions on a calendar, not two instants.
 */
export function daysBetween(from: string, to: string): number {
  const start = utcDay(from);
  const end = utcDay(to);
  if (start === null || end === null) return 0;
  return Math.round((end - start) / 86_400_000);
}

function utcDay(iso: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return null;
  return Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
}

/**
 * The status chip, and its tone is NEUTRAL for all five states.
 *
 * That is the studio's own decision and not an omission: `/studio/rodajes` paints
 * `<Tag label={…} />` with no tone for the status and keeps its colours for the
 * permits column beside it. `DESIGN.md` is the reason — `destructive` means «this
 * is wrong» and `ok` is an operational state, so painting `CANCELLED` red would
 * claim something went wrong when somebody simply called the shoot off, and
 * painting `READY` green would read as a clearance to fly. The product advises.
 */
export function statusTone(): ChipTone {
  return 'neutral';
}

/** What the permits column of `/studio/rodajes` says about one shoot. */
export type PermitSummary = {
  kind: 'overdue' | 'pending' | 'upToDate';
  count: number;
  tone: ChipTone;
};

/**
 * Overdue, then pending, then up to date — the web's ladder, in its order.
 *
 * «Al día» is also the answer when a shoot has NO permit requests at all, which
 * is what the studio's table says too. It is a statement about the paperwork this
 * platform calculated and nothing more, which is why the words stay the studio's
 * («al día») and never become anything that sounds like a clearance.
 *
 * `accent` has no counterpart in the phone's kit, so a shoot with paperwork still
 * to file wears `info`: five tones here against the web's four, and `info` is the
 * one that means «there is something to read», which is exactly this.
 */
export function permitSummary(shoot: Shoot, today: string): PermitSummary {
  const pending = shoot.permit_requests.filter((permit) => permit.status === 'PENDING');
  const overdue = pending.filter(
    (permit) => permit.deadline != null && daysBetween(today, permit.deadline) < 0,
  );
  if (overdue.length > 0) return { kind: 'overdue', count: overdue.length, tone: 'warn' };
  if (pending.length > 0) return { kind: 'pending', count: pending.length, tone: 'info' };
  return { kind: 'upToDate', count: 0, tone: 'ok' };
}

/**
 * `DJI Mavic 3 Pro`. The brand and the model, which is what the inventory holds.
 *
 * `brand` is nullable in the contract and the studio prints the pair with no
 * separator (`{item.brand} {item.model}`), so the join is a space and the trim is
 * what keeps a nameless brand from leaving one in front.
 */
export function equipmentName(item: ShootEquipment): string {
  return `${item.brand ?? ''} ${item.model}`.trim();
}

/** Who signs the filing, if anybody does. The studio marks them on the card. */
export function signer(crew: ShootCrew[]): ShootCrew | null {
  return crew.find((member) => member.signs) ?? null;
}

/** Pilots with no competency certificate on file — the studio's own warning. */
export function pilotsWithoutCompetency(crew: ShootCrew[]): ShootCrew[] {
  return crew.filter((member) => member.role === 'PILOT' && !member.competency_cert);
}

/**
 * The briefing's answer, as a phone can paint it: paragraphs and bullets.
 *
 * The API returns the model's own text, and the model writes markdown-ish prose:
 * measured against the local API on 2026-09-10 it came back with `**bold**` runs,
 * `- ` bullets and `[5]` markers into the citation list. There is no markdown
 * renderer in this app and there is not going to be one for six characters of
 * syntax — a parser would be a dependency that has to be kept safe on the one
 * screen that prints text somebody else generated.
 *
 * So the emphasis markers are REMOVED and nothing is added: no bold, no heading
 * sizes, no links. What survives is the structure a reader needs, which is where
 * one thought ends and the next begins, plus the fact that a line is one item of
 * a list. The citation markers stay exactly as the model wrote them, because they
 * point at the «Fuentes» block underneath and renumbering or dropping them would
 * break the only thread between a claim and where it came from.
 */
export type BriefingBlock = {
  /**
   * The block's identity, minted HERE and not by the renderer.
   *
   * Two paragraphs of a generated answer can repeat word for word, so the text
   * alone is not unique; and an answer is written once and never reordered, so its
   * position is stable. The pair is therefore a legitimate key — and it is
   * composed in this module so the screen never has to reach for an array index,
   * which is the shape that reads as a bug wherever a list CAN be reordered.
   */
  id: string;
  kind: 'paragraph' | 'bullet';
  text: string;
};

export function briefingBlocks(answer: string): BriefingBlock[] {
  const blocks: BriefingBlock[] = [];
  for (const raw of answer.split('\n')) {
    const line = raw.trim();
    if (line === '') continue;
    const bullet = /^([-*•]|\d+[.)])\s+/.exec(line);
    const body = plainMarkdown(bullet ? line.slice(bullet[0].length) : line);
    if (body === '') continue;
    blocks.push({
      id: `${blocks.length}:${body.slice(0, 24)}`,
      kind: bullet ? 'bullet' : 'paragraph',
      text: body,
    });
  }
  return blocks;
}

/**
 * The four markers this text really carries, and not a markdown grammar.
 *
 * Deliberately narrow: `**`/`__` for emphasis, a leading `#` run for a heading
 * and backticks. A general parser would have to decide what an unmatched marker
 * means, and the honest answer for a briefing is «leave it alone» — a stray
 * asterisk in view is a cosmetic defect, a sentence eaten by a greedy expression
 * is a regulatory claim that got altered on its way to the screen.
 */
function plainMarkdown(line: string): string {
  return line
    .replace(/^#{1,6}\s+/, '')
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/__(.+?)__/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .trim();
}

/** `[3] Real Decreto 517/2024 · BOE · 2024`. The source line, in one string. */
export function citationMeta(citation: Citation): string {
  return [citation.source, citation.doc_type, citation.vintage].filter(Boolean).join(' · ');
}
