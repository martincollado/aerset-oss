// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  type ClusterColours,
  clusteredSource,
  clusterLayerIds,
  clusterLayers,
  clusterMaxZoomFor,
  hitOf,
  keepPinImages,
  labelFont,
  type PointCollection,
  pinImageId,
  pinLayer,
  pointCollection,
  rasterizePins,
  readMapAnswer,
  zoomIntoCluster,
} from '@map-clusters';
import { Map as MaplibreMap, NavigationControl, setWorkerUrl } from 'maplibre-gl';
// And the stylesheet as a URL rather than as a STYLE — see `ensureMapStyles`.
import maplibreCssUrl from 'maplibre-gl/dist/maplibre-gl.css?url';
// MapLibre v6 loads its worker from a SEPARATE file whose URL it builds at
// runtime with `new URL('./maplibre-gl-worker.mjs', import.meta.url)` — a
// dynamic expression no bundler can rewrite, so under Vite it 404s and the map
// hangs forever with a loaded style, no sources and NO error anywhere (the
// worker-pool rejection is swallowed). `?worker&url` makes Vite bundle the
// worker with its own import graph and hand back a servable URL, in dev and in
// the build alike.
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';

setWorkerUrl(maplibreWorkerUrl);

import { useEffect, useRef, useState } from 'react';
import { isDark, pinImageUris, toneKey } from '@/components/spots/maps';
import type { HomeMapMessages } from '@/lib/i18n/messages';

/**
 * The shop window — the community's pins on the home page, at zero cost.
 *
 * This is deliberately NOT the studio map. It paints markers and nothing else:
 * no ficha, no search, no filters. Everything that costs money per request
 * (Google Maps, Places, geocoding) lives behind the session; this island runs
 * on MapLibre + OpenFreeMap, whose tiles are explicitly free for commercial
 * use (openfreemap.org, read 2026-08-05) — and self-hostable, which is the
 * exit if that ever changes. MapTiler's free tier was evaluated first and
 * rejected: it is non-commercial only.
 *
 * ## One drawing, grouped where it crowds (issue #299)
 *
 * The pins are the same `pinDataUri` drop the studio maps draw — since
 * 2026-09-23 as a SYMBOL of a clustered GeoJSON source (`@map-clusters`) and no
 * longer as up to 500 DOM markers. At the country zoom this poster opens on,
 * 500 drops were a smear the browser repositioned element by element on every
 * frame of a drag; now crowded spots are a circle with a count, in ink on
 * paper, that opens up on a click. The pins do nothing on a click, as before —
 * this is a poster, and the studio map is where a spot is read.
 *
 * What the DOM markers had for free and a layer does not: surviving `setStyle`.
 * The theme swap therefore carries the source and its layers across with
 * `transformStyle`, and the pin drawings come back through
 * `styleimagemissing` (`keepPinImages`).
 *
 * ## The dark style is computed, not curated
 *
 * OpenFreeMap ships Positron (light) only, so dark mode transforms the style's
 * colours at runtime: invert lightness, halve saturation. That keeps ONE
 * upstream style instead of a hand-maintained fork that would drift, at the
 * price of a palette that is derived rather than designed. Good enough for a
 * shop window — and since issue #212 (2026-08-13) it is what the studio maps
 * use too: `MAP_STYLE_DARK`, the hand-curated Google palette this line used to
 * point at, no longer exists. The derivation itself now lives in
 * `@/lib/maplibre-comun`; this island still carries its own copy of it, which
 * is debt, not a decision.
 *
 * ## Cooperative gestures
 *
 * Unlike `/studio/spots/mapa`, this map is a band in the middle of a page that
 * people are scrolling through. A map that grabs the wheel — or, on touch, the
 * only finger — is a scroll trap, so zooming asks for Ctrl/⌘ and panning on
 * touch asks for two fingers, in the language of the page.
 *
 * ## Its copy is a PROPERTY, and that was measured before deciding it
 *
 * Everything a person reads here is six strings — the three cooperative-gesture
 * messages, the failure notice and the two halves of the pin counter — and not
 * one of them needs `lib/maplibre-comun`, which this island does not use anyway
 * (it still carries its own copy of the dark derivation, which is debt). So the
 * slice comes down as a property like the chrome's, and no island imports the
 * catalogue.
 *
 * **The map's own LABELS are not translated**, and that is the decision: the
 * text-field chain below asks for `name:es` first, because a place in Spain is
 * called what it is called there. What that fixes is Positron's default, which
 * renders «Spain» from `name:latin`.
 */

