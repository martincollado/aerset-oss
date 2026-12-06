// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { ChipTone, NoticeTone } from '@/ui';

/**
 * THE PURE HALF OF «VOLAR AQUÍ».
 *
 * The screen next door wires these to the client and paints; everything that can
 * be wrong on its own lives here, with a test. The rule that shapes the whole
 * file: **nothing in it judges the weather or the airspace.** The verdicts are
 * the API's — `aerset_domain.flight_conditions.assess`, run over the hours of
 * the window we asked for — and what these functions do is READ them, name them
 * with the studio's own words and choose a colour. A threshold re-derived here
 * would be a second opinion about the same weather, which is exactly what
 * `ForecastHour.worst` exists to prevent.
 */
export type AirspaceLookup = components['schemas']['AirspaceLookup'];
export type AirspaceZone = components['schemas']['AirspaceZone'];
export type WeatherForecast = components['schemas']['WeatherForecast'];
export type ForecastHour = components['schemas']['ForecastHour'];
export type WindowAssessment = components['schemas']['WindowAssessment'];
export type AerodromeLookup = components['schemas']['AerodromeLookup'];
export type ProtectedAreaLookup = components['schemas']['ProtectedAreaLookup'];
export type ZonesInBox = components['schemas']['ZonesInBox'];

/** Where the phone thinks it is, and how it found out. */
export type Point = {
  lat: number;
  lon: number;
  /** Metres of horizontal accuracy the device reported, when it reported one. */
  accuracy: number | null;
  /** ISO instant of the fix, so the screen can say WHEN rather than just where. */
  at: string;
  source: 'device' | 'typed';
};

/**
 * THE SEVERITY OF A ZONE, and where it has to come from.
 *
 * `apps/web/src/components/spots/VolarMap.tsx` colours a zone by its servAIS
 * CLASS — `PROHIBITED`/`REQ_AUTHORIZATION` in `destructive`,
 * `RESTRICTED`/`REQ_NOTIFICATION`/`CONDITIONAL` in `warn`, `INFORMATION` in
 * `info`, and anything else grey «porque tintarlo de rojo o de ámbar afirmaría
 * algo que no sabemos». That table is copied here BY NAME, which is what stops
 * the two surfaces drifting into two opinions about the same polygon.
 *
 * **The class does not travel on `/v1/geo/airspace`, and that is measured.**
 * `AirspaceZone.kind` is ENAIRE's `extendedProperties`, and for Santander on
 * 2026-09-10 the four zones came back as «Aeródromo», «CTR», «TMA» and «ATZ» —
 * airspace types, not permission classes. The class only travels on
 * `/v1/geo/public/zones`, which is why the screen asks for a small box around the
 * point and joins by NAME. A name that is not in that answer, or whose entries
 * disagree with each other, comes out `neutral`: grey is the honest colour for a
 * class we could not establish.
 */
const ZONE_CLASS_TONE: Record<string, ChipTone> = {
  PROHIBITED: 'bad',
  REQ_AUTHORIZATION: 'bad',
  RESTRICTED: 'warn',
  REQ_NOTIFICATION: 'warn',
  CONDITIONAL: 'warn',
  INFORMATION: 'info',
};

/**
 * The zone TYPE ENAIRE publishes, as a chip label in the reader's language.
 *
 * `AirspaceZone.kind` is ENAIRE's own vocabulary and comes in Spanish; the only
 * word in it that is not an acronym is «Aeródromo» (measured on Santander,
 * 2026-09-10: «Aeródromo», «CTR», «TMA», «ATZ»). That one is named from the
 * catalogue; anything else goes through as ENAIRE wrote it, because a type we
 * do not know is better shown than guessed.
 */
export function zoneKindLabel(kind: string, words: { zoneKindAerodrome: string }): string {
  return kind.trim().toLocaleLowerCase('es') === 'aeródromo' ? words.zoneKindAerodrome : kind;
}

/** Zone name → its class, folded from the box answer. `null` = they disagree. */
export function zoneClassesByName(zones: ZonesInBox | null): Map<string, string | null> {
  const byName = new Map<string, string | null>();
  for (const zone of zones?.zones ?? []) {
    const kind = zone.kind ?? null;
    if (!byName.has(zone.name)) {
      byName.set(zone.name, kind);
      continue;
    }
    // Two polygons of the same name are the ordinary case — Santander's aerodrome
    // zone comes back twice, one from 0 m and one from 45 m. They agree there;
    // when they do not, no single chip can describe both.
    if (byName.get(zone.name) !== kind) byName.set(zone.name, null);
  }
  return byName;
}

