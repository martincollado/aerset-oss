// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE TEN PANELS, declared once as data.
 *
 * open-dronelog draws six charts and they are the six it decided; the contract
 * `replay.v1` carries thirty-one columns, and this screen lets the reader pick
 * which of ten panels to have on screen (issue #243's checklist, «nosotros
 * elegimos»). That choice only stays cheap if the panels are DATA: a list a
 * picker can walk, a preference can name and a screen can filter, instead of ten
 * blocks of JSX somebody has to keep in step with a menu.
 *
 * ## Why a function of `copy` and not a constant
 *
 * The titles and the series labels are copy, and copy arrives at an island as a
 * PROPERTY — an island that imports the catalogue drags both languages of every
 * page into the browser bundle, which is measured and written down in
 * `messages.ts`. So the shape is a function: the ids, the columns, the colour
 * tokens, the scales and the decimals are facts and live here; the words come in
 * as an argument.
 *
 * ## Two panels that are worth reading twice
 *
 * - **`cells`** draws the two cell voltages and their SPREAD, and the spread is
 *   the only series on this screen the log does not carry (`derive` in
 *   `model.ts`). It is here because it is the figure that finds a failing pack:
 *   two cells at 3,80 V and one at 3,95 against 3,65 both average 3,8, and only
 *   the second is a battery to stop flying with.
 * - **`satellites`** is satellites and nothing else, and the checklist asks for
 *   «satélites y nivel GPS». The contract has no GPS level column — there is no
 *   `gpsLevel` in `replay.v1` — so drawing one would mean inventing it. The panel
 *   draws what exists and the absence is written here rather than papered over.
 */

import type { ReplayMessages } from '@/lib/i18n/messages';
import type { ChartSeriesName } from '@/lib/replay/types';
import { CHART_IDS, type ChartId } from '@/lib/replay/view';

/** One line inside a panel. */
export interface SeriesDef {
  key: ChartSeriesName;
  label: string;
  /** A `global.css` token NAME. Read through `token()` so a token that stopped
   *  existing is loud instead of painting the previous grey — see #127. */
  color: string;
  /** Series sharing a scale share an axis. Two units in one chart (percent and
   *  volts) need two, and then the right-hand one is drawn on the right. */
  scale?: 'y' | 'y2';
  /** How many decimals the readout prints. */
  decimals?: number;
  unit?: string;
  /** Display factor applied to the record's value (3.6 turns m/s into km/h). The
   *  data itself is never rewritten: the CSV of a range keeps the record's unit.
   *  (`scale` above is the AXIS, uPlot's word; this is arithmetic.) */
  factor?: number;
}

export interface ChartPanel {
  id: ChartId;
  title: string;
  series: SeriesDef[];
}

/** Degrees. A symbol and not copy: it is the same in every language. */
const DEG = '°';

/**
 * The ten panels, in the order the picker and the column show them.
 *
 * The order is not arbitrary and it is not the checklist's either: it goes from
 * what every flight has and everybody reads (height, speed, battery) to what
 * only somebody looking for something reads (attitude, gimbal, satellites). A
 * reader who turns on two extra panels gets them below the ones they already
 * had, not shuffled into the middle.
 */
