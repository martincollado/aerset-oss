// SPDX-License-Identifier: AGPL-3.0-or-later
import { Map as LibreMap, NavigationControl, Popup } from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import type { LocationCell } from '@/components/panel/flight-stats';
import { isDark } from '@/components/spots/maps';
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

/**
 * WHERE THIS STUDIO FLIES, as clusters and as heat (issue #245, phase 4).
 *
 * ## What reaches the browser is a CELL and never a track
 *
 * The API buckets take-off points into squares of roughly a kilometre and sends
 * the centre plus a count. That is not a shortcut to save bytes — although it does
 * (CLAUDE.md measures one flight's telemetry at 1,6 MB of JSON): a panel that drew
 * the tracks would publish, on the first screen of the day, exactly where somebody
 * flies at metre resolution, and the pilot's own series is the one thing in this
 * product that only its owner and its importer may see. A count in a square
 * answers «dónde vuelo» without answering «por dónde pasé».
 *
 * So there is no track layer here and there is no `flights/{id}/telemetry` call.
 * The popup says the cell is about a kilometre across, because a dot drawn at a
 * cell's centre is otherwise read as a place.
 *
 * ## TWO SOURCES over the same data, and it is not duplication
 *
 * MapLibre's clustering REPLACES the points of a source with cluster features, so
 * a source with `cluster: true` cannot also feed a heatmap: the heat would be
 * drawn over the cluster centroids and would move as you zoom. Hence one plain
 * source for the heatmap and one clustered source for the circles, from the same
 * array. It is ~90 features on this studio's own year; the cost is a few kilobytes
 * of GeoJSON and the alternative is a heat map that lies about density.
 *
 * `clusterProperties` SUMS the flights rather than counting the features, which is
 * the whole point: a cluster of four cells with 20 flights each has to read 80 and
 * not 4.
 *
 * ## MapLibre + OpenFreeMap, like the other six maps
 *
 * Nothing new: the worker fix, the base style, the derived dark theme and the
 * library's own strings all come out of `lib/maplibre-comun.ts` (issue #212). The
 * IGN's orthophoto is deliberately NOT offered here — this map answers «dónde» and
 * not «qué hay debajo», and its attribution is a licence condition that only
 * belongs where the image is actually being looked at.
 */

interface Props {
  cells: readonly LocationCell[];
  /** The two letters the library's own controls are spoken in. */
  locale: string;
  copy: {
    heat: string;
    points: string;
    empty: string;
    /** «34 vuelos» is composed by the page; these two frame the cell itself. */
    flightOne: string;
    flightMany: string;
    cellNote: string;
  };
}

/** Peninsular centre, for the impossible case of a map with nothing to frame. */
const SPAIN = { lat: 40.3, lon: -3.7, zoom: 5 };

/** The id every source and layer of this map is registered under. */
const HEAT_SOURCE = 'flight-cells-heat';
const CLUSTER_SOURCE = 'flight-cells';

