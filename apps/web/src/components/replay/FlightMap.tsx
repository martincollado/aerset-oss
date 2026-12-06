// SPDX-License-Identifier: AGPL-3.0-or-later
import type { NumberLocale } from '@numbers';
import {
  type GeoJSONSource,
  Map as LibreMap,
  LngLat,
  Marker,
  NavigationControl,
} from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import LayerPanel from '@/components/replay/LayerPanel';
import type { ReplayMessages } from '@/lib/i18n/messages';
import {
  addOrthophoto,
  baseStyle,
  devHandle,
  hex,
  maplibreLocale,
  settle,
  settleOnLoad,
  showOrthophoto,
  themedStyle,
  token,
} from '@/lib/maplibre-comun';
import { RAMP_TOKENS, type RampLegend, trackColorExpression, trackRamp } from '@/lib/replay/colors';
import type { FlightContext } from '@/lib/replay/context';
import {
  boundsOf,
  dropAnchors,
  frameFor,
  gimbalCone,
  groundSlab,
  type RibbonSpec,
  ribbonSlab,
} from '@/lib/replay/geo';
import { indexAt, type ReplayModel } from '@/lib/replay/model';
import { clusterByPixels, liveMarkAt } from '@/lib/replay/photos';
import { type ReplayPlayer, throttled } from '@/lib/replay/player';
import { hasSticks } from '@/lib/replay/sticks';
import { type LayerId, LINE_PIXELS, type ReplayView } from '@/lib/replay/view';

/**
 * The theme, read the way `components/spots/maps.ts` reads it.
 *
 * It is one line and it is written again here rather than imported, on purpose:
 * `maps.ts` re-exports the difficulty vocabulary of the community, so importing
 * it from this island would drag six verdicts, their tones and their two
 * languages into a bundle that draws a flight. `maplibre-comun` takes `dark` as
 * a PARAMETER for exactly the same reason, and says so in its header.
 */
function isDark(): boolean {
  return document.documentElement.classList.contains('dark');
}

/**
 * The flight, on the terrain.
 *
 * ## THE 3D DECISION: MapLibre alone, and it was MEASURED
 *
 * The obvious way to draw a track at altitude is an elevated line, and MapLibre
 * **6.1.0 does not have one**: `line-z-offset` and `line-elevation-reference`
 * are absent from the style specification this build ships (grepped over
 * `dist/maplibre-gl-shared.mjs`, zero hits, against one hit for `terrarium` and
 * one for `raster-dem`). So the choice was a `deck.gl` `PathLayer` over the map
 * or `fill-extrusion`, which IS in this build.
 *
 * **`fill-extrusion` won, and not only on bundle size.** deck.gl's core plus
 * its layers is ~250 KB gzipped for one visual affordance, against zero bytes
 * here.
 *
 * ## THREE SHAPES AND NOT ONE, and wave 60 (#254) is why
 *
 * Until this wave there was ONE shape doing all the work: a CURTAIN from the
 * terrain up to the flight, one quad per decimated segment. Its top edge was the
 * track with its height and its foot was the ground track, so two questions were
 * answered by one shape — and on a real flight that shape is a wall. Measured on
 * the reference flight (a Mini 3 Pro, 22 m of height, 403 m travelled, 332
 * decimated segments): the aircraft hovers, so the MEDIAN segment is **7 cm**
 * long and 84 % of them are under two metres. Three hundred 22 m quads stacked
 * on one spot composite to something opaque whatever their opacity, and it
 * covers the ground line, the orthophoto and the event marks underneath.
 *
 * So the one shape is three, and each answers exactly one question:
 *
 * 1. **The RIBBON is the flight.** A very flat box at the height the log says —
 *    `fill-extrusion-base` at `height − thickness`, `fill-extrusion-height` at
 *    `height` — so from a tilted camera it reads as a ribbon in the air and from
 *    above it reads as the track. It carries the colour of the active mode and
 *    it is split at the cursor, exactly as the curtain was.
 * 2. **The DROP LINES tie it to the ground**, sampled rather than continuous:
 *    one thin vertical every `DROP_EVERY_MS` and never two within `DROP_GAP_M`
 *    of each other, which is what turns a hover into ONE line instead of sixty.
 *    Nineteen of them on the reference flight. They are neutral and they are NOT
 *    split at the cursor: they are the ruler, not the flight, and a ruler that
 *    grew while you scrubbed would make the shape of the flight look unstable.
 * 3. **The CURTAIN survives as an optional, translucent, neutral layer.** The
 *    question it answers — «high and far, or low and near» — is real; what was
 *    wrong was that it was the only answer, always on and painted in the colour
 *    of the flight. See `view.ts` for why it ships off.
 *
 * The price of all three is the same and is written down: an extrusion is
 * measured from the TERRAIN, and the heights the log carries are above the
 * TAKE-OFF point. Where the DEM has loaded, `queryTerrainElevation` closes that
 * gap once (the `settle` handler); where it has not, they are drawn as if the
 * ground were flat at the take-off elevation and the shapes are still right.
 *
 * ## The tiles, and the two attributions
 *
 * The relief is Terrain Tiles on AWS Open Data, terrarium encoding, capped at
 * z15 (~4,8 m/px), no key. Its attribution is a LICENCE CONDITION and rides in
 * the source, exactly like the IGN's: MapLibre only shows the attribution of
 * sources that are on, so turning the relief off withdraws it and turning it
 * back on brings it back. The orthophoto is the PNOA one the rest of the
 * product already draws, through `addOrthophoto`.
 *
 * ## NINE SWITCHABLE LAYERS, and the view is a PROPERTY and not state here
 *
 * Telemetry (the ribbon and the ground line), the aircraft (its symbol and the
 * camera's cone), the media (the photo marks), the events (the marks of what the
 * app said), the pilot's own trace, a simplified track, the context of #244 —
 * the UAS zones the track crossed and the protected spaces under it, with their
 * names and their published limits on the outline — and, since #254, the curtain
 * and the drop lines described above. The choice is
 * remembered per viewer and it belongs to the whole screen — the chart picker
 * reads the same document — so `ReplayScreen` owns it and hands it down. That
 * matters mechanically: **`view` is deliberately NOT a dependency of the effect
 * that builds the map.** A `setStyle` or a rebuild on a switch would drop the
 * sources, the markers' anchors and the terrain along with them; instead the
 * effect publishes an `apply` into a ref and a second effect calls it. Same
 * trade the orthophoto toggle already made in wave 55, generalised.
 *
 * ## THREE COLOURINGS, and not one geometry is rebuilt to change between them
 *
 * Start→end (the flown/pending split), by speed, by height. The trick is that
 * every slab of the ribbon and every segment of the ground line carries BOTH
 * values as properties from the moment they are built, so changing mode is two
 * `setPaintProperty` calls on a data expression — `['case', ['has', 'speed'],
 * ['interpolate', …], neutral]` — and never a `setData`. A segment that has no
 * value for the active mode is drawn in the neutral grey rather than at the low
 * end of the ramp, because «slow» and «we do not know» are different facts, and
 * the panel's legend prints that grey with its words beside the ramp.
 *
 * The curtain and the drop lines carry no values at all and are painted in one
 * neutral tone whatever the mode. That is a decision and not an omission: they
 * are the SCAFFOLDING under the flight, and a scaffold painted in the colours of
 * the data reads as more data.
 *
 * ## Nothing is rebuilt per frame
 *
 * The ribbon's slabs, the curtain's, the drop lines, the three tracks and the
 * event marks are computed ONCE. Scrubbing slices those arrays and calls
 * `setData`; the aircraft is a DOM marker, so moving it never touches the GL
 * pipeline. The whole thing is throttled to the 10 Hz the issue's budget names —
 * the eye cannot read a drone symbol faster and the map has other work to do.
 *
 * ## THE AIRCRAFT FLIES AT ITS HEIGHT, and it is still a DOM marker
 *
 * Until 2026-09-09 the symbol slid along the GROUND track while the ribbon flew
 * overhead: a marker is anchored to a place on the terrain, and MapLibre 6.1
 * has no altitude on a marker. Seen from a tilted camera that read as the
 * aircraft's shadow, and the owner said so.
 *
 * The fix keeps the marker (crisp at every zoom, rotates with the yaw, costs
 * the GL pipeline nothing) and moves its ANCHOR: `Marker.setOffset` takes screen
 * pixels, and the offset is the difference between where the map projects the
 * ground point and where it projects the same point at the flight's height —
 * `transform.locationToScreenPoint` with a `Terrain` whose one job is to answer
 * that height. It is the projection the ribbon's own extrusion is drawn with,
 * so the symbol sits ON the ribbon from any camera. The height is the ribbon's
 * height: above take-off from the log, corrected by the DEM once it has
 * answered (`settle`'s `datum`), so a hillside does not pull the two apart.
 *
 * Two things are deliberately NOT done. The offset is not cached: it depends on
 * pitch, zoom and bearing, so it is recomputed on every scrub tick and on every
 * `move`, which is one projection each and cheap. And the projection is reached
 * structurally — it is `map._camera.transform` on 6.1.0, measured, and absent
 * from the declared type — so when it is not there, or it throws, or it answers
 * a non-finite number, the offset is zero and the symbol is back on its ground
 * track: the behaviour of every release before this one, never a symbol thrown
 * off screen. Verified in the browser and not assumed: the first cut read
 * `map.transform`, compiled through a cast, and lifted nothing.
 *
 * A LIVE drop line hangs from the symbol to the ground (`DROP_LIVE`), the same
 * slab the sampled drop lines are, rebuilt per tick as one feature: it is what
 * makes a height readable against the terrain while the aircraft moves, where
 * the nineteen fixed ones only say where it was.
 */

