// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

/**
 * THE PURE HALF OF A SPOT'S FULL SHEET.
 *
 * The screen next door wires these to the client and paints; everything that can
 * be wrong on its own lives here with a test — the split `src/fly/point.ts`
 * already makes, and for the same reason: what a classification says, what a
 * histogram looks like and where a video lives are answers this file can be
 * asked about without a simulator.
 *
 * ## `classification` is an untyped bag, and that is the API's shape
 *
 * `SpotDetail.classification` is generated as `{ [key: string]: unknown }` —
 * FastAPI serves the JSONB column as it stored it, so the zones, the protected
 * areas, the aerodrome, the reasons and the judgement height have no schema and
 * cannot get one from `openapi-typescript`. `apps/web/src/pages/studio/spots/
 * [slug].astro` reads them with five casts at the top of the file; here they are
 * five READERS with a test, because a cast that is wrong on a phone paints a blank
 * line and a reader that is wrong fails in CI.
 *
 * Every reader answers the EMPTY shape and never `undefined` for a bag that is
 * missing or malformed: a spot whose classification failed is the ordinary case
 * («Sin comprobar»), not an error path.
 */
export type SpotDetail = components['schemas']['SpotDetail'];
export type Panel = components['schemas']['PanelOut'];
export type Photo = components['schemas']['aerset_api__routes__spots__PhotoOut'];
export type Track = components['schemas']['TrackOut'];
export type RatingsPage = components['schemas']['RatingsPage'];
export type Review = components['schemas']['RatingOut'];

/** The bag as it arrives: unknown values under known names. */
type Bag = Record<string, unknown>;

function bagOf(value: unknown): Bag {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as Bag) : {};
}

