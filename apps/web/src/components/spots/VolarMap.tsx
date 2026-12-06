// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  clusteredSource,
  clusterLayerIds,
  clusterLayers,
  hitOf,
  keepPinImages,
  labelFont,
  pinImageId,
  pinLayer,
  pointCollection,
  rasterizePins,
  zoomIntoCluster,
} from '@map-clusters';
import { Map as LibreMap, NavigationControl } from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import { isDark, pinImageUris, toneKey } from '@/components/spots/maps';
import type { FlyMapMessages } from '@/lib/i18n/messages';
import {
  baseStyle,
  devHandle,
  hex,
  maplibreLocale,
  settle,
  settleOnLoad,
  themedStyle,
  token,
  visibleBounds,
} from '@/lib/maplibre-comun';

/**
 * The wizard's map: the candidates, the searched radius and ENAIRE's zones.
 *
 * ## Why the zones are painted HERE and not in /spots
 *
 * ENAIRE already has a map of zones, it is official and it will always be more
 * up to date than us: copying it would be offering a worse version of something
 * free. In the wizard the polygon is not a query — it is the REASON a place gets
 * discarded and the reason the one ten minutes further out gets proposed. That
 * they do not do, because they have neither people's spots nor how to get there.
 *
 * ## And why only from close up
 *
 * Asking for the zones of a whole viewport is megabytes of polygons, and at low
 * zoom they look like a smear that informs of nothing. Below `ZOOM_ZONAS` they
 * are not requested and any there are get erased, which is what Martin asked
 * for: if it cannot be seen in detail, it is not painted.
 *
 * On top of that there are two more brakes, because on the other side there is a
 * third-party service: a delay after the map stops moving, and a cache per
 * rounded viewport — dragging and coming back does not ask again.
 *
 * ## MapLibre + OpenFreeMap since issue #212
 *
 * It used to be the Maps API, which is billed per LOAD. What changes is the
 * engine: the zones still come from `/api/zonas` (ENAIRE), the circle still
 * draws the searched radius and the pins are still the same drawing. Two pieces
 * had no direct equivalent and are reasoned out below: MapLibre carries no
 * geographic `Circle` —it is approximated with a polygon— and the zone polygons
 * are ONE source with two layers instead of an object per zone.
 *
 * ## The candidates are GROUPED where they crowd (issue #299)
 *
 * They used to be one DOM marker each. Now they are one clustered source
 * (`@map-clusters`), the same as the community map: a circle with a count in
 * ink on paper, the same drop once they separate, and a click on a circle zooms
 * to where it splits. The keyboard path is the candidate cards beside the map,
 * which were already the list — a pin here only jumps to its card.
 */
interface Pin {
  id: string;
  slug: string;
  name: string;
  lat: number;
  lon: number;
  difficulty: string;
  verification: string;
  rating_avg: number | null;
  rating_count: number;
  distance_km: number;
}

interface Zona {
  name: string;
  rings: number[][][];
  kind: string | null;
  lower_limit: string | null;
  upper_limit: string | null;
  message: string | null;
  updated_at: string | null;
}

/**
 * From here on zones are requested. Below this they are a useless smear.
 *
 * It is **9 and not 10** because MapLibre's zoom is offset by one against
 * Google's: there the whole world fits in a 256 px tile and here in a 512 one,
 * so the same scale on the ground is called one number less. The threshold has
 * not changed; what changed is the unit it is written in.
 */
const ZOOM_ZONAS = 9;

/** How long is waited after letting go of the map before asking ENAIRE. */
const ESPERA_MS = 450;

/**
 * What each class of zone SAYS. The colour comes from the brand, not this file.
 *
 * Painting them all alike turns the map into a red smear that does not tell
 * «pide autorización» from «entérate de esto». servAIS gives the class in `type`.
 *
 * **Until 2026-08-13 this was six hand-written hexadecimals** and the red was
 * mc-theme's rust, that is, the identity buried on 2026-08-03; it was recorded
 * as debt in `test_web_tokens.py::PENDING`. What was missing was not a `sed`:
 * the amber and the blue **had no token in the brand**, so translating only the
 * red would have left half the scale in the new identity and half in the dead
 * one. With `--warn` («aviso») and `--info` («informativo») in `global.css` the
 * whole scale comes from the same place and inverts itself with the theme.
 *
 * The limit that is inherited and has to be said: under deuteranopia the red and
 * the amber are the pair that separates worst of the three —ΔE 19,7 in light and
 * 39,7 in dark, against the 13,9 the previous hexadecimals gave—, and in THIS map
 * colour is the only signal: the zones cannot be tapped to find out what they
 * are. It improves, it is not resolved.
 */