/**
 * MapLibre's OWN stylesheet, attached WHEN THE MAP IS BUILT and not by an
 * `import` at the top of this file. The one part of this island that is about
 * the home page's speed rather than about the map (wave 84c).
 *
 * ## Measured, on 2026-09-14, against the production build
 *
 * A plain `import 'maplibre-gl/dist/maplibre-gl.css'` puts that file in the
 * PAGE's stylesheet set, and Astro then emits it as a `<link rel="stylesheet">`
 * in the `<head>` of `/`: **83.133 B of render-blocking CSS that Lighthouse
 * reports as 100% unused**, on the most crawled address of the site, to style a
 * map that is `client:visible` and sits below the fold. No other public page
 * carries it — `/producto`, `/precios`, `/normativa` and `/blog` were measured
 * and never did.
 *
 * **A dynamic `import()` of the CSS is NOT enough, and that was measured too**:
 * Astro walks dynamic edges when it collects a page's styles, so the `<link>`
 * stayed in the head and only the file's name changed. `?url` is what actually
 * moves it: Vite emits the compiled CSS as an ASSET and hands back its address,
 * so nothing in the page's style set points at it and the only thing that can
 * fetch it is this function.
 *
 * It is not awaited: a stylesheet is not a precondition for `new MaplibreMap()`,
 * and blocking on it would put a serial round trip in front of the thing
 * somebody scrolled down to see. The cost is that the zoom controls are
 * unstyled for the length of one request, against a map that is already waiting
 * on `STYLE_URL` from a third party.
 *
 * Idempotent by `data-maplibre-css`, because this component can mount more than
 * once on a page and a duplicated `<link>` is a duplicated download.
 */
function ensureMapStyles(): void {
  if (typeof document === 'undefined') return;
  if (document.querySelector('link[data-maplibre-css]')) return;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = maplibreCssUrl;
  link.dataset.maplibreCss = '';
  document.head.append(link);
}

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron';

/** Wide enough for the whole country including the Canaries, under the API's 24° cap. */
const FETCH_BBOX = { north: 44.2, south: 27.4, east: 4.6, west: -18.4 };

/** What the map frames on load: the peninsula. The Canaries are a drag away. */
const PENINSULA: [[number, number], [number, number]] = [
  [-10.2, 35.6],
  [4.6, 44.2],
];

/** The poster stops at 10, so spots have separated by then (`clusterMaxZoomFor`). */
const MAX_ZOOM = 10;
const SPOTS_SOURCE = 'community-spots';
const SPOT_LAYERS = clusterLayerIds(SPOTS_SOURCE);
const PIN_HEIGHT_PX = 30;

// --- The brand's ink and paper, in something the style spec reads ------------

/**
 * A `global.css` token as the sheet writes it. The same read as
 * `lib/maplibre-comun.ts::token`, kept here for the reason this island keeps its
 * own dark derivation: importing that module brings MapLibre's stylesheet into
 * the head of `/` (wave 84c). The name is always written INSIDE the call, which
 * is what lets `test_web_tokens.py` find it.
 */
function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/**
 * Any CSS colour → `#rrggbb` over an opaque background, by the browser's own
 * engine on a 1×1 canvas: a style is validated against a spec that does not know
 * `oklch()`. A colour the canvas cannot read comes out MAGENTA, never «the one
 * from before» — the rule `maplibre-comun`'s `hex()` wrote down first.
 */
