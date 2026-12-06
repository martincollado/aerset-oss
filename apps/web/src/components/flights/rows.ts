// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Flight, flightLabel, hasTelemetry } from '@/lib/api';

/**
 * A row of the logbook as the import screen paints it.
 *
 * It is composed on the SERVER — by the page for the first paint and by
 * `pages/studio/vuelos/importar/vuelos.ts` for every re-read — so that whether
 * the API already publishes `has_telemetry` (issue #243) and whether it publishes
 * a flight NAME (wave 56) are answered in exactly one place, `lib/api.ts`, and
 * the island never has to guess.
 *
 * The island imports the TYPE from here and nothing else: this module reads
 * `lib/api`, which reads `astro:env/server`, so a value import would drag the
 * server client into the browser bundle.
 */
export interface FlightRow {
  id: string;
  flown_on: string;
  place: string | null;
  duration_min: number;
  hasTelemetry: boolean;
  /**
   * The name the black box gave this flight (`display_name`, wave 56) and the
   * colour that goes with it. **`null` is the normal state** while 56a's half is
   * not deployed, and it is also the normal state for a row somebody typed: a
   * hand-written flight has no name, and labelling the ordinary is noise on every
   * row. Whoever paints these two paints nothing when they are `null` — never a
   * placeholder, never an empty swatch.
   */
  displayName: string | null;
  color: string | null;
}

export function toRow(flight: Flight): FlightRow {
  const label = flightLabel(flight);
  return {
    id: flight.id,
    flown_on: flight.flown_on,
    place: flight.place,
    duration_min: flight.duration_min,
    hasTelemetry: hasTelemetry(flight),
    displayName: label.name,
    color: label.color,
  };
}
