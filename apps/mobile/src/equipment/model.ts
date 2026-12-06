// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { Locale } from '@/i18n';
import type { ChipTone, NoticeTone } from '@/ui';

export type Equipment = components['schemas']['EquipmentOut'];
export type EquipmentDetail = components['schemas']['EquipmentDetailOut'];
export type EquipmentCategory = components['schemas']['EquipmentCategory'];
export type EquipmentStatus = components['schemas']['EquipmentStatus'];
export type Repair = components['schemas']['RepairOut'];
export type RepairIn = components['schemas']['RepairIn'];
export type BatteryHealth = components['schemas']['BatteryHealthOut'];
export type AircraftHours = components['schemas']['AircraftHours'];
export type Maintenance = components['schemas']['MaintenanceOut'];

/**
 * THE FLEET, read on a phone, and the fault register written from the field.
 *
 * ## The category order is the STUDIO's, and it is a table and not a `sort`
 *
 * `apps/web/src/lib/forms.ts::EQUIPMENT_CATEGORIES` decides in what order the
 * groups come out — aircraft first, then what hangs off them — and the API orders
 * `by category, model`, which is the ENUM's order and not that one. So the
 * grouping is done here against the same list the studio prints, because two
 * screens of the same product that group the same fleet differently is how
 * somebody stops finding their batteries where they left them.
 *
 * A category this build does not know is NOT dropped: it comes out as its own
 * group under its raw value, which is the `termLabel` decision of the occurrence
 * reports — a value we do not recognise is a list that grew, never a hole.
 *
 * ## What the phone does NOT do, and why the list is short
 *
 * `/studio/equipo` registers, edits, deletes, proposes a model to the catalogue
 * and records a service. None of those is what somebody standing beside the case
 * needs, and every one of them writes a figure the permit engine reads — the
 * weight and the class marking, whose provenance `routes/equipment.py` DERIVES
 * and never accepts from a body. The phone READS the fleet, and writes the one
 * thing that happens where the kit is: a fault.
 */

/** The studio's order, mirrored. */
export const CATEGORY_ORDER: readonly EquipmentCategory[] = [
  'DRONE_FPV',
  'DRONE_STAB',
  'REMOTE',
  'CAMERA',
  'LENS',
  'GIMBAL',
  'BATTERY',
  'FILTER',
  'ACCESSORY',
];

export type FleetGroup = {
  /** The raw category value: the key of the list and what a test can name. */
  key: string;
  label: string;
  items: Equipment[];
};

/**
 * The fleet in the studio's order, with the empty groups gone.
 *
 * The labels come in from the catalogue rather than being looked up here: this
 * module is pure and has no reader, which is what lets it be tested without a
 * renderer — the shape of `papers/model.ts::groupPapers`.
 */
export function groupFleet(
  items: Equipment[],
  labels: Record<EquipmentCategory, string>,
): FleetGroup[] {
  const known = new Set<string>(CATEGORY_ORDER);
  const groups: FleetGroup[] = CATEGORY_ORDER.map((key) => ({
    key,
    label: labels[key],
    items: items.filter((item) => item.category === key),
  })).filter((group) => group.items.length > 0);

  // Whatever the API sends that this build has no name for, under its own value.
  const strangers = items.filter((item) => !known.has(item.category));
  const seen: string[] = [];
  for (const item of strangers) {
    if (seen.includes(item.category)) continue;
    seen.push(item.category);
    groups.push({
      key: item.category,
      label: item.category,
      items: strangers.filter((other) => other.category === item.category),
    });
  }
  return groups;
}

/** «DJI Mavic 3 Pro». The model alone when nobody typed a brand. */
export function nameOf(item: { brand?: string | null; model: string }): string {
  return `${item.brand ?? ''} ${item.model}`.trim();
}

/**
 * The status chip's tone. The web paints `ok` / `accent` / `mute`, and `accent`
 * has no counterpart in a kit whose chips are ink and a hairline.
 *
 * `MAINTENANCE` comes out `info` and NOT `warn`: a piece of kit its owner has
 * declared to be in the workshop is a state somebody chose, not a warning, and
 * the warning on this screen belongs to the fault register — which is the OTHER
 * claim and gets its own chip beside this one (`DESIGN.md`, #113).
 */
export function statusTone(status: EquipmentStatus): ChipTone {
  switch (status) {
    case 'OPERATIONAL':
      return 'ok';
    case 'MAINTENANCE':
      return 'info';
    default:
      return 'neutral';
  }
}

/** Aircraft only: on a filter the weight and the marking decide nothing. */
export function isAircraft(item: { category: string }): boolean {
  return item.category === 'DRONE_FPV' || item.category === 'DRONE_STAB';
}

export function isBattery(item: { category: string }): boolean {
  return item.category === 'BATTERY';
}

const markingOf = (item: Equipment) => (item.eas_class ?? '').trim().toUpperCase();

/** A real class marking is claimed. `LEGACY` and empty are not claims. */
export function classIsClaimed(item: Equipment): boolean {
  const raw = markingOf(item);
  return raw !== '' && raw !== 'LEGACY';
}

/**
 * A class is claimed and nobody has said THIS airframe carries the label
 * (issue #232, migration 0090). It also reaches the rows older than 0055, which
 * need the question just the same — which is why the marker is this one and not a
 * `specs_source` value, where it means something else.
 */
export function classNeedsAnAnswer(item: Equipment): boolean {
  return isAircraft(item) && classIsClaimed(item) && item.class_label_confirmed_at == null;
}

export type ClassMarkingCopy = {
  unrecorded: string;
  legacy: string;
  confirmedBefore: string;
  confirmedAfter: string;
  unconfirmedBefore: string;
  unconfirmedAfter: string;
};