function flatten(color: string, background: string): string {
  const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  if (!ctx) return '#ff00ff';
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, 1, 1);
  ctx.fillStyle = '#ff00ff';
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
  return `#${[r, g, b].map((c) => c.toString(16).padStart(2, '0')).join('')}`;
}

/** Ink and paper against the theme that is set RIGHT NOW. */
function inkAndPaper(): ClusterColours {
  const paper = flatten(token('--background'), '#ffffff');
  return { paper, ink: flatten(token('--foreground'), paper) };
}

/**
 * The spots' source and layers, appended to a style. Used on the first paint
 * and on every theme swap, so the two cannot drift.
 */
// biome-ignore lint/suspicious/noExplicitAny: style JSON.
function withSpots(style: any, spots: PointCollection, colours: ClusterColours): any {
  const font = labelFont(style.layers);
  return {
    ...style,
    sources: {
      ...style.sources,
      [SPOTS_SOURCE]: clusteredSource(spots, clusterMaxZoomFor(MAX_ZOOM)),
    },
    layers: [
      ...style.layers,
      ...clusterLayers(SPOTS_SOURCE, colours, font),
      pinLayer(SPOTS_SOURCE, PIN_HEIGHT_PX),
    ],
  };
}

// --- Dark mode: derive a dark palette from the light style -------------------

function parseColor(value: string): [number, number, number, number] | null {
  const v = value.trim().toLowerCase();
  if (v === 'white') return [0, 0, 100, 1];
  if (v === 'black') return [0, 0, 0, 1];

  const hex = v.match(/^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/);
  if (hex) {
    let h = hex[1];
    if (h.length === 3)
      h = h
        .split('')
        .map((c) => c + c)
        .join('');
    const r = Number.parseInt(h.slice(0, 2), 16);
    const g = Number.parseInt(h.slice(2, 4), 16);
    const b = Number.parseInt(h.slice(4, 6), 16);
    const a = h.length === 8 ? Number.parseInt(h.slice(6, 8), 16) / 255 : 1;
    return rgbToHsl(r, g, b, a);
  }

  const rgb = v.match(
    /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/,
  );
  if (rgb)
    return rgbToHsl(Number(rgb[1]), Number(rgb[2]), Number(rgb[3]), rgb[4] ? Number(rgb[4]) : 1);

  const hsl = v.match(
    /^hsla?\(\s*([\d.]+)\s*,\s*([\d.]+)%\s*,\s*([\d.]+)%\s*(?:,\s*([\d.]+)\s*)?\)$/,
  );
  if (hsl) return [Number(hsl[1]), Number(hsl[2]), Number(hsl[3]), hsl[4] ? Number(hsl[4]) : 1];

  return null;
}

function rgbToHsl(r: number, g: number, b: number, a: number): [number, number, number, number] {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) * 60;
    else if (max === gn) h = ((bn - rn) / d + 2) * 60;
    else h = ((rn - gn) / d + 4) * 60;
  }
  return [h, s * 100, l * 100, a];
}

function darkColor(value: string): string | null {
  const parsed = parseColor(value);
  if (!parsed) return null;
  const [h, s, l, a] = parsed;
  // Invert lightness (paper white → near black), keep it off the rails at both
  // ends, and mute the little colour Positron has so water and parks read as
  // tone rather than glow against a dark page.
  const l2 = Math.min(92, Math.max(4, 100 - l));
  return `hsla(${h.toFixed(0)}, ${(s * 0.55).toFixed(1)}%, ${l2.toFixed(1)}%, ${a})`;
}

/** Colours live in `paint`; walk it and swap every colour-looking string. */
function walkPaint(node: unknown): unknown {
  if (typeof node === 'string') return darkColor(node) ?? node;
  if (Array.isArray(node)) return node.map(walkPaint);
  if (node && typeof node === 'object')
    return Object.fromEntries(Object.entries(node).map(([k, v]) => [k, walkPaint(v)]));
  return node;
}