export function chartPanels(copy: ReplayMessages): ChartPanel[] {
  const panels: Record<ChartId, ChartPanel> = {
    height: {
      id: 'height',
      title: copy.chartHeight,
      series: [
        { key: 'height', label: copy.seriesHeight, color: '--foreground', unit: ' m' },
        { key: 'vpsHeight', label: copy.seriesVps, color: '--info', decimals: 1, unit: ' m' },
      ],
    },
    speed: {
      id: 'speed',
      title: copy.chartSpeed,
      series: [
        // km/h, because that is what the header, the logbook and the map's legend
        // print for the horizontal speed (wave 60: one unit on one screen). The
        // vertical speed stays in m/s, which is how a pilot reads a climb.
        {
          key: 'speed',
          label: copy.seriesSpeed,
          color: '--foreground',
          decimals: 1,
          unit: ' km/h',
          factor: 3.6,
        },
        // `velocityZ` and not a sign flip of it: the log's own convention is what
        // the aircraft published, and rewriting it here would put this screen and
        // the CSV export at odds over which way is up.
        {
          key: 'velocityZ',
          label: copy.seriesVerticalSpeed,
          color: '--info',
          decimals: 1,
          unit: ' m/s',
        },
      ],
    },
    battery: {
      id: 'battery',
      title: copy.chartBattery,
      series: [
        { key: 'battery', label: copy.seriesBattery, color: '--foreground', unit: ' %' },
        {
          key: 'batteryTemp',
          label: copy.seriesTemperature,
          color: '--warn',
          scale: 'y2',
          decimals: 1,
          unit: ' °C',
        },
      ],
    },
    cells: {
      id: 'cells',
      title: copy.chartCells,
      series: [
        { key: 'cellVoltage1', label: copy.seriesCell1, color: '--info', decimals: 2, unit: ' V' },
        { key: 'cellVoltage2', label: copy.seriesCell2, color: '--warn', decimals: 2, unit: ' V' },
        {
          key: 'cellSpread',
          label: copy.seriesCellSpread,
          color: '--foreground',
          scale: 'y2',
          decimals: 2,
          unit: ' V',
        },
      ],
    },
    capacity: {
      id: 'capacity',
      title: copy.chartCapacity,
      series: [
        {
          key: 'batteryRemainedCapacity',
          label: copy.seriesCapacityLeft,
          color: '--foreground',
          unit: ' mAh',
        },
        {
          key: 'batteryFullCapacity',
          label: copy.seriesCapacityFull,
          color: '--muted-foreground',
          unit: ' mAh',
        },
      ],
    },
    attitude: {
      id: 'attitude',
      title: copy.chartAttitude,
      series: [
        { key: 'pitch', label: copy.seriesPitch, color: '--info', unit: DEG },
        { key: 'roll', label: copy.seriesRoll, color: '--warn', unit: DEG },
        { key: 'yaw', label: copy.seriesYaw, color: '--foreground', unit: DEG },
      ],
    },
    gimbal: {
      id: 'gimbal',
      title: copy.chartGimbal,
      series: [
        { key: 'gimbalPitch', label: copy.seriesPitch, color: '--info', unit: DEG },
        { key: 'gimbalRoll', label: copy.seriesRoll, color: '--warn', unit: DEG },
        { key: 'gimbalYaw', label: copy.seriesYaw, color: '--foreground', unit: DEG },
      ],
    },
    link: {
      id: 'link',
      title: copy.chartLink,
      series: [
        { key: 'rcUplink', label: copy.seriesUplink, color: '--info', unit: ' %' },
        { key: 'rcDownlink', label: copy.seriesDownlink, color: '--warn', unit: ' %' },
        { key: 'rcSignal', label: copy.seriesRcSignal, color: '--foreground', unit: ' %' },
      ],
    },
    sticks: {
      id: 'sticks',
      title: copy.chartSticks,
      series: [
        { key: 'rcAileron', label: copy.seriesAileron, color: '--info' },
        { key: 'rcElevator', label: copy.seriesElevator, color: '--warn' },
        { key: 'rcThrottle', label: copy.seriesThrottle, color: '--ok' },
        { key: 'rcRudder', label: copy.seriesRudder, color: '--muted-foreground' },
      ],
    },
    satellites: {
      id: 'satellites',
      title: copy.chartSatellites,
      series: [{ key: 'satellites', label: copy.seriesSatellites, color: '--foreground' }],
    },
  };
  // Walked through `CHART_IDS` rather than through the object's own keys: the
  // order of a preference and the order of a picker have to be the same list, and
  // `Object.values` is insertion order, which is one refactor away from changing.
  return CHART_IDS.map((id) => panels[id]);
}
