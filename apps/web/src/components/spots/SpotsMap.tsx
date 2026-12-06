// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  CLUSTER_MAX_ZOOM,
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
  readMapAnswer,
  snapBounds,
  zoomIntoCluster,
} from '@map-clusters';
import type { NumberLocale } from '@numbers';
import { Map as LibreMap, NavigationControl } from 'maplibre-gl';
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  isDark,
  LEGEND_ORDER,
  pinImageUris,
  toneFor,
  toneKey,
  toneLocale,
} from '@/components/spots/maps';
import SpotPanel from '@/components/spots/SpotPanel';
import type { SpotPanelMessages, SpotsMapMessages } from '@/lib/i18n/messages';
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
 * The community map.
 *
 * A real island: panning, zooming, filtering and searching are all behaviour,
 * and none of it survives being rendered on the server. Everything AROUND it —
 * the page, the copy, the legend — stays `.astro`.
 *
 * ## It runs on MapLibre + OpenFreeMap since issue #212
 *
 * Before it was the Maps API, which is billed per LOAD: every time somebody
 * opened this screen, filtered it or came back to it, that was one more load.
 * Nothing in here needed Google —pins, framing and style— and the search box
 * already called `/api/geocode`, which is unchanged. What changes is the engine;
 * the screen is the same.
 *
 * ## Pins are fetched by viewport, never all at once
 *
 * The map route (`/studio/api/spots?format=map`, issue #299) serves every spot
 * in the box up to its `MAP_CEILING` and refuses a box wider than 24°. It is the
 * studio's door to it and not the public `/api/spots`: it carries the session,
 * so the authors this person blocked are not drawn (0121, App Review 1.2).
 * That is not a limitation to work around: a map showing every spot in Spain at
 * country zoom is a cloud of overlapping markers that answers no question. The
 * empty state says "acerca el mapa" rather than pretending.
 *
 * ## Crowded spots are GROUPED, and drawn by the GPU (issue #299)
 *
 * Until 2026-09-23 every pin was a DOM `Marker`: up to 500 `<img>` elements the
 * browser repositioned on every frame of a pan. Now the pins are one GeoJSON
 * source with MapLibre's clustering on (`@map-clusters`): a circle with a count
 * where they crowd, the same drop as a symbol once they separate — clicking a
 * circle zooms to where it splits. A symbol is not an element, so the keyboard
 * path is the LIST the state card opens: every spot in view, as a button that
 * opens its card. Before, the pins were `<img>` without a tab stop, so there was
 * no keyboard path at all; the list is new, not a replacement.
 *
 * ## The colours mean paperwork, not danger
 *
 * `libre` → `sencillo` → `restringido` is an axis of how much you have to do
 * before flying, and the legend says so in words. Colour alone would be a
 * guess for anyone with reduced colour perception, so every pin also carries
 * its verdict in the panel that opens when you click it.
 */

/**
 * A spot as this map holds it. Since issue #299 the map reads the COMPACT
 * answer (`/studio/api/spots?format=map`: slug, name, point and verdict), so the
 * verification and the rating are OPTIONAL here: the card fills them from its
 * own fetch (`/studio/api/spots/panel/[slug]`), which always carries them.
 */
export interface Pin {
  slug: string;
  name: string;
  lat: number;
  lon: number;
  difficulty: string;
  verification?: string;
  rating_avg?: number | null;
  rating_count?: number;
}

interface Props {
  /** Where to open when there is nothing else to go on: centre of Spain. */
  initialLat?: number;
  initialLon?: number;
  initialZoom?: number;
  /**
   * Top offset classes for the floating search bar. The default clears the
   * marketing navbar, which floats OVER the map on the public page; inside the
   * studio the map sits in a plain box with no overlay, so the page passes
   * `top-4` or the bar would hover mid-map for no reason.
   */
  searchTop?: string;
  /**
   * In what convention the figures of the side card are printed (issue #226,
   * migration 0096). This island does not print a number itself: it hands it
   * down to `SpotPanel`, which does. Its default is Spanish, which is what the
   * card printed before the parameter existed.
   */
  locale?: NumberLocale;
  /**
   * This island's words, and the card's (issue #226, phase 3).
   *
   * They come down as PROPERTIES and are never imported: an island that imports
   * `lib/i18n/messages` drags `es.ts` AND `en.ts` into the browser bundle, the
   * marketing pages' copy included, because the properties of an object are not
   * tree-shaken. `import type` is erased, so the two type imports above cost
   * nothing.
   *
   * `panelCopy` travels THROUGH here rather than being read by the card: the
   * card is opened by this island and has no page above it to ask.
   */
  copy: SpotsMapMessages;
  panelCopy: SpotPanelMessages;
}

/** The source id of the spots, and the three layers it gets. */
const SPOTS_SOURCE = 'community-spots';
const SPOT_LAYERS = clusterLayerIds(SPOTS_SOURCE);

/**
 * How many spots the keyboard's list offers at once. A list of thousands is not
 * one anybody tabs through; the rest are one zoom away, and the list says so.
 */
const LIST_LIMIT = 200;

/** The height the pin is drawn at on this map, in CSS pixels, as before. */
const PIN_HEIGHT_PX = 34;

/** The pins as the clustered source wants them: the verdict names the drawing. */
function spotCollection(pins: Pin[]) {
  return pointCollection(
    pins,
    (pin) => [pin.lon, pin.lat],
    (pin) => ({ id: pin.slug, name: pin.name, icon: pinImageId(toneKey(pin.difficulty)) }),
  );
}

// Peninsular centre and with enough zoom to see territory and not a blot: at 6
// half of Europe fitted around it and Spain came out small in the middle.
//
// MapLibre's zoom is offset by ONE from Google's: the same framing Google called
// 7 is 6 here, because MapLibre counts the vector style's 512 px tiles. Checked
// on screen, not deduced.
const SPAIN = { lat: 40.3, lon: -3.7, zoom: 6 };

export default function SpotsMap({
  initialLat = SPAIN.lat,
  initialLon = SPAIN.lon,
  initialZoom = SPAIN.zoom,
  searchTop = 'top-24 md:top-28',
  locale = 'es',
  copy,
  panelCopy,
}: Props) {
  /**
   * The tones' language, narrowed back out of `@numbers`'s wider union.
   *
   * `locale` here is a `NumberLocale` —eight languages, because what it first
   * had to answer was which separator `formatDecimals` uses— and the tone table
   * is a `Record<Locale, …>` over the two the site serves. `toneLocale` falls to
   * Spanish and never throws, exactly like `numberLocale()`.
   */
  const tones = toneLocale(locale);
  const holder = useRef<HTMLDivElement | null>(null);
  const map = useRef<LibreMap | null>(null);
  /** The source and its layers exist: before that, data waits in `latestPins`. */
  const ready = useRef(false);
  /** The last pins that arrived, so the source can be born with them. */
  const latestPins = useRef<Pin[]>([]);
  /** What a click on a symbol resolves to: a feature only carries scalars. */
  const pinsById = useRef<Map<string, Pin>>(new Map());
  /** The words the map's own listeners read, without rebuilding the map. */
  const latestCopy = useRef(copy);
  const listId = useId();

  const [pins, setPins] = useState<Pin[]>([]);
  const [selected, setSelected] = useState<Pin | null>(null);
  const [filter, setFilter] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [tooWide, setTooWide] = useState(false);
  const [failed, setFailed] = useState(false);
  /** The API's ceiling, once an answer said it; printed only when it was hit. */
  const [ceiling, setCeiling] = useState<number | null>(null);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false);
  /** The real viewport of the last answer: what «a la vista» counts against. */
  const [viewBox, setViewBox] = useState<ReturnType<typeof visibleBounds> | null>(null);
  /** The newest request; an older answer landing late does not paint. */
  const requestSeq = useRef(0);

  useEffect(() => {
    latestCopy.current = copy;
  }, [copy]);

  const fetchPins = useCallback(async () => {
    if (!map.current) return;
    const view = visibleBounds(map.current);
    const { north, south, east, west } = view;

    // Mirrors the API's own cap (24°, wide enough for the whole country) so the
    // UI can explain instead of surfacing a 422 the person did not cause.
    if (north - south > 24 || east - west > 24) {
      setTooWide(true);
      setPins([]);
      return;
    }
    setTooWide(false);
    setLoading(true);
    const ticket = ++requestSeq.current;
    try {
      // The box is SNAPPED outward to a grid before asking, so a small pan asks
      // the same URL and the answer's `max-age` actually gets a hit. What is
      // counted and listed as «a la vista» is filtered back to the real view.
      const asked = snapBounds(view);
      const params = new URLSearchParams({
        format: 'map',
        north: String(asked.north),
        south: String(asked.south),
        east: String(asked.east),
        west: String(asked.west),
      });
      if (filter) params.set('difficulty', filter);
      // The STUDIO door and not the public `/api/spots`: it forwards the
      // session, so the authors this person blocked are not on the map (0121,
      // App Review 1.2). `lib/spots-proxy.ts` says why it is a second address.
      const response = await fetch(`/studio/api/spots?${params}`);
      if (!response.ok) throw new Error(String(response.status));
      const answer = readMapAnswer(await response.json());
      // Answers can land out of order when somebody pans quickly: only the
      // newest request may paint.
      if (ticket !== requestSeq.current) return;
      setPins(
        answer.spots.map((spot) => ({
          slug: spot.slug,
          name: spot.name,
          lat: spot.lat,
          lon: spot.lon,
          difficulty: spot.verdict,
        })),
      );
      setViewBox(view);
      // Only when the API SAYS it stopped at its ceiling (issue #299). There is
      // no count-based guess any more: the old `>= 500` read «exactly 500» as
      // «more than 500».
      setCeiling(answer.capped ? answer.ceiling : null);
      setFailed(false);
    } catch {
      if (ticket !== requestSeq.current) return;
      // Distinguished from "no spots here": an empty map because the request
      // broke must not read as an empty map because nobody has been there.
      setFailed(true);
      setPins([]);
    } finally {
      if (ticket === requestSeq.current) setLoading(false);
    }
  }, [filter]);

  // The listener needs the CURRENT fetch, but the map must not be rebuilt to
  // get it. Without this ref `fetchPins` had to sit in the boot effect's
  // dependencies, and then picking a filter tore the map down and built a new
  // one — losing wherever the person had panned to, and leaving the old
  // listener behind on every change.
  const latestFetch = useRef(fetchPins);
  useEffect(() => {
    latestFetch.current = fetchPins;
  }, [fetchPins]);

  // --- Boot -----------------------------------------------------------------
  useEffect(() => {
    let cancelled = false;

    baseStyle()
      .then((base) => {
        if (cancelled || !holder.current) return;
        const instance = new LibreMap({
          container: holder.current,
          style: themedStyle(base, isDark()),
          center: [initialLon, initialLat],
          zoom: initialZoom,
          // The wheel zooms straight away, without asking for ⌘, which is what
          // the old `gestureHandling: 'greedy'` did (and is MapLibre's default).
          //
          // The «usa ⌘ + rueda» notice exists so that a map embedded in the
          // middle of an article does not hijack the page's scroll. Here the map
          // IS the page and takes up the whole screen, so there is no scroll to
          // hijack: the notice only adds a step to the one thing one comes here
          // to do.
          cooperativeGestures: false,
          // No rotation and no tilt: the Google map had neither and a north
          // that stops being up is a map that has to be reoriented before it can
          // be read.
          dragRotate: false,
          pitchWithRotate: false,
          // OpenFreeMap/OpenStreetMap attribution is a licence obligation, so
          // it is painted whole and not behind an «i».
          attributionControl: { compact: false },
          // This map was left with NO language when the shared list carried
          // only the cooperative-gesture texts, which are switched off here: its
          // zoom buttons said «Zoom in» on the community's most visited screen.
          // With the complete list (2026-08-13) they no longer do.
          // MapLibre's own controls, in the reader's language (issue #226,
          // phase 4). `maplibreLocale` takes a plain string and folds what it
          // does not carry back to the source language, which is what lets
          // this island keep importing nothing from `lib/i18n`.
          locale: maplibreLocale(locale),
        });
        map.current = instance;
        settleOnLoad(instance, holder.current);
        devHandle('spots', instance);
        instance.touchZoomRotate.disableRotation();
        instance.addControl(new NavigationControl({ showCompass: false }), 'bottom-right');

        // Steady state: `moveend` and not `move`, because the second one fires
        // on every frame of a drag and that would be one request per
        // frame.
        instance.on('moveend', () => latestFetch.current());

        // The spots, once the style can take a source. The pin drawings go in
        // FIRST: a symbol whose image is missing is not an error, it is nothing
        // drawn. The colours are the brand's ink and paper, resolved against the
        // theme set right now, as the style's `isDark()` above is.
        instance.on('load', async () => {
          const images = await rasterizePins(pinImageUris());
          if (cancelled) return;
          keepPinImages(instance, images);
          const paper = hex(token('--background'), '#ffffff');
          const ink = hex(token('--foreground'), paper);
          instance.addSource(SPOTS_SOURCE, clusteredSource(spotCollection(latestPins.current)));
          const font = labelFont(instance.getStyle().layers);
          for (const layer of clusterLayers(SPOTS_SOURCE, { ink, paper }, font)) {
            instance.addLayer(layer);
          }
          instance.addLayer(pinLayer(SPOTS_SOURCE, PIN_HEIGHT_PX));
          ready.current = true;
        });

        // What is under the pointer, among OUR layers only.
        const hitAt = (point: { x: number; y: number }) =>
          ready.current
            ? hitOf(
                instance.queryRenderedFeatures([point.x, point.y], {
                  layers: [SPOT_LAYERS.points, SPOT_LAYERS.circles],
                }),
              )
            : null;

        // ONE click listener decides all three outcomes: a circle zooms to
        // where it splits, a pin opens its card, anything else closes the card.
        // With a listener per layer plus the map's own, a pin's click would also
        // reach the map's and close the card it had just opened.
        instance.on('click', (event) => {
          const hit = hitAt(event.point);
          if (hit?.kind === 'cluster') {
            void zoomIntoCluster(instance, SPOTS_SOURCE, hit);
            return;
          }
          setSelected(hit?.kind === 'point' ? (pinsById.current.get(hit.id) ?? null) : null);
        });

        // The hand cursor and the name on hover, which the `<img title>` of the
        // DOM markers used to give. A circle says how many it holds.
        instance.on('mousemove', (event) => {
          const hit = hitAt(event.point);
          const canvas = instance.getCanvas();
          canvas.style.cursor = hit ? 'pointer' : '';
          canvas.title =
            hit?.kind === 'point'
              ? (pinsById.current.get(hit.id)?.name ?? '')
              : hit?.kind === 'cluster'
                ? `${hit.count} ${latestCopy.current.clusterHint}`
                : '';
        });

        // The first load is asked for NOW, without waiting for `load`.
        // MapLibre's `getBounds()` answers as soon as the map exists —the
        // framing comes from the container's size, not from having painted— and
        // hanging the first query on the tiles finishing left the screen saying
        // «aquí no hay spots» wherever the network was slow, which is a claim
        // about the data and not about the map.
        latestFetch.current();
      })
      .catch(() => {
        if (holder.current) settle(holder.current);
        setFailed(true);
      });

    return () => {
      cancelled = true;
      ready.current = false;
      map.current?.remove();
      map.current = null;
    };
  }, [initialLat, initialLon, initialZoom, locale]);

  // Re-query when the filter changes, without waiting for a pan.
  useEffect(() => {
    if (map.current) fetchPins();
  }, [fetchPins]);

  // --- Pins into the source -------------------------------------------------
  useEffect(() => {
    latestPins.current = pins;
    pinsById.current = new Map(pins.map((pin) => [pin.slug, pin]));
    if (!ready.current) return;
    // biome-ignore lint/suspicious/noExplicitAny: MapLibre's source union adds nothing here.
    const source = map.current?.getSource(SPOTS_SOURCE) as any;
    source?.setData?.(spotCollection(pins));
  }, [pins]);

  /**
   * The list's way onto the map: open the card and bring the pin into view,
   * close enough that it is its own drop and not folded into a circle.
   */
  const showPin = useCallback((pin: Pin) => {
    setSelected(pin);
    const instance = map.current;
    if (!instance) return;
    instance.easeTo({
      center: [pin.lon, pin.lat],
      zoom: Math.max(instance.getZoom(), CLUSTER_MAX_ZOOM + 1),
    });
  }, []);

  // --- Search ---------------------------------------------------------------
  const search = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      const term = query.trim();
      if (!term || !map.current) return;

      // Pasted coordinates: it is what an operator does with a point they
      // already have, and geocoding them would be a round trip for nothing.
      const coords = term.match(/^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/);
      if (coords) {
        map.current.jumpTo({ center: [Number(coords[2]), Number(coords[1])], zoom: 12 });
        setSearchError(null);
        return;
      }

      // And if not, to the server. The browser geocoder did not work —it ran on
      // the Maps JS key, which needs the Geocoding API enabled— and it also
      // failed SILENTLY: mistyping a city and having the key misconfigured
      // looked exactly the same.
      setSearching(true);
      setSearchError(null);
      try {
        const response = await fetch(
          `/api/geocode?q=${encodeURIComponent(term)}&locale=${encodeURIComponent(locale)}`,
        );
        const payload = await response.json();
        if (!response.ok) {
          setSearchError(payload?.error ?? copy.searchFailed);
          return;
        }
        map.current.jumpTo({ center: [payload.lon, payload.lat], zoom: 11 });
      } catch {
        setSearchError(copy.searchFailedNow);
      } finally {
        setSearching(false);
      }
    },
    // `copy` is in the list because the two failure sentences are read here now.
    // It costs nothing: the page resolves the slice once per render and this
    // island is the top of its own tree, so the reference does not change over
    // the component's life — and naming the whole object rather than the two
    // fields is what keeps the list true when a third sentence gets used.
    [query, copy, locale],
  );

  /**
   * The pins actually IN VIEW. The request asks a snapped, slightly larger box
   * (see `fetchPins`), so what the card counts as «a la vista» and what the list
   * offers is filtered back to the viewport the answer was for.
   */
  const inView = useMemo(
    () =>
      viewBox
        ? pins.filter(
            (p) =>
              p.lat <= viewBox.north &&
              p.lat >= viewBox.south &&
              p.lon <= viewBox.east &&
              p.lon >= viewBox.west,
          )
        : pins,
    [pins, viewBox],
  );

  const counts = useMemo(() => {
    const tally: Record<string, number> = {};
    for (const pin of inView) tally[pin.difficulty] = (tally[pin.difficulty] ?? 0) + 1;
    return tally;
  }, [inView]);

  /**
   * The list, alphabetical and BOUNDED. Without the ceiling of 500 a viewport
   * can hold thousands of spots, and thousands of buttons is not a list anybody
   * tabs through — so it offers the first `LIST_LIMIT` by name and says the
   * rest are one zoom away. Only computed while it is open.
   */
  const listed = useMemo(() => {
    if (!listOpen) return [];
    const collator = new Intl.Collator(tones);
    return [...inView].sort((a, b) => collator.compare(a.name, b.name)).slice(0, LIST_LIMIT);
  }, [inView, listOpen, tones]);

  return (
    /* FULL BLEED, and not a window inside a column.
       In a community product the map IS the product: looking at it through a
       60vh slot between a headline and a legend turns it into an illustration.
       It takes up the screen and the controls float on top, which is how any map
       people already know how to use works. */
    <div className="absolute inset-0">
      {/* The map SHRINKS when a card is open, it does not stay underneath: if
          it only overlapped, the pin you have just pressed could end up covered
          by exactly what you opened to look at it. MapLibre watches its
          container's size with a `ResizeObserver`, so it needs no telling.

          They are TWO divs and not one: MapLibre stamps its own with the class
          `.maplibregl-map`, which brings `position: relative` and silently beats
          an `absolute inset-*`, leaving the map at ZERO height — a blank canvas
          without a single error, which is this library's classic failure. The
          outer one POSITIONS, the inner one only has SIZE. */}
      <div
        className={`absolute inset-y-0 left-0 transition-[right] duration-200 ${
          selected ? 'right-0 md:right-[380px] lg:right-[min(34%,520px)]' : 'right-0'
        }`}
      >
        <div ref={holder} data-map-loading="" aria-busy="true" className="h-full w-full" />
      </div>

      {/* Floating bar. The offset is decided by the page: see `searchTop`. */}
      <div className={`pointer-events-none absolute inset-x-0 z-10 px-4 ${searchTop}`}>
        <div className="pointer-events-auto mx-auto w-full max-w-3xl">
          <form
            onSubmit={search}
            className="flex gap-2 rounded-lg border border-border bg-card/95 p-2 shadow-lg backdrop-blur"
          >
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={copy.searchPlaceholder}
              aria-label={copy.searchLabel}
              className="flex-1 border-0 bg-transparent shadow-none focus:shadow-none"
            />
            {/* A search bar floating over the map: input and button share ONE
                row at every width, so the button keeps its own (ADR-058). */}
            <button
              type="submit"
              className="btn-primary shrink-0"
              disabled={searching}
              data-intrinsic-width
            >
              {searching ? copy.searching : copy.search}
            </button>
          </form>

          {searchError && (
            <p
              className="text-meta mt-2 rounded-md border border-destructive/40 bg-card/95 px-3 py-2 text-destructive backdrop-blur"
              role="status"
            >
              {searchError}
            </p>
          )}

          <div className="mt-2 flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => setFilter('')}
              className={`btn-row bg-card/95 backdrop-blur ${filter === '' ? 'border-foreground text-foreground' : ''}`}
            >
              {copy.filterAll}
            </button>
            {/* The SIX verdicts and not five (issue #221). Filtering by «fuera
                de nuestras fuentes» is exactly what somebody looking for where
                to fly on a trip will do, and «sin comprobar» stopped being a
                rarity the day a permissive verdict with no evidence gets
                downgraded: a colour that comes out on the map and is not in the
                filter is a pin that can be neither found nor discarded. The list
                comes from `LEGEND_ORDER`, the same one that paints the legend. */}
            {LEGEND_ORDER.map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => setFilter(filter === key ? '' : key)}
                className={`btn-row bg-card/95 backdrop-blur ${filter === key ? 'border-foreground text-foreground' : ''}`}
              >
                <span
                  aria-hidden="true"
                  className="mr-1.5 inline-block size-2 rounded-full"
                  style={{ backgroundColor: toneFor(key, tones).color }}
                />
                {toneFor(key, tones).label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* State, bottom left. The count is not decoration: it is how you tell
          «aquí no hay nada» from «el filtro lo ha escondido todo». */}
      <div className="pointer-events-none absolute bottom-6 left-4 z-10 max-w-[min(22rem,calc(100%-2rem))] md:left-6">
        <div className="pointer-events-auto rounded-lg border border-border bg-card/95 px-4 py-3 shadow-lg backdrop-blur">
          {loading ? (
            <p className="text-meta text-muted-foreground">{copy.loading}</p>
          ) : tooWide ? (
            <p className="text-meta text-muted-foreground">{copy.zoomInToSee}</p>
          ) : failed ? (
            <p className="text-meta text-destructive">{copy.loadFailed}</p>
          ) : inView.length === 0 ? (
            <p className="text-meta text-muted-foreground">{copy.emptyHere}</p>
          ) : (
            <>
              <p className="text-meta text-foreground">
                {ceiling !== null ? `${copy.moreThan}${ceiling}` : inView.length}{' '}
                {ceiling === null && inView.length === 1 ? copy.spotOne : copy.spotMany}
              </p>
              <p className="text-meta mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-muted-foreground">
                {Object.entries(counts).map(([key, n]) => (
                  <span key={key} className="inline-flex items-center">
                    <span
                      aria-hidden="true"
                      className="mr-1.5 inline-block size-2 rounded-full"
                      style={{
                        backgroundColor: toneFor(key, tones).color,
                      }}
                    />
                    {toneFor(key, tones).label}: {n}
                  </span>
                ))}
              </p>
              {/* Said ONLY when the API said it stopped at its ceiling. Then the
                  pins drawn are the most rated of the box, and the counts above
                  are of those, not of the box. */}
              {ceiling !== null && (
                <p className="text-meta mt-1 text-muted-foreground">
                  {copy.cappedShowing} · {copy.zoomInForAll}
                </p>
              )}
              {/* The keyboard's way to every spot (issue #299). The pins are
                  symbols on a canvas now, which no tab stop reaches — and as
                  `<img>` markers they had none either. The list is the spots
                  in view, in the order the API ranks them, each a button that
                  opens its card. Folded by default: the map is the page. */}
              <button
                type="button"
                className="btn-row mt-2"
                aria-expanded={listOpen}
                aria-controls={listId}
                onClick={() => setListOpen((open) => !open)}
              >
                {listOpen ? copy.listHide : copy.listShow}
              </button>
              {listOpen && (
                <ul
                  id={listId}
                  aria-label={copy.listLabel}
                  className="mt-2 max-h-[40vh] overflow-y-auto border-t border-border"
                >
                  {listed.map((pin) => (
                    <li key={pin.slug} className="border-b border-border last:border-b-0">
                      <button
                        type="button"
                        onClick={() => showPin(pin)}
                        aria-current={selected?.slug === pin.slug ? 'true' : undefined}
                        className="flex w-full items-center gap-2 py-2 text-left text-sm text-foreground hover:bg-accent focus-visible:bg-accent aria-[current=true]:font-medium"
                      >
                        <span
                          aria-hidden="true"
                          className="inline-block size-2 shrink-0 rounded-full"
                          style={{ backgroundColor: toneFor(pin.difficulty, tones).color }}
                        />
                        <span className="min-w-0 flex-1 truncate">{pin.name}</span>
                        <span className="text-meta shrink-0 text-muted-foreground">
                          {toneFor(pin.difficulty, tones).label}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {listOpen && inView.length > LIST_LIMIT && (
                <p className="text-meta mt-2 text-muted-foreground">
                  {copy.listMoreBefore}
                  {LIST_LIMIT}
                  {copy.listMoreAfter}
                </p>
              )}
            </>
          )}
        </div>
      </div>

      {selected && (
        <SpotPanel
          pin={selected}
          onClose={() => setSelected(null)}
          locale={locale}
          copy={panelCopy}
        />
      )}
    </div>
  );
}