/**
 * Positron labels in `name:latin`/`name_en`, which renders «Spain» over a map of
 * Spain. Swap any name-carrying text-field for a Spanish-first fallback chain —
 * OpenMapTiles ships `name:es` in the tiles. This is deliberately NOT localised
 * with the page: a place name is not interface copy.
 */
// biome-ignore lint/suspicious/noExplicitAny: style JSON.
function localizeLayer(layer: any): any {
  const field = layer.layout?.['text-field'];
  if (!field || !JSON.stringify(field).includes('name')) return layer;
  return {
    ...layer,
    layout: {
      ...layer.layout,
      'text-field': ['coalesce', ['get', 'name:es'], ['get', 'name:latin'], ['get', 'name']],
    },
  };
}

// biome-ignore lint/suspicious/noExplicitAny: a style JSON has no useful type here.
function themedStyle(base: any, dark: boolean): any {
  return {
    ...base,
    // biome-ignore lint/suspicious/noExplicitAny: idem.
    layers: base.layers.map((layer: any) => {
      const localized = localizeLayer(layer);
      return dark && localized.paint
        ? { ...localized, paint: walkPaint(localized.paint) }
        : localized;
    }),
  };
}

// -----------------------------------------------------------------------------

export default function CommunityMap({ copy }: { copy: HomeMapMessages }) {
  const holder = useRef<HTMLDivElement | null>(null);
  const [count, setCount] = useState(0);
  const [truncated, setTruncated] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!holder.current) return;
    let disposed = false;
    let map: MaplibreMap | null = null;
    let observer: MutationObserver | null = null;
    /** The spots once they are on the map; the theme swap carries them across. */
    let spots: PointCollection | null = null;

    (async () => {
      ensureMapStyles();

      // The style is fetched by hand so BOTH theme variants come from the one
      // download — `setStyle` with an object swaps themes without re-fetching.
      // biome-ignore lint/suspicious/noExplicitAny: style JSON.
      let base: any;
      try {
        const response = await fetch(STYLE_URL);
        if (!response.ok) throw new Error(String(response.status));
        base = await response.json();
      } catch {
        if (!disposed) setFailed(true);
        return;
      }
      if (disposed || !holder.current) return;

      map = new MaplibreMap({
        container: holder.current,
        style: themedStyle(base, isDark()),
        center: [-3.7, 40.2],
        zoom: 5,
        minZoom: 3.5,
        maxZoom: MAX_ZOOM,
        dragRotate: false,
        pitchWithRotate: false,
        cooperativeGestures: true,
        locale: {
          'CooperativeGesturesHandler.WindowsHelpText': copy.zoomWindows,
          'CooperativeGesturesHandler.MacHelpText': copy.zoomMac,
          'CooperativeGesturesHandler.MobileHelpText': copy.pan,
        },
      });
      if (import.meta.env.DEV) {
        // biome-ignore lint/suspicious/noExplicitAny: debug handle, dev only.
        (window as any).__llmap = map;
      }
      map.touchZoomRotate.disableRotation();
      map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
      map.fitBounds(PENINSULA, { animate: false, padding: 24 });
      const instance = map;
      // Registered NOW, in the same tick as the map: the style loads
      // asynchronously, so `load` cannot have fired yet.
      const loaded = new Promise<void>((resolve) => instance.once('load', () => resolve()));
      // The drawings are rasterised while the style loads, and go into it once
      // it has: an image handed to a style still loading is not guaranteed to
      // be there when it finishes.
      const pinImages = Promise.all([loaded, rasterizePins(pinImageUris())]).then(([, images]) => {
        if (!disposed) keepPinImages(instance, images);
      });

      // Theme swaps arrive as a class change on <html> (ThemeToggle). A layer,
      // unlike a DOM marker, does NOT survive `setStyle`, so the spots ride
      // across in `transformStyle` with the ink and paper of the new theme.
      observer = new MutationObserver(() => {
        const colours = inkAndPaper();
        map?.setStyle(themedStyle(base, isDark()), {
          // biome-ignore lint/suspicious/noExplicitAny: style JSON.
          transformStyle: (_previous: any, next: any) =>
            spots ? withSpots(next, spots, colours) : next,
        });
      });
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

      // One fetch, the whole country, in the COMPACT shape (issue #299). No
      // viewport re-query: this is a poster, not a browser. Since the 500-pin
      // cap went, its budget is the map route's `MAP_CEILING`, and the chip
      // says so only when the route says it was reached.
      try {
        const params = new URLSearchParams(
          Object.entries(FETCH_BBOX).map(([k, v]) => [k, String(v)]),
        );
        params.set('format', 'map');
        const response = await fetch(`/api/spots?${params}`);
        if (!response.ok) throw new Error(String(response.status));
        const answer = readMapAnswer(await response.json());
        const pins = answer.spots;
        await Promise.all([loaded, pinImages]);
        if (disposed || !map) return;

        const collection = pointCollection(
          pins,
          (pin) => [pin.lon, pin.lat],
          (pin) => ({ id: pin.slug, name: pin.name, icon: pinImageId(toneKey(pin.verdict)) }),
        );
        const added = withSpots(instance.getStyle(), collection, inkAndPaper());
        instance.addSource(SPOTS_SOURCE, added.sources[SPOTS_SOURCE]);
        for (const layer of added.layers.slice(-3)) instance.addLayer(layer);
        spots = collection;

        // A circle opens up on a click; a pin says its name on hover, as the
        // `<img title>` did. Nothing else here is clickable — it is a poster.
        const names = new Map(pins.map((pin) => [pin.slug, pin.name]));
        const hitAt = (point: { x: number; y: number }) =>
          hitOf(
            instance.queryRenderedFeatures([point.x, point.y], {
              layers: [SPOT_LAYERS.points, SPOT_LAYERS.circles],
            }),
          );
        instance.on('click', (event) => {
          const hit = hitAt(event.point);
          if (hit?.kind === 'cluster') void zoomIntoCluster(instance, SPOTS_SOURCE, hit);
        });
        instance.on('mousemove', (event) => {
          const hit = hitAt(event.point);
          const canvas = instance.getCanvas();
          canvas.style.cursor = hit?.kind === 'cluster' ? 'pointer' : '';
          canvas.title =
            hit?.kind === 'point'
              ? (names.get(hit.id) ?? '')
              : hit?.kind === 'cluster'
                ? `${hit.count} ${copy.clusterHint}`
                : '';
        });
        // «Más de N» only when the route SAYS it stopped at its ceiling; the
        // old `>= 500` read «exactly 500» as «more than 500».
        setCount(answer.capped ? answer.ceiling : pins.length);
        setTruncated(answer.capped);
      } catch {
        /* the map without its chip is still a map; the chip must not lie */
      }
    })();

    return () => {
      disposed = true;
      observer?.disconnect();
      map?.remove();
    };
  }, []);

  if (failed) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <p className="rounded-md border border-border bg-card p-4 text-sm text-muted-foreground">
          {copy.unavailable}
        </p>
      </div>
    );
  }

  return (
    <div className="absolute inset-0">
      {/* Sized, not positioned: MapLibre stamps `.maplibregl-map` on this div
          and that class sets `position: relative`, which silently beats an
          `absolute inset-0` and collapses the height to zero. */}
      <div ref={holder} className="h-full w-full" />
      {count > 0 && (
        <div className="pointer-events-none absolute bottom-6 left-4 z-10 md:left-6">
          <p className="rounded-lg border border-border bg-card/95 px-4 py-2.5 text-meta text-foreground shadow-lg backdrop-blur">
            {/* The participle agrees TOO: the singular branch used to leave
                «1 spot compartidos», which is why the two forms are two
                strings in the catalogue and not one with a plural `s`. */}
            {truncated ? copy.moreThan : ''}
            {`${count} ${count === 1 ? copy.one : copy.many}${copy.tail}`}
          </p>
        </div>
      )}
    </div>
  );
}
