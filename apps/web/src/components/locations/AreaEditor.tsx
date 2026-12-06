// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatNumber, numberLocale } from '@numbers';
import { Map as LibreMap, Marker as LibreMarker, NavigationControl } from 'maplibre-gl';
import { useCallback, useEffect, useRef, useState } from 'react';
import { isDark } from '@/components/spots/maps';
import {
  type AreaKind,
  type AreaRefusal,
  circleRing,
  closeRing,
  openRing,
  ringAreaM2,
  type Vertex,
  validateRadius,
  validateRing,
} from '@/lib/areas';
import type { LocationAreaEditorMessages } from '@/lib/i18n/messages';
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

/**
 * Draw the zone of operation: a polygon click by click, or a circle (#260).
 *
 * ## It owns the MAP and the surrounding `.astro` form owns the SUBMIT
 *
 * Exactly the contract `SpotPicker` has, and the reason is the same: an island
 * cannot contain a `<form>` (`test_island_inside_a_form.py`), so what crosses
 * the boundary are hidden inputs. Every button here is `type="button"` — a
 * `<button>` with no type inside a form IS its submit button, which is how «draw
 * a vertex» becomes «save half a polygon».
 *
 * ## No drawing library, and the measurement that decided it
 *
 * mapbox-gl-draw is the obvious dependency and it is 190 KB minified, ships its
 * own CSS, and is written against Mapbox's API rather than MapLibre's — the
 * community fork is a third package. What it buys is a general editor: holes,
 * multi-polygons, snapping, a dozen modes. What this screen needs is one ring
 * and a circle, both of which the domain already defines, so the library would
 * be the second definition of a shape whose first one is what gets stored.
 *
 * ## The circle is a PREVIEW here and a record on the server
 *
 * `circleRing` is compiled to the browser from `lib/areas.ts`, which is a copy
 * of `aerset_domain.location_areas.circle_ring` kept honest by a test that
 * reads the three constants out of this file. What is SAVED is always the
 * server's: the wire carries the centre and the radius, never the polygon this
 * draws. Two implementations of one radius would be two different circles, and
 * this is the one nobody stores.
 *
 * ## What survives with the JavaScript off
 *
 * A circle: its centre and its radius are ordinary number fields the server
 * reads. A polygon does not — the ring travels in a hidden input this island
 * writes — and that is said out loud on the screen rather than left to be
 * discovered. It is a studio screen behind a session, which is the trade this
 * repository already accepts for its other islands.
 */

interface SavedArea {
  id: string;
  name: string;
  kind: AreaKind;
  ring: number[][];
  /** `ok` · `info` · `warn` · `destructive`, decided by the ASSESSMENT and
   *  computed on the server: the island paints, it does not judge. */
  tone: AreaTone;
}

export type AreaTone = 'ok' | 'info' | 'warn' | 'destructive';

interface Props {
  /** The location's own point: where the map opens when nothing is drawn yet. */
  lat: number | null;
  lon: number | null;
  /** Every area already stored, painted underneath so a new one is drawn beside
   *  what is there and not on a blank map. */
  saved: SavedArea[];
  /** The area being edited, if any. Its outline is the starting shape. */
  editingId: string | null;
  editingKind: AreaKind;
  editingRing: number[][] | null;
  editingCentre: [number, number] | null;
  editingRadius: number | null;
  copy: LocationAreaEditorMessages;
  locale?: string;
}

/** MapLibre's zoom runs one below Google's for the same scale. */
const SPAIN = { lat: 40.1, lon: -3.7, zoom: 5 };
const DETAIL_ZOOM = 15;

const SOURCE = 'areas';
const DRAFT = 'draft';

