// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A `global.css` token, and any CSS colour flattened to `#rrggbb` — what the
 * maps AND the flight analysis charts both need, and the only part of
 * `maplibre-comun.ts` the charts need.
 *
 * It lives apart because `maplibre-comun.ts` imports `maplibre-gl` at the top
 * (the worker fix has to run before the first map), so a chart importing these
 * two functions from there pulled the whole map library into the analysis
 * screen — also on a phone, where the rule is that nothing heavy is downloaded
 * that the screen does not draw. This module imports nothing, and
 * `maplibre-comun.ts` re-exports both so no map had to change its import.
 */

// --- A brand token, in something the style understands ------------------------

/**
 * The «falta la textura» magenta. It is not in the brand, and that is the point.
 */
const BROKEN = '#ff00ff';

/**
 * The value of a `global.css` token, exactly as the sheet writes it.
 *
 * `getPropertyValue()` of a variable that does NOT exist returns the empty
 * string, not an error. That is why `LocationMap.astro` painted the previous
 * identity for eight days: it had four reads with a `|| '#hex'` beside each that
 * looked like a fallback and was the only value, and three of those variables
 * had been dead since 2026-08-03 (#127). A fallback that activates unnoticed is
 * worse than no fallback, so there is no credible one here:
 *
 * - in DEVELOPMENT it blows up, which is the only moment somebody can fix it
 *   before it reaches a customer;
 * - in PRODUCTION it is logged and painted MAGENTA. The map is not turned off
 *   because it is how an operator sees whether their point falls in a UAS zone
 *   and turning it off would be turning off a safety function — but a magenta
 *   map is reported the same day and a slightly wrong grey never is.
 *
 * And there is a third layer before these two: `test_web_tokens.py` checks that
 * every name that is read is still declared in `global.css`, so this path can
 * only trigger if the whole stylesheet failed to load. **That test looks for the
 * call with its literal name inside, in the file that MAKES it**, not here: that
 * is why the names are always written inside the call and never passed through
 * a variable.
 */
export function token(name: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  if (value) return value;
  const warning = `[mapa] el token CSS ${name} no existe en global.css`;
  if (import.meta.env.DEV) throw new Error(`${warning}: arréglalo antes de seguir`);
  console.error(`${warning}: el mapa se pinta en magenta`);
  return BROKEN;
}

let canvasCtx: CanvasRenderingContext2D | null | undefined;

/**
 * Any CSS colour → `#rrggbb`, flattened over `background` (which must be
 * opaque).
 *
 * A MapLibre style is validated against the style specification, which does not
 * know `oklch()`, and the brand's tokens are written that way — the same problem
 * that Google's API had and with the same solution, because in front of it there
 * is still a browser: the conversion is done by its OWN engine over a canvas of
 * 1×1. `brand.py`'s arithmetic is not duplicated here, and the map ends up
 * painted with exactly the colour the browser puts on the page around it.
 *
 * Flattening is needed because `--border` in the dark theme is
 * `oklch(1 0 0 / 10%)` and a translucent layer would mix with whatever it has
 * underneath —the satellite, another zone— instead of with the land. Which
 * background it is flattened over is decided by whoever uses it, which is
 * exactly what `brand.py` says.
 */
export function hex(color: string, background: string): string {
  // The canvas is created once and reused: it is six colours per map and making
  // a `<canvas>` for each one is wasted work. In two lines and not with a `??=`
  // inside the expression — biome does not allow that outside an Astro
  // `<script>`, which is where this code came from.
  if (canvasCtx === undefined) {
    canvasCtx = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  }
  const ctx = canvasCtx;
  if (!ctx) return BROKEN;
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, 1, 1);
  // A `fillStyle` the browser cannot read is IGNORED in silence and leaves the
  // previous one in place. That is why the previous one is the magenta: a colour
  // that is not understood comes out magenta instead of coming out «el de antes».
  ctx.fillStyle = BROKEN;
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, 1, 1);
  const [r, v, a] = ctx.getImageData(0, 0, 1, 1).data;
  return `#${[r, v, a].map((c) => c.toString(16).padStart(2, '0')).join('')}`;
}
