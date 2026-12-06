// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What THIS reader chose to look at, remembered between flights.
 *
 * Seven switchable layers, three ways of colouring the track, three line widths
 * and ten chart panels of which the reader picks the ones they want. All of it
 * per VIEWER and none of it per flight: somebody who reads replays to check
 * battery health wants the cells and the mAh open on every flight they open,
 * and somebody checking framing wants the gimbal. Asking them again on every
 * flight is the thing that makes a cockpit tiring.
 *
 * ## Why `localStorage` and not the account
 *
 * This is a view, not a fact about the flight. It never leaves the browser, it
 * is worth nothing to anybody else, and putting it on the account would mean a
 * column, a migration, a route and a round trip to decide which of ten boxes to
 * paint. The FLIGHT's own colour and name are the opposite — they are facts the
 * whole studio reads — and those go to the API (see `FlightIdentity.tsx`).
 *
 * ## Every read and every write is inside a `try`
 *
 * `localStorage` throws rather than returning null in more places than it looks:
 * Safari in private browsing, a browser told to block site data, an iframe with
 * third-party storage partitioned off. The accessor itself throws — not the
 * read — so even `typeof localStorage` is not safe to reach for outside a try.
 * A screen that cannot remember a preference still has to open, so every failure
 * here is silent and the answer is the default.
 *
 * ## The stored document is VALIDATED and never trusted
 *
 * What comes back is whatever was in that browser: an older version of this
 * screen, a hand-edited value, a layer that no longer exists. Every field is
 * read through a check and anything unrecognised falls back to the default, so a
 * stale document degrades to «the screen as it ships» instead of a map with no
 * layers or a chart list naming a panel that was deleted. The key carries a
 * version for the same reason.
 */

import { DEFAULT_STICK_MODE, readStickMode, type StickMode } from './sticks.ts';

/**
 * The switchable layers of the map, in the order the panel lists them.
 *
 * **`context` is the seventh and it arrived in wave 57 (#244)**, appended rather
 * than slotted among the six: the first six are the FLIGHT cut into the things
 * somebody turns off to see what is underneath, and this one is not the flight at
 * all — it is what ENAIRE and MITECO published over the track.
 *
 * **`sticks` is the tenth and it arrived in wave 62 (#256), and it is the first
 * switch in this list that draws NOTHING on the map.** It is the two virtual
 * transmitter sticks that sit beside the live figures — see `StickGauges.tsx`.
 * It is here rather than in a panel of its own because the reader's question is
 * the same one the other nine answer, «what do I want on screen while I scrub»,
 * and a second place to ask it is a second place to look for it.
 *
 * **`curtain` and `drops` are the eighth and the ninth and they arrived in wave
 * 60 (#254).** They are the two ways of answering ONE question — «was it high and
 * far, or low and near» — and they used to be a single unswitchable shape welded
 * into `telemetry`. Splitting them is what lets the expensive one be off by
 * default without taking the answer away with it; see `FlightMap.tsx` for the
 * measurement that decided which.
 */
export const LAYER_IDS = [
  'telemetry',
  'aircraft',
  'media',
  'events',
  'pilot',
  'simplified',
  'context',
  'curtain',
  'drops',
  'sticks',
  // The eleventh (2026-09-18): the aircraft in 3D wearing the logged attitude,
  // beside the live figures like the sticks. See `AircraftView.tsx`.
  'model3d',
] as const;
export type LayerId = (typeof LAYER_IDS)[number];

/** What decides the colour of the track. */
export const TRACK_COLOR_BY = ['time', 'speed', 'height'] as const;
export type TrackColorBy = (typeof TRACK_COLOR_BY)[number];

/** How thick the flown line is drawn. */
export const LINE_WIDTHS = ['thin', 'normal', 'thick'] as const;
export type LineWidthName = (typeof LINE_WIDTHS)[number];