interface Props {
  /** Whether the catalogue has a 3D model of this airframe (issue #273). */
  aircraft3dAvailable: boolean;
  model: ReplayModel;
  player: ReplayPlayer;
  copy: ReplayMessages;
  locale: string;
  /** How this reader writes numbers, for the legend of the colour ramp. */
  numbers: NumberLocale;
  view: ReplayView;
  onViewChange: (view: ReplayView) => void;
  /**
   * What ENAIRE and MITECO published over this track (issue #244), or `null` when
   * nobody has crossed the flight with them yet.
   *
   * It travels as a PROPERTY and is deliberately NOT a dependency of the effect
   * that builds the map — same trade as `view`, for the same reason: a crossing
   * that arrives, or a recompute that changes it, must not drop the sources, the
   * markers' anchors and the terrain. The building effect publishes a `drawContext`
   * into a ref and a second effect calls it.
   */
  context?: FlightContext | null;
  /** True once the pilot's own series has been deleted from the server: the
   *  layer goes, and its switch with it, without reloading the screen. */
  pilotGone?: boolean;
  /**
   * Called when the reader opens a photo mark (issue #246).
   *
   * It carries the mark's INDEX into `model.photos` and not a moment, because
   * what a click opens is the viewer, and the viewer walks the list. The map
   * moves the clock itself before calling this — the two things are one
   * gesture: somebody clicking a photograph wants the flight sitting at the
   * second it was taken when they close it.
   */
  onPhoto?: (at: number) => void;
}

const TRACK_PAST = 'replay-track-past';
const TRACK_FUTURE = 'replay-track-future';
/** The whole ground track, once and unchanging: the casing under the coloured
 *  line, and the geometry the simplified layer thins down. */
const TRACK_WHOLE = 'replay-track-whole';
/** One two-point feature per track segment, each carrying its speed and its
 *  height. Only painted when the colouring is by a value. */
const TRACK_VALUE = 'replay-track-value';
const SIMPLE = 'replay-simple';
/** The flight itself, flying at the height the log says. Split at the cursor. */
const RIBBON_PAST = 'replay-ribbon-past';
const RIBBON_FUTURE = 'replay-ribbon-future';
const CURTAIN_PAST = 'replay-curtain-past';
const CURTAIN_FUTURE = 'replay-curtain-future';
/** The thin verticals that tie the ribbon to the ground. One layer and not two:
 *  they are the ruler and they do not follow the cursor. See the header. */
const DROPS = 'replay-drops';
/** The one drop line that DOES follow the cursor: from the aircraft's symbol,
 *  at its height, down to the ground. One feature, rebuilt per tick. */
const DROP_LIVE = 'replay-drop-live';
/** Its width on the ground, the sampled drop lines' own (see `DROP_WIDTH_M`). */
const DROP_LIVE_WIDTH_M = 0.6;
const GIMBAL = 'replay-gimbal';
const PILOT = 'replay-pilot';
const EVENTS = 'replay-events';
const TERRAIN = 'replay-terrain';
/** The UAS zones the track crossed, and the protected spaces under it (#244).
 *  Two sources and not one: they are two datasets with two provenances, they are
 *  drawn differently on purpose, and one of them can arrive while the other
 *  cannot be consulted at all. */
const CONTEXT_ZONES = 'replay-context-zones';
const CONTEXT_AREAS = 'replay-context-areas';

const TERRARIUM_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';

/**
 * How far the opening frame is allowed to zoom in.
 *
 * See `settle` for the two measurements behind the number: what the old 16 cost
 * (a 132 m flight in 76 pixels) and why it does not go higher (the PNOA
 * orthophoto runs out of detail past z18).
 */
const MAX_FRAME_ZOOM = 17.5;

/** How much room a hover thumbnail needs above a mark before it flips below it:
 *  its own 80 px, its 26 px offset and a little air. */
const THUMB_CLEARANCE_PX = 112;

/** How many vertices the simplified track keeps. It answers «what shape was this
 *  flight», so it wants the route and not the corrections inside it. */
const SIMPLE_VERTICES = 140;

/** The aircraft, seen from above, pointing up the screen at yaw 0. */
function droneElement(fill: string, stroke: string): HTMLElement {
  const el = document.createElement('div');
  el.innerHTML = [
    '<svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true">',
    `<g fill="${fill}" stroke="${stroke}" stroke-width="1.6" stroke-linejoin="round">`,
    // The four arms, then the body. A triangle in the nose is what makes the
    // heading readable at 28 px, which a symmetric quad is not.
    '<circle cx="6" cy="6" r="4"/><circle cx="26" cy="6" r="4"/>',
    '<circle cx="6" cy="26" r="4"/><circle cx="26" cy="26" r="4"/>',
    '<path d="M16 3 L23 15 L16 12 L9 15 Z"/>',
    '<rect x="12" y="12" width="8" height="10" rx="2"/>',
    '</g></svg>',
  ].join('');
  el.style.lineHeight = '0';
  return el;
}

function dotElement(colour: string, size: number, title: string): HTMLElement {
  const el = document.createElement('div');
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.style.borderRadius = '9999px';
  el.style.background = colour;
  el.style.border = '2px solid rgba(255,255,255,.9)';
  el.style.boxShadow = '0 1px 3px rgba(0,0,0,.4)';
  el.title = title;
  return el;
}

/**
 * A photo mark: a small camera, deliberately NOT a dot (issue #246).
 *
 * The events are dots on a GeoJSON layer and the home and the pilot are dots as
 * DOM markers, so a fourth dot would have been a fourth colour to learn on a map
 * that already asks the reader to hold three. A camera says what it is at 18 px
 * without a legend.
 *
 * It carries its own thumbnail, hidden, shown on hover. A MapLibre `Popup` was
 * the obvious alternative and it loses twice: it re-anchors on every frame of a
 * zoom, and it would put the image in a node this code no longer owns — so
 * hiding the whole layer would have to hide the popup too, by hand.
 */
function photoElement(colour: string, casing: string, title: string): HTMLElement {
  const el = document.createElement('div');
  el.className = 'replay-photo-mark';
  el.style.position = 'relative';
  el.style.width = '20px';
  el.style.height = '20px';
  el.style.cursor = 'pointer';
  el.title = title;
  el.innerHTML = [
    `<svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true" style="display:block">`,
    `<rect x="1.2" y="4.6" width="17.6" height="12.2" rx="3" fill="${colour}" stroke="${casing}" stroke-width="1.6"/>`,
    `<path d="M6.6 4.6 L7.8 2.4 L12.2 2.4 L13.4 4.6 Z" fill="${colour}" stroke="${casing}" stroke-width="1.6" stroke-linejoin="round"/>`,
    `<circle cx="10" cy="10.7" r="3.5" fill="none" stroke="${casing}" stroke-width="1.8"/>`,
    '</svg>',
  ].join('');
  return el;
}

/**
 * The pin of the photo being taken right now, and the way back.
 *
 * A `transform` and an outline, written straight onto the element: MapLibre owns
 * that node's `transform` for POSITION, so the scale goes on the `<svg>` inside
 * it and never on the marker's own element — scaling the marker would fight the
 * camera and the pin would drift.
 */
function litPhotoMark(el: HTMLElement, colour: string): void {
  const svg = el.firstElementChild as HTMLElement | null;
  if (svg) svg.style.transform = 'scale(1.45)';
  // The accent is passed in rather than read as `currentColor`: this node
  // inherits no colour from anything, so `currentColor` would resolve to the
  // initial black and the glow would be a smudge on a dark basemap.
  el.style.filter = `drop-shadow(0 0 6px ${colour})`;
  el.style.zIndex = '2';
}

function dimPhotoMark(el: HTMLElement): void {
  const svg = el.firstElementChild as HTMLElement | null;
  if (svg) svg.style.transform = '';
  el.style.filter = '';
  el.style.zIndex = '';
}

/** The badge a pin grows when more than one photo sits under it at this zoom. */
function groupBadge(colour: string, casing: string): HTMLElement {
  const badge = document.createElement('span');
  badge.style.position = 'absolute';
  badge.style.top = '-7px';
  badge.style.right = '-7px';
  badge.style.minWidth = '15px';
  badge.style.height = '15px';
  badge.style.padding = '0 3px';
  badge.style.borderRadius = '9999px';
  badge.style.background = casing;
  badge.style.color = colour;
  badge.style.border = `1px solid ${colour}`;
  badge.style.font = '600 10px/15px ui-monospace, monospace';
  badge.style.textAlign = 'center';
  badge.style.boxSizing = 'content-box';
  badge.hidden = true;
  return badge;
}

/**
 * The thumbnail a mark shows on hover.
 *
 * `loading="lazy"` is deliberate on a node that starts hidden: the bytes come
 * from a route with `Cache-Control: no-store`, so every one of these is a real
 * request, and a flight with four photos would otherwise fetch four JPEGs the
 * moment the map draws.
 */
function hoverThumb(url: string, casing: string): HTMLImageElement {
  const img = document.createElement('img');
  img.src = url;
  img.loading = 'lazy';
  img.alt = '';
  img.style.position = 'absolute';
  img.style.bottom = '26px';
  img.style.left = '50%';
  img.style.transform = 'translateX(-50%)';
  img.style.width = '128px';
  img.style.height = '80px';
  // Preflight sets `img { max-width: 100% }`, and 100 % of a 20 px marker is
  // 20 px: without this the thumbnail comes out as a coloured sliver, at the
  // right place and the wrong size, with nothing anywhere saying why. Found by
  // looking at the screenshot.
  img.style.maxWidth = 'none';
  img.style.objectFit = 'cover';
  img.style.borderRadius = '6px';
  img.style.border = `2px solid ${casing}`;
  img.style.boxShadow = '0 2px 10px rgba(0,0,0,.45)';
  img.style.pointerEvents = 'none';
  img.hidden = true;
  return img;
}

/**
 * The GeoJSON shapes this file writes, declared HERE.
 *
 * The global `GeoJSON` namespace comes from `@types/geojson`, which reaches this
 * project only as a transitive dependency of `maplibre-gl` — under pnpm's
 * isolated layout that puts it inside maplibre's own tree, so `astro check`
 * cannot see the namespace and `import from 'geojson'` does not resolve either.
 * Adding the types package to `package.json` to name five shapes would be a
 * dependency bought for a type. These are structurally what MapLibre's own
 * signatures ask for, which is all TypeScript needs.
 */
type Position = [number, number];

/** What a quad or a segment carries so it can be coloured by either value. The
 *  two are optional because a hole in a series is a hole (`model.ts`). */
interface ValueProps {
  speed?: number;
  height?: number;
}

