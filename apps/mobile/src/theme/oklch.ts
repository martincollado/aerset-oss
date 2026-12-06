// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `oklch()` → `#rrggbb`, Björn Ottosson's conversion, arithmetic only.
 *
 * The SAME conversion `packages/shared-domain/src/aerset_domain/brand.py`
 * carries for the mail and the PDF, ported line by line — including the clip to
 * `[0, 1]` per channel, which is what a browser does with a colour outside sRGB
 * (`--destructive` is one: `oklch(0.55 0.245 27.325)` gives a negative green,
 * and the clip is what produces the `#dd0000` the web paints today).
 *
 * It lives here and not in the theme because only the TEST uses it: the app
 * reads the hexadecimals that are already written down. Deriving them at start-up
 * would be arithmetic on every launch to reach a constant.
 */
export type Oklch = { lightness: number; chroma: number; hue: number; alpha: number | null };

export function parseOklch(value: string): Oklch | null {
  const inside = /^oklch\(([^)]*)\)$/.exec(value.trim());
  if (!inside?.[1]) return null;
  const [colour, alphaText] = inside[1].split('/');
  const numbers = (colour ?? '').trim().split(/\s+/).map(Number);
  if (numbers.length !== 3 || numbers.some((n) => Number.isNaN(n))) return null;
  const [lightness, chroma, hue] = numbers as [number, number, number];

  let alpha: number | null = null;
  if (alphaText !== undefined) {
    const raw = alphaText.trim();
    const parsed = raw.endsWith('%') ? Number(raw.slice(0, -1)) / 100 : Number(raw);
    if (Number.isNaN(parsed)) return null;
    alpha = parsed;
  }
  return { lightness, chroma, hue, alpha };
}

/** Linear sRGB → sRGB. The straight segment at the bottom keeps near-blacks black. */
function transfer(linear: number): number {
  const clipped = Math.min(Math.max(linear, 0), 1);
  return clipped <= 0.0031308 ? 12.92 * clipped : 1.055 * clipped ** (1 / 2.4) - 0.055;
}

export function oklchToHex(colour: Oklch): string {
  const a = colour.chroma * Math.cos((colour.hue * Math.PI) / 180);
  const b = colour.chroma * Math.sin((colour.hue * Math.PI) / 180);

  const l = (colour.lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (colour.lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (colour.lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;

  const linear = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];

  const channels = linear.map((channel) => Math.round(transfer(channel) * 255));
  const hex = `#${channels.map((channel) => channel.toString(16).padStart(2, '0')).join('')}`;
  if (colour.alpha === null) return hex;
  return (
    hex +
    Math.round(colour.alpha * 255)
      .toString(16)
      .padStart(2, '0')
  );
}