const ZONE_CLASS: Record<string, 'prohibida' | 'aviso' | 'informativa'> = {
  PROHIBITED: 'prohibida',
  REQ_AUTHORIZATION: 'prohibida',
  RESTRICTED: 'aviso',
  REQ_NOTIFICATION: 'aviso',
  CONDITIONAL: 'aviso',
  INFORMATION: 'informativa',
};

type ColoresDeZona = Record<
  'prohibida' | 'aviso' | 'informativa' | 'otra' | 'tinta' | 'papel',
  string
>;

/**
 * The four colours, resolved against the theme that is set RIGHT NOW.
 *
 * Every token name is written INSIDE its `token(...)` and is not passed through
 * a variable: that way `test_web_tokens.py` finds them by reading the file and
 * fails if one of them stops existing in `global.css`. They are flattened onto
 * the paper because a MapLibre style does not understand `oklch()` — the 1×1
 * canvas of `maplibre-comun`, the same one the shoot's map uses.
 *
 * They are resolved ONCE, on mounting, like the style's `isDark()`: this map is
 * not re-dressed when the theme changes with it open and the two things have to
 * expire together.
 */
function coloresDeZona(): ColoresDeZona {
  const paper = hex(token('--background'), '#ffffff');
  const over = (valor: string) => hex(valor, paper);
  return {
    prohibida: over(token('--destructive')),
    aviso: over(token('--warn')),
    informativa: over(token('--info')),
    // A class servAIS does not publish today: grey, never one of the three,
    // because tinting it red or amber would assert something we do not know.
    otra: over(token('--muted-foreground')),
    // The circle of the searched radius. It was `#0d0d0d` by hand, that is,
    // nearly black in both themes: at 4% opacity over a DARK map nothing showed,
    // and that drawing is what translates «a 50 km» into a distance on the
    // ground. With the theme's ink it inverts itself.
    tinta: over(token('--foreground')),
    // The paper the clusters are filled with (issue #299): with the ink above,
    // the brand's maximum-contrast pair.
    papel: paper,
  };
}

const ZONES_SOURCE = 'zonas-enaire';
const RADIUS_SOURCE = 'radio-buscado';
const SPOTS_SOURCE = 'candidatos';
const SPOT_LAYERS = clusterLayerIds(SPOTS_SOURCE);

/**
 * The degrees a distance in km spans.
 *
 * Longitude is corrected by the cosine of the latitude; without that the circle
 * below would come out squashed horizontally, and at Spain's latitude the error
 * is 25%.
 */
const gradosLat = (km: number) => km / 111.32;
const gradosLon = (lat: number, km: number) =>
  gradosLat(km) / Math.max(0.01, Math.cos((lat * Math.PI) / 180));

/**
 * The searched area, as a polygon.
 *
 * MapLibre has no GEOGRAPHIC circle: its `circle` layer measures the radius in
 * pixels, so «50 km» would stay the same size on zooming out, which is exactly
 * the opposite of what this drawing exists to show. It is approximated with 96
 * vertices, which at this scale cannot be told from a circumference.
 */
// biome-ignore lint/suspicious/noExplicitAny: a GeoJSON has no useful type here.
function circulo(lat: number, lon: number, km: number, lados = 96): any {
  const anillo: number[][] = [];
  for (let i = 0; i <= lados; i++) {
    const a = (i / lados) * 2 * Math.PI;
    anillo.push([lon + gradosLon(lat, km) * Math.cos(a), lat + gradosLat(km) * Math.sin(a)]);
  }
  return {
    type: 'FeatureCollection',
    features: [
      { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [anillo] } },
    ],
  };
}

/** The bounds of the circle, for framing. */
function circleBounds(lat: number, lon: number, km: number): [[number, number], [number, number]] {
  return [
    [lon - gradosLon(lat, km), lat - gradosLat(km)],
    [lon + gradosLon(lat, km), lat + gradosLat(km)],
  ];
}