export default function AreaEditor({
  lat,
  lon,
  saved,
  editingId,
  editingKind,
  editingRing,
  editingCentre,
  editingRadius,
  copy,
  locale = 'es',
}: Props) {
  const holder = useRef<HTMLDivElement | null>(null);
  const map = useRef<LibreMap | null>(null);
  const vertexMarkers = useRef<LibreMarker[]>([]);

  const [kind, setKind] = useState<AreaKind>(editingKind);
  const [ring, setRing] = useState<Vertex[]>(
    editingRing ? (openRing(editingRing as Vertex[]) as Vertex[]) : [],
  );
  const [centre, setCentre] = useState<[number, number] | null>(editingCentre);
  const [radius, setRadius] = useState<number>(editingRadius ?? 300);
  const [closed, setClosed] = useState<boolean>(Boolean(editingRing));
  const [satellite, setSatellite] = useState(true);
  const [failed, setFailed] = useState(false);

  /** The shape as it stands, whichever mode is on. One expression so the
   *  preview, the surface and the hidden input cannot disagree. */
  const outline: Vertex[] =
    kind === 'circle'
      ? centre
        ? circleRing(centre[1], centre[0], radius)
        : []
      : closed && ring.length >= 3
        ? closeRing(ring)
        : ring;

  const refusal: AreaRefusal | null =
    kind === 'circle'
      ? centre
        ? validateRadius(radius)
        : null
      : ring.length >= 3
        ? validateRing(ring)
        : null;

  const surface = outline.length >= 4 ? ringAreaM2(outline) : 0;

  // --- The map ---------------------------------------------------------------

  const latest = useRef({ kind, ring, closed, centre });
  useEffect(() => {
    latest.current = { kind, ring, closed, centre };
  }, [kind, ring, closed, centre]);

  const onMapClick = useCallback((lngLat: { lng: number; lat: number }) => {
    const state = latest.current;
    if (state.kind === 'circle') {
      setCentre([lngLat.lng, lngLat.lat]);
      return;
    }
    if (state.closed) return;
    const next: Vertex = [lngLat.lng, lngLat.lat];
    // Clicking the FIRST vertex closes the outline. The tolerance is in pixels
    // and not in degrees on purpose: a degree is a different distance at every
    // zoom, so a fixed one would be unusable zoomed out and impossible zoomed in.
    const first = state.ring[0];
    if (first && state.ring.length >= 3 && map.current) {
      const a = map.current.project(first as [number, number]);
      const b = map.current.project([next[0], next[1]]);
      if (Math.hypot(a.x - b.x, a.y - b.y) < 14) {
        setClosed(true);
        return;
      }
    }
    setRing([...state.ring, next]);
  }, []);

  const start = useRef({ lat, lon, ring: editingRing, centre: editingCentre });

  useEffect(() => {
    let cancelled = false;
    baseStyle()
      .then((base) => {
        if (cancelled || !holder.current) return;
        const from = start.current;
        const anchor =
          (from.ring?.[0] as [number, number] | undefined) ??
          from.centre ??
          (from.lat != null && from.lon != null ? [from.lon, from.lat] : null);
        const instance = new LibreMap({
          container: holder.current,
          style: themedStyle(base, isDark()),
          center: anchor ?? [SPAIN.lon, SPAIN.lat],
          zoom: anchor ? DETAIL_ZOOM : SPAIN.zoom,
          attributionControl: { compact: true },
          locale: maplibreLocale(locale),
        });
        map.current = instance;
        settleOnLoad(instance, holder.current);
        devHandle('areas', instance);
        instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');
        instance.on('click', (event) => onMapClick(event.lngLat));
        instance.on('load', () => {
          addOrthophoto(instance, { visible: true });
          for (const [id, opacity] of [
            [SOURCE, 0.18],
            [DRAFT, 0.3],
          ] as const) {
            instance.addSource(id, {
              type: 'geojson',
              data: { type: 'FeatureCollection', features: [] },
            });
            instance.addLayer({
              id: `${id}-fill`,
              type: 'fill',
              source: id,
              paint: { 'fill-color': ['get', 'colour'], 'fill-opacity': opacity },
            });
            instance.addLayer({
              id: `${id}-line`,
              type: 'line',
              source: id,
              paint: { 'line-color': ['get', 'colour'], 'line-width': 2 },
            });
          }
          paintSaved(instance, saved, editingId);
        });
      })
      .catch(() => {
        if (holder.current) settle(holder.current);
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      map.current?.remove();
      map.current = null;
    };
  }, [onMapClick, locale, saved, editingId]);

  // The draft outline and its handles, repainted on every change of shape.
  useEffect(() => {
    const instance = map.current;
    if (!instance?.getSource(DRAFT)) return;
    const colour = hex(token('--foreground'), token('--background'));
    const shape = outline.length >= 4 ? closeRing(outline) : [];
    // biome-ignore lint/suspicious/noExplicitAny: MapLibre's source type adds nothing here.
    (instance.getSource(DRAFT) as any).setData({
      type: 'FeatureCollection',
      features: shape.length
        ? [
            {
              type: 'Feature',
              properties: { colour },
              geometry: { type: 'Polygon', coordinates: [shape] },
            },
          ]
        : [],
    });

    for (const marker of vertexMarkers.current) marker.remove();
    vertexMarkers.current = [];
    if (kind !== 'polygon') return;
    ring.forEach((vertex, index) => {
      const element = document.createElement('button');
      element.type = 'button';
      element.className = 'll-vertex';
      element.style.cssText =
        `width:14px;height:14px;border-radius:9999px;cursor:grab;` +
        `background:${colour};border:2px solid ${hex(token('--background'), token('--background'))}`;
      const marker = new LibreMarker({ element, draggable: true })
        .setLngLat(vertex as [number, number])
        .addTo(instance);
      marker.on('dragend', () => {
        const at = marker.getLngLat();
        setRing((current) =>
          current.map((v, i) => (i === index ? ([at.lng, at.lat] as Vertex) : v)),
        );
      });
      vertexMarkers.current.push(marker);
    });
  }, [outline, ring, kind]);

  useEffect(() => {
    if (map.current) showOrthophoto(map.current, satellite);
  }, [satellite]);

  // --- What crosses to the form ---------------------------------------------

  const wireRing = kind === 'polygon' && closed ? JSON.stringify(closeRing(ring)) : '';

  return (
    <div className="area-editor">
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="ring" value={wireRing} />
      {editingId && <input type="hidden" name="area_id" value={editingId} />}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        {(['polygon', 'circle'] as const).map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => {
              setKind(option);
              setClosed(false);
            }}
            aria-pressed={kind === option}
            className={
              kind === option
                ? 'border border-foreground px-3 py-1 font-mono text-xs uppercase tracking-[0.12em]'
                : 'border border-border px-3 py-1 font-mono text-xs uppercase tracking-[0.12em] text-muted-foreground'
            }
          >
            {option === 'polygon' ? copy.drawPolygon : copy.drawCircle}
          </button>
        ))}
        <button
          type="button"
          onClick={() => setSatellite((on) => !on)}
          aria-pressed={satellite}
          className="border border-border px-3 py-1 font-mono text-xs uppercase tracking-[0.12em] text-muted-foreground"
        >
          {copy.satellite}
        </button>
      </div>

      <div className="relative h-[380px] w-full overflow-hidden border border-border">
        <div ref={holder} data-map-loading="" aria-busy="true" className="h-full w-full" />
        {failed && (
          <p className="absolute inset-0 flex items-center justify-center bg-background p-6 text-center text-sm text-muted-foreground">
            {copy.mapFailed}
          </p>
        )}
      </div>

      <p className="mt-2 font-mono text-xs text-muted-foreground">
        {kind === 'circle' ? copy.circleHelp : copy.drawHelp} {copy.touchHelp}
      </p>

      {kind === 'polygon' && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="btn-row"
            onClick={() => {
              setClosed(false);
              setRing((current) => current.slice(0, -1));
            }}
          >
            {copy.undo}
          </button>
          <button
            type="button"
            className="btn-row"
            onClick={() => {
              setRing([]);
              setClosed(false);
            }}
          >
            {copy.clear}
          </button>
          {!closed && ring.length >= 3 && (
            <button type="button" className="btn-row" onClick={() => setClosed(true)}>
              {copy.finish}
            </button>
          )}
        </div>
      )}

      {kind === 'circle' && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="radius_m">{copy.radius}</label>
            {/* `text` + `inputmode`, never `type="number"`: with a comma that
                control sends the EMPTY string, and its `min`/`max` block the
                whole form instead of this field. */}
            <input
              id="radius_m"
              name="radius_m"
              type="text"
              inputMode="decimal"
              value={String(radius)}
              onChange={(event) => setRadius(Number(event.currentTarget.value.replace(',', '.')))}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <input
              name="centre_lat"
              type="text"
              inputMode="decimal"
              placeholder="43.4623"
              value={centre ? String(centre[1]) : ''}
              onChange={(event) =>
                setCentre([centre?.[0] ?? 0, Number(event.currentTarget.value.replace(',', '.'))])
              }
            />
            <input
              name="centre_lon"
              type="text"
              inputMode="decimal"
              placeholder="-3.8099"
              value={centre ? String(centre[0]) : ''}
              onChange={(event) =>
                setCentre([Number(event.currentTarget.value.replace(',', '.')), centre?.[1] ?? 0])
              }
            />
          </div>
        </div>
      )}

      <p className="mt-3 font-mono text-xs uppercase tracking-[0.12em] text-muted-foreground">
        {copy.surface}:{' '}
        {/* Hectares, which is the unit the list beside it prints: two units for
            one magnitude on the same screen is a number nobody can compare. */}
        {surface > 0
          ? `${formatNumber(Math.round(surface / 100) / 100, numberLocale(locale))} ha`
          : '—'}
      </p>
      {refusal && (
        <p className="mt-2 border border-destructive/40 bg-destructive/5 p-3 font-mono text-sm text-destructive">
          {copy.refusals[refusal]}
        </p>
      )}
    </div>
  );
}

/** The stored areas, tinted by what the assessment made of each one. */
function paintSaved(
  // biome-ignore lint/suspicious/noExplicitAny: MapLibre's `Map` type adds nothing here.
  instance: any,
  saved: SavedArea[],
  editingId: string | null,
): void {
  const tones: Record<AreaTone, string> = {
    ok: hex(token('--ok'), token('--background')),
    info: hex(token('--info'), token('--background')),
    warn: hex(token('--warn'), token('--background')),
    destructive: hex(token('--destructive'), token('--background')),
  };
  instance.getSource(SOURCE)?.setData({
    type: 'FeatureCollection',
    features: saved
      .filter((area) => area.id !== editingId && area.ring.length >= 4)
      .map((area) => ({
        type: 'Feature',
        properties: { colour: tones[area.tone] },
        geometry: { type: 'Polygon', coordinates: [area.ring] },
      })),
  });
}
