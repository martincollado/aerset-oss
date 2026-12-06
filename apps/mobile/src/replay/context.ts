// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';

/**
 * WHAT THE PLATFORM KNOWS ABOUT THAT DAY — two sections of it, on a phone.
 *
 * `GET /v1/flights/{id}/context` answers the document migration 0107 describes:
 * nine sections, each with its own envelope, read in the browser by
 * `apps/web/src/lib/replay/context.ts` — a 999-line normaliser that trusts
 * nothing. **This is not a port of it.** The phone's summary prints two of the
 * nine — the weather of the hour and whether the track crossed a published zone
 * — so this reads two, in the same shape and with the same rules, and the other
 * seven stay where the screen that shows them is.
 *
 * ## The three states, and they are not two
 *
 * The distinction is the whole reason 0107 has an envelope, and it is repeated
 * here rather than flattened:
 *
 * 1. **`ready`** — it was consulted. An empty list inside a ready section says
 *    «no consta ninguna» and never «no hay ninguna»: our sources are not the
 *    world.
 * 2. **`unavailable`** — it could NOT be consulted, and `reason` says why. This
 *    is the state the design exists for: answering «no zones» because a query
 *    broke is the one thing this block must never do.
 * 3. **`pending`** — nobody has computed it yet. The API answers **404** for the
 *    whole document, which arrives here as `null`, and the summary simply does
 *    not draw the block. The phone does NOT offer to compute it: `POST
 *    …/context/recompute` is a write against third-party services, and it lives
 *    on the screen that can show all nine answers.
 *
 * `available` alone cannot carry three states, which is why a section with no
 * envelope at all is `pending` and not `unavailable`.
 *
 * ## `reason` is printed on a READY section too, and that is the contract
 *
 * 0107 makes it a numbered point: `zones` always carries one, because ENAIRE
 * publishes no per-zone temporal validity — so what can be answered is «the zones
 * published today» and not «the ones in force at the hour of the flight», and a
 * section that did not say which of the two it is would be answering a different
 * question. The API composes the sentence in the reader's language; ours is never
 * a paraphrase of it.
 */

export type SectionState = 'ready' | 'unavailable' | 'pending';

export type SectionEnvelope = {
  state: SectionState;
  /** The API's own sentence about this block, already in the reader's language. */
  reason: string | null;
};

/** The hour's weather at the take-off point. Metres per second, as served. */
export type ContextWeather = {
  windMs: number | null;
  gustsMs: number | null;
  temperatureC: number | null;
};

/**
 * One published zone the track crossed.
 *
 * `kind` is a word out of ENAIRE's catalogue (`REQ_AUTHORIZATION`, `PROHIBITED`,
 * `REQ_NOTIFICATION`, `INFORMATION`…) and it decides **no colour**, which is the
 * decision `ContextPanel` already took on the web: a crossing is a measurement
 * and not a verdict about the flight (#223), and painting a zone red would be the
 * phone deciding somebody did something wrong.
 */
export type ContextZone = { name: string | null; identifier: string | null; kind: string | null };

export type FlightContext = {
  weather: SectionEnvelope & { data: ContextWeather };
  zones: SectionEnvelope & { data: ContextZone[] };
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null;
}

/**
 * The wire writes `snake_case` and 0107's own examples show `camelCase` in
 * places, so both are read — the same `either` the browser's normaliser applies
 * to every field of all nine sections.
 */
function either(raw: Record<string, unknown>, snake: string, camel: string): unknown {
  return raw[snake] !== undefined ? raw[snake] : raw[camel];
}

function envelope(raw: unknown): SectionEnvelope {
  if (!isRecord(raw)) return { state: 'pending', reason: null };
  return { state: raw.available === true ? 'ready' : 'unavailable', reason: text(raw.reason) };
}

function zoneOf(raw: unknown): ContextZone | null {
  if (!isRecord(raw)) return null;
  return { name: text(raw.name), identifier: text(raw.identifier), kind: text(raw.kind) };
}

/** The two sections, normalised, or `null` when there is no document at all. */
export function readContext(raw: unknown): FlightContext | null {
  if (!isRecord(raw)) return null;
  const sections = isRecord(raw.sections) ? raw.sections : {};
  const weatherRaw = isRecord(sections.weather) ? sections.weather : null;
  const zonesRaw = isRecord(sections.zones) ? sections.zones : null;
  const listed = zonesRaw && Array.isArray(zonesRaw.zones) ? zonesRaw.zones : [];

  return {
    weather: {
      ...envelope(sections.weather),
      data: {
        windMs: weatherRaw ? figure(either(weatherRaw, 'wind_ms', 'windMs')) : null,
        gustsMs: weatherRaw ? figure(either(weatherRaw, 'gusts_ms', 'gustsMs')) : null,
        temperatureC: weatherRaw
          ? figure(either(weatherRaw, 'temperature_c', 'temperatureC'))
          : null,
      },
    },
    zones: {
      ...envelope(sections.zones),
      data: listed.map(zoneOf).filter((zone): zone is ContextZone => zone !== null),
    },
  };
}

/**
 * The context of one flight, or `null` when there is none to read.
 *
 * **A failure here is `null` and never an error the reader is shown.** The
 * summary's spine is the black box; the context is what the platform can add to
 * it, and a weather service that did not answer must not turn a flight's figures
 * into an error screen. The same call from another lane's screen may well want to
 * say more — this one does not.
 */
export async function loadContext(
  client: AersetClient,
  flightId: string,
): Promise<FlightContext | null> {
  try {
    const answer = await client.GET('/v1/flights/{flight_id}/context', {
      params: { path: { flight_id: flightId } },
    });
    if (answer.error) return null;
    return readContext(answer.data);
  } catch {
    return null;
  }
}
