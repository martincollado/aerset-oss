// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THIS READER CHOSE TO SEE ON THE ANALYSIS SCREEN, remembered per viewer.
 *
 * The sibling of `view.ts` and deliberately a SEPARATE document, under its own
 * key. The cockpit's view is «which layers, which of the ten panels, how the
 * track is coloured» on a screen whose left half is a map; this one is «how tall
 * the graphs are and whether the readout is open» on a screen that has no map at
 * all. Folding them into one document would mean that opening the five panels
 * somebody wants at 110 px beside the map also opens them at 320 px on the
 * screen they came to read a fall on — which is the opposite of what each screen
 * is for. The chart CATALOGUE is shared (`CHART_IDS`), the choice is not.
 *
 * Everything `view.ts`'s header says about storage holds here word for word and
 * is not repeated: every read and every write is inside a `try` because the
 * accessor itself throws in a private window, and what comes back is VALIDATED
 * field by field rather than trusted, so a document written by an older version
 * of this screen degrades to «the screen as it ships».
 */

import { DEFAULT_STICK_MODE, readStickMode, type StickMode } from './sticks.ts';
import { CHART_IDS, type ChartId } from './view.ts';

/** How tall a graph is drawn. Three sizes and not a slider: what somebody wants
 *  is «more of them at once» or «this one properly», and a continuous control
 *  for that is a control nobody finishes adjusting. */
export const CHART_SIZES = ['compact', 'normal', 'tall'] as const;
export type ChartSize = (typeof CHART_SIZES)[number];

/**
 * The pixel heights behind those three words.
 *
 * `normal` is 260 and the cockpit's is 110, which is the whole errand of #254:
 * ten graphs of about 150 px in a column beside a map is a strip chart, and a
 * strip chart cannot be read for an incident. At 260 px a 22 m flight has a
 * metre to the centimetre and a link drop is a notch rather than a pixel.
 */
export const CHART_PIXELS: Record<ChartSize, number> = {
  compact: 170,
  normal: 260,
  tall: 420,
};

/**
 * The panels the analysis screen opens with, and they are NOT `DEFAULT_CHARTS`.
 *
 * The cockpit's five are the five wave 55 measured for a screen that also has to
 * build a map; these six are what somebody reading a flight for a report opens
 * in order, and each one answers a different question: what it did (height,
 * speed, attitude), what state it was in (battery), what the pilot still had
 * (link), and what the aircraft knew about where it was (satellites). The other
 * four are one click away in the same picker.
 */
export const ANALYSIS_DEFAULT_CHARTS: readonly ChartId[] = [
  'height',
  'speed',
  'attitude',
  'battery',
  'link',
  'satellites',
];

export interface AnalysisView {
  charts: ChartId[];
  size: ChartSize;
  /** Whether the column of numbers at the cursor is open. On by default: it is
   *  the reason this screen exists beside the cockpit, and a panel that is off
   *  by default is a feature nobody finds. */
  readout: boolean;
  /**
   * How this reader's transmitter is wired (#256).
   *
   * A SECOND copy of the same preference, and deliberately so: this document is
   * separate from the cockpit's by the argument in the header, and folding one
   * field back would mean folding the document. What it costs is that somebody
   * who flies mode 1 sets it twice, once per screen; what a shared field would
   * cost is the whole of `view.ts` arriving here. The vocabulary is shared —
   * `StickMode` — so the two can never mean different things.
   */
  stickMode: StickMode;
}

export function defaultAnalysisView(): AnalysisView {
  return {
    charts: [...ANALYSIS_DEFAULT_CHARTS],
    size: 'normal',
    readout: true,
    stickMode: DEFAULT_STICK_MODE,
  };
}

/** Bumped whenever a field changes meaning rather than merely appearing. */
const STORAGE_KEY = 'aerset.replay.analysis.v1';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

/**
 * A stored document, checked field by field against what exists TODAY.
 *
 * Exported for its test, exactly like `readView`: it takes the parsed value
 * rather than the string so the test does not have to go through storage to say
 * what it means.
 */
export function readAnalysisView(stored: unknown): AnalysisView {
  const base = defaultAnalysisView();
  if (!isRecord(stored)) return base;

  if (typeof stored.size === 'string' && (CHART_SIZES as readonly string[]).includes(stored.size)) {
    base.size = stored.size as ChartSize;
  }
  if (typeof stored.readout === 'boolean') base.readout = stored.readout;
  // Through `sticks.ts`'s own reader, for the reason `readView` writes down: the
  // vocabulary of the three modes belongs beside the layout table it names.
  base.stickMode = readStickMode(stored.stickMode, base.stickMode);
  if (Array.isArray(stored.charts)) {
    const wanted = new Set(stored.charts.filter((id): id is string => typeof id === 'string'));
    // Filtered THROUGH `CHART_IDS` and not sorted afterwards, for the three
    // reasons `readView` writes down: it drops a panel a browser remembers from
    // a version that had it, it keeps the order the screen was designed in, and
    // it cannot admit a duplicate. An empty result is left empty — somebody who
    // closed every graph meant it.
    base.charts = CHART_IDS.filter((id) => wanted.has(id));
  }
  return base;
}

/** What is remembered, or the default when nothing is or nothing can be. */
export function loadAnalysisView(): AnalysisView {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return readAnalysisView(raw === null ? null : JSON.parse(raw));
  } catch {
    return defaultAnalysisView();
  }
}

/** Remember it, or do not. Never throws. */
export function saveAnalysisView(view: AnalysisView): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(view));
  } catch {
    /* storage can be absent, full or forbidden — see the header */
  }
}
