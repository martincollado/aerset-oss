// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): how the live view writes its figures. Pure, `node --test`-able.
 *
 * Three rules, all from DESIGN.md and one exception:
 *
 * - **Decimals with a COMMA** in Spanish (`7,5 m/s`), through `packages/numbers`,
 *   the one writer of a decimal mark in this product.
 * - **Every datum carries its age**, written short and in capitals by the screen
 *   (`HACE 4 S`), because a live view whose figures do not say how old they are is
 *   a still photograph pretending to be a window.
 * - **A countdown is hours and minutes** (`2 h 01 min`), never a bare minute count
 *   past an hour: 121 is a figure a pilot has to divide in their head.
 * - **The exception: radio frequencies keep their DOT** (`118.705`), in every
 *   language. See `liveFrequency`.
 */

import { formatDecimals, type NumberLocale } from '../numbers/numbers.ts';

export interface AgeUnits {
  seconds: string;
  minutes: string;
  hours: string;
}

/** `4 s`, `3 min`, `2 h` — the unit words come from the catalogue. */
export function ageShort(seconds: number | null | undefined, units: AgeUnits): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return null;
  const s = Math.max(0, Math.round(seconds));
  if (s < 120) return `${s} ${units.seconds}`;
  if (s < 2 * 3600) return `${Math.round(s / 60)} ${units.minutes}`;
  return `${Math.round(s / 3600)} ${units.hours}`;
}

/**
 * A countdown split into its two figures, so the screen can print `2 h 01 min`
 * with the numbers big and the units small. `null` once it has passed: a
 * negative countdown is not a countdown, and the screen says what happened instead.
 */
export function countdown(seconds: number | null | undefined): { h: number; m: number } | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  const minutes = Math.floor(seconds / 60);
  return { h: Math.floor(minutes / 60), m: minutes % 60 };
}

/** Minutes with their leading zero when hours stand in front: `2 h 01 min`, `45 min`. */
export function countdownText(
  c: { h: number; m: number },
  units: { hours: string; minutes: string },
): string {
  return c.h > 0
    ? `${c.h} ${units.hours} ${String(c.m).padStart(2, '0')} ${units.minutes}`
    : `${c.m} ${units.minutes}`;
}

/** `HH:MM` of an instant, on the shoot's clock (Madrid unless the answer says otherwise). */
export function clockOf(iso: string | number | Date, timeZone = 'Europe/Madrid'): string {
  const at = iso instanceof Date ? iso : new Date(iso);
  if (Number.isNaN(at.getTime())) return '—';
  return new Intl.DateTimeFormat('es-ES', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone,
  }).format(at);
}

/** `00:12:40` — how long the session has been running. */
export function elapsed(fromIso: string, nowMs: number): string {
  const start = new Date(fromIso).getTime();
  if (Number.isNaN(start)) return '00:00:00';
  const total = Math.max(0, Math.floor((nowMs - start) / 1000));
  const hh = Math.floor(total / 3600);
  const mm = Math.floor((total % 3600) / 60);
  const ss = total % 60;
  return [hh, mm, ss].map((n) => String(n).padStart(2, '0')).join(':');
}

/**
 * How far the SERVER's clock is ahead of this device's, learnt from a reply's own
 * timestamp (`ShootLiveOut.generated_at`) at the moment it arrived (#369).
 *
 * The session's start is the server's (`shoot_sessions.started_at`), so counting it
 * against a device clock that runs a minute fast would show a minute that never
 * flew. The offset is kept between replies, so the clock keeps counting — corrected —
 * with no connection at all. An unreadable stamp, or one more than a day away (a
 * cached reply, a device with no clock set), keeps the previous offset.
 */
export function serverOffset(
  serverIso: string | null | undefined,
  receivedAtMs: number,
  previousMs: number,
): number {
  const server = serverIso ? Date.parse(serverIso) : Number.NaN;
  if (Number.isNaN(server)) return previousMs;
  const offset = server - receivedAtMs;
  return Math.abs(offset) > 86_400_000 ? previousMs : offset;
}

/** `00:12:40` of the session, on the SERVER's clock: the device's now plus the offset. */
export function sessionClock(startedAtIso: string, deviceNowMs: number, offsetMs: number): string {
  return elapsed(startedAtIso, deviceNowMs + offsetMs);
}

/** A wind figure in m/s with the reader's decimal mark; `—` when there is none. */
export function windFigure(ms: number | null | undefined, locale: NumberLocale): string {
  return formatDecimals(ms ?? null, 1, '—', locale);
}

/**
 * Where a value sits on the wind bar, 0-1. The scale runs to a third past the
 * aircraft's limit (or past the value, if it is higher), so the limit's mark is
 * never at the edge and a value over the limit still fits on the track.
 */
export function windScale(
  value: number | null | undefined,
  limit: number | null | undefined,
): { valueAt: number | null; limitAt: number | null; max: number } {
  const top = Math.max(limit ?? 0, value ?? 0);
  const max = top > 0 ? top * 1.2 : 20;
  return {
    valueAt: value === null || value === undefined ? null : Math.min(1, Math.max(0, value / max)),
    limitAt: limit === null || limit === undefined ? null : Math.min(1, limit / max),
    max,
  };
}

/**
 * A radio frequency EXACTLY as published: `118.705`.
 *
 * **The one number in this product written with a DOT whatever the language**, and
 * on purpose (decided for #341): a frequency is copied onto the radio, and the
 * AIP, the radio's display and the controller all say «one one eight decimal seven
 * zero five» with a point. Rewriting it `118,705` would put a mark on screen that
 * appears nowhere the pilot has to match it against. So it is never passed through
 * `formatDecimals`; the value travels as the API's string and is printed verbatim.
 */
export function liveFrequency(value: string): string {
  const v = value.trim();
  // OurAirports trims trailing zeros (`118.1`); the AIP and the radio dial always
  // read three decimals (`118.100`). Pad only a plain decimal, never anything else.
  const m = /^(\d{3})(?:\.(\d{1,3}))?$/.exec(v);
  return m ? `${m[1]}.${(m[2] ?? '').padEnd(3, '0')}` : v;
}

/** Bytes as `38 MB` / `740 KB`, for the offline package. */
export function sizeShort(bytes: number, locale: NumberLocale): string {
  if (bytes >= 1024 * 1024) return `${formatDecimals(bytes / (1024 * 1024), 1, '—', locale)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