export default function FlightLocationsMap({ cells, locale, copy }: Props) {
  const holder = useRef<HTMLDivElement | null>(null);
  const map = useRef<LibreMap | null>(null);
  const [heat, setHeat] = useState(true);
  const [points, setPoints] = useState(true);

  useEffect(() => {
    const host = holder.current;
    if (!host || cells.length === 0) return;

    const features = cells.map((cell) => ({
      type: 'Feature' as const,
      properties: { flights: cell.flights },
      geometry: { type: 'Point' as const, coordinates: [cell.lon, cell.lat] },
    }));
    const collection = { type: 'FeatureCollection' as const, features };
    const busiest = cells.reduce((most, cell) => Math.max(most, cell.flights), 1);

    /**
     * The map's ink, out of the SAME tokens the rest of the screen is painted in.
     *
     * Flattened over `--background` because that is what a map tile sits on, and a
     * style is validated against the style specification, which does not know
     * `oklch()` — the conversion is `lib/maplibre-comun.ts`'s job and its header
     * explains why it goes through a 1×1 canvas. The names are written INSIDE the
     * call on purpose: that is the literal `test_web_tokens.py` looks for.
     */
    const ground = token('--background');
    const ink = hex(token('--foreground'), ground);
    const paper = hex(token('--background'), ground);
    /**
     * The heat is ONE HUE and it is `--info`, not the library's blue-to-red ramp.
     *
     * MapLibre's default goes through yellow into red, and red in this product
     * means «esto te impide volar» — `DESIGN.md` and `test_no_promises.py` both
     * rest on that. A map of where somebody flies a lot is not a warning about
     * anything, so it must not borrow the colour of one. A single hue with rising
     * density says «más» without saying «peor», which is exactly the claim.
     */
    const warm = hex(token('--info'), ground);

    let instance: LibreMap | null = null;
    let cancelled = false;

    baseStyle()
      .then((base) => {
        if (cancelled) return;
        instance = new LibreMap({
          container: host,
          style: themedStyle(base, isDark()),
          center: [SPAIN.lon, SPAIN.lat],
          zoom: SPAIN.zoom,
          locale: maplibreLocale(locale),
          attributionControl: { compact: true },
          // The panel is a scrolling page, so a wheel over the map has to scroll
          // the page and not zoom by accident. The hint is one of the nine strings
          // the locale table carries.
          cooperativeGestures: true,
        });
        map.current = instance;
        if (holder.current) settleOnLoad(instance, holder.current);
        devHandle('panel-locations', instance);
        instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');

        instance.on('load', () => {
          if (!instance) return;
          instance.addSource(HEAT_SOURCE, { type: 'geojson', data: collection });
          instance.addSource(CLUSTER_SOURCE, {
            type: 'geojson',
            data: collection,
            cluster: true,
            clusterRadius: 44,
            clusterMaxZoom: 12,
            // SUMMED and not counted. See the header.
            clusterProperties: { flights: ['+', ['get', 'flights']] },
          });

          instance.addLayer({
            id: 'cells-heat',
            type: 'heatmap',
            source: HEAT_SOURCE,
            paint: {
              // The weight is the CELL's count against the busiest one, so the
              // heat means «relative to this studio's own year» — the same
              // decision the activity map's five steps take, for the same reason.
              'heatmap-weight': ['interpolate', ['linear'], ['get', 'flights'], 0, 0, busiest, 1],
              'heatmap-color': [
                'interpolate',
                ['linear'],
                ['heatmap-density'],
                0,
                'rgba(0, 0, 0, 0)',
                0.2,
                `${warm}44`,
                0.6,
                `${warm}99`,
                1,
                warm,
              ],
              'heatmap-intensity': 1,
              // Measured on screen against this studio's own year: at the zoom a
              // whole country is framed at, a radius of 12 px puts the heat
              // UNDERNEATH the cluster circles and it cannot be seen at all — a
              // layer that is on and invisible reads as a switch that does
              // nothing. 20 px at country zoom is the smallest that still shows.
              'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 4, 20, 12, 38],
              'heatmap-opacity': 0.55,
            },
          });

          instance.addLayer({
            id: 'cells-clusters',
            type: 'circle',
            source: CLUSTER_SOURCE,
            filter: ['has', 'point_count'],
            paint: {
              'circle-color': ink,
              'circle-opacity': 0.78,
              'circle-stroke-color': paper,
              'circle-stroke-width': 1.5,
              'circle-radius': [
                'interpolate',
                ['linear'],
                ['get', 'flights'],
                1,
                12,
                busiest * 4,
                26,
              ],
            },
          });
          instance.addLayer({
            id: 'cells-cluster-count',
            type: 'symbol',
            source: CLUSTER_SOURCE,
            filter: ['has', 'point_count'],
            layout: {
              'text-field': ['number-format', ['get', 'flights'], {}],
              'text-size': 11,
              'text-font': ['Noto Sans Regular'],
            },
            paint: { 'text-color': paper, 'text-halo-color': ink, 'text-halo-width': 0.6 },
          });
          instance.addLayer({
            id: 'cells-point',
            type: 'circle',
            source: CLUSTER_SOURCE,
            filter: ['!', ['has', 'point_count']],
            paint: {
              'circle-color': ink,
              'circle-opacity': 0.78,
              'circle-stroke-color': paper,
              'circle-stroke-width': 1.5,
              'circle-radius': ['interpolate', ['linear'], ['get', 'flights'], 1, 5, busiest, 14],
            },
          });

          // Frame the year. Computed by hand instead of with `LngLatBounds`
          // because four numbers say what this does and a class does not.
          const lats = cells.map((cell) => cell.lat);
          const lons = cells.map((cell) => cell.lon);
          instance.fitBounds(
            [
              [Math.min(...lons), Math.min(...lats)],
              [Math.max(...lons), Math.max(...lats)],
            ],
            { padding: 48, maxZoom: 11, duration: 0 },
          );

          /** A cell says how many flights and how big it is. Without the second
           *  half a dot at a cell's centre reads as a place somebody took off from,
           *  which is a precision the datum does not have. */
          const tell = (event: { lngLat: { lng: number; lat: number } }, flights: number) => {
            if (!instance) return;
            new Popup({ closeButton: true, offset: 12 })
              .setLngLat(event.lngLat)
              .setText(
                `${flights} ${flights === 1 ? copy.flightOne : copy.flightMany} · ${copy.cellNote}`,
              )
              .addTo(instance);
          };
          instance.on('click', 'cells-point', (event) => {
            const flights = Number(event.features?.[0]?.properties?.flights ?? 0);
            tell(event, flights);
          });
          instance.on('click', 'cells-clusters', (event) => {
            const flights = Number(event.features?.[0]?.properties?.flights ?? 0);
            tell(event, flights);
          });
          for (const layer of ['cells-point', 'cells-clusters']) {
            instance.on('mouseenter', layer, () => {
              if (instance) instance.getCanvas().style.cursor = 'pointer';
            });
            instance.on('mouseleave', layer, () => {
              if (instance) instance.getCanvas().style.cursor = '';
            });
          }
        });
      })
      .catch(() => {
        if (holder.current) settle(holder.current);
        /* The style did not come down. The box keeps its own sentence below
           rather than showing a grey rectangle that looks like a broken map. */
      });

    return () => {
      cancelled = true;
      instance?.remove();
      map.current = null;
    };
  }, [cells, locale, copy]);

  /** The two layers are toggled and NOT rebuilt: `setLayoutProperty` on a map that
   *  already holds them, which is what `showOrthophoto` does one module over. */
  useEffect(() => {
    const instance = map.current;
    if (!instance?.getLayer?.('cells-heat')) return;
    instance.setLayoutProperty('cells-heat', 'visibility', heat ? 'visible' : 'none');
  }, [heat]);

  useEffect(() => {
    const instance = map.current;
    if (!instance?.getLayer?.('cells-point')) return;
    for (const layer of ['cells-clusters', 'cells-cluster-count', 'cells-point']) {
      instance.setLayoutProperty(layer, 'visibility', points ? 'visible' : 'none');
    }
  }, [points]);

  if (cells.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
        {copy.empty}
      </p>
    );
  }

  return (
    <div className="relative overflow-hidden rounded-lg border border-border">
      <div
        ref={holder}
        data-map-loading=""
        aria-busy="true"
        className="h-[320px] w-full sm:h-[420px]"
      />
      {/* The two switches, over the map and reachable by keyboard. They are real
          `<button>`s with `aria-pressed`, not styled `<div>`s: a control that
          cannot be tabbed to is a control half the readers do not have. */}
      <div className="absolute top-3 left-3 flex gap-1.5">
        {(
          [
            [copy.heat, heat, () => setHeat((on) => !on)],
            [copy.points, points, () => setPoints((on) => !on)],
          ] as const
        ).map(([label, on, toggle]) => (
          <button
            key={label}
            type="button"
            aria-pressed={on}
            onClick={toggle}
            className={`rounded-md border px-2 py-1 font-mono text-[11px] uppercase tracking-[0.08em] ${
              on
                ? 'border-foreground bg-foreground text-background'
                : 'border-border bg-card text-muted-foreground'
            }`}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