/** The zones as a GeoJSON collection, with their colour inside each feature. */
// biome-ignore lint/suspicious/noExplicitAny: same.
function coleccionDeZonas(lista: Zona[] | null, colores: ColoresDeZona): any {
  return {
    type: 'FeatureCollection',
    features: (lista ?? []).map((z) => ({
      type: 'Feature',
      properties: { color: colores[ZONE_CLASS[z.kind ?? ''] ?? 'otra'] },
      // servAIS already gives them as [lon, lat], which is GeoJSON's order: with
      // Google they had to be flipped and here they do not.
      geometry: { type: 'Polygon', coordinates: z.rings },
    })),
  };
}

/**
 * Dumps the zones into the source. Nothing to erase: the whole data is replaced.
 *
 * It lives OUTSIDE the component on purpose: it closes over no state, so the
 * effect that calls it can go on depending only on `zonas`.
 */
function pintarZonas(
  instance: LibreMap | null,
  lista: Zona[] | null,
  colores: ColoresDeZona | null,
) {
  if (!colores) return;
  // biome-ignore lint/suspicious/noExplicitAny: MapLibre's source type adds nothing here.
  const source = instance?.getSource?.(ZONES_SOURCE) as any;
  source?.setData?.(coleccionDeZonas(lista, colores));
}