/**
 * One photo mark on the map: its marker, the node the group state is written on,
 * and which marks it currently stands for.
 *
 * `group` is an OBJECT and not a plain array because the click handler closes
 * over it once, when the marker is built, and `regroup` rewrites its contents on
 * every camera settle. Closing over the array itself would freeze the grouping
 * at whatever the opening frame happened to be.
 */
interface PhotoMarker {
  /** Its index into `model.photos`, which is what the viewer opens at. */
  at: number;
  group: { members: number[] };
  element: HTMLElement;
  badge: HTMLElement;
  marker: Marker;
  /** True while another pin at this zoom is standing for this one. */
  hiddenByGroup?: boolean;
}

interface Line {
  type: 'Feature';
  properties: Record<string, never>;
  geometry: { type: 'LineString'; coordinates: Position[] };
}

interface ValueLine {
  type: 'Feature';
  properties: ValueProps;
  geometry: { type: 'LineString'; coordinates: Position[] };
}

/**
 * One extruded slab: a footprint plus the two heights it is drawn between.
 *
 * `b` and `h` are the base and the top, in metres above the take-off point, and
 * they are two properties rather than one plus a paint constant because the
 * ribbon's base MOVES with its top — the whole point is a fixed-thickness band
 * that follows the flight, so a constant base would either sink it into the
 * ground or float it above itself.
 */
interface PolygonFeature {
  type: 'Feature';
  properties: ValueProps & { b: number; h: number };
  geometry: { type: 'Polygon'; coordinates: Position[][] };
}

interface Cone {
  type: 'Feature';
  properties: Record<string, never>;
  geometry: { type: 'Polygon'; coordinates: Position[][] };
}

interface EventPoint {
  type: 'Feature';
  properties: { t: number; severity: string };
  geometry: { type: 'Point'; coordinates: Position };
}

/**
 * One enclosure of a UAS zone or of a protected space, with the words that go on
 * it (#244).
 *
 * `label` is composed in TypeScript and travels as ONE string, rather than as a
 * name plus two limits assembled by a `concat` expression: MapLibre's `concat`
 * over a property that is absent paints the string «undefined» with no error, and
 * an ENAIRE zone with no published ceiling is a normal zone. Composing here means
 * a missing half is simply not written.
 */
interface NamedPolygon {
  type: 'Feature';
  properties: { label: string };
  geometry: { type: 'Polygon'; coordinates: Position[][] };
}

interface Collection<F> {
  type: 'FeatureCollection';
  features: F[];
}

const EMPTY_NAMED: Collection<NamedPolygon> = { type: 'FeatureCollection', features: [] };

/**
 * The rings of a set of named outlines, as one feature per ENCLOSURE.
 *
 * **A ring is a polygon and never a hole**, which is the trap `LocationMap.astro`
 * writes down about the same data: a zone publishes several enclosures, and
 * folding them into one GeoJSON polygon turns the second into a hole in the first
 * — a drawing that says there is no zone there.
 *
 * The ring is closed here because ENAIRE does not always send it closed, and an
 * unclosed ring is drawn by MapLibre as whatever it feels like.
 */
function namedPolygons(
  entries: readonly { rings: number[][][]; label: string }[],
): Collection<NamedPolygon> {
  const features: NamedPolygon[] = [];
  for (const entry of entries) {
    for (const ring of entry.rings) {
      const points = ring.map(([lon, lat]) => [lon, lat] as Position);
      if (points.length < 3) continue;
      const first = points[0];
      const last = points[points.length - 1];
      if (last[0] !== first[0] || last[1] !== first[1]) points.push(first);
      features.push({
        type: 'Feature',
        properties: { label: entry.label },
        geometry: { type: 'Polygon', coordinates: [points] },
      });
    }
  }
  return { type: 'FeatureCollection', features };
}

/** «Nombre · 0 m AGL → 120 m AGL», with whatever half is missing left out. The
 *  limits arrive already assembled and legible from the source, so nothing here
 *  recomposes a figure out of three fields. */
function zoneLabel(name: string | null, lower: string | null, upper: string | null): string {
  const limits = lower && upper ? `${lower} → ${upper}` : (lower ?? upper);
  return [name, limits].filter((part) => part !== null && part !== '').join('\n');
}

function line(coordinates: Position[]): Line {
  return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates } };
}

const EMPTY_POLYGONS: Collection<PolygonFeature> = { type: 'FeatureCollection', features: [] };

/** A finite value or nothing at all: the property is left OUT rather than set to
 *  zero, so `['has', …]` can tell the two apart in the paint expression. */
function valueProps(speed: number, height: number): ValueProps {
  const out: ValueProps = {};
  if (Number.isFinite(speed)) out.speed = speed;
  if (Number.isFinite(height)) out.height = height;
  return out;
}