/**
 * The pixel widths behind those three words, and the casing under each.
 *
 * The casing is what keeps a dark line readable over an orthophoto of a pine
 * wood and a light one over snow, so it grows with the line rather than staying
 * put — a 6 px line over a 6 px casing has no casing at all.
 */
export const LINE_PIXELS: Record<LineWidthName, { line: number; casing: number }> = {
  thin: { line: 2, casing: 4 },
  normal: { line: 3.5, casing: 6 },
  thick: { line: 6, casing: 9 },
};

/** The ten chart panels this screen can draw. See `charts.ts` for what each is. */
export const CHART_IDS = [
  'height',
  'speed',
  'battery',
  'cells',
  'capacity',
  'attitude',
  'gimbal',
  'link',
  'sticks',
  'satellites',
] as const;
export type ChartId = (typeof CHART_IDS)[number];

/**
 * The five panels the screen opens with, which are the five wave 55 measured.
 *
 * They are the default and not «all ten» on purpose, and the reason is the
 * budget of issue #243 rather than taste: the first paint of this screen was
 * measured at 164–312 ms with five charts mounted, and ten canvases is ten
 * uPlot instances built before the map can settle. The other five are one click
 * away and are remembered once clicked.
 */
export const DEFAULT_CHARTS: readonly ChartId[] = ['height', 'speed', 'battery', 'link', 'sticks'];

export interface ReplayView {
  layers: Record<LayerId, boolean>;
  /** The PNOA orthophoto, which is a base map and not one of the six. */
  orthophoto: boolean;
  /** The terrain, likewise: turning it off withdraws its attribution too. */
  relief: boolean;
  colorBy: TrackColorBy;
  lineWidth: LineWidthName;
  /** Which panels are on screen. Order follows `CHART_IDS`, never insertion. */
  charts: ChartId[];
  /**
   * How this reader's transmitter is wired (#256).
   *
   * It is a view and not a fact about the flight — the log carries the four
   * channels and no layout at all — so it belongs here beside «which layers»
   * rather than on the account or on the row. Mode 2 is what every DJI ships
   * set to; see `lib/replay/sticks.ts`.
   */
  stickMode: StickMode;
}

/**
 * The screen as it ships.
 *
 * `simplified` is off because it draws the same flight a second time in one
 * flat line: it is what somebody turns on to read the SHAPE of a route with
 * everything else out of the way, and having both on by default would just
 * thicken the track. The rule for everything else is that a layer which is off
 * by default is a feature nobody finds — so the two exceptions carry their
 * measurement, and both were taken on the reference flight of #254 (a Mini 3
 * Pro, 22 m of height, 403 m travelled, 332 decimated segments).
 *
 * ## `curtain` is OFF and it is the only layer that ships off for a MEASURED
 * ## reason rather than a compositional one
 *
 * The curtain is a vertical ribbon from the terrain up to the flight, one quad
 * per segment. On this flight the aircraft HOVERS: the median decimated segment
 * is **7 cm** long and 84 % of them are under two metres, so at the hover point
 * some three hundred quads sit on top of each other, each of them 22 m tall.
 * Even at a low opacity that stack composites to an opaque slab — which is
 * exactly the «ocre wall» the owner reported, and it covers the ground line, the
 * orthophoto and the event marks underneath it.
 *
 * It stays, translucent and one switch away, because the question it answers is
 * real. What answers that question by default is `drops`, which is the same
 * shape sampled instead of continuous: one thin vertical every few seconds AND
 * never two within a few metres of each other, so a hover contributes ONE line
 * and a transit contributes a comb. Nineteen of them on this flight against 332
 * quads.
 *
 * ## `colorBy` opens on HEIGHT, and the number is why
 *
 * It used to be `time`, i.e. the flown/pending split, and the reader lands on
 * this screen with the whole flight flown — so the track was ONE colour and the
 * other two modes were a feature nobody found. Of the two that carry a value,
 * height is the one that spreads: over the ramp's three thirds it falls
 * **42,7 % / 40,2 % / 17,1 %** (normalised entropy 0,94) against speed's
 * **84,9 % / 2,8 % / 12,3 %** (0,45) — a drone hovers, so its speed is one flat
 * colour for five sixths of the flight, which is the failure being fixed. And
 * the flight opens framed from above, where the ribbon's own height reads as
 * nothing at all, so colouring by height is not redundant with the geometry: at
 * that camera it is the only thing saying it.
 */
