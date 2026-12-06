// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the decisions the four voice components take, pure, so
 * `node --test` pins them without a DOM (`voice-ui.test.ts`).
 *
 * - **How «Preguntar» listens** (`askMode`), the coordinator's rule: it works on
 *   EVERY plan and is limited by the ASSISTANT's quota, never by the premium voice.
 *   Premium minutes → the device records and the API transcribes (`scribe_v2`);
 *   none → the browser's own recogniser and the system voice; no recogniser either
 *   → a text field; the assistant's quota at 0 → the button explains and links to
 *   the plans. It is never hidden.
 * - **What the voice indicator says** (`indicatorState`): the voice speaks ONLY IN
 *   FLIGHT (`live-speech.ts::voiceState`), so «en espera» comes before anything else;
 *   muted wins over everything because it is the pilot's own choice.
 * - **WHO speaks, always** (`voiceSource`), the coordinator's rule with the voice
 *   intents: the indicator names the premium voice or the system one at every
 *   moment, and when it is the system one it says WHY — no minutes, no connection,
 *   an error of the premium voice, a plan without it, or the pilot's own choice. A
 *   voice that changes under the pilot without a word reads as a fault.
 * - **The three rows of the parte card** (`briefRows`), from the SAME facts the voice
 *   says (`live-announcer.ts::reportFacts`), so the card and the voice cannot drift.
 */

import type { VoiceState } from './speech.ts';

/**
 * What these decisions read of `GET /v1/live/voice` (`VoiceStatusOut`). Each client
 * keeps its own full wire type — the web's `voice-premium.ts::VoiceStatus`, the
 * phone's generated one — and this is the structural floor both satisfy.
 */
export interface VoiceStatus {
  premium: boolean;
  /** `not_configured` | `not_in_plan` | `quota_exhausted` | `declined` | null. */
  reason: string | null;
  minutes_limit: number;
  minutes_used: number;
  seconds_remaining: number;
  /** «Preguntar» spends the ASSISTANT's quota: questions left (`null` = no ceiling). */
  assistant_left: number | null;
}

/**
 * The sample of «Probar la voz» (web and app): a light aircraft 3 km north, 1,500 ft,
 * closing — a CRITICAL intent, so the test rings the earcon a pilot most needs to
 * know. Composed by the announcer like any alert; repeated, the premium voice serves
 * it from the phrase cache and it costs nothing.
 */
export const SAMPLE_REASON = 'live.traffic.approaching';
export const SAMPLE_FACTS = {
  distance_km: 3,
  sector: 'n',
  altitude_ft: 1500,
  altitude_kind: 'pressure',
  closing: true,
  category: 'A1',
  count: 1,
};

export type AskMode = 'premium' | 'browser' | 'text' | 'no_quota';

export interface AskAbilities {
  /** `MediaRecorder` + `getUserMedia` exist. */
  record: boolean;
  /** `SpeechRecognition` / `webkitSpeechRecognition` exists. */
  recognise: boolean;
  /** The microphone was refused once this session: ask by text from then on. */
  micRefused: boolean;
}

export function askMode(status: VoiceStatus | null, can: AskAbilities): AskMode {
  if (status && status.assistant_left === 0) return 'no_quota';
  if (can.micRefused) return 'text';
  if (status?.premium && status.seconds_remaining > 0 && can.record) return 'premium';
  if (can.recognise) return 'browser';
  return 'text';
}

export type IndicatorState = 'active' | 'briefing' | 'waiting' | 'landed' | 'muted';

export function indicatorState(i: {
  voice: VoiceState;
  muted: boolean;
  briefing: boolean;
}): IndicatorState {
  if (i.muted) return 'muted';
  if (i.voice === 'landed') return 'landed';
  if (i.voice !== 'flying') return 'waiting';
  if (i.briefing) return 'briefing';
  return 'active';
}

/** Why the SYSTEM voice speaks instead of the premium one; `null` = it is premium. */
export type SystemWhy =
  | 'no_minutes'
  | 'offline'
  | 'error'
  | 'not_in_plan'
  | 'declined'
  | 'loading';

export interface VoiceSource {
  source: 'premium' | 'system';
  why: SystemWhy | null;
}

/**
 * Who speaks now, and why the system voice when it is the system voice. In order:
 * no connection (nothing premium can arrive), what the server says (`reason`: a plan
 * without minutes, the month's minutes spent, the service not configured, the pilot
 * declined), and the last premium phrase that FAILED (`premiumFailed`, cleared by
 * the next one that plays). `status === null` before the first answer is
 * `loading`; after a failed read it is an `error`.
 */
export function voiceSource(i: {
  status: VoiceStatus | null;
  online: boolean;
  premiumFailed: boolean;
  statusFailed?: boolean;
}): VoiceSource {
  const system = (why: SystemWhy): VoiceSource => ({ source: 'system', why });
  if (!i.online) return system('offline');
  if (i.status === null) return system(i.statusFailed ? 'error' : 'loading');
  switch (i.status.reason) {
    case 'not_in_plan':
      return system('not_in_plan');
    case 'quota_exhausted':
      return system('no_minutes');
    case 'declined':
      return system('declined');
    case 'not_configured':
      return system('error');
    default:
      break;
  }
  if (!i.status.premium || i.status.seconds_remaining <= 0) return system('no_minutes');
  if (i.premiumFailed) return system('error');
  return { source: 'premium', why: null };
}

