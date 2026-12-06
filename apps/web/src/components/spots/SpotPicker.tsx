// SPDX-License-Identifier: AGPL-3.0-or-later
import { Map as LibreMap, type Marker as LibreMarker, NavigationControl } from 'maplibre-gl';
import { useCallback, useEffect, useRef, useState } from 'react';
import { isDark, pinDataUri, toneFor } from '@/components/spots/maps';
import type { Locale } from '@/lib/i18n';
import type { SpotPickerMessages } from '@/lib/i18n/messages';
import {
  addOrthophoto,
  baseStyle,
  createMarker,
  devHandle,
  maplibreLocale,
  pinElement,
  settle,
  settleOnLoad,
  showOrthophoto,
  themedStyle,
} from '@/lib/maplibre-comun';

/**
 * Pick the point, and see what we make of it before saving.
 *
 * The verdict is shown BEFORE the form is submitted on purpose. The competitor
 * asks the person to declare the category themselves and attach a screenshot of
 * ENAIRE; we already know, so the honest move is to say it out loud and let
 * them correct the PIN if the place is not what they meant. It also means the
 * one thing we cannot check — whether this is really where they flew — is the
 * one thing we ask them to confirm.
 *
 * The hidden inputs are the contract with the page: this island owns the map,
 * the surrounding `.astro` form owns the submit.
 *
 * ## The satellite view is ITS function, and since issue #212 the IGN supplies it
 *
 * This screen started in `mapTypeId: 'hybrid'` because whoever marks a spot
 * wants to see the GROUND —where one can park, whether that is a meadow or a
 * pine wood—, not the names of the streets. On leaving Google that imagery had
 * to be replaced, and for a product that only looks at Spain the answer is not a
 * substitute: the **IGN's PNOA orthophotos at 25 cm** are better imagery than
 * Google's over the Spanish countryside, which is exactly where people fly.
 * Checked by opening a z18 tile over Cantabria.
 *
 * Two consequences that do not show in the diff:
 *
 * - **PNOA attribution is a licence condition**, so it travels in the source
 *   itself (`@/lib/maplibre-comun`) and MapLibre shows it exactly while the
 *   imagery is on screen.
 * - **The orthophoto goes UNDER the labels**, which is what reproduces the
 *   `hybrid`: the imagery covers the vector drawing and the names stay on top.
 *   Plain satellite would be a different screen.
 *
 * ## And the search box no longer geocodes in the browser
 *
 * `google.maps.Geocoder` ran on the Maps JS key and **failed silently**: the
 * code returned if the `status` was not `OK`, so mistyping a city and having the
 * key misconfigured looked the same. It now uses `/api/geocode`, which is the
 * same door as the community map, and the failure is SAID out loud.
 */

interface Props {
  /** Editing an existing spot: start there instead of at the centre of Spain. */
  initialLat?: number | null;
  initialLon?: number | null;
  /**
   * This island's words (issue #226, phase 3), handed down by the page as a
   * PROPERTY. Never imported: an island that imports `lib/i18n/messages` drags
   * `es.ts` and `en.ts` into the browser bundle, marketing copy included.
   */
  copy: SpotPickerMessages;
  /**
   * The language of the airspace VERDICT, which does not come in `copy`: the
   * six tones live in `components/spots/difficulty.ts` and not in the catalogue
   * (`test_proven_verdict.py` allows exactly one file to key the six verdicts),
   * so this island has to name the language rather than receive the sentence.
   * The type is erased at build time, so importing it costs no bytes.
   */
  locale?: Locale;
}

interface Verdict {
  difficulty?: string;
  reasons?: string[];
  complete?: boolean;
  unavailable?: boolean;
  detail?: { country?: string | null; judged_at_height_m?: number };
}

// MapLibre's zoom runs one below Google's for the same scale: the world fits in
// a 512 px tile and not a 256 px one.
const SPAIN = { lat: 40.1, lon: -3.7, zoom: 5 };

