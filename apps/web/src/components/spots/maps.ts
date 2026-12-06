// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What the surfaces that draw a spot share: the drawing of the pin and the
 * theme.
 *
 * ## No map API is loaded here any more (issue #212, 2026-08-13)
 *
 * This file used to have a `loadMaps()` that put the Maps API `<script>` into
 * the document, deduplicated through the DOM and not through a module variable
 * —Vite's HMR hands over a new module on every edit and a second island imports
 * its own copy, and loading the Maps API twice gave a map that builds with no
 * error, paints nothing and never fires `idle`—.
 *
 * It went with its only three clients: `SpotsMap`, `VolarMap` and `SpotPicker`
 * run on MapLibre + OpenFreeMap, and what they need lives in
 * `@/lib/maplibre-comun`. **The lesson stays written because it was not about
 * Google's loader: it was about where a lock that two copies of the same module
 * have to share must live.** MapLibre does not need it —one extra download of
 * the style is the worst that happens— and that is why there the lock is a
 * module variable.
 *
 * **And since 2026-08-13 the STATIC map's palette is gone too.** Here lived
 * `MAP_STYLE_LIGHT` —the translation of the brand into a Google style— and
 * `staticMapStyles()`, which dumped it into the repeated `style=` parameters the
 * Maps Static API asks for. They went with their only caller: a spot's card
 * draws its map with `SpotMiniMap.astro`, and with them went the last reader of
 * `GOOGLE_MAPS_API_KEY` in the whole repository.
 */

import { pinImageId } from '@map-clusters';
import { LEGEND_ORDER, toneFor } from '@/components/spots/difficulty';

// The verdict (label, colour, explanation) moved to `difficulty.ts`: three
// things paint it and only two are a map. It is re-exported so as not to touch
// whoever was already importing it from here.
//
// `DIFFICULTY` — the raw table — stopped being re-exported on 2026-08-24, when
// the words became one `Record<Locale, …>` and the colours another: a table
// exported whole is a second way of reading a tone, and the second reader is the
// one that gets a language wrong. `toneFor()` is the only door, and `toneLocale`
// is how an island holding `@numbers`'s wider union gets back into this one.
export {
  LEGEND_ORDER,
  type Tone,
  toneFor,
  toneKey,
  toneLocale,
} from '@/components/spots/difficulty';

export function isDark(): boolean {
  return document.documentElement.classList.contains('dark');
}

/**
 * The pin: a drop with the verdict in its body and the mark inside.
 *
 * ## Why this is NOT a Google `Symbol`
 *
 * A `Symbol` takes a single `fillColor`, and this drawing has three layers of
 * colour at once: the shadow, the body tinted by the verdict and the dark disc
 * with the mark. With a symbol there would have to be three markers per spot
 * —three times the events, three times the cost— so it goes as an SVG in a
 * `data:` URI, which is one single image and asks nothing of the network.
 *
 * What was there before was a monochrome quadcopter cross, and it competed with
 * the map instead of standing out over it. The drop reads instantly as «aquí hay
 * algo» because it is the shape everybody already knows how to read, and the
 * shadow gives it the relief that separates the pin from the background.
 *
 * ## Decisions taken by looking at it, not by reasoning about it
 *
 * - **The colour goes in the BODY, not in the border.** At 30 px a coloured
 *   border cannot be told apart; the whole body can.
 * - **40×54 and no less.** It is the size at which the LL mark inside is still
 *   readable. Checked by rendering the six colours at 40, 30 and 50 px.
 * - **The tip is the anchor.** A pin marks with its tip, not with its centre; if
 *   it were anchored at the middle, the spot would sit half a pin further north.
 *
 * The `data:` URIs are cached: there are twelve at most (six verdicts × two
 * states) and re-encoding them for every marker is work thrown away when there
 * are five hundred pins in view.
 */
const CACHE_PINES = new Map<string, string>();

/**
 * It is exported because the pin lives in FIVE maps —the home page's shop
 * window, the community map, the «dónde volar» assistant's, the one that places
 * a spot's point and, since 2026-08-13, the spot's own card—, all of them
 * MapLibre since #212 and all drawing this same `data:` URI: the two single-pin
 * maps as a DOM marker, the three that draw a list as a style image of a
 * clustered symbol layer (issue #299, `pinImageUris` below). One drawing, five
 * maps.
 */
export function pinDataUri(color: string, seleccionado = false): string {
  const key = `${color}|${seleccionado}`;
  const guardado = CACHE_PINES.get(key);
  if (guardado) return guardado;

  const svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 54">',
    // The shadow, first so that it sits underneath everything.
    '<ellipse cx="20" cy="49" rx="8" ry="2.6" fill="#0d0d0d" opacity=".22"/>',
    // The drop. Cubic curves and not one arc: Google's path parser does not
    // understand `A`/`a` — here it is an `<img>` and it would not matter, but the
    // drawing is shared with the rest and that trap already cost an afternoon.
    '<path d="M20,45 C14,35 6.5,26.5 6.5,18 C6.5,10.5 12.5,4.5 20,4.5',
    ' C27.5,4.5 33.5,10.5 33.5,18 C33.5,26.5 26,35 20,45 Z"',
    ` fill="${color}" stroke="#0d0d0d" stroke-width="${seleccionado ? 2.4 : 1.8}"`,
    ' stroke-linejoin="round"/>',
    '<circle cx="20" cy="18" r="8.4" fill="#0d0d0d"/>',
    // The mark, in its original proportion and shrunk to fit inside the disc.
    '<g fill="#fafafa" transform="translate(20,18) scale(0.30) translate(-33.5,-30)">',
    '<rect x="16.5" y="17.5" width="5.8" height="25"/>',
    '<rect x="16.5" y="36.8" width="14.8" height="5.8"/>',
    // The second L at half opacity, just as in the logo: they are two «L», not
    // one repeated.
    '<g opacity=".55"><rect x="35.8" y="17.5" width="5.8" height="25"/>',
    '<rect x="35.8" y="36.8" width="14.8" height="5.8"/></g>',
    '</g></svg>',
  ].join('');

  const uri = `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
  CACHE_PINES.set(key, uri);
  return uri;
}

/**
 * The six pin drawings, keyed by the style image id each verdict is registered
 * under on a clustered map (issue #299).
 *
 * The clustered maps draw a spot as a SYMBOL, so the drawing has to be in the
 * style before a feature can name it: this is the whole set, built from the same
 * `pinDataUri` the DOM markers used, so a pin looks the same whichever renderer
 * draws it. `LEGEND_ORDER` is the list of verdicts, and `toneKey` folds anything
 * else into `desconocido`, whose drawing is in here too.
 */
export function pinImageUris(): Record<string, string> {
  return Object.fromEntries(
    LEGEND_ORDER.map((verdict) => [pinImageId(verdict), pinDataUri(toneFor(verdict).color)]),
  );
}