/**
 * A servAIS CLASS, as a tone. `null`, empty or unknown is `neutral` — grey is the
 * honest colour for a class we could not establish.
 *
 * Exported because the native map (`src/map/ZonesLayer.tsx`) colours the polygons
 * of `/v1/geo/public/zones`, which carry the class in `kind` and need no join by
 * name. Two readings of `ZONE_CLASS_TONE` would be two opinions about the same
 * polygon, which is the exact thing this table exists to prevent.
 */
export function zoneClassTone(kind: string | null | undefined): ChipTone {
  if (!kind) return 'neutral';
  return ZONE_CLASS_TONE[kind] ?? 'neutral';
}

export function zoneTone(zone: AirspaceZone, classes: Map<string, string | null>): ChipTone {
  return zoneClassTone(zone.name ? classes.get(zone.name) : null);
}

/**
 * The zone's floor and ceiling, written the way the studio writes it:
 * `{lower}–{upper} m {lower_reference}` (`rodajes/[id]/operaciones.astro`). The
 * reference is what makes the pair mean anything — a floor that does not say
 * whether it is over the terrain or over the sea says nothing — so with no
 * reference the whole line is dropped rather than printed bare.
 */
export function zoneLimits(zone: AirspaceZone): string | null {
  if (zone.lower === null || zone.lower === undefined) return null;
  if (zone.upper === null || zone.upper === undefined) return null;
  const reference = (zone.lower_reference ?? '').trim();
  if (!reference) return null;
  return `${zone.lower}–${zone.upper} m ${reference}`;
}

/**
 * ENAIRE's `message` is HTML, and printing it raw is a bug this screen had to
 * find on its own — the web never prints it. Measured for Santander: it carries
 * `<p>`, `<b>`, `<font color="#dc143c">`, `<a href>` and an `<elem>` tag of
 * ENAIRE's own, and a React Native `<Text>` renders every one of those as
 * literal characters.
 *
 * **This strips MARKUP and never rewords anything.** The sentences arrive as
 * ENAIRE wrote them and leave as ENAIRE wrote them — `DESIGN.md`: «safety copy
 * travels verbatim» — with the block tags becoming paragraph breaks so the
 * reading order survives. The five named entities are the ones this source uses;
 * a numeric one is decoded too, and anything else is left alone rather than
 * guessed at.
 */
export function plainText(html: string | null | undefined): string {
  if (!html) return '';
  const withBreaks = html
    .replace(/<\s*br\s*\/?\s*>/gi, '\n')
    // The OPENING tag breaks too, and that is not symmetry for its own sake:
    // ENAIRE's own message opens its second sentence with `<p>` immediately after
    // the first, with no `</p>` in between, so closing tags alone glue the two
    // into one line. Measured on the Santander answer, 2026-09-10.
    .replace(/<\s*\/?\s*(p|div|tr)\s*[^>]*>/gi, '\n')
    .replace(/<\s*\/\s*li\s*>/gi, '\n')
    .replace(/<\s*li\s*[^>]*>/gi, '\n· ');
  const withoutTags = withBreaks.replace(/<[^>]*>/g, '');
  const decoded = withoutTags
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#(\d+);/g, (_all, code: string) => String.fromCharCode(Number(code)));
  return decoded
    .split('\n')
    .map((line) => line.replace(/[ \t]+/g, ' ').trim())
    .filter((line) => line.length > 0)
    .join('\n');
}

/**
 * The verdict's tone, and the mapping is the web's.
 *
 * `rodajes/[id]/meteo.astro` paints `STOP` in `destructive` and everything else
 * in grey, and names the three cases with `weather.window.{stop,caution,clear}`.
 * Here `CAUTION` gets `warn` rather than grey, because the phone HAS that token
 * since issue #212 and `DESIGN.md` gives it exactly this meaning — «aplica y no
 * impide» — while grey would make «vigila las condiciones» look like a note.
 * Nothing crossed a threshold is `ok`, which is operational state and not
 * permission: the sentence it carries is «nada cruza los umbrales genéricos».
 */