export default function VolarMap({
  lat,
  lon,
  radiusKm,
  pins,
  copy,
  locale = 'es',
}: {
  lat: number;
  lon: number;
  radiusKm: number;
  pins: Pin[];
  /**
   * This island's words (issue #226, phase 3), handed down by the page.
   *
   * It draws pins by COLOUR only, so `toneFor` needs no language here and none
   * is passed: the tone's LABEL is painted by the card beside the map, on the
   * server. What this slice does not reach is MapLibre's own controls, which is
   * what `locale` below is for.
   */
  copy: FlyMapMessages;
  /**
   * The language MapLibre's OWN controls speak (issue #226, phase 4).
   *
   * A plain `string` and not the site's `Locale`: what receives it is
   * `maplibreLocale`, which lives in a module that imports NOTHING so the back
   * office can keep a character-identical copy of it. It defaults to the source
   * language, so a second screen that mounts this and passes nothing prints
   * exactly what it printed before the parameter existed.
   */
  locale?: string;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const map = useRef<LibreMap | null>(null);
  const cache = useRef(new Map<string, Zona[]>());
  const temporizador = useRef<number | null>(null);
  /** The last thing known, so it can be painted when the style finishes. */
  const ultimasZonas = useRef<Zona[] | null>(null);
  /** The palette, resolved on mounting: reading it needs a `document` in front. */
  const colores = useRef<ColoresDeZona | null>(null);
  const [zonas, setZonas] = useState<Zona[] | null>(null);
  const [lejos, setLejos] = useState(false);
  const [fallo, setFallo] = useState(false);

  function pedirZonas() {
    if (temporizador.current) window.clearTimeout(temporizador.current);
    temporizador.current = window.setTimeout(async () => {
      if (!map.current) return;
      const { north, south, east, west } = visibleBounds(map.current);
      // The key is rounded to two decimals: dragging a little and coming back
      // falls in the same cell and does not ask again.
      const key = [north, south, east, west].map((n) => n.toFixed(2)).join(',');
      const guardado = cache.current.get(key);
      if (guardado) {
        setZonas(guardado);
        return;
      }
      try {
        // The page's own locale travels (wave 82): this route's one refusal —
        // «zoom in to see the zones», which a wide viewport at this zoom floor
        // CAN reach — used to come back in Spanish whatever the reader was
        // looking at. It is NOT part of the cache key three lines up: the
        // payload is ENAIRE's geometry and carries no language, so keying on it
        // would halve this map's hit rate to store byte-identical answers.
        const r = await fetch(
          `/api/zonas?north=${north}&south=${south}&east=${east}&west=${west}&locale=${locale}`,
        );
        if (!r.ok) throw new Error(String(r.status));
        const d = await r.json();
        // `available:false` is «no lo sé», and is never painted as «no hay zonas»:
        // an empty map caused by a network failure is the worst lie possible here.
        if (!d.available) {
          setFallo(true);
          return;
        }
        setFallo(false);
        cache.current.set(key, d.zones);
        setZonas(d.zones);
      } catch {
        setFallo(true);
      }
    }, ESPERA_MS);
  }

  // The map is mounted ONCE. Putting `pins`, `lat` or `radiusKm` in here would
  // rebuild it whole on every change, which is the bug that has already cost
  // twice in this project.
  // biome-ignore lint/correctness/useExhaustiveDependencies: single mount, on purpose
  useEffect(() => {
    let alive = true;
    const paleta = coloresDeZona();
    colores.current = paleta;

    baseStyle()
      .then((base) => {
        if (!alive || !holder.current) return;
        const instance = new LibreMap({
          container: holder.current,
          style: themedStyle(base, isDark()),
          center: [lon, lat],
          // The zoom is adjusted right away to the requested radius; this is the start.
          zoom: 9,
          // No rotation and no tilt: the Google map had neither, and a north that
          // stops being up is a map that has to be reoriented before it can be
          // read.
          dragRotate: false,
          pitchWithRotate: false,
          // This map lives INSIDE a page that scrolls, unlike the community one,
          // so the wheel is not hijacked: it asks for Ctrl/⌘.
          cooperativeGestures: true,
          locale: maplibreLocale(locale),
          // OpenFreeMap/OpenStreetMap attribution is a licence obligation, so it
          // is painted whole and not behind an «i».
          attributionControl: { compact: false },
        });
        map.current = instance;
        settleOnLoad(instance, holder.current);
        devHandle('volar', instance);
        instance.touchZoomRotate.disableRotation();
        instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');

        // The framing is fitted to the requested radius so that «50 km» is seen,
        // not imagined.
        instance.fitBounds(circleBounds(lat, lon, radiusKm), { animate: false, padding: 24 });

        instance.on('load', async () => {
          if (!alive) return;

          // The searched area, drawn. Without this, «a 50 km» is an abstract number
          // nobody can translate into a real distance on the ground.
          instance.addSource(RADIUS_SOURCE, { type: 'geojson', data: circulo(lat, lon, radiusKm) });
          instance.addLayer({
            id: `${RADIUS_SOURCE}-relleno`,
            type: 'fill',
            source: RADIUS_SOURCE,
            paint: { 'fill-color': paleta.tinta, 'fill-opacity': 0.04 },
          });
          instance.addLayer({
            id: `${RADIUS_SOURCE}-linea`,
            type: 'line',
            source: RADIUS_SOURCE,
            paint: {
              'line-color': paleta.tinta,
              'line-opacity': 0.35,
              'line-width': 1.5,
            },
          });

          // The zones: ONE source with two layers and the colour per datum
          // (`['get','color']`). With an object per zone —as Google did— they have
          // to be created and destroyed by hand on every repaint, which is where
          // the accumulated translucent layers darkening the map came from.
          instance.addSource(ZONES_SOURCE, {
            type: 'geojson',
            data: coleccionDeZonas(null, paleta),
          });
          instance.addLayer({
            id: `${ZONES_SOURCE}-relleno`,
            type: 'fill',
            source: ZONES_SOURCE,
            paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.12 },
          });
          instance.addLayer({
            id: `${ZONES_SOURCE}-linea`,
            type: 'line',
            source: ZONES_SOURCE,
            paint: { 'line-color': ['get', 'color'], 'line-opacity': 0.7, 'line-width': 1.2 },
          });
          // The zones may have arrived before the style was ready.
          pintarZonas(instance, ultimasZonas.current, colores.current);

          // The candidates, on top of the zones: the drawings first, because a
          // symbol whose image is missing draws nothing and says nothing.
          const images = await rasterizePins(pinImageUris());
          if (!alive) return;
          keepPinImages(instance, images);
          instance.addSource(
            SPOTS_SOURCE,
            clusteredSource(
              pointCollection(
                pins,
                (pin) => [pin.lon, pin.lat],
                (pin) => ({
                  id: pin.slug,
                  name: pin.name,
                  icon: pinImageId(toneKey(pin.difficulty)),
                }),
              ),
            ),
          );
          const font = labelFont(instance.getStyle().layers);
          for (const layer of clusterLayers(
            SPOTS_SOURCE,
            { ink: paleta.tinta, paper: paleta.papel },
            font,
          )) {
            instance.addLayer(layer);
          }
          instance.addLayer(pinLayer(SPOTS_SOURCE, 34));

          const names = new Map(pins.map((pin) => [pin.slug, pin.name]));
          const hitAt = (point: { x: number; y: number }) =>
            hitOf(
              instance.queryRenderedFeatures([point.x, point.y], {
                layers: [SPOT_LAYERS.points, SPOT_LAYERS.circles],
              }),
            );
          // A pin jumps to its card, as the DOM marker did; a circle opens up.
          instance.on('click', (event) => {
            const hit = hitAt(event.point);
            if (hit?.kind === 'cluster') void zoomIntoCluster(instance, SPOTS_SOURCE, hit);
            else if (hit?.kind === 'point') window.location.hash = `spot-${hit.id}`;
          });
          instance.on('mousemove', (event) => {
            const hit = hitAt(event.point);
            const canvas = instance.getCanvas();
            canvas.style.cursor = hit ? 'pointer' : '';
            canvas.title =
              hit?.kind === 'point'
                ? (names.get(hit.id) ?? '')
                : hit?.kind === 'cluster'
                  ? `${hit.count} ${copy.clusterHint}`
                  : '';
          });
        });

        instance.on('moveend', () => {
          if (instance.getZoom() < ZOOM_ZONAS) {
            setLejos(true);
            setZonas(null);
            return;
          }
          setLejos(false);
          pedirZonas();
        });

        // The first framing does NOT fire `moveend`: the `fitBounds` runs without
        // animation and happens before anybody is listening. Without this call the
        // map started saying «Consultando zonas…» for ever until somebody moved it.
        if (instance.getZoom() < ZOOM_ZONAS) setLejos(true);
        else pedirZonas();
      })
      .catch(() => {
        // No style, no map: the placeholder must not go on promising one.
        if (holder.current) settle(holder.current);
      });

    return () => {
      alive = false;
      if (temporizador.current) window.clearTimeout(temporizador.current);
      map.current?.remove();
      map.current = null;
    };
  }, []);

  // Repaint when the zones change.
  useEffect(() => {
    ultimasZonas.current = zonas;
    pintarZonas(map.current, zonas, colores.current);
  }, [zonas]);

  return (
    <div className="absolute inset-0">
      {/* Two divs: MapLibre stamps `.maplibregl-map` on its own, which brings
          `position: relative` and silently beats an `absolute inset-0`, leaving
          the map zero tall — a blank canvas with no error at all. The outer one
          POSITIONS, the inner one only has SIZE. */}
      <div className="absolute inset-0">
        {/* `data-map-loading`: the placeholder `global.css` pulses until the
            map paints (issue #297); `settleOnLoad`/`settle` take it down. */}
        <div ref={holder} data-map-loading="" aria-busy="true" className="h-full w-full" />
      </div>

      {/* What the map is saying, in words. A map with no zones painted can mean
          three very different things and it has to say which. */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 p-4">
        <div className="pointer-events-auto inline-block rounded-lg border border-border bg-card/95 px-4 py-3 shadow-lg backdrop-blur">
          {lejos ? (
            <p className="text-meta text-muted-foreground">{copy.zoomIn}</p>
          ) : fallo ? (
            <p className="text-meta text-destructive">{copy.failed}</p>
          ) : zonas === null ? (
            <p className="text-meta text-muted-foreground">{copy.querying}</p>
          ) : zonas.length === 0 ? (
            <p className="text-meta text-muted-foreground">{copy.none}</p>
          ) : (
            <>
              <p className="text-meta text-foreground">
                {zonas.length} {zonas.length === 1 ? copy.zoneOne : copy.zoneMany}
              </p>
              {/* The attribution goes without alpha. «La credibilidad es
                  atribución, no adjetivos» (`DESIGN.md`), so the line that names
                  the source and its date cannot be the worst-reading one: `/70`
                  is 2,71:1 in light. */}
              {/* «ENAIRE» stays here: it is the source's NAME, the same in
                  every language, and the prose around it comes from the page.
                  The spaces live INSIDE the interpolations — `{copia}{' '}<a>`
                  makes React emit a `<!-- -->` between two text nodes, which
                  changes the served bytes for nothing. */}
              <p className="text-meta mt-1 text-muted-foreground">
                {`ENAIRE · ${copy.updated} `}
                {(zonas.find((z) => z.updated_at)?.updated_at ?? '').slice(0, 10) || copy.noDate}
                {copy.lastWordBefore}
                <a
                  href="https://drones.enaire.es/"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline underline-offset-2"
                >
                  {copy.viewer}
                </a>
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
