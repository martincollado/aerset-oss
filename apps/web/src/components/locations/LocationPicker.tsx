// SPDX-License-Identifier: AGPL-3.0-or-later
import { Map as LibreMap, type Marker as LibreMarker, NavigationControl } from 'maplibre-gl';
import { useCallback, useEffect, useRef, useState } from 'react';
import { isDark, pinDataUri, toneFor } from '@/components/spots/maps';
import type { LocationProbe } from '@/lib/api';
import { formatPoint, type ParsedPoint, parseCoordinates } from '@/lib/coordinates';
import type { LocationPickerMessages } from '@/lib/i18n/messages';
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
 * A location is a pin and a name; the rest is ANSWERED (issue #309).
 *
 * The owner, adding Ucieda on 2026-09-28, split Google Maps' `43.235495,
 * -4.219424` into two fields by hand and then ticked three boxes and typed two
 * floors the product already knew. Here the point arrives three ways — pasted
 * whole into ONE field (`lib/coordinates.ts` reads what Google Maps and a GPS
 * copy), dropped on the map, or offered from the clipboard when the browser has
 * already been allowed to read it — and as soon as there is a point the API is
 * asked what it knows of it (`GET /v1/locations/probe`): the place from IGN's
 * CartoCiudad, the zones from ENAIRE, the protected spaces from MITECO.
 *
 * What comes back is a SUGGESTION on screen: the name is written into the field
 * only while the person has not typed their own, the environment is pre-selected
 * only until they choose, and the region only while it is empty. The boxes and
 * floors are not fields at all any more — the save measures the point and writes
 * them; contradicting that measurement, with a reason, is the location's own page.
 *
 * The contract with the page is the form fields this island renders (`name`,
 * `lat`, `lon`, `environment`, `region`); the surrounding `.astro` form owns the
 * submit. It is mounted inside that `<form>`, so nothing here is a `<form>` and
 * Enter in its fields never submits (`SpotPicker` learned both).
 *
 * The map is desktop and phone alike (it is 2D). Only the orthophoto costs bytes,
 * and it is the view one needs to see WHERE the pin is.
 */

interface Props {
  copy: LocationPickerMessages;
  locale?: string;
  /** Editing: the row's current values. */
  initial?: {
    name?: string | null;
    lat?: number | null;
    lon?: number | null;
    environment?: string | null;
    region?: string | null;
  };
  /** `[value, label]` pairs, already in the reader's language. */
  environments: readonly (readonly [string, string])[];
  /** The INE's long names, in INE order (`01`…`19`). Never translated. */
  regions: readonly string[];
}

const SPAIN = { lat: 40.1, lon: -3.7, zoom: 5 };
const DETAIL_ZOOM = 15;
const TOWN_ZOOM = 13;

type ProbeState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'ready'; probe: LocationProbe }
  | { kind: 'failed' };

export default function LocationPicker({
  copy,
  locale = 'es',
  initial,
  environments,
  regions,
}: Props) {
  const holder = useRef<HTMLDivElement | null>(null);
  const map = useRef<LibreMap | null>(null);
  const marker = useRef<LibreMarker | null>(null);

  const start =
    initial?.lat != null && initial?.lon != null ? { lat: initial.lat, lon: initial.lon } : null;
  const [point, setPoint] = useState<{ lat: number; lon: number } | null>(start);
  const [text, setText] = useState(start ? formatPoint(start) : '');
  const [parsed, setParsed] = useState<ParsedPoint | null | undefined>(undefined);
  const [name, setName] = useState(initial?.name ?? '');
  const nameTouched = useRef(Boolean(initial?.name));
  const [environment, setEnvironment] = useState(initial?.environment ?? '');
  const environmentTouched = useRef(Boolean(initial?.environment));
  const [region, setRegion] = useState(initial?.region ?? '');
  const [probe, setProbe] = useState<ProbeState>({ kind: 'idle' });
  const [clip, setClip] = useState<ParsedPoint | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [satellite, setSatellite] = useState(true);
  const [mapFailed, setMapFailed] = useState(false);
  // Known only in the browser; false on the server so the first paint matches.
  const [canPaste, setCanPaste] = useState(false);
  useEffect(() => {
    setCanPaste(Boolean(navigator.clipboard?.readText));
  }, []);

  const ask = useCallback(
    async (lat: number, lon: number) => {
      setProbe({ kind: 'loading' });
      try {
        const res = await fetch(`/studio/api/localizaciones/sondeo?lat=${lat}&lon=${lon}`);
        const body = await res.json();
        if (!res.ok || body?.unavailable) {
          setProbe({ kind: 'failed' });
          return;
        }
        const answer = body as LocationProbe;
        setProbe({ kind: 'ready', probe: answer });
        if (!nameTouched.current && answer.place?.name) setName(answer.place.name);
        if (!environmentTouched.current && answer.environment_hint)
          setEnvironment(answer.environment_hint);
        const code = Number(answer.place?.region_code);
        if (code >= 1 && code <= regions.length) setRegion((r) => r || regions[code - 1]);
      } catch {
        setProbe({ kind: 'failed' });
      }
    },
    [regions],
  );

  const place = useCallback(
    (lat: number, lon: number, fly = false) => {
      setPoint({ lat, lon });
      setText(formatPoint({ lat, lon }));
      const instance = map.current;
      if (instance) {
        if (!marker.current) {
          const el = pinElement(PIN, { height: 40 });
          el.style.cursor = 'grab';
          marker.current = createMarker(el, { height: 40, draggable: true });
          marker.current.on('dragend', () => {
            const p = marker.current?.getLngLat();
            if (p) latestPlace.current(p.lat, p.lng);
          });
          marker.current.setLngLat([lon, lat]).addTo(instance);
        } else {
          marker.current.setLngLat([lon, lat]);
        }
        if (fly)
          instance.jumpTo({ center: [lon, lat], zoom: Math.max(instance.getZoom(), DETAIL_ZOOM) });
      }
      ask(lat, lon);
    },
    [ask],
  );
  const latestPlace = useRef(place);
  useEffect(() => {
    latestPlace.current = place;
  }, [place]);

  const initialPoint = useRef(start);
  useEffect(() => {
    let cancelled = false;
    baseStyle()
      .then((base) => {
        if (cancelled || !holder.current) return;
        const from = initialPoint.current;
        const instance = new LibreMap({
          container: holder.current,
          style: themedStyle(base, isDark()),
          center: [from?.lon ?? SPAIN.lon, from?.lat ?? SPAIN.lat],
          zoom: from ? DETAIL_ZOOM : SPAIN.zoom,
          maxZoom: 19,
          dragRotate: false,
          pitchWithRotate: false,
          cooperativeGestures: true,
          locale: maplibreLocale(locale),
          attributionControl: { compact: false },
        });
        map.current = instance;
        settleOnLoad(instance, holder.current);
        devHandle('location-picker', instance);
        instance.touchZoomRotate.disableRotation();
        instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');
        instance.on('load', () => {
          if (!cancelled) addOrthophoto(instance, { visible: true });
        });
        instance.on('click', (e) => latestPlace.current(e.lngLat.lat, e.lngLat.lng));
        if (from) latestPlace.current(from.lat, from.lon);
      })
      .catch(() => {
        if (holder.current) settle(holder.current);
        if (!cancelled) setMapFailed(true);
      });
    return () => {
      cancelled = true;
      marker.current?.remove();
      marker.current = null;
      map.current?.remove();
      map.current = null;
    };
  }, [locale]);

  useEffect(() => {
    showOrthophoto(map.current, satellite);
  }, [satellite]);

  // The clipboard is OFFERED, never read behind anyone's back: only when the
  // browser already says reading is allowed (no prompt appears), and only as a
  // button the person presses.
  useEffect(() => {
    if (start) return;
    let gone = false;
    (async () => {
      try {
        const state = await navigator.permissions?.query({
          name: 'clipboard-read' as PermissionName,
        });
        if (state?.state !== 'granted' || !navigator.clipboard?.readText) return;
        const found = parseCoordinates(await navigator.clipboard.readText());
        if (!gone && found) setClip(found);
      } catch {
        // Firefox and Safari do not know the permission name: nothing to offer.
      }
    })();
    return () => {
      gone = true;
    };
  }, [start]);

  /** One field, two answers: a coordinate is PLACED; a name is SEARCHED and
   *  only centres the map (a town is not a take-off point). */
  const go = async (value: string, { searchNames = true } = {}) => {
    const term = value.trim();
    setSearchError(null);
    if (!term) return;
    const found = parseCoordinates(term);
    setParsed(found);
    if (found) {
      place(found.lat, found.lon, true);
      return;
    }
    // Digits and nothing else that reads as a pair is a mistyped coordinate.
    if (!searchNames || !/[a-záéíóúñü]{3}/i.test(term) || !map.current) return;
    setParsed(undefined);
    setSearching(true);
    try {
      const res = await fetch(
        `/api/geocode?q=${encodeURIComponent(term)}&locale=${encodeURIComponent(locale)}`,
      );
      const payload = await res.json();
      if (!res.ok) {
        setSearchError(payload?.error ?? copy.searchFailed);
        return;
      }
      map.current.jumpTo({ center: [payload.lon, payload.lat], zoom: TOWN_ZOOM });
    } catch {
      setSearchError(copy.searchFailed);
    } finally {
      setSearching(false);
    }
  };

  const pasteFromClipboard = async () => {
    try {
      const value = await navigator.clipboard.readText();
      setText(value);
      go(value, { searchNames: false });
    } catch {
      setParsed(null);
    }
  };

  const ready = probe.kind === 'ready' ? probe.probe : null;

  return (
    <div className="col-span-full grid gap-5">
      {/* 1 · The point */}
      <div>
        <label htmlFor="coordinates">{copy.coordinates}</label>
        <div className="flex flex-wrap gap-2">
          <input
            id="coordinates"
            type="text"
            inputMode="text"
            autoComplete="off"
            spellCheck={false}
            value={text}
            placeholder={copy.coordinatesPlaceholder}
            onChange={(e) => setText(e.target.value)}
            onPaste={(e) => {
              const value = e.clipboardData.getData('text');
              e.preventDefault();
              setText(value);
              go(value, { searchNames: false });
            }}
            onBlur={() => go(text, { searchNames: false })}
            onKeyDown={(e) => {
              // Enter here places or searches, and never submits the location.
              if (e.key === 'Enter') {
                e.preventDefault();
                go(text);
              }
            }}
            className="min-w-0 flex-1 font-mono"
          />
          <button
            type="button"
            className="btn-line shrink-0"
            onClick={() => go(text)}
            disabled={searching}
          >
            {copy.search}
          </button>
          {canPaste && (
            <button type="button" className="btn-line shrink-0" onClick={pasteFromClipboard}>
              {copy.paste}
            </button>
          )}
        </div>
        {searchError && <p className="text-meta mt-2 text-destructive">{searchError}</p>}
        {parsed === null && <p className="text-meta mt-2 text-destructive">{copy.unreadable}</p>}
        {parsed?.swapped && <p className="text-meta mt-2 text-muted-foreground">{copy.swapped}</p>}
        {!parsed && !point && (
          <p className="mt-2 text-xs text-muted-foreground">{copy.coordinatesHelp}</p>
        )}
        {clip && !point && (
          <div className="mt-3 flex flex-wrap items-center gap-3 rounded-md border border-info/40 bg-info/5 px-3 py-2">
            <span className="text-sm text-foreground">
              {copy.clipboardOffer} <span className="font-mono">{formatPoint(clip)}</span>
            </span>
            <button
              type="button"
              className="btn-row"
              onClick={() => {
                place(clip.lat, clip.lon, true);
                setClip(null);
              }}
            >
              {copy.useIt}
            </button>
          </div>
        )}
        <input type="hidden" name="lat" value={point?.lat ?? ''} />
        <input type="hidden" name="lon" value={point?.lon ?? ''} />
      </div>

      {/* 2 · The map */}
      {mapFailed ? (
        <p className="rounded-md border border-border bg-card p-3 text-sm text-muted-foreground">
          {copy.mapUnavailable}
        </p>
      ) : (
        <div>
          <div className="relative overflow-hidden rounded-lg border border-border">
            <div
              ref={holder}
              data-map-loading=""
              aria-busy="true"
              className="h-[40vh] min-h-[280px] w-full"
            />
            <div className="absolute top-2 left-2 z-10 flex gap-1.5">
              <button
                type="button"
                onClick={() => setSatellite(true)}
                aria-pressed={satellite}
                className={`btn-row bg-card/95 backdrop-blur ${satellite ? 'border-foreground text-foreground' : ''}`}
              >
                {copy.satellite}
              </button>
              <button
                type="button"
                onClick={() => setSatellite(false)}
                aria-pressed={!satellite}
                className={`btn-row bg-card/95 backdrop-blur ${satellite ? '' : 'border-foreground text-foreground'}`}
              >
                {copy.vector}
              </button>
            </div>
          </div>
          <p className="text-meta mt-2 text-muted-foreground">{copy.mapHint}</p>
        </div>
      )}

      {/* 3 · What we know of it */}
      {point && (
        <section className="rounded-md border border-border bg-card p-4" aria-live="polite">
          <h3 className="text-meta text-muted-foreground">{copy.knownTitle}</h3>
          {probe.kind === 'loading' && (
            <p className="mt-3 text-sm text-muted-foreground">{copy.checking}</p>
          )}
          {probe.kind === 'failed' && (
            <p className="mt-3 text-sm text-muted-foreground">{copy.checkFailed}</p>
          )}
          {ready && (
            <div className="mt-3 grid gap-3 text-sm">
              {ready.place && (
                <p className="text-foreground">
                  {[ready.place.municipality, ready.place.province].filter(Boolean).join(' · ')}
                </p>
              )}
              {!ready.available ? (
                <p className="text-muted-foreground">{copy.checkFailed}</p>
              ) : (
                <>
                  <ul className="flex flex-wrap gap-2">
                    <Fact
                      on={ready.measured?.in_ctr}
                      yes={copy.inControlled}
                      no={copy.notControlled}
                      floor={ready.ctr_floor_m}
                      copy={copy}
                    />
                    <Fact
                      on={ready.measured?.near_aerodrome}
                      yes={copy.nearAerodrome}
                      no={copy.notAerodrome}
                      floor={ready.aerodrome_floor_m}
                      copy={copy}
                    />
                    <Fact
                      on={ready.measured?.in_protected_area}
                      yes={copy.inProtected}
                      no={copy.notProtected}
                      copy={copy}
                    />
                  </ul>
                  {ready.zones.length > 0 && (
                    <ul className="space-y-1">
                      {ready.zones.map((z) => (
                        <li key={`${z.name}-${z.lower_limit}`} className="text-muted-foreground">
                          <span className="text-foreground">{z.name}</span>
                          {z.lower_limit && ` · ${z.lower_limit}`}
                          {z.upper_limit && ` – ${z.upper_limit}`}
                        </li>
                      ))}
                    </ul>
                  )}
                  {ready.protected_areas.map((p) => (
                    <p key={p.name ?? ''} className="text-muted-foreground">
                      <span className="text-foreground">{p.name}</span>
                      {p.authority && ` · ${copy.managedBy} ${p.authority}`}
                    </p>
                  ))}
                  <p className="text-xs text-muted-foreground">{copy.measuredNote}</p>
                  <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-muted-foreground">
                    {ready.zones_attribution} · {ready.protected_attribution}
                  </p>
                </>
              )}
            </div>
          )}
        </section>
      )}

      {/* 4 · Name, environment, region — suggested, never imposed */}
      <div className="grid gap-5 md:grid-cols-2">
        <div>
          <label htmlFor="name">{copy.name}</label>
          <input
            id="name"
            name="name"
            required
            value={name}
            onChange={(e) => {
              nameTouched.current = true;
              setName(e.target.value);
            }}
          />
          {ready?.place?.name && !nameTouched.current && (
            <p className="mt-1 text-xs text-muted-foreground">{copy.suggestedByIgn}</p>
          )}
        </div>
        <div>
          <label htmlFor="region">{copy.region}</label>
          <select
            id="region"
            name="region"
            value={region}
            onChange={(e) => setRegion(e.target.value)}
          >
            <option value="">—</option>
            {regions.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
      </div>
      <fieldset>
        <legend className="text-meta mb-2 text-muted-foreground">{copy.environment}</legend>
        <div className="flex flex-wrap gap-2" role="radiogroup">
          {environments.map(([value, label]) => (
            <label
              key={value}
              className={`btn-row cursor-pointer ${environment === value ? 'border-foreground bg-foreground text-background hover:bg-foreground hover:text-background' : ''}`}
            >
              <input
                type="radio"
                name="environment"
                value={value}
                checked={environment === value}
                onChange={() => {
                  environmentTouched.current = true;
                  setEnvironment(value);
                }}
                className="sr-only"
              />
              {label}
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted-foreground">
          {ready?.environment_hint && !environmentTouched.current
            ? copy.environmentSuggested
            : copy.environmentHelp}
        </p>
      </fieldset>
    </div>
  );
}

function Fact({
  on,
  yes,
  no,
  floor,
  copy,
}: {
  on: boolean | undefined;
  yes: string;
  no: string;
  floor?: number | null;
  copy: LocationPickerMessages;
}) {
  return (
    <li
      className={`rounded-sm border px-2 py-1 font-mono text-xs uppercase tracking-[0.08em] ${
        on ? 'border-warn/50 bg-warn/5 text-foreground' : 'border-border text-muted-foreground'
      }`}
    >
      {on ? yes : no}
      {on && floor != null && ` · ${copy.fromFloor.replace('{m}', String(floor))}`}
    </li>
  );
}

/** A neutral pin, the «sin comprobar» grey: this point is where the place is,
 *  not a verdict about it. The brand's drawing, as on the community map. */
const PIN = pinDataUri(toneFor(null).color);