export type Sector = 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw';
const SECTORS: Sector[] = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'];

/** The eight winds of a bearing, as the announcer says them. */
export function sectorOf(bearingDeg: number): Sector {
  const i = Math.round((((bearingDeg % 360) + 360) % 360) / 45) % 8;
  return SECTORS[i] as Sector;
}

export interface BriefCardWords {
  hours: string;
  minutes: string;
  untilSunset: string;
  untilDusk: string;
  dark: string;
  /** `{gusts}` `{limit}` `{unit}`. */
  gustsLimit: string;
  /** `{gusts}` `{unit}`. */
  gustsOnly: string;
  /** `{wind}` `{unit}`. */
  meanOnly: string;
  unit: string;
  noWind: string;
  noLight: string;
  trafficUnknown: string;
  trafficNoneSeen: string;
  /** `{n}`: one and many. */
  trafficOne: string;
  trafficMany: string;
  /** `{km}` `{dir}`, and `{ft}` when the altitude is known. */
  nearest: string;
  nearestAlt: string;
  feet: string;
  sectors: Record<Sector, string>;
}

function num(value: number, locale: string, digits = 1): string {
  return new Intl.NumberFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
    maximumFractionDigits: digits,
    // «2.800 pies»: es-ES leaves four digits ungrouped by default.
    useGrouping: 'always',
  }).format(value);
}

function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (_, k: string) => values[k] ?? '');
}

/** «1 h 49 min», «12 min», «2 h». */
export function shortDuration(
  totalMinutes: number,
  w: Pick<BriefCardWords, 'hours' | 'minutes'>,
): string {
  const m = Math.max(0, Math.round(totalMinutes));
  const h = Math.floor(m / 60);
  const rest = m % 60;
  if (h === 0) return `${rest} ${w.minutes}`;
  return rest === 0 ? `${h} ${w.hours}` : `${h} ${w.hours} ${rest} ${w.minutes}`;
}

export interface BriefRows {
  light: string;
  wind: string;
  traffic: string;
}

/** The card's rows from the report's facts (`reportFacts`), in the screen's units. */
export function briefRows(
  facts: Record<string, unknown>,
  w: BriefCardWords,
  locale: string,
): BriefRows {
  const n = (k: string) => (typeof facts[k] === 'number' ? (facts[k] as number) : null);
  const event = facts.light_event;
  const left = n('light_minutes');
  const light =
    event === 'sunset' && left !== null
      ? fill(w.untilSunset, { duration: shortDuration(left, w) })
      : event === 'civil_dusk' && left !== null
        ? fill(w.untilDusk, { duration: shortDuration(left, w) })
        : event === 'dark'
          ? w.dark
          : w.noLight;
  const gusts = n('gusts_ms');
  const mean = n('wind_ms');
  const limit = n('limit_ms');
  const wind =
    gusts !== null && limit !== null
      ? fill(w.gustsLimit, { gusts: num(gusts, locale), limit: num(limit, locale), unit: w.unit })
      : gusts !== null
        ? fill(w.gustsOnly, { gusts: num(gusts, locale), unit: w.unit })
        : mean !== null
          ? fill(w.meanOnly, { wind: num(mean, locale), unit: w.unit })
          : w.noWind;
  const count = facts.traffic_count;
  let traffic: string;
  if (typeof count !== 'number') traffic = w.trafficUnknown;
  else if (count === 0) traffic = w.trafficNoneSeen;
  else {
    traffic = fill(count === 1 ? w.trafficOne : w.trafficMany, { n: String(count) });
    const km = n('nearest_km');
    const bearing = n('bearing_deg');
    if (km !== null && bearing !== null) {
      const ft = n('altitude_ft');
      traffic += fill(ft !== null ? w.nearestAlt : w.nearest, {
        km: num(km, locale),
        dir: w.sectors[sectorOf(bearing)],
        ft: ft !== null ? num(Math.round(ft / 100) * 100, locale, 0) : '',
      });
    }
  }
  return { light, wind, traffic };
}

/** «1 de octubre» / «1 October», from `renews_on`. */
export function renewsLabel(isoDate: string, locale: string): string {
  const [y, m, d] = isoDate.split('-').map(Number);
  if (!y || !m || !d) return isoDate;
  return new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
    day: 'numeric',
    month: 'long',
    timeZone: 'UTC',
  }).format(Date.UTC(y, m - 1, d));
}

/** Minutes used of the plan's premium minutes, as the quota bar fills (0–1). */
export function quotaShare(status: VoiceStatus | null): number {
  if (!status || status.minutes_limit <= 0) return 0;
  return Math.min(1, Math.max(0, status.minutes_used / status.minutes_limit));
}

/** A clock «HH:MM» in the shoot's zone (Madrid), for «Próximo parte a las 18:15». */
export function clockOf(at: number, locale: string): string {
  return new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Europe/Madrid',
  }).format(at);
}
