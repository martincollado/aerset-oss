// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the ANNOUNCER — an alert's `reason` + `facts` said as
 * one phrase, in a NATURAL style (the default) or with AERONAUTICAL phraseology
 * (digits one by one, «decimal», «uno mil quinientos», the ICAO alphabet).
 *
 * It is the TWIN of `packages/shared-domain/src/aerset_domain/live_announcer.py`,
 * and the two are held equal by a golden file: pytest writes
 * `packages/shared-domain/tests/fixtures/live_announcer_golden.json` from the Python
 * module and `live-announcer.test.ts` reads it here. The WORDS are not written twice
 * — they are generated from Python into `live-announcer.words.generated.ts` — only
 * the logic is. Why two copies at all: the browser composes the phrase for the SYSTEM
 * voice with no network (a valley is where an alert matters most), and the server
 * composes it again for the PREMIUM voice, because `/v1/live/voice/speak` speaks
 * nothing it did not compose itself.
 *
 * Numbers are formatted by hand, rounding half UP like `Math.round` — the Python
 * side does the same on purpose (its `round()` is half-to-even). It ADVISES and never
 * grants (#223): the one sentence about an absence carries its other half.
 *
 * Plugs into `live-voice.ts` as an `Announcer` (`announcerFor(style)`). Imports only
 * its generated words and types, so `node --test` runs it.
 */

import {
  COMPOSABLE,
  CREW_CUSTOM_REASON,
  CREW_REASONS,
  CREW_ROLES,
  INTENT_SOUNDS,
  INTENTS,
  REASONS,
  REPORT_REASON,
  WORDS,
} from './announcer.words.generated.ts';

export {
  COMPOSABLE,
  CREW_CUSTOM_REASON,
  CREW_REASONS,
  CREW_ROLES,
  INTENT_SOUNDS,
  INTENTS,
  REASONS,
  REPORT_REASON,
};

/** How a message SOUNDS (`aerset_domain/voice_intents.py`): its earcon and its opening. */
export type VoiceIntent = (typeof INTENTS)[number];

export type AnnouncerStyle = 'natural' | 'aeronautical';
export type AnnouncerLocale = 'es' | 'en';
export const STYLES: readonly AnnouncerStyle[] = ['natural', 'aeronautical'];
export const DEFAULT_STYLE: AnnouncerStyle = 'natural';

type Words = (typeof WORDS)['es'];
type Facts = Readonly<Record<string, unknown>>;

const SECTORS = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'] as const;
type Sector = (typeof SECTORS)[number];

function fmt(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{([a-z_]+)\}/g, (whole, name: string) =>
    name in values ? String(values[name]) : whole,
  );
}

// --- numbers, by hand: every byte equal to the Python side ---------------------------

function roundHalfUp(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.floor(value * factor + 0.5) / factor;
}

function group(digits: string, mark: string): string {
  let out = '';
  const reversed = [...digits].reverse();
  reversed.forEach((ch, i) => {
    if (i && i % 3 === 0) out = mark + out;
    out = ch + out;
  });
  return out;
}

function wholeAndFraction(value: number, decimals: number): [number, number] {
  const rounded = roundHalfUp(Math.abs(value), decimals);
  const whole = Math.trunc(rounded);
  const frac = decimals ? Math.round((rounded - whole) * 10 ** decimals) : 0;
  return [whole, frac];
}

export function number(value: number, w: Words, decimals = 1): string {
  const [whole, frac] = wholeAndFraction(value, decimals);
  const sign = value < 0 && (whole || frac) ? '-' : '';
  let text = group(String(whole), w.thousands_mark);
  if (frac) text += w.decimal_mark + String(frac).padStart(decimals, '0').replace(/0+$/, '');
  return sign + text;
}

export function spellDigits(text: string, w: Words): string {
  const words: string[] = [];
  for (const ch of text) {
    if (ch >= '0' && ch <= '9') words.push(w.digits[Number(ch)] ?? '');
    else if (ch === '.' || ch === ',') words.push(w.point);
  }
  return words.join(' ');
}

export function spellNumber(value: number, w: Words, decimals = 1): string {
  const [whole, frac] = wholeAndFraction(value, decimals);
  let text = String(whole);
  if (frac) text += `.${String(frac).padStart(decimals, '0').replace(/0+$/, '')}`;
  return spellDigits(text, w);
}