function listOf(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function textOf(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return null;
}

/** The sentences the engine wrote about the point, in its own words. */
export function reasonsOf(classification: unknown): string[] {
  return listOf(bagOf(classification).reasons).flatMap((reason) => {
    const line = textOf(reason);
    return line ? [line] : [];
  });
}

/**
 * ONE UAS ZONE over the point.
 *
 * `appliesAtHeight === false` is the one value that means something and is not a
 * gap: the zone was CHECKED against the open category's ceiling and ruled out,
 * which is what the web prints as «fuera de tu alcance legal». `null` is
 * «undecidable», and an undecidable zone counts — the rule is
 * `aerset_domain.permits.engine.zone_applies_at_height`'s and this file only
 * carries it across, it does not re-derive it.
 */
export type Zone = {
  name: string;
  /** The floor as ENAIRE publishes it, and its reference. Both may be absent. */
  lower: string | null;
  lowerReference: string | null;
  appliesAtHeight: boolean | null;
};

export function zonesOf(classification: unknown): Zone[] {
  return listOf(bagOf(classification).zones).map((raw) => {
    const zone = bagOf(raw);
    return {
      // The web falls back `name → identifier → —`; the em dash is the kit's job
      // (`Row` paints it), so what travels here is the identifier or an empty
      // name, and the screen decides how a nameless zone is drawn.
      name: textOf(zone.name) ?? textOf(zone.identifier) ?? '',
      lower: textOf(zone.lower),
      lowerReference: textOf(zone.lower_reference),
      appliesAtHeight: typeof zone.applies_at_height === 'boolean' ? zone.applies_at_height : null,
    };
  });
}

/** The MITECO areas that contain the point, by name. */
export function protectedAreasOf(classification: unknown): string[] {
  return listOf(bagOf(classification).protected_areas).flatMap((raw) => {
    const name = textOf(bagOf(raw).name);
    return name ? [name] : [];
  });
}

/** The nearest aerodrome and how far, or `null` when none was established. */
export function aerodromeOf(classification: unknown): { name: string; km: number | null } | null {
  const aerodrome = bagOf(bagOf(classification).nearest_aerodrome);
  const name = textOf(aerodrome.name);
  if (!name) return null;
  const km = aerodrome.distance_km;
  return { name, km: typeof km === 'number' && Number.isFinite(km) ? km : null };
}

/** The height the verdict was judged at, in metres above the ground. */
export function judgedAtHeight(classification: unknown): number | null {
  const height = bagOf(classification).judged_at_height_m;
  return typeof height === 'number' && Number.isFinite(height) ? height : null;
}

/**
 * WHERE THE VIDEO LIVES, as a page and not as a player.
 *
 * `components/spots/SpotPanel.tsx` builds an EMBED address
 * (`youtube-nocookie.com/embed/…`, `player.vimeo.com/video/…`) because what it
 * puts it in is an `<iframe>`. A phone hands the address to the system browser,
 * and an embed URL opened as a page is a bare player with no title, no channel
 * and no way back — so what this builds is the WATCH page, which is exactly the
 * canonical address `pages/studio/spots/[slug]/editar.astro` composes from the
 * same two columns.
 *
 * The provider decides, and anything that is not `vimeo` is YouTube: that is the
 * web's own `? :` in both files, and it is safe because the API validates the
 * pair — `community/media.py::parse_video` stores an id out of an ALLOW LIST of
 * characters precisely so that what is concatenated here cannot become another
 * address.
 */
export function videoUrl(
  provider: string | null | undefined,
  id: string | null | undefined,
): string | null {
  const videoId = textOf(id);
  if (!videoId) return null;
  return provider === 'vimeo'
    ? `https://vimeo.com/${videoId}`
    : `https://www.youtube.com/watch?v=${videoId}`;
}

/**
 * A PHOTO'S BYTES. Public, and with NO size to ask for.
 *
 * `GET /v1/public/spots/photos/{photo_id}` takes no query parameter at all —
 * read in `routes/spots.py::photo_bytes`, not assumed — and it always serves the
 * DERIVED version (`display_key`, a WebP made on upload) rather than the
 * original, which is the half that matters on a phone: the original weighs
 * megabytes and carries the GPS of where it was taken. So there is nothing to
 * ask for and nothing to trim, and `<Image>` gets the address as it is.
 *
 * It is built here and not through the typed client because the body is bytes and
 * not JSON — the split `spotTrackDownload` and `documentFile` already made — and
 * it carries no credential: the route has no session, which is what makes it the
 * same address the public map uses.
 */
export function photoUrl(baseUrl: string, photoId: string): string {
  return `${baseUrl.replace(/\/+$/, '')}/v1/public/spots/photos/${photoId}`;
}

/** One page of reviews, the same twenty the web asks for. */
export const REVIEWS_PER_PAGE = 20;

/** One bar of the histogram: the stars, how many, and how long the bar is. */
export type StarBar = { stars: number; count: number; ratio: number };

/**
 * THE SPREAD, as bars.
 *
 * The web divides each count by the LARGEST count and not by the total, and that
 * is the decision worth keeping: a 4,0 made of two fives and a three is not the
 * same 4,0 as one made of four fours, and normalising by the total flattens every
 * histogram of a spot with three reviews into three slivers. The tallest bar is
 * always full.
 *
 * The rows come back in the API's own order — it serves five buckets, five down to
 * one — and an empty distribution answers an empty list rather than five zeroes:
 * a histogram of nothing is not a histogram, and the section says «todavía no ha
 * valorado nadie» instead.
 */
export function distributionBars(
  distribution: readonly { stars: number; count: number }[] | null | undefined,
): StarBar[] {
  const rows = distribution ?? [];
  if (rows.length === 0) return [];
  const tallest = Math.max(1, ...rows.map((row) => row.count));
  return rows.map((row) => ({
    stars: row.stars,
    count: row.count,
    ratio: Math.max(0, Math.min(1, row.count / tallest)),
  }));
}

/** `★★★☆☆` — the web's own drawing, and the label a reader hears is the number. */
export function stars(rating: number): string {
  const filled = Math.max(0, Math.min(5, Math.round(rating)));
  return '★'.repeat(filled) + '☆'.repeat(5 - filled);
}

/**
 * The day out of an instant. `created_at` is a `date-time` and `formatDate` takes
 * a date, so the tail is cut HERE rather than inside the formatter: the formatter
 * belongs to the whole app and a spot's review is the only place this happens.
 */
export function dayOf(iso: string | null | undefined): string | null {
  if (!iso) return null;
  return iso.slice(0, 10);
}

/**
 * THE SIX REASONS A SPOT CAN BE REPORTED, as the database stores them.
 *
 * The VALUES do not move and are not copy — they are what `spot_reports.reason`
 * holds and what the back office queue reads — so they live here and the labels
 * live in the catalogue, exactly the split `[slug].astro` makes for the same six.
 */
export const REPORT_REASONS = [
  'peligroso',
  'ilegal',
  'inexacto',
  'duplicado',
  'spam',
  'otro',
] as const;

export type ReportReason = (typeof REPORT_REASONS)[number];

/**
 * Is that a date the API will take?
 *
 * `flew_on` is optional, so an EMPTY box is valid and means «no lo digo». What is
 * refused is a half-typed date, and it is refused HERE rather than by the API for
 * one reason: this field is typed by hand. The web draws `<input type="date">` and
 * the browser guarantees the shape; this app has no date picker module — adding a
 * native one for one optional field would cost a custom dev client, which
 * `docs/MOBILE.md` says this app does not require — so the box is a text field
 * with the shape written in its hint and checked before anything is sent.
 *
 * The calendar is checked too and not only the pattern: `2026-02-31` matches the
 * shape and is not a day.
 */
export function isFlewOn(value: string): boolean {
  const text = value.trim();
  if (!text) return true;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!match) return false;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  if (month < 1 || month > 12 || day < 1) return false;
  const date = new Date(Date.UTC(year, month - 1, day));
  return (
    date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day
  );
}

/**
 * The labels a term list is PAINTED with, resolved once.
 *
 * `GET /v1/public/spots/{slug}/panel` already answers these six lists with their
 * labels translated («Ideal para puesta de sol» and not `puesta_sol`) — read in
 * `routes/spots.py::spot_panel`, which folds them through `label_in` for the
 * locale it is asked for. So the phone does NOT call
 * `/v1/public/spots/vocabulary`: that would be a second read of the same table to
 * translate what already arrived translated.
 *
 * The fallback is the sheet's own raw values with their underscores opened, which
 * is what the web falls back to when its vocabulary read fails: ugly and legible,
 * and it only happens when the panel could not be read at all.
 */
export function labelled(resolved: string[] | undefined, raw: string[]): string[] {
  if (resolved && resolved.length > 0) return resolved;
  return raw.map((value) => value.replace(/_/g, ' '));
}
