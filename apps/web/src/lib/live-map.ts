// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the live map. 2D ONLY, on every size, and on purpose.
 *
 * The design drew a 2D/3D switch on the tablet; the coordinator struck it: in the
 * field what matters is the battery and how fast the screen answers, and the 3D
 * view (#292) already lives on its own screen. So this is MapLibre flat, north up
 * (rotation off, so the «N» of the scale never lies), with what the design asks:
 *
 * - the 1, 3 and 5 km rings around the point, in `--control-border`, and the OUTER
 *   ring of the traffic the screen asks for (`radius_km` of the API, 15 km today),
 *   dashed in `--info` and labelled «15 km · tráfico visible»: the owner could not
 *   tell why no aircraft showed, because nothing said the traffic is the SHOOT's
 *   only. The number is the API's, never written here;
 * - the operation's point, paper filled with an ink ring and an ink dot, and its
 *   label in reversed ink with the ceiling and the coordinates (dot decimals —
 *   coordinates are the product's one other dot);
 * - the ENAIRE zones that REACH the height in `--warn`, the ones above it dashed
 *   in `--muted-foreground`;
 * - the visible traffic in `--info`: ADS-B filled, OGN outlined (the source is
 *   told by SHAPE, never by a second colour — #304), a one-minute vector, and a
 *   label with the altitude and the age; the aircraft that triggers the alert
 *   gets a `--warn` ring and label: the traffic stays `--info`, what is an alert
 *   is `--warn`.
 *
 * Offline, the traffic DISAPPEARS (it is not frozen: an old position is a lie
 * about where an aircraft is) and the island paints «tráfico apagado desde».
 *
 * NOTAM are not drawn: `/v1/geo/airspace` publishes their Q-line limits and text
 * but no geometry, so a circle here would be invented. They speak through the
 * alerts, which name them.
 *
 * Everything drawn over the base map is a DOM marker or a GeoJSON layer painted
 * from the brand's tokens resolved at mount time (`token('--…')` with the literal
 * name, which is what `test_map_tokens` greps for).
 */

import { Map as LibreMap, Marker, ScaleControl } from 'maplibre-gl';
import { isDark } from '@/components/spots/maps';
import type { TrafficAircraft } from '@/lib/api';
import type { PackedZone } from '@/lib/live-package';
import {
  baseStyle,
  devHandle,
  hex,
  maplibreLocale,
  settle,
  settleOnLoad,
  themedStyle,
  token,
} from '@/lib/maplibre-comun';
import { glyphFor } from '@/lib/traffic';
import './live-map.css';

export interface LiveMapCopy {
  point: string;
  maxHeight: string;
  zone: string;
  approaching: string;
  ringUnit: string;
  /** «tráfico visible», after the traffic ring's «15 KM ·». */
  trafficScope: string;
  feet: string;
}

export interface LiveMapOptions {
  container: HTMLElement;
  lat: number;
  lon: number;
  maxHeightM: number | null;
  zones: PackedZone[];
  locale: string;
  copy: LiveMapCopy;
  /** Phones: short zone labels and no point label. */
  compact: boolean;
  /** How many aircraft fall out of the frame, each time it changes. */
  onOutOfFrame?: (n: number) => void;
}

export interface LiveMapHandle {
  setTraffic(
    aircraft: TrafficAircraft[],
    alerted: TrafficAircraft | null,
    ageLabel: (s: number | null) => string,
  ): void;
  /** The traffic's radius as the API serves it: draws and labels the outer ring. */
  setScope(radiusKm: number): void;
  recenter(): void;
  destroy(): void;
}

const RINGS_KM = [1, 3, 5];

/** A circle as a closed ring of `[lon, lat]`, on the sphere — enough at 5 km. */
export function circle(lat: number, lon: number, km: number, steps = 96): [number, number][] {
  const out: [number, number][] = [];
  const dLat = km / 111.32;
  const dLon = km / (111.32 * Math.cos((lat * Math.PI) / 180));
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * 2 * Math.PI;
    out.push([lon + dLon * Math.sin(a), lat + dLat * Math.cos(a)]);
  }
  return out;
}

/** Where a point lands `km` away along a track (degrees from true north). */
function along(lat: number, lon: number, trackDeg: number, km: number): [number, number] {
  const a = (trackDeg * Math.PI) / 180;
  return [
    lon + (km * Math.sin(a)) / (111.32 * Math.cos((lat * Math.PI) / 180)),
    lat + (km * Math.cos(a)) / 111.32,
  ];
}

function el(tag: string, className: string, text?: string): HTMLElement {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** The arrow of an aircraft: filled for ADS-B, outlined for OGN. Turned by its track. */
function arrowSvg(source: 'adsb' | 'ogn', category: string | null): string {
  const glyph = glyphFor(category);
  const fill = source === 'adsb' ? 'currentColor' : 'var(--background)';
  if (glyph === 'dot') {
    return `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="6" fill="${fill}" stroke="currentColor" stroke-width="2"/></svg>`;
  }
  return `<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path d="M12 2 L20 21 L12 16.5 L4 21 Z" fill="${fill}" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`;
}

function zoneReaches(z: PackedZone): boolean {
  return z.applies_at_height !== false;
}

/** The ring vertex nearest the point: where a zone's label says where its edge is. */
function nearestVertex(z: PackedZone, lat: number, lon: number): [number, number] | null {
  let best: [number, number] | null = null;
  let bestD = Number.POSITIVE_INFINITY;
  for (const ring of z.rings) {
    for (const [x, y] of ring) {
      const d = (x - lon) ** 2 + (y - lat) ** 2;
      if (d < bestD) {
        bestD = d;
        best = [x, y];
      }
    }
  }
  return best;
}

function limitText(value: number | null, reference: string | null): string {
  if (value === null) return '—';
  if (value === 0 && (reference ?? '').toUpperCase() === 'AGL') return 'SFC';
  return `${Math.round(value)} M ${reference ?? ''}`.trim();
}

export async function createLiveMap(opts: LiveMapOptions): Promise<LiveMapHandle | null> {
  const { container, lat, lon, copy } = opts;
  let base: unknown;
  try {
    base = await baseStyle();
  } catch {
    settle(container);
    return null;
  }

  const map = new LibreMap({
    container,
    style: themedStyle(base, isDark()),
    center: [lon, lat],
    zoom: 12,
    // North up, always: the scale's «N» and every «al norte» of an alert assume it.
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
    attributionControl: { compact: true },
    locale: maplibreLocale(opts.locale),
  });
  map.touchZoomRotate.disableRotation();
  map.keyboard.disableRotation();
  // The phone's map is 216 px tall: no scale (the rings say the distance), and the
  // licence attribution folded behind its «i», still one tap away.
  if (!opts.compact) {
    map.addControl(new ScaleControl({ unit: 'metric', maxWidth: 110 }), 'bottom-right');
  } else {
    map.once('load', () =>
      container
        .querySelector('.maplibregl-ctrl-attrib')
        ?.classList.remove('maplibregl-compact-show'),
    );
  }
  settleOnLoad(map, container);
  devHandle('rodando', map);

  // What the frame fits: the 5 km ring, and the traffic's ring once the API has
  // said how far the traffic reaches (`setScope`).
  let outer = circle(lat, lon, 5.3);
  const frame = (animate: boolean) => {
    let w = 180;
    let s = 90;
    let e = -180;
    let n = -90;
    for (const [x, y] of outer) {
      w = Math.min(w, x);
      e = Math.max(e, x);
      s = Math.min(s, y);
      n = Math.max(n, y);
    }
    map.fitBounds(
      [
        [w, s],
        [e, n],
      ],
      { padding: opts.compact ? 8 : 24, animate },
    );
  };
  frame(false);

  // --- the point, its label and the rings' labels: DOM, so they survive a theme ---
  const pointNode = el('div', 'live-point');
  pointNode.append(el('span', 'live-point-dot'));
  new Marker({ element: pointNode }).setLngLat([lon, lat]).addTo(map);
  if (!opts.compact) {
    const label = el('div', 'live-point-label');
    const first = [
      copy.point,
      opts.maxHeightM !== null ? `${copy.maxHeight} ${opts.maxHeightM} M` : null,
    ]
      .filter(Boolean)
      .join(' · ');
    label.append(el('span', '', first));
    label.append(
      el(
        'span',
        '',
        `${Math.abs(lat).toFixed(4)} ${lat >= 0 ? 'N' : 'S'} ${Math.abs(lon).toFixed(4)} ${lon >= 0 ? 'E' : 'W'}`,
      ),
    );
    new Marker({ element: label, anchor: 'top-left', offset: [26, 16] })
      .setLngLat([lon, lat])
      .addTo(map);
  }
  const ringLabels: HTMLElement[] = [];
  for (const km of RINGS_KM) {
    const [x, y] = circle(lat, lon, km, 4)[2]; // due south
    const node = el('span', 'live-ring-label', `${km} ${copy.ringUnit.toUpperCase()}`);
    ringLabels.push(node);
    new Marker({ element: node, anchor: 'bottom' }).setLngLat([x, y]).addTo(map);
  }
  // Zone labels, at the edge nearest the point — only for the zones that REACH the
  // height: a zone above it is drawn dashed and says nothing, or two labels pile
  // up on the same corner and neither can be read.
  for (const z of opts.zones) {
    const reaches = zoneReaches(z);
    if (!reaches) continue;
    const at = nearestVertex(z, lat, lon);
    if (!at) continue;
    const label = el('div', `live-zone-label${reaches ? '' : ' is-above'}`);
    const name = z.identifier ?? z.name ?? '';
    if (opts.compact) {
      label.append(el('span', '', copy.zone.toUpperCase()));
    } else {
      label.append(el('span', '', `${copy.zone} · ${name}`.toUpperCase()));
      label.append(
        el(
          'span',
          '',
          `${limitText(z.lower, z.lower_reference)} – ${limitText(z.upper, z.upper_reference)}`,
        ),
      );
    }
    new Marker({ element: label, anchor: 'left', offset: [8, 0] }).setLngLat(at).addTo(map);
  }

  // --- the layers painted from tokens ---------------------------------------------
  const paint = () => {
    const paper = hex(token('--background'), '#ffffff');
    const warn = hex(token('--warn'), paper);
    const info = hex(token('--info'), paper);
    const ring = hex(token('--control-border'), paper);
    const above = hex(token('--muted-foreground'), paper);

    map.addSource('live-rings', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: RINGS_KM.map((km) => ({
          type: 'Feature',
          properties: {},
          geometry: { type: 'LineString', coordinates: circle(lat, lon, km) },
        })),
      },
    });
    map.addLayer({
      id: 'live-rings',
      type: 'line',
      source: 'live-rings',
      paint: { 'line-color': ring, 'line-width': 1 },
    });

    map.addSource('live-zones', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: opts.zones.map((z) => ({
          type: 'Feature',
          properties: { reaches: zoneReaches(z) },
          geometry: { type: 'Polygon', coordinates: z.rings },
        })),
      },
    });
    map.addLayer({
      id: 'live-zones-reach',
      type: 'line',
      source: 'live-zones',
      filter: ['==', ['get', 'reaches'], true],
      paint: { 'line-color': warn, 'line-width': 2.5 },
    });
    map.addLayer({
      id: 'live-zones-above',
      type: 'line',
      source: 'live-zones',
      filter: ['==', ['get', 'reaches'], false],
      paint: { 'line-color': above, 'line-width': 1.5, 'line-dasharray': [3, 2] },
    });

    map.addSource('live-vectors', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
    });
    map.addLayer({
      id: 'live-vectors',
      type: 'line',
      source: 'live-vectors',
      paint: { 'line-color': info, 'line-width': 2 },
    });
  };
  // The traffic's ring is painted with the rest once the style is in; `setScope`
  // draws it straight away when that already happened.
  let painted = false;
  let scopeKm: number | null = null;
  let scopeLabel: Marker | null = null;
  const paintAll = () => {
    paint();
    painted = true;
    drawScope();
  };
  if (map.loaded()) paintAll();
  else map.once('load', paintAll);

  // --- the traffic ------------------------------------------------------------------
  let markers: Marker[] = [];
  let last: TrafficAircraft[] = [];

  const countOutOfFrame = () => {
    if (!opts.onOutOfFrame) return;
    const b = map.getBounds();
    opts.onOutOfFrame(last.filter((a) => !b.contains([a.lon, a.lat])).length);
  };
  map.on('moveend', countOutOfFrame);

  /**
   * A label that would run past the right edge goes to the LEFT of its aircraft,
   * and one past the bottom or top is nudged inside: «1900 FT · 7 S» half cut by
   * the frame is a figure nobody can read. Re-run after every move.
   */
  const placeLabels = () => {
    const box = container.getBoundingClientRect();
    for (const m of markers) {
      const node = m.getElement();
      const label = node.querySelector<HTMLElement>('.live-aircraft-label');
      if (!label) continue;
      const at = map.project(m.getLngLat());
      node.classList.toggle('is-left', at.x + 24 + label.offsetWidth > box.width - 8);
      const half = label.offsetHeight / 2;
      const shift =
        at.y - half < 4
          ? 4 - (at.y - half)
          : at.y + half > box.height - 4
            ? box.height - 4 - (at.y + half)
            : 0;
      label.style.marginTop = `${shift}px`;
    }
  };
  map.on('moveend', placeLabels);

  // --- the traffic's scope: the outer ring ----------------------------------------------
  function drawScope() {
    if (scopeKm === null || !painted) return;
    const data = {
      type: 'FeatureCollection' as const,
      features: [
        {
          type: 'Feature' as const,
          properties: {},
          geometry: { type: 'LineString' as const, coordinates: circle(lat, lon, scopeKm) },
        },
      ],
    };
    const source = map.getSource('live-scope') as { setData?: (d: unknown) => void } | undefined;
    if (source?.setData) {
      source.setData(data);
      return;
    }
    const paper = hex(token('--background'), '#ffffff');
    map.addSource('live-scope', { type: 'geojson', data });
    map.addLayer(
      {
        id: 'live-scope',
        type: 'line',
        source: 'live-scope',
        paint: {
          'line-color': hex(token('--info'), paper),
          'line-width': 1.5,
          'line-dasharray': [4, 3],
        },
      },
      map.getLayer('live-vectors') ? 'live-vectors' : undefined,
    );
  }

  return {
    setScope(radiusKm) {
      if (!Number.isFinite(radiusKm) || radiusKm <= 0 || radiusKm === scopeKm) return;
      const first = scopeKm === null;
      scopeKm = radiusKm;
      scopeLabel?.remove();
      // Due south like the other rings on the tablet; due NORTH on a phone, where the
      // bottom edge carries the caveat and would hide it.
      const [x, y] = circle(lat, lon, radiusKm, 4)[opts.compact ? 0 : 2];
      scopeLabel = new Marker({
        element: el(
          'span',
          'live-ring-label is-scope',
          `${radiusKm} ${copy.ringUnit.toUpperCase()} · ${copy.trafficScope.toUpperCase()}`,
        ),
        anchor: opts.compact ? 'top' : 'bottom',
      })
        .setLngLat([x, y])
        .addTo(map);
      // Framed on the traffic's ring, the 1 and 3 km labels pile up on the point:
      // the rings stay, their numbers go (the 5 km one keeps its own).
      for (const node of ringLabels.slice(0, -1)) node.hidden = true;
      outer = circle(lat, lon, radiusKm + 0.3);
      drawScope();
      if (first) frame(false);
    },
    setTraffic(aircraft, alerted, ageLabel) {
      last = aircraft;
      for (const m of markers) m.remove();
      markers = [];
      const vectors = [];
      for (const a of aircraft) {
        const isAlert = alerted !== null && a === alerted;
        const node = el('div', `live-aircraft${isAlert ? ' is-alert' : ''}`);
        const glyph = el('span', 'live-aircraft-glyph');
        glyph.innerHTML = arrowSvg(a.source, a.category);
        if (a.track_deg !== null) glyph.style.transform = `rotate(${a.track_deg}deg)`;
        node.append(glyph);
        const label = el('div', 'live-aircraft-label');
        const alt =
          a.altitude_ft === null
            ? '—'
            : `${Math.round(a.altitude_ft / 100) * 100} ${copy.feet.toUpperCase()}`;
        const trend =
          a.vertical_rate_fpm === null
            ? ''
            : a.vertical_rate_fpm > 200
              ? ' ↑'
              : a.vertical_rate_fpm < -200
                ? ' ↓'
                : '';
        // A phone's map is 216 px tall: the alerted aircraft keeps its altitude
        // and trend, and the card below carries the rest.
        const line = opts.compact
          ? `${alt}${trend}`
          : [`${alt}${trend}`, isAlert ? copy.approaching.toUpperCase() : null, ageLabel(a.age_s)]
              .filter(Boolean)
              .join(' · ');
        label.append(el('span', '', line));
        if (!opts.compact || isAlert) node.append(label);
        markers.push(new Marker({ element: node }).setLngLat([a.lon, a.lat]).addTo(map));
        if (a.track_deg !== null && a.ground_speed_kt) {
          vectors.push({
            type: 'Feature' as const,
            properties: {},
            geometry: {
              type: 'LineString' as const,
              coordinates: [
                [a.lon, a.lat],
                along(a.lat, a.lon, a.track_deg, (a.ground_speed_kt * 1.852) / 60),
              ],
            },
          });
        }
      }
      const source = map.getSource('live-vectors') as
        | { setData?: (d: unknown) => void }
        | undefined;
      source?.setData?.({ type: 'FeatureCollection', features: vectors });
      countOutOfFrame();
      // After layout, so the labels have a width to measure.
      requestAnimationFrame(placeLabels);
    },
    recenter() {
      frame(true);
    },
    destroy() {
      map.remove();
    },
  };
}