/**
 * The marking, with the distinction that changes the REGIME in plain sight.
 * Three states and not two, and the third is the one that had to be surfaced: a
 * class inherited from the catalogue that nobody has confirmed on this unit.
 */
export function classMarkingLabel(item: Equipment, copy: ClassMarkingCopy): string {
  const raw = markingOf(item);
  if (!raw) return copy.unrecorded;
  if (raw === 'LEGACY') return copy.legacy;
  return item.class_label_confirmed_at
    ? `${copy.confirmedBefore}${raw}${copy.confirmedAfter}`
    : `${copy.unconfirmedBefore}${raw}${copy.unconfirmedAfter}`;
}

/**
 * Open → `warn`, closed → `ok`, exactly the two tones
 * `/studio/equipo/reparaciones` uses. Nothing here is `bad`: an unclosed fault
 * ADVISES and does not forbid — `DESIGN.md`: «puedes salir igual, pero conviene
 * mirarlo».
 */
export function repairTone(repair: Repair): ChipTone {
  return repair.open ? 'warn' : 'ok';
}

/**
 * The tone of the whole sheet's fault line. `warn` while something is open, and
 * `ok` is deliberately NOT used for «nothing open»: no fault on record is not a
 * statement that the aircraft is serviceable, and painting it green would be this
 * screen giving a verdict it cannot give.
 */
export function openRepairsTone(count: number): NoticeTone {
  return count > 0 ? 'warn' : 'neutral';
}

/** The device's clock as `YYYY-MM-DD`, which is what a `date` column takes. */
export function isoDay(now: Date): string {
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

/**
 * WHAT THE FAULT FORM HOLDS. Two fields, and their names are the API's.
 *
 * `RepairIn` demands `equipment_id`, `reported_on` and `failure`, and everything
 * else has a default. The phone sends exactly that plus the notes, and it leaves
 * `repaired_by` at `OPERATOR`: the trio person/workshop is checked in both
 * directions by `_validate_who` AND by the `CHECK` of 0072, so a form that
 * offered «un taller» without the name field would be a guaranteed 422. Who did
 * the repair, what it cost, its invoice and the parts changed are recorded in the
 * studio, when there is something to record — at the moment a fault is written
 * down in a field, none of that has happened yet.
 */
export type RepairDraft = {
  failure: string;
  notes: string;
};

export function emptyRepairDraft(): RepairDraft {
  return { failure: '', notes: '' };
}

/**
 * The one field the API demands with no default. Checked here so the button can
 * say what is missing BEFORE the round trip: the API's 422 is honest and arrives
 * after somebody has already pressed send.
 */
export function repairDraftIsComplete(draft: RepairDraft): boolean {
  return draft.failure.trim() !== '';
}

/**
 * The request body. `notes` is `null` when empty and never `''` — those are two
 * different statements, and the API stores the second one as an empty column
 * rather than as «nothing was noted».
 */
export function repairBody(equipmentId: string, draft: RepairDraft, now: Date): RepairIn {
  return {
    equipment_id: equipmentId,
    reported_on: isoDay(now),
    failure: draft.failure.trim(),
    notes: draft.notes.trim() || null,
    // The three the model declares with a default. Sent explicitly because the
    // generated type has them required, and each one is the safe value: nobody
    // else did it, nothing is closed, and nothing about the weight or the class
    // marking is being claimed — that checkbox is a claim and it belongs on the
    // screen that can also correct the figure.
    repaired_by: 'OPERATOR',
    affects_specs: false,
    parts: [],
  };
}

/**
 * The volts of a cell spread, at three decimals, in the reader's language.
 *
 * Wrapped like every formatter of this app and for the measured reason of
 * `src/format.ts`: `Intl` without ICU turns figures into rubbish with NO error at
 * all, so the fallback is the plain number — worse-looking, never wrong. Three
 * decimals because the threshold this is read against is 0,090 V and two would
 * round a pack over the line onto it.
 */
export function formatVolts(value: number, locale: Locale, unit: string): string {
  try {
    return `${new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      minimumFractionDigits: 3,
      maximumFractionDigits: 3,
    }).format(value)} ${unit}`;
  } catch {
    return `${value.toFixed(3)} ${unit}`;
  }
}

/** A percentage with one decimal: `82.4` → `82,4 %`. */
export function formatPercent(value: number, locale: Locale): string {
  try {
    return `${new Intl.NumberFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(value)} %`;
  } catch {
    return `${value.toFixed(1)} %`;
  }
}

/**
 * Whether that fault could be the one that carried the pending service
 * (`DESIGN.md`, #113). It is a QUESTION and it is painted in grey: there is
 * nothing broken here, there is something only a person can answer, and the
 * answer is recorded in the studio because a service moves the threshold and this
 * screen must not.
 *
 * The condition is the studio's: a service is pending AND a fault was closed
 * after the last recorded service. Without the second half the question would
 * land on every aircraft with any history, which is how a question stops being
 * read.
 */
export function serviceMightBeInARepair(
  serviceDue: boolean,
  lastServiceOn: string | null,
  repairs: Repair[],
): boolean {
  if (!serviceDue) return false;
  return repairs.some(
    (repair) =>
      repair.closed_on != null && (lastServiceOn === null || repair.closed_on > lastServiceOn),
  );
}

/** The most recent recorded service, or `null` when there is none. */
export function lastServiceOf(services: Maintenance[]): Maintenance | null {
  const sorted = [...services].sort((a, b) => (a.performed_on < b.performed_on ? 1 : -1));
  return sorted[0] ?? null;
}