export function weatherTone(worst: string | null | undefined): NoticeTone {
  if (worst === 'STOP') return 'bad';
  if (worst === 'CAUTION') return 'warn';
  return 'ok';
}

export type WeatherWords = { stop: string; caution: string; clear: string };

/** The verdict's sentence, verbatim from `weather.window` of the web. */
export function weatherSentence(worst: string | null | undefined, words: WeatherWords): string {
  if (worst === 'STOP') return words.stop;
  if (worst === 'CAUTION') return words.caution;
  return words.clear;
}

/**
 * The hour to ask the forecast about, and the hour to read back.
 *
 * `date` is the phone's LOCAL date and `hour` its local hour, which is the same
 * assumption `src/field/today.ts` already makes for «hoy»: the coordinate's own
 * timezone is what Open-Meteo answers in (`timezone=auto`), and for a point in
 * Spain that is the phone's. It is written down rather than left implicit because
 * the day somebody flies from the Canaries with a peninsular phone the two differ
 * by an hour — the API resolves the window from the coordinate either way, so
 * what a mismatch costs is one hour of offset in the row values, never a wrong
 * verdict for a place.
 */
export function hourKey(now: Date): { date: string; hour: string } {
  const pad = (value: number) => String(value).padStart(2, '0');
  return {
    date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    hour: `${pad(now.getHours())}:00`,
  };
}

/** The forecast's row for that hour, or `null` when the series does not reach it. */
export function hourNow(
  forecast: WeatherForecast | null,
  key: { date: string; hour: string },
): ForecastHour | null {
  for (const hour of forecast?.hours ?? []) {
    if (hour.date === key.date && hour.hour === key.hour) return hour;
  }
  return null;
}

/**
 * Coordinates in the mono register: five decimals, which is about a metre.
 *
 * Written with a POINT in both languages and never with a comma, exactly as the
 * studio does: a coordinate is not a quantity somebody reads, it is a code they
 * transcribe into ENAIRE's viewer and into the Ministry's form. That is the
 * decision `packages/numbers` already wrote down for this one field.
 */
export function formatPoint(lat: number, lon: number): string {
  return `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
}

/**
 * The manual fallback: coordinates somebody typed.
 *
 * Accepts a comma, a semicolon or whitespace between the two figures, and a
 * comma as a decimal separator ONLY when it cannot be the pair separator — which
 * is what makes `43,4623 -3,8100` readable without making `43,4623` ambiguous.
 * Out of range is refused rather than clamped: a latitude of 91 is a typo, and a
 * point on the globe that is not where somebody is standing is the one answer
 * this field must not produce.
 */
export function parsePoint(raw: string): { lat: number; lon: number } | null {
  const text = raw.trim();
  if (!text) return null;

  // Two figures separated by a semicolon, whitespace, or a comma that is not
  // acting as a decimal separator. `\s` after the comma disambiguates the pair
  // «43,46 -3,81» from the pair «43.46, -3.81».
  const parts = text
    .split(/\s*;\s*|,\s+|\s+/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);

  const pair = parts.length === 2 ? parts : text.split(',').map((part) => part.trim());
  if (pair.length !== 2) return null;

  const numbers = pair.map((part) => Number(part.replace(',', '.')));
  const [lat, lon] = numbers;
  if (lat === undefined || lon === undefined) return null;
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return { lat, lon };
}

/**
 * The box the zone lookup is asked for, around the point.
 *
 * A twentieth of a degree — about five and a half kilometres tall — which is far
 * under the route's own `MAX_ZONE_BBOX_DEGREES` of 1,5 and wide enough that the
 * polygons over the point are certainly inside it. Clamped at the poles, because
 * `north`/`south` are validated `ge=-90, le=90` and a point at 89,99 would
 * otherwise be a 422.
 */
export const ZONE_BOX_DEGREES = 0.05;

export function zoneBox(lat: number, lon: number) {
  const half = ZONE_BOX_DEGREES / 2;
  return {
    north: Math.min(90, lat + half),
    south: Math.max(-90, lat - half),
    east: Math.min(180, lon + half),
    west: Math.max(-180, lon - half),
  };
}