export function spellFeet(feet: number, w: Words): string {
  const hundredsTotal = Math.floor(Math.abs(feet) / 100 + 0.5);
  const thousands = Math.floor(hundredsTotal / 10);
  const hundreds = hundredsTotal % 10;
  const parts: string[] = [];
  if (thousands) parts.push(`${spellDigits(String(thousands), w)} ${w.thousand}`);
  if (hundreds) parts.push(w.hundreds[hundreds] ?? '');
  return parts.length ? parts.join(' ') : w.digits[0];
}

export function spellCode(code: string, w: Words): string {
  const alphabet = w.alphabet as Readonly<Record<string, string>>;
  const words: string[] = [];
  for (const ch of code.toUpperCase()) {
    if (ch >= '0' && ch <= '9') words.push(w.digits[Number(ch)] ?? '');
    else if (ch in alphabet) words.push(alphabet[ch] ?? '');
    else if (ch === '/') words.push(w.slash);
  }
  return words.join(' ');
}

/** An identifier said naturally: letters as they are, digits one by one, «barra». */
export function spellId(code: string, w: Words): string {
  const words: string[] = [];
  for (const ch of code.toUpperCase()) {
    if (ch >= '0' && ch <= '9') words.push(w.digits[Number(ch)] ?? '');
    else if (ch >= 'A' && ch <= 'Z') words.push(ch);
    else if (ch === '/') words.push(w.slash);
  }
  return words.join(' ');
}

export function spellClock(clock: string, w: Words): string {
  return spellDigits(clock.replace(':', ''), w);
}

function sectorOf(f: Facts): Sector {
  const sector = f.sector;
  if (typeof sector === 'string' && (SECTORS as readonly string[]).includes(sector)) {
    return sector as Sector;
  }
  const bearing = f.bearing_deg;
  if (typeof bearing === 'number') {
    return SECTORS[Math.floor((((bearing % 360) + 360) % 360) / 45 + 0.5) % 8] ?? 'n';
  }
  return 'n';
}