export default function FlightMap({
  aircraft3dAvailable,
  model,
  player,
  copy,
  locale,
  numbers,
  view,
  onViewChange,
  context = null,
  pilotGone = false,
  onPhoto,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LibreMap | null>(null);
  const [failed, setFailed] = useState(false);
  /**
   * The view, applied to the live map.
   *
   * Published by the building effect into a ref and called by the effect below,
   * which is what keeps `view` out of the map's own dependency list. `null` until
   * the style has loaded; the last view is replayed as soon as it is set, so a
   * switch flipped while the map was still loading is not lost.
   */
  const applyView = useRef<((next: ReplayView, pilotIsGone: boolean) => void) | null>(null);
  /**
   * The LATEST view and the latest state of the pilot's series, as refs.
   *
   * Refs and not dependencies, and the reason is the one the header states: the
   * effect that builds the map must not run again when a switch is flipped. The
   * ref also closes the gap the obvious version leaves — the style loads
   * asynchronously, so a reader who flips a switch while the map is still
   * arriving does it before `applyView` exists, and reading the ref at that
   * moment is what makes the click count instead of being replayed as the view
   * the screen opened with.
   */
  const latestView = useRef(view);
  latestView.current = view;
  const pilotIsGone = useRef(pilotGone);
  pilotIsGone.current = pilotGone;
  /**
   * The context, applied to the live map (#244). Same mechanism as `applyView` and
   * for the same two reasons: a crossing that arrives must not rebuild the map, and
   * a crossing that arrives BEFORE the style has loaded must not be lost — which is
   * why the ref below is read inside the `load` handler as well.
   */
  const drawContext = useRef<((next: FlightContext | null) => void) | null>(null);
  const latestContext = useRef(context);
  latestContext.current = context;
  /** Whether this flight has anything to draw for the context layer. It is state
   *  and not a ref because the LAYER PANEL reads it: a switch with nothing behind
   *  it teaches the reader that the switches do nothing. */
  const [hasContextShapes, setHasContextShapes] = useState(false);
  /** What the colouring resolved to, for the legend. Read once per mode change
   *  rather than per render: it walks the whole column. */
  const [legend, setLegend] = useState<{
    legend: RampLegend | null;
    ramp: [string, string, string] | null;
    /** The grey «no value for this mode» is drawn in, so the panel can print it
     *  beside the ramp instead of reading the token a second time. */
    neutral: string | null;
  }>({ legend: null, ramp: null, neutral: null });

  useEffect(() => {
    const host = box.current;
    if (!host) return;
    let map: LibreMap | null = null;
    let cancelled = false;
    let unsubscribe: (() => void) | null = null;
    let settled = false;

    // --- Everything the scrub needs, computed ONCE -------------------------
    const background = token('--background');
    // ONE warm accent for the aircraft and everything it has already done — the
    // symbol, the flown track, the curtain under it and the camera's cone — and
    // the muted grey for what it has not done yet. Measured by looking: a
    // near-black line over an orthophoto of a pine wood is legible and quiet to
    // the point of being missed, and this is the one thing on the map somebody
    // came to follow.
    const flown = hex(token('--warn'), background);
    const pending = hex(token('--muted-foreground'), background);
    const accent = hex(token('--warn'), background);
    const home = hex(token('--info'), background);
    const casing = hex(token('--background'), background);
    const serious = hex(token('--destructive'), background);
    /**
     * The two tints of the context (#244), and neither is a verdict.
     *
     * A UAS zone is drawn in `--destructive` at 8 % fill because that is what the
     * studio's OWN airspace map already draws it in (`LocationMap.astro`), and one
     * dataset painted two ways across a product is two datasets as far as the
     * reader is concerned. A protected space is `--ok` and DASHED, which is the
     * redundancy that keeps the two apart with no colour vision at all — the same
     * reasoning that file writes down for its out-of-reach zones.
     *
     * Neither tone says anything about the flight: what the outline means is in
     * the panel's words, with its source and its date.
     */
    const zoneTint = hex(token('--destructive'), background);
    const areaTint = hex(token('--ok'), background);
    /** The three colours of the value ramp, resolved once against the live
     *  tokens. `colors.ts` names them and does not read them — see its header. */
    const ramp = RAMP_TOKENS.map((name) => hex(token(name), background)) as [
      string,
      string,
      string,
    ];

    /**
     * The RIBBON, the CURTAIN and the DROP LINES, all built here and all ONCE.
     *
     * **Every one of them has WIDTH on the ground, and finding out why cost a
     * blank map.** A `fill-extrusion` extrudes a 2D FOOTPRINT upwards, so the
     * obvious shape — the segment written as `[a, b, b, a]` — has zero area and
     * extrudes to nothing at all: no error, no shape, just a flight that draws
     * only its ground line. `geo.ts` buffers each segment sideways and, for the
     * 84 % of them that are shorter than the ribbon is wide, gives it a minimum
     * length along a CARRIED course — see `ribbonSlab`, which is where those two
     * traps and their measurements live.
     *
     * ## The three numbers, and they were chosen by looking at the fixture
     *
     * `widthM: 2` is the top of the band this was allowed to use, because the
     * screen frames the flight at z16 where a metre is 1,74 px: at 1,5 m the
     * ribbon is under a pixel and only the ground line is left. `thicknessM:
     * 0.8` is what makes it read as a band and not as a wall from a tilted
     * camera — 22 m of flight against 0,8 m of thickness is a ratio of 27:1.
     * `minLengthM: 2.5` is a hair above the width, so a hovering aircraft leaves
     * a short bar rather than a starburst of slivers.
     *
     * **The curtain went from 4 m to 1,2 m, and that is a fix and not taste.**
     * `fill-extrusion` writes DEPTH, so a curtain wider than the ribbon occludes
     * it — and occludes the ground line under it too. Seen by turning the layer
     * on at the shipped framing: the ribbon came out chewed into fragments and
     * the ground line disappeared entirely, which is the original complaint
     * reproduced by the optional layer. Narrower than the ribbon, the flight
     * overhangs its own veil and nothing of it is hidden.
     */
    const RIBBON: RibbonSpec = { widthM: 2, thicknessM: 0.8, minLengthM: 2.5 };
    const CURTAIN_WIDTH_M = 1.2;
    const DROP_WIDTH_M = 0.6;
    /**
     * How often a drop line is allowed, in time AND on the ground.
     *
     * Both conditions, and the second is the one a hovering drone makes
     * necessary — see `dropAnchors`. Measured on the reference flight: 5 s / 5 m
     * gives **19** drop lines over 432 s and 403 m, one every ~7 m of the 132 m
     * the flight spans. At 8 s / 8 m it drops to 12, which starts to leave long
     * stretches of ribbon with nothing under them; at 3 s it turns into a fence.
     */
    const DROP_EVERY_MS = 5000;
    const DROP_GAP_M = 5;

    const ribbons: PolygonFeature[] = [];
    const veils: PolygonFeature[] = [];
    /** The course each slab was built along, kept so the drop lines can reuse
     *  it instead of recomputing a bearing from two points that may be 7 cm
     *  apart — which is noise, as `ribbonSlab` writes down. */
    const courses: number[] = [];
    let course = 0;
    for (const segment of model.curtain) {
      const slab = ribbonSlab(segment.a, segment.b, segment.h, RIBBON, course);
      course = slab.course;
      courses.push(course);
      // The value at the segment's FAR end, like its height: a segment is drawn
      // as «how the aircraft was when it got here».
      const at = indexAt(model, segment.t);
      ribbons.push({
        type: 'Feature',
        properties: {
          b: slab.base,
          h: slab.top,
          ...valueProps(model.speed[at], model.height[at]),
        },
        geometry: { type: 'Polygon', coordinates: [slab.ring] },
      });
      const veil = groundSlab(
        segment.a,
        segment.b,
        segment.h,
        CURTAIN_WIDTH_M,
        RIBBON.minLengthM,
        course,
      );
      // The veil stops at the ribbon's UNDERSIDE and not at the flight height:
      // two extrusions whose faces are coplanar fight over the depth buffer, and
      // the loser is drawn in stripes. It also reads better — the curtain hangs
      // FROM the flight rather than swallowing it.
      veils.push({
        type: 'Feature',
        properties: { b: 0, h: Math.max(0.1, slab.base) },
        geometry: { type: 'Polygon', coordinates: [veil.ring] },
      });
    }

    const dropAt = dropAnchors(
      model.curtain.map((segment) => segment.b),
      model.curtain.map((segment) => segment.t),
      DROP_EVERY_MS,
      DROP_GAP_M,
    );
    /** Rebuilt from the CURTAIN's heights rather than from the log's, so a drop
     *  line lifted by the DEM lands on the terrain like everything else. */
    const dropLines = (): Collection<PolygonFeature> => ({
      type: 'FeatureCollection',
      features: dropAt.map((at) => {
        const segment = model.curtain[at];
        // Up to the ribbon's own underside, read off the ribbon and not off the
        // veil: the veil is optional and a drop line that stopped where an
        // invisible layer stops would hang in the air for no reason.
        const slab = groundSlab(
          segment.b,
          segment.b,
          Math.max(0.1, ribbons[at].properties.b),
          DROP_WIDTH_M,
          DROP_WIDTH_M,
          courses[at],
        );
        return {
          type: 'Feature' as const,
          properties: { b: 0, h: slab.top },
          geometry: { type: 'Polygon' as const, coordinates: [slab.ring] },
        };
      }),
    });

    const sliceOf = (source: PolygonFeature[], from: number, to: number) =>
      ({
        type: 'FeatureCollection',
        features: source.slice(from, to),
      }) as Collection<PolygonFeature>;

    /** The ground line cut into one feature per segment, each carrying its two
     *  values. Built once; the mode only changes the paint. */
    const valueSegments: Collection<ValueLine> = {
      type: 'FeatureCollection',
      features: model.track.slice(1).map((point, at) => {
        const source = model.trackSource[at + 1];
        return {
          type: 'Feature' as const,
          properties: valueProps(model.speed[source], model.height[source]),
          geometry: {
            type: 'LineString' as const,
            coordinates: [model.track[at], point] as Position[],
          },
        };
      }),
    };

    /** The route, thinned to its shape. */
    const simpleStride = Math.max(1, Math.ceil(model.track.length / SIMPLE_VERTICES));
    const simpleTrack = model.track.filter((_, at) => at % simpleStride === 0);
    if (simpleTrack[simpleTrack.length - 1] !== model.track[model.track.length - 1]) {
      simpleTrack.push(model.track[model.track.length - 1]);
    }

    /**
     * Where each event happened, as points.
     *
     * A GeoJSON layer and not one DOM marker each, which is the shape wave 55
     * used for the photos: a flight can carry a few hundred mode changes and
     * warnings, and three hundred absolutely positioned `<div>`s over a map is a
     * scroll that stutters. The click is one handler on the layer.
     */
    const eventPoints: Collection<EventPoint> = {
      type: 'FeatureCollection',
      features: model.events.flatMap((event) => {
        const at = indexAt(model, event.t_ms);
        const lon = model.lon[at];
        const lat = model.lat[at];
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) return [];
        return [
          {
            type: 'Feature' as const,
            properties: { t: event.t_ms, severity: String(event.severity) },
            geometry: { type: 'Point' as const, coordinates: [lon, lat] as Position },
          },
        ];
      }),
    };

    /** The decimated track vertex at or before a moment. */
    const trackIndexAt = (tMs: number): number => {
      const t = model.trackT;
      let lo = 0;
      let hi = t.length - 1;
      if (t.length === 0) return 0;
      if (tMs <= t[0]) return 0;
      if (tMs >= t[hi]) return hi;
      while (lo < hi - 1) {
        const mid = (lo + hi) >> 1;
        if (t[mid] <= tMs) lo = mid;
        else hi = mid;
      }
      return lo;
    };

    baseStyle()
      .then((base) => {
        if (cancelled) return;
        const dark = isDark();
        map = new LibreMap({
          container: host,
          style: themedStyle(base, dark),
          center: [model.lon[0], model.lat[0]],
          zoom: 15,
          // FLAT to begin with, and the tilt comes later on purpose. See the
          // `idle` handler: a camera framed at pitch 60 before the DEM has
          // arrived is framed as if the ground were at sea level, and over a
          // hillside at 645 m that puts it UNDERGROUND — a white canvas with the
          // style loaded, every layer in place and not one error anywhere.
          pitch: 0,
          bearing: 0,
          attributionControl: { compact: false },
          locale: maplibreLocale(locale),
          // The replay is read, not surveyed: dragging the map while somebody
          // scrolls the page is the classic phone annoyance.
          cooperativeGestures: true,
        });
        mapRef.current = map;
        if (box.current) settleOnLoad(map, box.current);
        map.addControl(new NavigationControl({ visualizePitch: true }), 'top-right');
        devHandle('replay', map);

        map.on('load', () => {
          const m = map;
          if (!m) return;

          m.addSource(TERRAIN, {
            type: 'raster-dem',
            tiles: [TERRARIUM_TILES],
            encoding: 'terrarium',
            tileSize: 256,
            // The tiles exist above z15 but stop adding detail there, and asking
            // for them is bytes for nothing.
            maxzoom: 15,
            attribution: copy.terrainAttribution,
          });
          m.setTerrain({ source: TERRAIN, exaggeration: 1 });
          m.setSky({ 'sky-color': dark ? '#0b1220' : '#a8c7e8', 'horizon-fog-blend': 0.6 });

          addOrthophoto(m, { visible: true });

          /* --- The context, UNDER the flight (#244) ---------------------------
           *
           * Added here and not after the track on purpose: these are the ground
           * the flight happened over, and an outline drawn on top of the flown
           * line hides the thing somebody came to follow. The LABELS go the other
           * way and are added last, because text under a 6 px track is text
           * nobody can read.
           *
           * The sources are created EMPTY and always exist, so `drawContext` is a
           * `setData` and never an `addSource`: a source added on the second
           * arrival of a crossing would need its layers added too, in the right
           * order, over a style somebody may have re-themed in between. */
          m.addSource(CONTEXT_AREAS, { type: 'geojson', data: EMPTY_NAMED });
          m.addSource(CONTEXT_ZONES, { type: 'geojson', data: EMPTY_NAMED });
          m.addLayer({
            id: `${CONTEXT_AREAS}-fill`,
            type: 'fill',
            source: CONTEXT_AREAS,
            paint: { 'fill-color': areaTint, 'fill-opacity': 0.06 },
          });
          m.addLayer({
            id: `${CONTEXT_AREAS}-line`,
            type: 'line',
            source: CONTEXT_AREAS,
            paint: {
              'line-color': areaTint,
              'line-width': 1.6,
              'line-opacity': 0.9,
              'line-dasharray': [3, 2],
            },
          });
          m.addLayer({
            id: `${CONTEXT_ZONES}-fill`,
            type: 'fill',
            source: CONTEXT_ZONES,
            paint: { 'fill-color': zoneTint, 'fill-opacity': 0.08 },
          });
          m.addLayer({
            id: `${CONTEXT_ZONES}-line`,
            type: 'line',
            source: CONTEXT_ZONES,
            paint: { 'line-color': zoneTint, 'line-width': 2, 'line-opacity': 0.95 },
          });

          m.addSource(TRACK_FUTURE, { type: 'geojson', data: line(model.track) });
          m.addSource(TRACK_PAST, { type: 'geojson', data: line([]) });
          m.addSource(TRACK_WHOLE, { type: 'geojson', data: line(model.track) });
          m.addSource(TRACK_VALUE, { type: 'geojson', data: valueSegments });
          m.addSource(SIMPLE, { type: 'geojson', data: line(simpleTrack) });
          m.addSource(CURTAIN_FUTURE, { type: 'geojson', data: sliceOf(veils, 0, veils.length) });
          m.addSource(CURTAIN_PAST, { type: 'geojson', data: EMPTY_POLYGONS });
          m.addSource(DROPS, { type: 'geojson', data: dropLines() });
          m.addSource(RIBBON_FUTURE, {
            type: 'geojson',
            data: sliceOf(ribbons, 0, ribbons.length),
          });
          m.addSource(RIBBON_PAST, { type: 'geojson', data: EMPTY_POLYGONS });
          m.addSource(GIMBAL, { type: 'geojson', data: line([]) });
          m.addSource(EVENTS, { type: 'geojson', data: eventPoints });

          /* --- The scaffolding, UNDER the flight ------------------------------
           *
           * The curtain and the drop lines go in first and in ONE neutral tone.
           * Both of them are the answer to «high and far, or low and near», and
           * neither of them is data: painting them in the colour of the active
           * mode would double every reading of the ramp.
           *
           * **The curtain's opacity is 0,15 and it was measured rather than
           * chosen.** It is not the opacity of one quad: on the reference flight
           * three hundred of them overlap at the hover point, and alpha stacks —
           * so the number that matters is what the pile looks like, not what one
           * quad looks like. At 0,15 the orthophoto is still readable through
           * the pile; that is also why this layer ships OFF (see `view.ts`).
           */
          m.addLayer({
            id: CURTAIN_FUTURE,
            type: 'fill-extrusion',
            source: CURTAIN_FUTURE,
            layout: { visibility: 'none' },
            paint: {
              'fill-extrusion-color': pending,
              'fill-extrusion-opacity': 0.15,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          m.addLayer({
            id: CURTAIN_PAST,
            type: 'fill-extrusion',
            source: CURTAIN_PAST,
            layout: { visibility: 'none' },
            paint: {
              'fill-extrusion-color': pending,
              'fill-extrusion-opacity': 0.15,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          // Nineteen shapes instead of three hundred, so these can be nearly
          // solid without hiding anything: a drop line is meant to be FOLLOWED
          // down to the ground, and a 15 % one cannot be.
          m.addLayer({
            id: DROPS,
            type: 'fill-extrusion',
            source: DROPS,
            paint: {
              'fill-extrusion-color': pending,
              'fill-extrusion-opacity': 0.55,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          // The live one, in the aircraft's own colour: it belongs to the symbol
          // it hangs from, not to the ruler. Empty until the first tick.
          m.addSource(DROP_LIVE, {
            type: 'geojson',
            data: { type: 'FeatureCollection', features: [] },
          });
          m.addLayer({
            id: DROP_LIVE,
            type: 'fill-extrusion',
            source: DROP_LIVE,
            paint: {
              'fill-extrusion-color': accent,
              'fill-extrusion-opacity': 0.6,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          /* The camera's cone, unchanged by #254 and CHECKED against the ribbon
             rather than assumed harmless.
     
             It shares its hue with the top of the ramp — `accent` and `--warn`
             are the same token — so on a fast stretch coloured by speed the two
             are the same colour. What keeps them apart was measured by looking:
             the cone is a FLAT wash on the ground at 16 % against an extruded
             band at 95 % in the air, it is a wedge and not a line, and the only
             place it can overlap the ribbon in projection is directly under the
             aircraft. Repainting it would cost more than it buys — it belongs to
             the aircraft, whose symbol is that colour, and the two other tokens
             are already spoken for (home and pilot take `--info`). */
          m.addLayer({
            id: `${GIMBAL}-fill`,
            type: 'fill',
            source: GIMBAL,
            paint: { 'fill-color': accent, 'fill-opacity': 0.16 },
          });
          // The casing is what keeps a dark track readable over a dark
          // orthophoto and a light one over snow. Cartography, not decoration.
          m.addLayer({
            id: `${TRACK_WHOLE}-casing`,
            type: 'line',
            source: TRACK_WHOLE,
            layout: { 'line-cap': 'round', 'line-join': 'round', visibility: 'none' },
            paint: { 'line-color': casing, 'line-width': 6, 'line-opacity': 0.7 },
          });
          m.addLayer({
            id: TRACK_VALUE,
            type: 'line',
            source: TRACK_VALUE,
            layout: { 'line-cap': 'round', 'line-join': 'round', visibility: 'none' },
            paint: { 'line-color': pending, 'line-width': 3.5 },
          });
          m.addLayer({
            id: `${TRACK_FUTURE}-casing`,
            type: 'line',
            source: TRACK_FUTURE,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': casing, 'line-width': 5, 'line-opacity': 0.5 },
          });
          m.addLayer({
            id: TRACK_FUTURE,
            type: 'line',
            source: TRACK_FUTURE,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': pending, 'line-width': 2, 'line-dasharray': [2, 2] },
          });
          m.addLayer({
            id: `${TRACK_PAST}-casing`,
            type: 'line',
            source: TRACK_PAST,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': casing, 'line-width': 6, 'line-opacity': 0.7 },
          });
          m.addLayer({
            id: TRACK_PAST,
            type: 'line',
            source: TRACK_PAST,
            layout: { 'line-cap': 'round', 'line-join': 'round' },
            paint: { 'line-color': flown, 'line-width': 3.5 },
          });
          /* --- The RIBBON, above the ground line ------------------------------
           *
           * Last of the flight's own shapes on purpose: it is the one that flies,
           * so it has to draw over the line that marks its shadow. The two are
           * the same colour by design — one flight read at two heights — and what
           * tells them apart is that one has thickness and the other does not.
           */
          m.addLayer({
            id: RIBBON_FUTURE,
            type: 'fill-extrusion',
            source: RIBBON_FUTURE,
            paint: {
              'fill-extrusion-color': pending,
              'fill-extrusion-opacity': 0.55,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          m.addLayer({
            id: RIBBON_PAST,
            type: 'fill-extrusion',
            source: RIBBON_PAST,
            paint: {
              'fill-extrusion-color': flown,
              // Nearly solid: this IS the flight, and everything else on the map
              // is drawn quieter than it on purpose.
              'fill-extrusion-opacity': 0.95,
              'fill-extrusion-base': ['get', 'b'],
              'fill-extrusion-height': ['get', 'h'],
            },
          });
          // Above the two tracks: it is the shape of the route and it is what
          // somebody turns on to read it through everything else.
          m.addLayer({
            id: SIMPLE,
            type: 'line',
            source: SIMPLE,
            layout: { 'line-cap': 'round', 'line-join': 'round', visibility: 'none' },
            paint: { 'line-color': home, 'line-width': 2.5, 'line-opacity': 0.9 },
          });
          m.addLayer({
            id: EVENTS,
            type: 'circle',
            source: EVENTS,
            paint: {
              'circle-radius': 4,
              'circle-color': [
                'match',
                ['get', 'severity'],
                'serious',
                serious,
                'warning',
                accent,
                pending,
              ],
              'circle-stroke-width': 1.5,
              'circle-stroke-color': casing,
            },
          });

          /* --- The context's WORDS, on top of everything (#244) ----------------
           *
           * `Noto Sans Regular` and not the specification's default: the default
           * is `Open Sans Regular`, OpenFreeMap's glyph server does not publish
           * it, and a fontstack that 404s renders NO TEXT AT ALL with nothing said
           * anywhere — the same family of silent failure as the collapsed map
           * heights above. The three faces the style itself uses were read off
           * `styles/positron` before this line was written.
           *
           * `symbol-placement` is left at `point`, and that was MEASURED rather
           * than assumed. A zone is a POLYGON, and the obvious reading — put the
           * name along its outline — draws nothing at all: with `line-center`
           * this layer rendered **0** labels on the reference flight and with
           * `line` it rendered 3, one per tile the ring crosses, i.e. the same
           * name three times. At `point` it renders **2**, one per zone, placed
           * inside the enclosure and de-duplicated by MapLibre's own collision
           * box. Zero labels with no error anywhere is this screen's recurring
           * failure, so the number is written down.
           */
          for (const [source, tint] of [
            [CONTEXT_AREAS, areaTint],
            [CONTEXT_ZONES, zoneTint],
          ] as const) {
            m.addLayer({
              id: `${source}-label`,
              type: 'symbol',
              source,
              layout: {
                'text-field': ['get', 'label'],
                'text-font': ['Noto Sans Regular'],
                'text-size': 11,
                'text-anchor': 'center',
                'text-allow-overlap': false,
                'text-padding': 6,
                // The name and its limits arrive as ONE string with a newline in
                // it (`zoneLabel`), so the wrapping is already decided: a
                // `text-max-width` in ems would re-wrap the name and leave the
                // limits on a line of their own halfway through it.
                'text-max-width': 14,
              },
              paint: {
                'text-color': tint,
                'text-halo-color': casing,
                'text-halo-width': 1.4,
              },
            });
          }

          if (model.pilotTrack) {
            m.addSource(PILOT, { type: 'geojson', data: line(model.pilotTrack) });
            m.addLayer({
              id: PILOT,
              type: 'line',
              source: PILOT,
              paint: { 'line-color': home, 'line-width': 2, 'line-dasharray': [1, 2] },
            });
          }

          // Clicking a mark goes to that instant, which is the same promise the
          // event list makes with words.
          m.on('click', EVENTS, (event) => {
            const t = event.features?.[0]?.properties?.t;
            if (typeof t === 'number') player.seek(t);
          });
          m.on('mouseenter', EVENTS, () => {
            m.getCanvas().style.cursor = 'pointer';
          });
          m.on('mouseleave', EVENTS, () => {
            m.getCanvas().style.cursor = '';
          });

          // --- The markers ---------------------------------------------------
          const drone = new Marker({
            element: droneElement(accent, casing),
            rotationAlignment: 'map',
          })
            .setLngLat([model.lon[0], model.lat[0]])
            .addTo(m);

          /**
           * Where the aircraft is right now, in the two verticals the map uses:
           * `aboveGround` is what an extrusion at this footprint needs (metres
           * above the terrain here) and `altitude` is what a projection needs
           * (metres above the datum the transform measures from). See the
           * header, «the aircraft flies at its height».
           */
          type Aloft = { lon: number; lat: number; aboveGround: number; altitude: number };
          let aloft: Aloft | null = null;
          /**
           * The map's own projection, which is NOT in the public type. Measured
           * on 6.1.0 in the browser: the map object has no `transform` of its
           * own any more — it lives on `map._camera.transform` (and the same
           * object on `map.painter.transform`), which is what a Marker positions
           * itself with. Reached structurally, resolved on every use and guarded,
           * so a release of MapLibre that moves it again costs the lift and
           * nothing else — see `placeAloft`.
           */
          type ScreenProjection = {
            locationToScreenPoint(at: LngLat, terrain?: unknown): { x: number; y: number };
          };
          const projectionOf = (map: LibreMap): ScreenProjection | undefined => {
            const bag = map as unknown as {
              transform?: ScreenProjection;
              _camera?: { transform?: ScreenProjection };
              painter?: { transform?: ScreenProjection };
            };
            const found = bag.transform ?? bag._camera?.transform ?? bag.painter?.transform;
            return found && typeof found.locationToScreenPoint === 'function' ? found : undefined;
          };
          /** A `Terrain` whose one answer is the aircraft's altitude. */
          const liftedTo = (altitude: number): unknown => ({
            getElevationForLngLat: () => altitude,
          });
          const whereAloft = (i: number, lon: number, lat: number): Aloft => {
            const h = model.height[i];
            const above = Number.isFinite(h) ? Math.max(0, h) : 0;
            // The same correction `settle` applies to the ribbon, so the two
            // agree on a hillside: the log's height is above the TAKE-OFF, the
            // map's verticals are above the terrain HERE and above the datum.
            const datum = model.home
              ? m.queryTerrainElevation([model.home.lon, model.home.lat])
              : null;
            const there = m.queryTerrainElevation([lon, lat]);
            if (datum == null || there == null) {
              return { lon, lat, aboveGround: above, altitude: above };
            }
            return {
              lon,
              lat,
              aboveGround: Math.max(0, above + datum - there),
              altitude: above + datum,
            };
          };
          /** Lift the symbol to its height, from the camera where it stands now. */
          const placeAloft = () => {
            if (!aloft) return;
            let dx = 0;
            let dy = 0;
            try {
              const projection = projectionOf(m);
              if (projection) {
                const at = new LngLat(aloft.lon, aloft.lat);
                const ground = projection.locationToScreenPoint(at, m.terrain ?? undefined);
                const up = projection.locationToScreenPoint(at, liftedTo(aloft.altitude));
                dx = up.x - ground.x;
                dy = up.y - ground.y;
              }
            } catch {
              // The symbol stays on its ground track — every release before this
              // one — rather than being thrown somewhere by a half answer.
            }
            if (!Number.isFinite(dx) || !Number.isFinite(dy)) {
              dx = 0;
              dy = 0;
            }
            drone.setOffset([dx, dy]);
          };
          m.on('move', placeAloft);
          m.on('terrain', placeAloft);

          if (model.home) {
            new Marker({ element: dotElement(home, 12, copy.legendHome) })
              .setLngLat([model.home.lon, model.home.lat])
              .addTo(m);
          }

          const pilotMarker = model.pilot
            ? new Marker({ element: dotElement(home, 10, copy.legendPilot) })
                .setLngLat([model.pilot.lon[0], model.pilot.lat[0]])
                .addTo(m)
            : null;

          /**
           * The photo marks (issue #246), one DOM marker per placed photo.
           *
           * They are markers and not a GeoJSON layer, unlike the events, because
           * each one carries an IMAGE: a symbol layer cannot hold a thumbnail,
           * and an image loaded per feature into the style would be four fetches
           * the map cannot defer. The price is that grouping has to be done by
           * hand — see `regroup`.
           */
          const photoMarks: PhotoMarker[] = [];
          for (let at = 0; at < model.photos.length; at++) {
            const photo = model.photos[at];
            if (photo.lat === null || photo.lon === null) continue;
            const el = photoElement(accent, casing, copy.photos.markLabel);
            const badge = groupBadge(accent, casing);
            const thumb = hoverThumb(photo.url, casing);
            el.append(thumb, badge);
            /** Which marks this pin stands for, rewritten on every `regroup`. */
            const group = { members: [at] };
            el.addEventListener('mouseenter', () => {
              // ABOVE the mark, or BELOW it when there is no room above, and the
              // room is measured against the map's own box rather than the
              // window. The pane is 213 px tall at 1440x900 once the strip is in
              // (`PhotoStrip` has the number), so a mark in the upper third has
              // its thumbnail clipped by `overflow-hidden` — seen by looking at
              // the first mark of the reference flight.
              const room =
                el.getBoundingClientRect().top - m.getContainer().getBoundingClientRect().top;
              const below = room < THUMB_CLEARANCE_PX;
              thumb.style.bottom = below ? 'auto' : '26px';
              thumb.style.top = below ? '26px' : 'auto';
              thumb.hidden = false;
            });
            el.addEventListener('mouseleave', () => {
              thumb.hidden = true;
            });
            el.addEventListener('click', (event) => {
              // The map's own click handlers sit under this element, and a mark
              // that also nudged the camera would fight the gesture that opened
              // the viewer.
              event.stopPropagation();
              const first = group.members[0];
              const moment = model.photos[first].tMs;
              if (moment !== null) player.seek(moment);
              onPhoto?.(first);
            });
            photoMarks.push({
              at,
              group,
              element: el,
              badge,
              marker: new Marker({ element: el }).setLngLat([photo.lon, photo.lat]).addTo(m),
            });
          }

          /**
           * Which marks share a pin AT THIS ZOOM, recomputed when the camera
           * settles.
           *
           * Two photos taken from a hover are metres apart, which is one pixel
           * at the opening frame and forty at close range, so «are these the same
           * mark» is a question about the SCREEN — see `lib/replay/photos.ts`. The
           * leader keeps its pin and the rest are hidden, so a group never drifts
           * as the reader zooms, and the leader's badge says how many are under
           * it.
           *
           * `moveend` and not `move`: this walks the DOM, and the format keeps at
           * most a handful of photos, so paying it sixty times a second during a
           * drag would be work nobody can see.
           */
          const regroup = () => {
            if (photoMarks.length === 0) return;
            const points = photoMarks.map((mark) => m.project(mark.marker.getLngLat()));
            for (const members of clusterByPixels(points)) {
              const leader = photoMarks[members[0]];
              const indices = members.map((k) => photoMarks[k].at);
              leader.group.members = indices;
              leader.hiddenByGroup = false;
              leader.badge.hidden = members.length < 2;
              leader.badge.textContent = String(members.length);
              leader.badge.title = `${copy.photos.groupBefore}${members.length}${copy.photos.groupAfter}`;
              for (const k of members.slice(1)) {
                photoMarks[k].hiddenByGroup = true;
                photoMarks[k].group.members = [photoMarks[k].at];
              }
            }
            applyView.current?.(latestView.current, pilotIsGone.current);
          };
          m.on('moveend', regroup);

          // --- The frame ------------------------------------------------------
          //
          // Flat, and re-framed by `settle` once the ground is known. It goes
          // through the same arithmetic as that one for one reason: the two
          // framings have to agree, and `fitBounds` here against `frameFor`
          // there would move the camera on the second pass for no reason a
          // reader could see.
          const bounds = boundsOf(model.lat, model.lon);
          if (bounds) {
            const opening = frameFor(
              bounds,
              m.getCanvas().clientWidth,
              m.getCanvas().clientHeight,
              48,
              MAX_FRAME_ZOOM,
            );
            m.jumpTo({ center: opening.center, zoom: opening.zoom, pitch: 0 });
          }
          // The first grouping, once the camera is where the flight is. The
          // `moveend` above would fire anyway on the jump, and calling it here
          // is what covers the flight that produced no bounds at all.
          regroup();

          // --- The scrub -------------------------------------------------------
          /** Whether the curtain is on screen right now. Read by `paint` and
           *  written by `applyView`; see the note beside its use. */
          let curtainOn = false;
          /** Which PIN is lit right now, as an index into `photoMarks`, or -1. */
          let litPin = -1;
          /** The pin standing for a mark at this zoom — itself, or its group's
           *  leader. Linear over a handful of marks; see `photos.ts`. */
          const leaderOf = (at: number): number => {
            for (let k = 0; k < photoMarks.length; k++) {
              if (photoMarks[k].hiddenByGroup) continue;
              if (photoMarks[k].group.members.includes(at)) return k;
            }
            return -1;
          };
          const paint = (tMs: number) => {
            const i = indexAt(model, tMs);
            const k = trackIndexAt(tMs);
            const lon = model.lon[i];
            const lat = model.lat[i];
            const hasFix = Number.isFinite(lat) && Number.isFinite(lon);

            if (hasFix) {
              drone.setLngLat([lon, lat]);
              const yaw = model.yaw[i];
              if (Number.isFinite(yaw)) drone.setRotation(yaw);
              aloft = whereAloft(i, lon, lat);
              placeAloft();
              // The live drop line: the aircraft's footprint taken up to its
              // height, one feature. `groundSlab` floors the top at one metre,
              // so a landed aircraft still shows a stub and never nothing.
              const stub = groundSlab(
                [lon, lat],
                [lon, lat],
                aloft.aboveGround,
                DROP_LIVE_WIDTH_M,
                DROP_LIVE_WIDTH_M,
                Number.isFinite(yaw) ? yaw : 0,
              );
              (m.getSource(DROP_LIVE) as GeoJSONSource | undefined)?.setData({
                type: 'FeatureCollection',
                features: [
                  {
                    type: 'Feature',
                    properties: { b: 0, h: stub.top },
                    geometry: { type: 'Polygon', coordinates: [stub.ring] },
                  },
                ],
              });
            }

            const past = model.track.slice(0, k + 1);
            if (hasFix) past.push([lon, lat]);
            (m.getSource(TRACK_PAST) as GeoJSONSource | undefined)?.setData(line(past));
            const future = model.track.slice(k);
            if (hasFix) future.unshift([lon, lat]);
            (m.getSource(TRACK_FUTURE) as GeoJSONSource | undefined)?.setData(line(future));

            // The slabs are pre-built, so this is a slice of object references
            // and never a rebuild — the budget of the issue in one line. The
            // drop lines are deliberately absent: they do not follow the cursor.
            let q = 0;
            while (q < ribbons.length && model.curtain[q].t <= tMs) q++;
            (m.getSource(RIBBON_PAST) as GeoJSONSource | undefined)?.setData(
              sliceOf(ribbons, 0, q),
            );
            (m.getSource(RIBBON_FUTURE) as GeoJSONSource | undefined)?.setData(
              sliceOf(ribbons, q, ribbons.length),
            );
            // The curtain is only sliced while it is ON, and that is measured
            // rather than tidy: it ships OFF, its two sources carry the same 332
            // quads as the ribbon's, and `setData` serialises the collection to
            // the worker on every one of the ten ticks a second. Skipping it in
            // the default view halves the extrusion work of a scrub for a layer
            // nobody is looking at. Turning it on re-runs this whole handler,
            // which is what fills it in (see `applyView`).
            if (curtainOn) {
              (m.getSource(CURTAIN_PAST) as GeoJSONSource | undefined)?.setData(
                sliceOf(veils, 0, q),
              );
              (m.getSource(CURTAIN_FUTURE) as GeoJSONSource | undefined)?.setData(
                sliceOf(veils, q, veils.length),
              );
            }

            const height = model.height[i];
            const gimbalYaw = model.gimbalYaw[i];
            const gimbalPitch = model.gimbalPitch[i];
            const cone =
              hasFix && Number.isFinite(gimbalYaw) && Number.isFinite(gimbalPitch)
                ? gimbalCone(lat, lon, height, gimbalYaw, gimbalPitch)
                : [];
            const wedge: Cone | Collection<PolygonFeature> =
              cone.length > 0
                ? {
                    type: 'Feature',
                    properties: {},
                    geometry: { type: 'Polygon', coordinates: [cone] },
                  }
                : EMPTY_POLYGONS;
            (m.getSource(GIMBAL) as GeoJSONSource | undefined)?.setData(wedge);

            if (pilotMarker && model.pilot) {
              const plat = model.pilot.lat[i];
              const plon = model.pilot.lon[i];
              if (Number.isFinite(plat) && Number.isFinite(plon))
                pilotMarker.setLngLat([plon, plat]);
            }

            // THE MARK OF THE PHOTO BEING TAKEN LIGHTS UP FOR A MOMENT (#246).
            //
            // Two `style` writes on two nodes and never a re-render, which is the
            // trade the whole of this screen makes. It is the LIVE index and not
            // the mark's own: a photo hidden inside a group at this zoom lights
            // the pin that stands for it, so the reader sees something happen
            // wherever they are looking from.
            const live = liveMarkAt(model.photos, tMs);
            const pin = live < 0 ? -1 : leaderOf(live);
            if (pin !== litPin) {
              if (litPin >= 0) dimPhotoMark(photoMarks[litPin].element);
              if (pin >= 0) litPhotoMark(photoMarks[pin].element, accent);
              litPin = pin;
            }
          };

          const onTick = throttled(paint, 10);
          unsubscribe = player.subscribe(onTick);

          /**
           * The view, applied to the live map.
           *
           * Every branch is a `setLayoutProperty`, a `setPaintProperty` or a
           * `style.display` on a marker's element — never a rebuild. `getLayer`
           * is asked before each one because the pilot's layer only exists on
           * the flights that carry the series, and `setLayoutProperty` on a
           * layer that is not there throws.
           */
          const show = (ids: string[], on: boolean) => {
            for (const id of ids) {
              if (m.getLayer(id)) {
                m.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
              }
            }
          };

          applyView.current = (next: ReplayView, gone: boolean) => {
            const byValue = next.colorBy !== 'time';
            const resolved = byValue ? trackRamp(model, next.colorBy, ramp) : null;
            // Colouring by a series the log did not carry falls back to the
            // flown/pending split rather than painting one flat colour, and the
            // panel says so in words. `legend === null` is what tells it.
            const coloured = byValue && resolved !== null;
            const telemetry = next.layers.telemetry;

            show([RIBBON_PAST, RIBBON_FUTURE], telemetry);
            // The two of them hang off `telemetry` as well as their own switch:
            // scaffolding for a flight that is not drawn is scaffolding for
            // nothing.
            const showCurtain = telemetry && next.layers.curtain;
            show([CURTAIN_PAST, CURTAIN_FUTURE], showCurtain);
            // Switched ON, its two sources hold whatever the last tick that
            // bothered to fill them left there — which is nothing, on a screen
            // that opens with it off. The re-tick below is what draws it, and it
            // is one call and not a loop: `paint` is idempotent for a moment.
            const curtainWasOn = curtainOn;
            curtainOn = showCurtain;
            show([DROPS], telemetry && next.layers.drops);
            show(
              [TRACK_PAST, `${TRACK_PAST}-casing`, TRACK_FUTURE, `${TRACK_FUTURE}-casing`],
              telemetry && !coloured,
            );
            show([TRACK_VALUE, `${TRACK_WHOLE}-casing`], telemetry && coloured);
            show([SIMPLE], next.layers.simplified);
            show([`${GIMBAL}-fill`, DROP_LIVE], next.layers.aircraft);
            show([EVENTS], next.layers.events);
            show([PILOT], next.layers.pilot && !gone);
            // The seventh switch covers the six layers of the two datasets at
            // once: they are one answer to one question, and offering «zones» and
            // «protected spaces» apart would be two switches for the thing the
            // panel already lists item by item.
            show(
              [
                `${CONTEXT_ZONES}-fill`,
                `${CONTEXT_ZONES}-line`,
                `${CONTEXT_ZONES}-label`,
                `${CONTEXT_AREAS}-fill`,
                `${CONTEXT_AREAS}-line`,
                `${CONTEXT_AREAS}-label`,
              ],
              next.layers.context,
            );

            drone.getElement().style.display = next.layers.aircraft ? '' : 'none';
            for (const mark of photoMarks) {
              // Two reasons to be off and they are NOT the same: the reader
              // turned the layer off, or another pin at this zoom is standing
              // for this one. Folding them into one flag makes a group come back
              // wrong the first time the layer is switched on.
              const on = next.layers.media && !mark.hiddenByGroup;
              mark.element.style.display = on ? '' : 'none';
            }
            if (pilotMarker) {
              pilotMarker.getElement().style.display = next.layers.pilot && !gone ? '' : 'none';
            }

            /**
             * The GROUND LINE is drawn thinner than the flown track used to be,
             * and the reason is that since #254 it is no longer the flight — it
             * is the flight's shadow, and the ribbon above it is what carries
             * the height.
             *
             * «Thinner than the ribbon» cannot be promised in pixels and this is
             * the honest version of it: a ribbon is two METRES wide and a line is
             * so many PIXELS, so which one is wider depends on the zoom. Measured
             * on the reference flight, the 2 m ribbon is 1,1 px at z16 (where the
             * screen frames the flight) and 6,1 px at z18,5 (where somebody looks
             * at a manoeuvre), against a line that is 2,5 px at either. So at the
             * opening frame the line carries the track and at close range the
             * ribbon does — which is the right way round, because at the opening
             * frame the height is not readable anyway.
             */
            const px = LINE_PIXELS[next.lineWidth];
            const ground = Math.max(1.5, px.line - 1);
            // The casing comes down WITH the line and not by the same amount: at
            // the full 6 px around a 2,5 px line the halo is what the eye reads
            // and the mode's colour disappears into a white cord — measured by
            // looking at the reference flight over an orthophoto of a pine wood.
            // A pixel and a bit each side is enough to keep it off the trees.
            const halo = Math.max(ground + 2, px.casing - 1.5);
            m.setPaintProperty(TRACK_PAST, 'line-width', ground);
            m.setPaintProperty(`${TRACK_PAST}-casing`, 'line-width', halo);
            m.setPaintProperty(TRACK_VALUE, 'line-width', ground);
            m.setPaintProperty(`${TRACK_WHOLE}-casing`, 'line-width', halo);
            // The un-flown half stays thinner than the flown one at every width:
            // it is context, and drawing it as loudly as the flight would make
            // the cursor's position harder to see rather than easier.
            m.setPaintProperty(TRACK_FUTURE, 'line-width', Math.max(1, px.line - 1.5));
            m.setPaintProperty(`${TRACK_FUTURE}-casing`, 'line-width', Math.max(2, px.casing - 1));

            if (coloured && resolved && next.colorBy !== 'time') {
              const paintColor = trackColorExpression(
                next.colorBy,
                resolved.ramp.stops,
                resolved.ramp.colors,
                pending,
              );
              m.setPaintProperty(TRACK_VALUE, 'line-color', paintColor);
              m.setPaintProperty(RIBBON_PAST, 'fill-extrusion-color', paintColor);
              m.setPaintProperty(RIBBON_FUTURE, 'fill-extrusion-color', paintColor);
            } else {
              m.setPaintProperty(RIBBON_PAST, 'fill-extrusion-color', flown);
              m.setPaintProperty(RIBBON_FUTURE, 'fill-extrusion-color', pending);
            }
            // The curtain and the drop lines are NOT repainted here, in either
            // branch: they stay neutral whatever the mode. See the header.
            setLegend({
              legend: resolved?.legend ?? null,
              ramp: resolved?.ramp.colors ?? null,
              neutral: pending,
            });
            if (showCurtain && !curtainWasOn) onTick(player.time);
          };
          /**
           * The crossing, drawn onto the live map (#244).
           *
           * A `setData` on two sources that already exist, plus one piece of React
           * state so the panel knows whether the switch has anything behind it.
           * Called with the LATEST context below, for the reason `applyView` is:
           * the style loads asynchronously, so a crossing that arrived while the
           * map was still coming would otherwise be drawn only on the next change.
           */
          drawContext.current = (next: FlightContext | null) => {
            const zones = namedPolygons(
              (next?.zones.data ?? []).map((zone) => ({
                rings: zone.rings,
                label: zoneLabel(zone.name ?? zone.identifier, zone.lowerLimit, zone.upperLimit),
              })),
            );
            const areas = namedPolygons(
              (next?.protectedAreas.data ?? []).map((area) => ({
                rings: area.rings,
                // The NAME alone, and the manager stays in the panel. Who to ask is
                // the useful output (RD 1180/2018 art. 19.2), but «Consejería de
                // Desarrollo Rural, Ganadería, Pesca y Alimentación de Cantabria»
                // over an orthophoto is forty characters of label covering the
                // flight it is meant to explain.
                label: zoneLabel(area.name, null, null),
              })),
            );
            (m.getSource(CONTEXT_ZONES) as GeoJSONSource | undefined)?.setData(zones);
            (m.getSource(CONTEXT_AREAS) as GeoJSONSource | undefined)?.setData(areas);
            setHasContextShapes(zones.features.length + areas.features.length > 0);
          };
          drawContext.current(latestContext.current);

          // The view as it is RIGHT NOW, applied here and not by the effect
          // below: that one has already run by the time the style loads, when
          // there was nothing to call.
          applyView.current(latestView.current, pilotIsGone.current);

          // --- What can only be done once the GROUND is known ------------------
          //
          // Two things wait for the first `idle`, and they wait for the same
          // reason: until the DEM has answered, this map believes the world is
          // at sea level.
          //
          // 1. **The tilt.** Framed flat and then tilted, the camera is placed
          //    with the terrain already under it. Measured on the reference
          //    flight, whose ground is at 645 m: tilted from the start the map
          //    renders ZERO features; tilted after, 192.
          // 2. **The curtain.** An extrusion grows from the ground beneath it and
          //    the log measures from the take-off point, so each segment is
          //    lifted by the difference. Where the DEM says nothing the height
          //    stays as it came, which is the flat-ground reading and still the
          //    right shape.
          const settle = () => {
            if (settled) return;
            settled = true;
            /**
             * The canvas is re-measured before anything is framed against it,
             * and this line is a bug fix rather than hygiene.
             *
             * `fitBounds` works out its zoom from the container's CURRENT size,
             * and `settle` can run from `idle` before the studio's layout has
             * given this island its height — so the frame was computed against a
             * canvas of a few dozen pixels and the flight came out four times
             * too small, with nothing on screen to say so. Measured over three
             * fresh loads of the reference flight: z15,54 · z15,54 · z17,50 for
             * the same flight, the same bounds and the same window, which is a
             * RACE and not a camera. `resize()` reads the box again and the
             * three become one.
             */
            m.resize();
            if (bounds) {
              /**
               * TWO steps and not one `fitBounds({ pitch })`, and the split is
               * measured. Framing and tilting together lands the camera low and
               * close over a hillside at 645 m, and MapLibre then quietly cuts
               * the tilt to keep it out of the ground: 60 asked for, **46,2
               * delivered**, with half the canvas white. Framing FLAT and
               * tilting afterwards keeps the same centre and zoom and paints the
               * whole view — measured on the reference flight, 13 rendered
               * features against 348.
               *
               * **And since #254 the frame is `frameFor` and not `fitBounds`,
               * because `fitBounds` is not deterministic over terrain.** Same
               * bounds, same 1.180 x 360 canvas re-measured inside this handler,
               * same window, three consecutive fresh loads: **z15,54 · z15,54 ·
               * z17,50**. At 15,54 this 132 m flight is 76 pixels of a 1.180 px
               * map — the shape it is drawn with stops mattering — and there is
               * nothing on screen to say what happened. `frameFor` is Web
               * Mercator arithmetic over the same numbers and answers the same
               * thing every time; its test carries these figures.
               *
               * `MAX_FRAME_ZOOM` is 17,5 rather than the old ceiling of 16 for
               * the reason above, and no higher because the PNOA orthophoto runs
               * at about 0,25-0,5 m/px: past z18 it is upscaled blur, and this
               * map is read against the ground it is drawn on. 45 and not 60 for
               * the tilt: 46,2 is where this map's own terrain-collision clamp
               * bit, so the tilt is asked for below it and therefore holds.
               */
              const framing = frameFor(
                bounds,
                m.getCanvas().clientWidth,
                m.getCanvas().clientHeight,
                48,
                MAX_FRAME_ZOOM,
              );
              m.jumpTo({ center: framing.center, zoom: framing.zoom, pitch: 45 });
            }
            if (!model.home) return;
            const datum = m.queryTerrainElevation([model.home.lon, model.home.lat]);
            if (datum == null) return;
            let moved = false;
            for (let s = 0; s < model.curtain.length; s++) {
              const there = m.queryTerrainElevation(model.curtain[s].b);
              if (there == null) continue;
              const lifted = Math.max(1, model.curtain[s].h + datum - there);
              // Compared against the RIBBON's top, which is the flight height:
              // the veil's top is a derived number and comparing against it
              // would drift by the ribbon's thickness on the first pass.
              if (Math.abs(lifted - ribbons[s].properties.h) <= 0.5) continue;
              // The two VALUE properties ride along: rewriting `properties` to
              // the heights alone would silently strip the speed and the height
              // the colouring reads, and the ribbon would go neutral grey the
              // moment the DEM answered — a bug that only shows on a hillside.
              const top = Math.max(lifted, RIBBON.thicknessM);
              ribbons[s] = {
                ...ribbons[s],
                properties: { ...ribbons[s].properties, b: top - RIBBON.thicknessM, h: top },
              };
              veils[s] = {
                ...veils[s],
                properties: { ...veils[s].properties, h: Math.max(0.1, top - RIBBON.thicknessM) },
              };
              moved = true;
            }
            // The drop lines are rebuilt whole and not sliced, because they are
            // nineteen features and because their source is never split.
            if (moved) {
              (m.getSource(DROPS) as GeoJSONSource | undefined)?.setData(dropLines());
              // And the symbol's own height, which the DEM just corrected.
              onTick(player.time);
            }
          };

          // `idle` means «nothing left to draw», and over terrain that moment can
          // be a long way off — measured: ninety seconds on this flight without
          // it arriving once. So the timer is not a belt on the event, it is the
          // other way round: whichever comes first wins, and `settled` makes sure
          // the second one does nothing.
          m.once('idle', settle);
          window.setTimeout(settle, 2500);
        });

        // A tile that 404s is NOT a failure of this screen: the orthophoto
        // stops at the coast and the DEM has holes, and MapLibre reports both
        // through the same event. Only a style that never arrives is worth
        // saying out loud, and that is the `catch` below.
        map.on('error', (event) => {
          if (import.meta.env.DEV) console.warn('[replay] maplibre', event.error);
        });
      })
      .catch(() => {
        if (box.current) settle(box.current);
        if (!cancelled) setFailed(true);
      });

    return () => {
      cancelled = true;
      unsubscribe?.();
      applyView.current = null;
      drawContext.current = null;
      mapRef.current = null;
      map?.remove();
    };
    // `view` and `pilotGone` are deliberately absent and travel as refs: see the
    // header and `latestView`. A switch must not rebuild the map, and the effect
    // below is what carries a change in.
  }, [model, player, copy, locale, onPhoto]);

  // The six layers, the colouring and the width are applied to the LIVE map
  // rather than by rebuilding the style: a `setStyle` would drop the sources, the
  // markers' anchors and the terrain along with them.
  useEffect(() => {
    // `pilotGone` travels as an ARGUMENT and not only as a ref, so that deleting
    // the pilot's series really re-applies the view: a ref changing does not
    // re-run an effect, and the layer would stay on screen until the next click.
    applyView.current?.(view, pilotGone);
  }, [view, pilotGone]);

  // The crossing, redrawn when it arrives or when a recompute replaced it. Two
  // `setData` calls on sources that already exist: the map is never rebuilt.
  useEffect(() => {
    drawContext.current?.(context);
  }, [context]);

  useEffect(() => {
    const map = mapRef.current;
    if (map) showOrthophoto(map, view.orthophoto);
  }, [view.orthophoto]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map?.isStyleLoaded()) return;
    map.setTerrain(view.relief ? { source: TERRAIN, exaggeration: 1 } : null);
  }, [view.relief]);

  /** Which of the nine switches this flight has anything behind. */
  const available: Record<LayerId, boolean> = {
    telemetry: true,
    aircraft: true,
    // The two of #254 are built from the same segments as the ribbon, so a
    // flight that can draw a track can draw them.
    curtain: true,
    drops: true,
    media: model.photos.some((photo) => photo.lat !== null && photo.lon !== null),
    events: model.events.length > 0,
    pilot: model.pilotTrack !== null && !pilotGone,
    simplified: true,
    // Only a log that carries an attitude, and only an aircraft we have a model
    // of: a switch for a panel that cannot draw teaches that switches do nothing.
    model3d: model.hasAttitude && aircraft3dAvailable,
    // Only when the crossing actually came back with an outline. A flight over
    // open country crosses nothing, and a switch that does nothing teaches the
    // reader that the switches do nothing.
    context: hasContextShapes,
    // The tenth switch draws nothing here — it turns the two virtual sticks on
    // and off beside the live figures (#256). It is decided against the CHART
    // table because that is the only one this component has and because
    // `model.ts` already drops a column with no real value in it, so «the key is
    // there» already means «there is something in it».
    sticks: hasSticks(model.chart.series),
  };

  return (
    <div className="absolute inset-0">
      {/* Two divs on purpose: `.maplibregl-map` brings its own `position:
          relative` and beats an `absolute inset-0` in silence, leaving a canvas
          of zero height and no error anywhere. The outer one positions. */}
      <div className="absolute inset-0">
        <div ref={box} data-map-loading="" aria-busy="true" className="h-full w-full" />
      </div>

      <LayerPanel
        copy={copy}
        view={view}
        onChange={onViewChange}
        available={available}
        legend={legend.legend}
        ramp={legend.ramp}
        neutral={legend.neutral}
        locale={numbers}
      />

      {failed && (
        <p className="absolute inset-x-3 bottom-3 rounded-lg border border-border bg-card px-3 py-2 text-xs text-muted-foreground">
          {copy.brokenBody}
        </p>
      )}
    </div>
  );
}