/** What opens on pasting a coordinate: the plot, not the district. */
const DETAIL_ZOOM = 14;
/** What opens on searching a name: the town, because the person places the point. */
const ZOOM_LUGAR = 13;

export default function SpotPicker({ initialLat, initialLon, copy, locale = 'es' }: Props) {
  const holder = useRef<HTMLDivElement | null>(null);
  const map = useRef<LibreMap | null>(null);
  const marker = useRef<LibreMarker | null>(null);

  const [point, setPoint] = useState<{ lat: number; lon: number } | null>(
    initialLat != null && initialLon != null ? { lat: initialLat, lon: initialLon } : null,
  );
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [checking, setChecking] = useState(false);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [satelite, setSatelite] = useState(true);
  const [failed, setFailed] = useState(false);

  const classify = useCallback(async (lat: number, lon: number) => {
    setChecking(true);
    try {
      const response = await fetch(`/studio/api/spots/classify?lat=${lat}&lon=${lon}`);
      setVerdict(await response.json());
    } catch {
      setVerdict({ unavailable: true });
    } finally {
      setChecking(false);
    }
  }, []);

  const place = useCallback(
    (lat: number, lon: number) => {
      setPoint({ lat, lon });
      const instance = map.current;
      if (!instance) return;
      if (!marker.current) {
        // The pin is the brand's drawing, not MapLibre's blue marker: that
        // colour means nothing in this system and competes with the five that do
        // mean something. It is born grey —«sin comprobar»— and is tinted with
        // the verdict as soon as it arrives, which is the same information and
        // the same colours the card below already shows.
        // `toneFor(null)` answers `desconocido`, which is what «sin comprobar»
        // is: the fallback IS the vocabulary's own value, so this asks for it by
        // the same door as everything else instead of reaching into the table.
        const el = pinElement(pinDataUri(toneFor(null).color), { height: 40 });
        el.style.cursor = 'grab';
        marker.current = createMarker(el, { height: 40, draggable: true });
        marker.current.on('dragend', () => {
          const p = marker.current?.getLngLat();
          if (p) place(p.lat, p.lng);
        });
        // The coordinate BEFORE `addTo`, not after: a marker with no position
        // blows up on being added to the map (`Cannot read properties of
        // undefined`), and that was this screen's first click. Seen exercising it.
        marker.current.setLngLat([lon, lat]).addTo(instance);
      } else {
        marker.current.setLngLat([lon, lat]);
      }
      classify(lat, lon);
    },
    [classify],
  );

  // Same shape as the public map, for the same reason: `place` is what a click
  // calls, and it sets state — so having it (or `point`) in the boot effect's
  // dependencies would rebuild the whole map on every click, dropping the
  // marker the person just placed and re-centring on Spain. The ref lets the
  // listener reach the current `place` without the effect depending on it.
  const latestPlace = useRef(place);
  useEffect(() => {
    latestPlace.current = place;
  }, [place]);

  // Only ever read at boot; kept in a ref so a later `setPoint` cannot make the
  // effect think its starting position changed.
  const start = useRef(point);

  useEffect(() => {
    let cancelled = false;

    baseStyle()
      .then((base) => {
        if (cancelled || !holder.current) return;
        const from = start.current;
        const instance = new LibreMap({
          container: holder.current,
          style: themedStyle(base, isDark()),
          center: [from?.lon ?? SPAIN.lon, from?.lat ?? SPAIN.lat],
          zoom: from ? DETAIL_ZOOM - 1 : SPAIN.zoom,
          // The orthophoto reaches z20 in the `GoogleMapsCompatible` set; above
          // that MapLibre would stretch the last tile and it would read as more
          // detail than there is.
          maxZoom: 19,
          dragRotate: false,
          pitchWithRotate: false,
          // The form scrolls underneath the map, so the wheel is not hijacked:
          // it is the equivalent of the `gestureHandling: 'auto'` Google applied
          // here because it sat on a scrolling page.
          cooperativeGestures: true,
          // MapLibre's own controls, in the reader's language (issue #226,
          // phase 4). `maplibreLocale` takes a plain string and folds what it
          // does not carry back to the source language, which is what lets
          // this island keep importing nothing from `lib/i18n`.
          locale: maplibreLocale(locale),
          // PNOA requires naming its source wherever it is seen, so the
          // attribution is painted whole and never behind an «i».
          attributionControl: { compact: false },
        });
        map.current = instance;
        settleOnLoad(instance, holder.current);
        devHandle('picker', instance);
        instance.touchZoomRotate.disableRotation();
        instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');

        instance.on('load', () => {
          if (cancelled) return;
          addOrthophoto(instance, { visible: true });
        });

        instance.on('click', (e) => latestPlace.current(e.lngLat.lat, e.lngLat.lng));

        if (from) latestPlace.current(from.lat, from.lon);
      })
      .catch(() => {
        // The form keeps working: the coordinates get typed. That fallback was
        // painted before by the PAGE when there was no Google key; with no key
        // to be missing, the only way to end up with no map is for the style not
        // to download, and only this island knows that.
        if (holder.current) settle(holder.current);
        if (!cancelled) setFailed(true);
      });

    return () => {
      cancelled = true;
      marker.current?.remove();
      marker.current = null;
      map.current?.remove();
      map.current = null;
    };
  }, [locale]);

  // The pin carries the verdict's colour as soon as it is known.
  useEffect(() => {
    const el = marker.current?.getElement() as HTMLImageElement | undefined;
    if (!el) return;
    // Only the COLOUR is read here, so no language is passed: `toneFor` falls
    // to `desconocido` for anything it does not recognise, which is exactly what
    // the three branches this replaces spelled out by hand.
    el.src = pinDataUri(toneFor(verdict?.difficulty).color);
  }, [verdict]);

  useEffect(() => {
    showOrthophoto(map.current, satelite);
  }, [satelite]);

  /**
   * Search. **It is not a `<form>`, and that absence is the correction.**
   *
   * This island is mounted INSIDE the sign-up `<form method="POST">`
   * (`/studio/spots/nuevo`), so a `<form>` here was a form inside another one:
   * invalid HTML. It gave no error at all —React hydrates the node and the
   * browser swallows the nesting— and that is why it had been there since day
   * one, one change away from becoming «publicar sin querer»: it takes only the
   * search button ending up associated with the outer form for searching a town
   * to publish a half-filled spot.
   *
   * What replaces the `<form>` is a `div` with a `type="button"` button, and
   * Enter is kept by hand on the field: inside a form, an Enter in an `<input>`
   * fires the IMPLICIT submission of the outer form, so `preventDefault` is not
   * courtesy but half the fix.
   */
  const search = useCallback(async () => {
    const term = query.trim();
    if (!term || !map.current) return;

    const coords = term.match(/^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/);
    if (coords) {
      const lat = Number(coords[1]);
      const lon = Number(coords[2]);
      map.current.jumpTo({ center: [lon, lat], zoom: DETAIL_ZOOM });
      setSearchError(null);
      place(lat, lon);
      return;
    }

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
      // Centre, NEVER place the point: the geocoder gets the city right, not
      // the place somebody took off from. Placing it here would write into the
      // form's field a coordinate nobody has chosen.
      map.current.jumpTo({ center: [payload.lon, payload.lat], zoom: ZOOM_LUGAR });
    } catch {
      setSearchError(copy.searchFailedNow);
    } finally {
      setSearching(false);
    }
    // `copy` joins the list because the two failure sentences are read here now:
    // they were the last two Spanish literals left inside this island, so on an
    // English form the whole picker read English and a mistyped town answered in
    // Spanish. Same shape as `SpotsMap`'s `search`, and it costs nothing — the
    // page resolves the slice once and this island is the top of its own tree.
  }, [query, place, copy, locale]);

  // `toneFor` and not a lookup of its own: it was the last reader of the raw
  // table, i.e. a second answer to «what does this verdict say». The tone's
  // words come from the picker's own slice — the page resolved the language
  // once and handed it down with everything else this island paints.
  const tone = verdict?.difficulty ? toneFor(verdict.difficulty, locale) : null;

  if (failed) {
    return (
      <div className="rounded-md border border-border bg-card p-4">
        <p className="text-sm text-muted-foreground">{copy.mapUnavailable}</p>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label>
            {copy.lat}
            <input
              type="text"
              name="lat"
              inputMode="decimal"
              required
              defaultValue={initialLat ?? ''}
            />
          </label>
          <label>
            {copy.lon}
            <input
              type="text"
              name="lon"
              inputMode="decimal"
              required
              defaultValue={initialLon ?? ''}
            />
          </label>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="mb-3 flex gap-2">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            // Enter here searches and does NOT publish the spot. See `search`.
            if (e.key === 'Enter') {
              e.preventDefault();
              search();
            }
          }}
          placeholder={copy.searchPlaceholder}
          aria-label={copy.searchLabel}
          className="flex-1"
        />
        {/* `type="button"` and not `submit`: without it, a button inside a form
            IS that form's submit button. */}
        <button
          type="button"
          onClick={() => search()}
          className="btn-line shrink-0"
          disabled={searching}
        >
          {searching ? copy.searching : copy.search}
        </button>
      </div>

      {searchError && (
        <p className="text-meta mb-3 text-destructive" role="status">
          {searchError}
        </p>
      )}

      <div className="relative overflow-hidden rounded-lg border border-border">
        <div
          ref={holder}
          data-map-loading=""
          aria-busy="true"
          className="h-[42vh] min-h-[300px] w-full"
        />
        {/* The toggle. The orthophoto is what one comes to look at, so it comes
            up on; the vector map exists for orienting oneself when the imagery
            alone does not say where one is. */}
        <div className="absolute top-2 left-2 z-10 flex gap-1.5">
          <button
            type="button"
            onClick={() => setSatelite(true)}
            aria-pressed={satelite}
            className={`btn-row bg-card/95 backdrop-blur ${satelite ? 'border-foreground text-foreground' : ''}`}
          >
            {copy.satellite}
          </button>
          <button
            type="button"
            onClick={() => setSatelite(false)}
            aria-pressed={!satelite}
            className={`btn-row bg-card/95 backdrop-blur ${satelite ? '' : 'border-foreground text-foreground'}`}
          >
            {copy.vector}
          </button>
        </div>
      </div>
      <p className="text-meta mt-2 text-muted-foreground">{copy.hint}</p>

      {/* The contract with the form around us. */}
      <input type="hidden" name="lat" value={point?.lat ?? ''} />
      <input type="hidden" name="lon" value={point?.lon ?? ''} />

      {point && (
        <p className="mt-3 font-mono text-sm text-muted-foreground">
          {/* With a decimal POINT, which is #178's written exception: a
              coordinate is not a quantity that gets read, it is a code that gets
              transcribed into ENAIRE and into the Ministry's form. */}
          {point.lat.toFixed(5)}, {point.lon.toFixed(5)}
        </p>
      )}

      {checking && <p className="text-meta mt-4 text-muted-foreground">{copy.checking}</p>}

      {!checking && verdict?.unavailable && (
        <p className="mt-4 rounded-md border border-border bg-card p-3 text-sm text-muted-foreground">
          {copy.checkFailed}
        </p>
      )}

      {!checking && tone && (
        <div className="mt-4 rounded-lg border border-border bg-card p-5">
          <p className="text-meta flex items-center gap-2 text-muted-foreground">
            <span
              aria-hidden="true"
              className="inline-block size-2.5 rounded-full"
              style={{ backgroundColor: tone.color }}
            />
            {tone.label}
          </p>
          <ul className="mt-3 space-y-1.5">
            {(verdict?.reasons ?? []).map((reason) => (
              <li key={reason} className="text-sm text-muted-foreground">
                · {reason}
              </li>
            ))}
          </ul>
          {verdict?.detail?.judged_at_height_m && (
            <p className="text-meta mt-3 text-muted-foreground">
              {copy.judgedAtBefore}
              {verdict.detail.judged_at_height_m}
              {copy.judgedAtAfter}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