export function defaultView(): ReplayView {
  return {
    layers: {
      telemetry: true,
      aircraft: true,
      media: true,
      events: true,
      pilot: true,
      simplified: false,
      context: true,
      curtain: false,
      drops: true,
      // ON by default, like every layer whose absence would make it a feature
      // nobody finds. It costs two SVGs of about 130 px and no map work at all.
      sticks: true,
      model3d: true,
    },
    orthophoto: true,
    relief: true,
    colorBy: 'height',
    lineWidth: 'normal',
    charts: [...DEFAULT_CHARTS],
    stickMode: DEFAULT_STICK_MODE,
  };
}

/**
 * Bumped whenever a field changes meaning rather than merely appearing.
 *
 * **v1 → v2 in wave 60 (#254), and it is the header's own rule and not a
 * convenience.** `telemetry` used to mean «the curtain and the ground line» and
 * now means «the ribbon and the ground line»: the curtain came out from under it
 * into a switch of its own. A v1 document saying `telemetry: true` would be
 * honoured as an opinion about a layer that no longer exists in that shape, and
 * it would also pin `colorBy: 'time'` — the default this wave moved for a
 * measured reason — on every reader who never chose it.
 */
const STORAGE_KEY = 'aerset.replay.view.v2';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : fallback;
}

function flag(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback;
}

/**
 * A stored document, checked field by field against what exists TODAY.
 *
 * Exported because its test is what pins the promise above: a document from an
 * older screen must come back as the current default and never as a half-built
 * view. It takes the parsed value rather than the string so the test does not
 * have to go through storage to say what it means.
 */
export function readView(stored: unknown): ReplayView {
  const base = defaultView();
  if (!isRecord(stored)) return base;

  const layers = isRecord(stored.layers) ? stored.layers : {};
  for (const id of LAYER_IDS) base.layers[id] = flag(layers[id], base.layers[id]);
  base.orthophoto = flag(stored.orthophoto, base.orthophoto);
  base.relief = flag(stored.relief, base.relief);
  base.colorBy = oneOf(stored.colorBy, TRACK_COLOR_BY, base.colorBy);
  base.lineWidth = oneOf(stored.lineWidth, LINE_WIDTHS, base.lineWidth);
  // Through its own reader rather than `oneOf`: the vocabulary of the three
  // modes belongs to `sticks.ts`, and a second copy of it here is one refactor
  // away from disagreeing with the layout table it names.
  base.stickMode = readStickMode(stored.stickMode, base.stickMode);

  if (Array.isArray(stored.charts)) {
    const wanted = new Set(stored.charts.filter((id): id is string => typeof id === 'string'));
    // Filtered THROUGH `CHART_IDS` and not sorted afterwards: that drops the
    // panel somebody's browser remembers from a version that had it, keeps the
    // order the screen was designed in, and cannot admit a duplicate. An empty
    // result is left empty — a reader who closed every chart meant it, and the
    // picker says so in words rather than quietly reopening five.
    base.charts = CHART_IDS.filter((id) => wanted.has(id));
  }
  return base;
}

/** What is remembered, or the default when nothing is or nothing can be. */
export function loadView(): ReplayView {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return readView(raw === null ? null : JSON.parse(raw));
  } catch {
    // A browser that will not remember is not a broken screen. See the header.
    return defaultView();
  }
}

/** Remember it, or do not. Never throws. */
export function saveView(view: ReplayView): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(view));
  } catch {
    /* see the header: storage can be absent, full or forbidden */
  }
}