function num(f: Facts, key: string): number | null {
  const value = f[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function int(f: Facts, key: string): number | null {
  const value = num(f, key);
  return value === null ? null : Math.floor(value + 0.5);
}

function str(f: Facts, key: string): string | null {
  const value = f[key];
  return typeof value === 'string' ? value : null;
}

function craft(f: Facts, w: Words): string {
  const category = str(f, 'category');
  const crafts = w.craft as Readonly<Record<string, string>>;
  return (category !== null ? crafts[category] : undefined) ?? w.craft_other;
}

function age(seconds: number | null, w: Words, aero: boolean): string {
  if (seconds === null) return '—';
  let n: number;
  let template: string;
  if (seconds < 120) [n, template] = [seconds, w.age_seconds];
  else if (seconds < 2 * 3600) [n, template] = [Math.floor(seconds / 60 + 0.5), w.age_minutes];
  else [n, template] = [Math.floor(seconds / 3600 + 0.5), w.age_hours];
  return fmt(template, { n: aero ? spellDigits(String(n), w) : String(n) });
}

// --- pronunciation: the same sounds for every voice ----------------------------------

/** ENAIRE's item F said aloud, token by token: `120M AGL` → «120 metros AGL». */
export function speakFloor(floor: string, w: Words, aero: boolean): string {
  const out: string[] = [];
  for (const token of floor.split(/\s+/).filter(Boolean)) {
    const metres = /^([0-9]+)M$/.exec(token);
    const feet = /^([0-9]+)FT$/.exec(token);
    const level = /^FL([0-9]+)$/.exec(token);
    if (metres) {
      const n = metres[1] ?? '';
      out.push(`${aero ? spellDigits(n, w) : number(Number(n), w, 0)} ${w.metres}`);
    } else if (feet) {
      const n = feet[1] ?? '';
      out.push(`${aero ? spellDigits(n, w) : number(Number(n), w, 0)} ${w.feet}`);
    } else if (level) {
      out.push(`${w.flight_level} ${spellDigits(level[1] ?? '', w)}`);
    } else {
      out.push(token);
    }
  }
  return out.join(' ');
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** Every WHOLE-WORD occurrence of `token` — the Python side's `_replace_token`. */
function replaceToken(text: string, token: string, said: string): string {
  const pattern = new RegExp(`(^|[^A-Za-z0-9])${escapeRegExp(token)}(?![A-Za-z0-9])`, 'g');
  return text.replace(pattern, (_whole, before: string) => before + said);
}

/** The pronunciation pass: each acronym of the lexicon as it is SAID, for every voice. */
export function normalise(text: string, locale: AnnouncerLocale | string, style = DEFAULT_STYLE) {
  const w: Words = (locale === 'en' ? WORDS.en : WORDS.es) as Words;
  return normaliseWith(text, w, style === 'aeronautical');
}

function normaliseWith(text: string, w: Words, aero: boolean): string {
  let out = text;
  for (const [token, natural, aeronautical] of w.lexicon as readonly (readonly string[])[]) {
    out = replaceToken(out, token ?? '', (aero ? aeronautical : natural) ?? '');
  }
  return out;
}

function firstUpper(text: string): string {
  return text.slice(0, 1).toUpperCase() + text.slice(1);
}

// --- the phrases ---------------------------------------------------------------------

function traffic(reason: string, f: Facts, w: Words, aero: boolean): string {
  const distance = num(f, 'distance_km') || 0;
  const sector = sectorOf(f);
  const feet = num(f, 'altitude_ft');
  const count = int(f, 'count') || 1;
  const unknownTrack = reason === 'live.traffic.track_unknown' || f.closing == null;
  if (aero) {
    let text = fmt(w.a_traffic, {
      sector: firstUpper(w.sector[sector]),
      distance: spellNumber(distance, w),
    });
    text += feet !== null ? `, ${spellFeet(feet, w)} ${w.feet}` : w.a_altitude_unknown;
    text += unknownTrack ? w.a_track_unknown : w.a_closing;
    if (count > 1) text += fmt(w.a_contacts, { count: spellDigits(String(count), w) });
    return text;
  }
  let text = fmt(w.traffic_there_is, { craft: craft(f, w) });
  text += fmt(w.traffic_at, {
    distance: number(distance, w),
    km: w.km,
    sector: w.to_sector[sector],
  });
  if (feet !== null) {
    const rounded = Math.floor(feet / 100 + 0.5) * 100;
    text += fmt(w.traffic_altitude, { feet: number(rounded, w, 0) });
  } else {
    text += w.traffic_altitude_unknown;
  }
  text += unknownTrack ? w.traffic_track_unknown : w.traffic_closing;
  if (count > 1) text += fmt(w.traffic_total, { count });
  return text;
}

function wind(reason: string, f: Facts, w: Words, aero: boolean): string {
  const raw = str(f, 'factor');
  const factor = raw === 'WIND' || raw === 'GUSTS' || raw === 'WIND_ALOFT' ? raw : 'WIND';
  const measured = num(f, 'measured_ms') || 0;
  const limit = num(f, 'limit_ms');
  const hour = str(f, 'hour');
  const own = Boolean(f.own_limit);
  const nextHour = reason === 'live.wind.next_hour' && Boolean(hour);
  if (aero) {
    let text = fmt(nextHour ? w.a_wind_at : w.a_wind, {
      hour: hour ? spellClock(hour, w) : '',
      factor: w.a_factor[factor],
      measured: spellNumber(measured, w),
    });
    text +=
      limit !== null
        ? fmt(own ? w.a_limit_own : w.a_limit_generic, { limit: spellNumber(limit, w) })
        : '.';
    return text;
  }
  const lead = nextHour ? fmt(w.wind_forecast_at, { hour: hour ?? '' }) : w.wind_forecast_now;
  const subject = fmt(
    { WIND: w.factor_wind, GUSTS: w.factor_gusts, WIND_ALOFT: w.factor_aloft }[factor],
    { measured: number(measured, w), ms: w.ms, height: number(num(f, 'height_m') || 0, w, 0) },
  );
  let text = lead + subject;
  text +=
    limit !== null
      ? fmt(own ? w.over_limit_own : w.over_limit_generic, { limit: number(limit, w) })
      : '.';
  return text;
}

function notam(reason: string, f: Facts, w: Words, aero: boolean, spoken = true): string {
  const id = str(f, 'notam_id');
  const rawFloor = str(f, 'floor_text');
  const floor = rawFloor && spoken ? speakFloor(rawFloor, w, aero) : rawFloor;
  const minutes = int(f, 'minutes');
  const clock = str(f, 'clock');
  const unknownSchedule = reason === 'live.notam.active' && f.schedule_known === false;
  if (aero) {
    let text = fmt(w.a_notam, { notam: id ? spellCode(id, w) : '—' });
    text +=
      reason === 'live.notam.soon'
        ? fmt(w.a_notam_soon, { minutes: spellDigits(String(minutes || 0), w) })
        : w.a_notam_active;
    if (floor) text += fmt(w.a_notam_from, { floor });
    return unknownSchedule ? text + w.a_notam_schedule_unknown : `${text}.`;
  }
  const name = id ? (spoken ? spellId(id, w) : id) : '—';
  let text =
    reason === 'live.notam.soon'
      ? fmt(w.notam_soon, { notam: name, minutes: minutes || 0, clock: clock || '—' })
      : fmt(w.notam_active, { notam: name });
  if (floor) text += fmt(w.notam_floor, { floor });
  text += w.notam_check;
  if (unknownSchedule) text += w.notam_schedule_unknown;
  return text;
}

function light(reason: string, f: Facts, w: Words, aero: boolean): string {
  const minutes = int(f, 'minutes') || 0;
  const clock = str(f, 'clock') ?? '—';
  const sunset = reason === 'live.light.sunset';
  if (aero) {
    return fmt(sunset ? w.a_sunset : w.a_civil_dusk, { minutes: spellDigits(String(minutes), w) });
  }
  return fmt(sunset ? w.light_sunset : w.light_civil_dusk, { minutes, clock });
}

function kp(f: Facts, w: Words, aero: boolean): string {
  const scale = str(f, 'scale') ?? '—';
  const value = num(f, 'kp');
  if (aero) {
    return fmt(w.a_kp, {
      scale: spellCode(scale, w),
      kp: value !== null ? spellNumber(value, w) : '—',
    });
  }
  return fmt(w.kp_storm, { scale, kp: value !== null ? number(value, w) : '—' });
}

function data(reason: string, f: Facts, w: Words, aero: boolean): string {
  if (reason === 'live.data.connection_lost') return aero ? w.a_connection_lost : w.connection_lost;
  const sources = w.sources as Readonly<Record<string, string>>;
  const key = String(f.source);
  const source = sources[key] ?? sources.weather ?? '';
  if (aero) {
    const text = fmt(w.a_data, { source });
    return reason === 'live.data.stale'
      ? text + fmt(w.a_data_stale, { age: age(int(f, 'age_s'), w, true) })
      : text + w.a_data_unavailable;
  }
  return reason === 'live.data.stale'
    ? fmt(w.data_stale, { source, age: age(int(f, 'age_s'), w, false) })
    : fmt(w.data_unavailable, { source });
}

function duration(minutes: number, w: Words): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  const parts: string[] = [];
  if (hours) parts.push(`${hours} ${hours === 1 ? w.hour : w.hours}`);
  if (rest || !hours) parts.push(`${rest} ${rest === 1 ? w.minute : w.minutes}`);
  return parts.join(w.and_);
}

function where(f: Facts, w: Words, aero: boolean): string {
  let out = '';
  const sector = str(f, 'sector');
  if (sector !== null && (SECTORS as readonly string[]).includes(sector)) {
    const s = sector as Sector;
    out += aero ? `, ${w.sector[s]}` : ` ${w.to_sector[s]}`;
  }
  const feet = num(f, 'altitude_ft');
  if (feet !== null) {
    if (aero) out += `, ${spellFeet(feet, w)} ${w.feet}`;
    else
      out += fmt(w.report_where_altitude, {
        feet: number(Math.floor(feet / 100 + 0.5) * 100, w, 0),
      });
  }
  return out;
}

function report(f: Facts, w: Words, aero: boolean): string {
  const lightMinutes = int(f, 'light_minutes');
  const lightEvent = str(f, 'light_event');
  const windMs = num(f, 'wind_ms');
  const gusts = num(f, 'gusts_ms');
  const limit = num(f, 'limit_ms');
  const count = int(f, 'traffic_count');
  const nearest = num(f, 'nearest_km');
  const frequency = num(f, 'frequency_mhz');
  const n = (v: number) => (aero ? spellNumber(v, w) : number(v, w));
  let text = '';
  if ((lightEvent === 'sunset' || lightEvent === 'civil_dusk') && lightMinutes !== null) {
    text += aero
      ? fmt(w.a_report_light, { minutes: spellDigits(String(lightMinutes), w) })
      : fmt(w.report_light[lightEvent], { duration: duration(lightMinutes, w) });
  } else if (lightEvent === 'dark') {
    text += w.report_light_gone;
  }
  if (windMs !== null) {
    text += fmt(aero ? w.a_report_wind : w.report_wind, { wind: n(windMs), ms: w.ms });
    if (gusts !== null)
      text += fmt(aero ? w.a_report_gusts : w.report_wind_gusts, { gusts: n(gusts) });
    if (limit !== null) text += fmt(aero ? w.a_report_limit : w.report_limit, { limit: n(limit) });
    text += '.';
  }
  if (count === null) {
    text += aero ? w.a_report_traffic_unknown : w.report_traffic_unknown;
  } else if (count === 0) {
    text += aero ? w.a_report_traffic_none : w.report_traffic_none;
  } else if (aero) {
    text += fmt(w.a_report_traffic, { count: spellDigits(String(count), w) });
    if (nearest !== null)
      text += fmt(w.a_report_nearest, {
        distance: spellNumber(nearest, w),
        where: where(f, w, true),
      });
    text += '.';
  } else if (count === 1) {
    text += fmt(w.report_traffic_one, {
      craft: craft(f, w),
      distance: number(nearest || 0, w),
      km: w.km,
      where: where(f, w, false),
    });
  } else {
    text += fmt(w.report_traffic_many, {
      count,
      distance: number(nearest || 0, w),
      km: w.km,
      where: where(f, w, false),
    });
  }
  if (frequency !== null) {
    text += aero
      ? fmt(w.a_frequency, { frequency: spellNumber(frequency, w, 3) })
      : fmt(w.report_frequency, { frequency: number(frequency, w, 3) });
  }
  return text.trim();
}

/** The custom call's text as it is said: whitespace folded (`crew_text`). */
export function crewText(f: Facts): string {
  const text = str(f, 'text');
  return text === null ? '' : text.replace(/\s+/g, ' ').trim();
}

/** A crew call (#372): who called it by ROLE, never by name — `_crew` in Python. */
function crew(reason: string, f: Facts, w: Words, aero: boolean): string {
  const kind = reason.slice('crew.'.length);
  const raw = str(f, 'crew_role');
  const role = raw !== null && (CREW_ROLES as readonly string[]).includes(raw) ? raw : 'crew';
  const who = ((aero ? w.a_crew_who : w.crew_who) as Readonly<Record<string, string>>)[role] ?? '';
  let where = '';
  const sector = str(f, 'sector');
  if (kind === 'traffic' && sector !== null && (SECTORS as readonly string[]).includes(sector)) {
    const s = sector as Sector;
    where = aero ? `, ${w.sector[s]}` : ` ${w.to_sector[s]}`;
  }
  const template = ((aero ? w.a_crew_say : w.crew_say) as Readonly<Record<string, string>>)[kind];
  return fmt(template ?? '', { who, where, text: kind === 'custom' ? crewText(f) : '' });
}

/** How an alert SOUNDS — the Python side's `intent_of`, held equal by the golden file. */
export function intentOf(reason: string, facts: Facts): VoiceIntent {
  if (reason.startsWith('crew.')) {
    return ['crew.stop', 'crew.land', 'crew.traffic', 'crew.people'].includes(reason)
      ? 'critical'
      : 'caution';
  }
  if (reason.startsWith('live.traffic.') || reason === 'live.wind.now') return 'critical';
  if (
    reason.startsWith('live.notam.') ||
    reason === 'live.wind.next_hour' ||
    reason === 'live.kp.storm'
  )
    return 'caution';
  if (reason.startsWith('live.light.')) {
    const step = int(facts, 'threshold_min') ?? int(facts, 'minutes');
    return step !== null && step <= 10 ? 'caution' : 'info';
  }
  if (reason === 'live.data.stale') return 'info';
  if (reason.startsWith('live.data.')) return 'data';
  return 'report';
}

function opening(reason: string, intent: VoiceIntent, f: Facts, w: Words, aero: boolean): string {
  if (reason.startsWith('crew.')) return aero ? w.a_open_crew : w.open_crew;
  if (intent === 'critical') {
    if (reason.startsWith('live.wind.')) return aero ? w.a_open_wind : w.open_wind;
    return aero ? w.a_open_traffic : w.open_traffic;
  }
  if (intent === 'caution') return aero ? w.a_open_caution : w.open_caution;
  if (intent === 'info') return aero ? w.a_open_info : w.open_info;
  if (intent === 'data') return aero ? w.a_open_data : w.open_data;
  const clock = str(f, 'clock');
  if (clock !== null && /^[0-9]{2}:[0-9]{2}$/.test(clock)) {
    return aero
      ? fmt(w.a_open_report_at, { clock: spellClock(clock, w) })
      : fmt(w.open_report_at, { clock });
  }
  return aero ? w.a_open_report : w.open_report;
}

/** What the announcer says: the intent, the opening words and the phrase. */
export interface Announcement {
  intent: VoiceIntent;
  opening: string;
  phrase: string;
  /** What EVERY voice says and a screen may print — never an audio tag. */
  text: string;
}

/** The phrase for one alert (or the periodic report), with its intent. An unknown reason throws. */
export function announce(
  reason: string,
  facts: Facts,
  locale: AnnouncerLocale | string,
  style: AnnouncerStyle | string = DEFAULT_STYLE,
): Announcement {
  if (!COMPOSABLE.includes(reason)) throw new Error(`unknown reason ${reason}`);
  const w: Words = (locale === 'en' ? WORDS.en : WORDS.es) as Words;
  const aero = style === 'aeronautical';
  let body: string;
  if (reason.startsWith('crew.')) body = crew(reason, facts, w, aero);
  else if (reason.startsWith('live.traffic.')) body = traffic(reason, facts, w, aero);
  else if (reason.startsWith('live.wind.')) body = wind(reason, facts, w, aero);
  else if (reason.startsWith('live.notam.')) body = notam(reason, facts, w, aero);
  else if (reason.startsWith('live.light.')) body = light(reason, facts, w, aero);
  else if (reason === 'live.kp.storm') body = kp(facts, w, aero);
  else if (reason.startsWith('live.data.')) body = data(reason, facts, w, aero);
  else body = report(facts, w, aero);
  const intent = intentOf(reason, facts);
  const open = opening(reason, intent, facts, w, aero);
  const phrase = firstUpper(normaliseWith(body, w, aero));
  return { intent, opening: open, phrase, text: `${open} ${phrase}`.trim() };
}

/**
 * The words for a SCREEN (the phone's card when the account speaks another
 * language): the phrase as it is WRITTEN — no opening, no pronunciation pass,
 * identifiers as they are («NOTAM V38805/26», never «nótam V tres ocho…»). Only the
 * client needs it: the API prints its own sentence (`live_alert_notes.py`).
 */
export function written(
  reason: string,
  facts: Facts,
  locale: AnnouncerLocale | string,
  style: AnnouncerStyle | string = DEFAULT_STYLE,
): string {
  if (!COMPOSABLE.includes(reason)) throw new Error(`unknown reason ${reason}`);
  const w: Words = (locale === 'en' ? WORDS.en : WORDS.es) as Words;
  const aero = style === 'aeronautical';
  if (reason.startsWith('crew.')) return firstUpper(crew(reason, facts, w, aero));
  if (reason.startsWith('live.traffic.')) return traffic(reason, facts, w, aero);
  if (reason.startsWith('live.wind.')) return wind(reason, facts, w, aero);
  if (reason.startsWith('live.notam.')) return notam(reason, facts, w, aero, false);
  if (reason.startsWith('live.light.')) return light(reason, facts, w, aero);
  if (reason === 'live.kp.storm') return kp(facts, w, aero);
  if (reason.startsWith('live.data.')) return data(reason, facts, w, aero);
  return report(facts, w, aero);
}

/** The words every voice says for one alert. An unknown reason throws. */
export function compose(
  reason: string,
  facts: Facts,
  locale: AnnouncerLocale | string,
  style: AnnouncerStyle | string = DEFAULT_STYLE,
): string {
  return announce(reason, facts, locale, style).text;
}

/** What an announcer reads of an alert (structurally `live-voice.ts::SpokenAlert`). */
export interface AnnouncedAlert {
  reason: string | null;
  facts: Facts;
  message: string;
}

/**
 * An `Announcer` for `live-voice.ts`'s `createSpeaker`: composes from `reason` +
 * `facts`, and falls back to the API's own sentence (`message`) for a reason it does
 * not know — a voice that goes silent over a new reason is the worse failure.
 */
export function announcerFor(style: AnnouncerStyle) {
  return {
    id: `announcer:${style}`,
    compose(alert: AnnouncedAlert, locale: AnnouncerLocale): string {
      if (!alert.reason || !COMPOSABLE.includes(alert.reason)) return alert.message;
      try {
        return compose(alert.reason, alert.facts, locale, style);
      } catch {
        return alert.message;
      }
    },
    /** The words for a SCREEN (`written`); the API's sentence for a reason it does not know. */
    written(alert: AnnouncedAlert, locale: AnnouncerLocale): string {
      if (!alert.reason || !COMPOSABLE.includes(alert.reason)) return alert.message;
      try {
        return written(alert.reason, alert.facts, locale, style);
      } catch {
        return alert.message;
      }
    },
    /** The intent of an alert; a reason it does not know is information. */
    intent(alert: AnnouncedAlert): VoiceIntent {
      if (!alert.reason || !COMPOSABLE.includes(alert.reason)) return 'info';
      return intentOf(alert.reason, alert.facts);
    },
  };
}

/** What the screen knows when the periodic report is due (#341, wave D). */
export interface ReportInputs {
  /** Seconds to sunset and to the end of civil twilight; negative once passed. */
  sunsetInS: number | null;
  civilDuskInS: number | null;
  windMs: number | null;
  gustsMs: number | null;
  limitMs: number | null;
  /** Aircraft visible now; `null` when the traffic layer could not be read. */
  trafficCount: number | null;
  nearestKm: number | null;
  nearestCategory?: string | null;
  /** Where the nearest one is from the point, and its altitude: said in the report. */
  nearestBearingDeg?: number | null;
  nearestAltitudeFt?: number | null;
  frequencyMhz?: number | null;
  /** «17:45», the local time the report is said at: «Parte de las 17:45». */
  clock?: string | null;
}

/**
 * The facts of the periodic report, in the shape `/v1/live/voice/speak` validates
 * (`VoiceFactsIn`): the light that is left (to sunset, else to the end of civil
 * twilight, else «dark»), the forecast wind against the limit, the visible traffic.
 */
export function reportFacts(r: ReportInputs): Record<string, unknown> {
  const facts: Record<string, unknown> = {};
  if (r.sunsetInS !== null && r.sunsetInS > 0) {
    facts.light_event = 'sunset';
    facts.light_minutes = Math.ceil(r.sunsetInS / 60);
  } else if (r.civilDuskInS !== null && r.civilDuskInS > 0) {
    facts.light_event = 'civil_dusk';
    facts.light_minutes = Math.ceil(r.civilDuskInS / 60);
  } else if (r.civilDuskInS !== null) {
    facts.light_event = 'dark';
  }
  if (r.windMs !== null) facts.wind_ms = r.windMs;
  if (r.gustsMs !== null) facts.gusts_ms = r.gustsMs;
  if (r.limitMs !== null) facts.limit_ms = r.limitMs;
  facts.traffic_count = r.trafficCount;
  if (r.nearestKm !== null) facts.nearest_km = Math.round(r.nearestKm * 10) / 10;
  if (r.nearestCategory) facts.category = r.nearestCategory;
  if (r.nearestBearingDeg !== null && r.nearestBearingDeg !== undefined)
    facts.bearing_deg = Math.round(r.nearestBearingDeg) % 360;
  if (r.nearestAltitudeFt !== null && r.nearestAltitudeFt !== undefined)
    facts.altitude_ft = Math.round(r.nearestAltitudeFt);
  if (r.frequencyMhz) facts.frequency_mhz = r.frequencyMhz;
  if (r.clock && /^[0-9]{2}:[0-9]{2}$/.test(r.clock)) facts.clock = r.clock;
  return facts;
}

/** The report as a structured alert, so the premium voice can say it too. */
export function reportAlert(
  facts: Record<string, unknown>,
  locale: AnnouncerLocale,
  style: AnnouncerStyle,
): { key: string; reason: string; facts: Record<string, unknown>; message: string } {
  return {
    key: 'report.periodic',
    reason: REPORT_REASON,
    facts,
    message: compose(REPORT_REASON, facts, locale, style),
  };
}
