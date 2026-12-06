// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * How big a piece of kit's QR label is printed — decided, not guessed (issue #371).
 *
 * The owner's challenge, verbatim: «pensar de manera automática el tamaño del QR que
 * se tiene que imprimir». A label too small does not scan from where the crew holds
 * the phone; one too big does not fit on a battery. Three facts decide it, and each
 * one is a number with its source:
 *
 * 1. **How many modules the symbol has.** It depends on the PAYLOAD and the error
 *    correction level, and it is computed by the same encoder that draws it
 *    (`qr.ts::qrVersionOf`). A short link `https://app.aerset.com/q/XXXXXXX` (32 bytes)
 *    at level M is version 3: 29 × 29 modules.
 * 2. **Where it is scanned from.** The rule of thumb every QR guide repeats is the
 *    10:1 ratio: the symbol is at least a TENTH of the scanning distance (Nielsen
 *    Norman Group's QR guidelines, as cited by Uniqode, «How to perfectly size your
 *    QR codes»: https://www.uniqode.com/blog/qr-code-best-practices/how-to-perfectly-size-your-qr-codes).
 *    The distance is per CATEGORY, the owner's figures (2026-10-01): an aircraft is
 *    scanned at ~20-30 cm, a battery or a remote at ~15-20 cm, a case or a bag at
 *    ~50 cm. `SCAN_DISTANCE_MM` takes one value inside each range and says which.
 * 3. **How small a module can be printed and still read.** `MIN_MODULE_MM` = 0,5 mm:
 *    the GS1 General Specifications set the X-dimension of a QR Code scanned by
 *    consumers' phones at a 0,396 mm minimum and a 0,495 mm TARGET (GS1 General
 *    Specifications, symbol specification tables for GS1 QR Code / GS1 Digital Link,
 *    https://ref.gs1.org/standards/genspecs/); 0,5 mm is that target, and it is also a
 *    whole number of dots on the printers a studio has: 4 dots at 203 dpi (thermal),
 *    6 at 300 dpi, 12 at 600 dpi (laser).
 *
 * Around the symbol the QUIET ZONE is 4 modules on every side (ISO/IEC 18004; GS1's
 * «4X») — it is part of what has to fit on the label, and the most common reason a
 * home-made QR does not scan. Below it, `TEXT_BAND_MM` carries the code in letters,
 * so a camera that will not focus can be answered by typing seven characters.
 *
 * The label is then the smallest STANDARD square adhesive format that holds symbol,
 * quiet zone and band (`LABEL_FORMATS`), and the symbol GROWS to fill it — a bigger
 * module is only ever easier to read. If even the largest format falls short of the
 * distance, it says how far it does read instead of pretending.
 *
 * Pure: numbers in, a plan out. The words are each screen's (`studioEquipmentLabels`).
 */
import { type QrLevel, qrVersionOf } from './qr.ts';

/** Level M: a label on a drone gets scuffed, and M recovers 15 % of the symbol. */
export const LABEL_QR_LEVEL: QrLevel = 'M';
/** ISO/IEC 18004's quiet zone, in modules, on every side. */
export const QUIET_ZONE_MODULES = 4;
/** GS1's target X-dimension for phone-scanned QR Codes, rounded to 0,5 mm (see header). */
export const MIN_MODULE_MM = 0.5;
/** The 10:1 rule: symbol width ≥ scan distance / 10 (see header). */
export const DISTANCE_TO_WIDTH = 10;
/** The band under the quiet zone that prints the code in letters. */
export const TEXT_BAND_MM = 3;

/**
 * Where each category is scanned from, in mm — one value inside the owner's range.
 * Small pieces take the low end of theirs: a battery's face is ~5 × 7 cm.
 */
export const SCAN_DISTANCE_MM: Record<string, number> = {
  DRONE_STAB: 250, // aircraft: 20-30 cm
  DRONE_FPV: 250,
  CAMERA: 250, // carried like an aircraft
  GIMBAL: 250,
  REMOTE: 150, // battery / remote: 15-20 cm
  BATTERY: 150,
  LENS: 150,
  FILTER: 150,
  ACCESSORY: 500, // cases and bags (the catalogue files them here): ~50 cm
};
/** A category the table does not know is read like an aircraft. */
export const DEFAULT_SCAN_DISTANCE_MM = 250;

/** A standard square adhesive label. `reference` is a product it is sold as, or `null`. */
export interface LabelFormat {
  sideMm: number;
  reference: string | null;
}

/**
 * The square formats the sheet chooses from, smallest first. The references are
 * products checked to exist in that size (2026-10-01); a `null` is a size sold by
 * many makers under no reference we checked — and any of them can be printed on a
 * full A4 adhesive sheet and cut along the guide.
 */
export const LABEL_FORMATS: readonly LabelFormat[] = [
  { sideMm: 20, reference: null },
  { sideMm: 25, reference: null },
  { sideMm: 35, reference: 'Avery Zweckform L7120-25' },
  { sideMm: 45, reference: 'Avery Zweckform L7121-25' },
  { sideMm: 50, reference: 'APLI 102166' },
];

/** Which constraint set the symbol's minimum width. */
export type SizeDriver = 'distance' | 'module';
/** What the plan wants the screen to say out loud. */
export type SizeWarning = 'module_below_min' | 'short_of_distance';

export interface LabelPlan {
  /** The format printed: the override when there is one, else the automatic one. */
  format: LabelFormat;
  /** What the rule picks, whatever the override says. */
  auto: LabelFormat;
  overridden: boolean;
  level: QrLevel;
  version: number;
  /** Modules per side of the symbol (without the quiet zone). */
  modules: number;
  moduleMm: number;
  /** The symbol's side, without the quiet zone. */
  symbolMm: number;
  /** Symbol plus quiet zone: the side of the drawn `<svg>`. */
  footprintMm: number;
  textBandMm: number;
  /** The category's planned scan distance. */
  distanceMm: number;
  /** How far the printed symbol reads by the 10:1 rule. */
  readsUpToMm: number;
  driver: SizeDriver;
  warnings: SizeWarning[];
}

/** The format with this side, if it is one of ours. */
export function formatOf(sideMm: number | null | undefined): LabelFormat | null {
  return LABEL_FORMATS.find((f) => f.sideMm === sideMm) ?? null;
}

function round(value: number, places = 2): number {
  const f = 10 ** places;
  return Math.round(value * f) / f;
}

/** The side a format must have for a symbol of `symbolMm` with `modules` modules. */
function sideNeeded(symbolMm: number, modules: number): number {
  return (symbolMm * (modules + 2 * QUIET_ZONE_MODULES)) / modules + TEXT_BAND_MM;
}

/**
 * The label for a payload and a category, optionally with the owner's chosen side.
 *
 * An override that is not one of `LABEL_FORMATS` is ignored (the automatic choice
 * stands): the sheet only offers those, and a number typed elsewhere is not a format.
 */
export function planLabel(
  payload: string,
  category: string,
  overrideSideMm?: number | null,
): LabelPlan {
  const { version, size: modules } = qrVersionOf(payload, LABEL_QR_LEVEL);
  const distanceMm = SCAN_DISTANCE_MM[category] ?? DEFAULT_SCAN_DISTANCE_MM;
  const byDistance = distanceMm / DISTANCE_TO_WIDTH;
  const byModule = modules * MIN_MODULE_MM;
  const driver: SizeDriver = byDistance >= byModule ? 'distance' : 'module';
  const needed = sideNeeded(Math.max(byDistance, byModule), modules);
  const largest = LABEL_FORMATS[LABEL_FORMATS.length - 1] as LabelFormat;
  const auto = LABEL_FORMATS.find((f) => f.sideMm >= needed - 1e-9) ?? largest;
  const chosen = formatOf(overrideSideMm);
  const format = chosen ?? auto;

  // The symbol grows to fill the label: the band takes the bottom, the quiet zone
  // the rest of the margin.
  const moduleMm = (format.sideMm - TEXT_BAND_MM) / (modules + 2 * QUIET_ZONE_MODULES);
  const symbolMm = moduleMm * modules;
  const readsUpToMm = symbolMm * DISTANCE_TO_WIDTH;
  const warnings: SizeWarning[] = [];
  if (moduleMm < MIN_MODULE_MM - 1e-9) warnings.push('module_below_min');
  if (readsUpToMm < distanceMm - 1e-9) warnings.push('short_of_distance');

  return {
    format,
    auto,
    overridden: chosen !== null && chosen.sideMm !== auto.sideMm,
    level: LABEL_QR_LEVEL,
    version,
    modules,
    moduleMm: round(moduleMm, 3),
    symbolMm: round(symbolMm),
    footprintMm: round(moduleMm * (modules + 2 * QUIET_ZONE_MODULES)),
    textBandMm: TEXT_BAND_MM,
    distanceMm,
    readsUpToMm: round(readsUpToMm, 0),
    driver,
    warnings,
  };
}

/** Plans grouped by printed side, smallest first — the sheet prints one group per format. */
export function groupBySide<T extends { plan: LabelPlan }>(items: readonly T[]): [number, T[]][] {
  const groups = new Map<number, T[]>();
  for (const item of items) {
    const side = item.plan.format.sideMm;
    groups.set(side, [...(groups.get(side) ?? []), item]);
  }
  return [...groups.entries()].sort((a, b) => a[0] - b[0]);
}
