// SPDX-License-Identifier: AGPL-3.0-or-later
import { Camera, Layer, Map as LibreMap, RasterSource } from '@maplibre/maplibre-react-native';
import { type ReactNode, useEffect, useState } from 'react';
import { type NativeSyntheticEvent, Text, useColorScheme, View } from 'react-native';
import { useTheme } from '@/theme/useTheme';
import {
  type BaseMap,
  baseMap,
  firstLabelLayer,
  OPENFREEMAP_CREDIT,
  PNOA_CREDIT,
  PNOA_ID,
  pnoaSource,
  type StyleJson,
  themedStyle,
} from './style';

/**
 * THE NATIVE MAP — the one somebody DRAGS.
 *
 * `src/locations/StaticMap.tsx` stays exactly where it is and keeps every card
 * that shows a picture of a place: it cannot steal a scroll, it paints on the
 * first pass and it costs no GL surface. What arrives here is the other half —
 * the map with a pin you move and layers you turn on — which the phone could not
 * draw inside Expo Go and can draw inside the dev client.
 *
 * ## The four decisions that are not obvious
 *
 * - **The attribution is OURS and it is always on.** MapLibre native publishes it
 *   behind a button (`attribution` + a tap), and `DESIGN.md` is explicit: «una
 *   atribución detrás de un clic no es una atribución visible». So the library's
 *   own control is off and the two lines are printed under the frame, the same
 *   decision `StaticMap` already took for the IGN's credit — and the PNOA line
 *   appears exactly while the orthophoto is on, which is what MapLibre's own
 *   behaviour would have done.
 * - **The compass and the scale bar are off by default.** North stops being up
 *   the moment a map can rotate, and a map that has to be reoriented before it
 *   can be read is a map nobody reads; rotation and pitch are off too, the same
 *   `dragRotate: false` / `pitchWithRotate: false` the web sets on all six of its
 *   maps.
 * - **A style that will not download is a CAPTION, never a blank square.** The
 *   frame keeps its size so the screen does not jump, and it says what happened.
 *   The map is how somebody sees whether their point falls in a UAS zone, so it
 *   is never silently blank.
 * - **The frame is the kit's** — `--border` at `border.regular`, `radius.md`, and
 *   `overflow: hidden` so the GL surface is clipped by the same corner every card
 *   of this app has.
 *
 * ## What you cannot see in the simulator today
 *
 * `@maplibre/maplibre-react-native` is a NATIVE module, so it only exists inside
 * a dev client that was built after it was added. The client installed on a
 * simulator before that build does not carry it and the screen will fail to find
 * the native view. That is expected until the orchestrator rebuilds the clients;
 * what this component's behaviour rests on is `map.test.tsx`, which mocks the
 * native module, and `style.test.ts`, which crosses the URLs and the licence line
 * against `apps/web` without rendering anything at all.
 */
export type LngLatPoint = { lat: number; lon: number };

/** The height of a map that does not say otherwise: tall enough to drag on. */
export const MAP_HEIGHT = 280;

/** The zoom a single point is opened at. The same 15 the raster grid uses. */
export const POINT_ZOOM = 15;

/** The orthophoto reaches z20; above that MapLibre stretches the last tile. */
export const MAX_ZOOM = 19;

type Loaded = { state: 'loading' } | { state: 'ready'; map: BaseMap } | { state: 'failed' };

/**
 * The base map, once per process, without taking the screen down when it fails.
 *
 * A component that threw here would take the whole screen with it over a tile
 * server having a bad minute.
 */
export function useBaseMap(): Loaded {
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' });
  useEffect(() => {
    let alive = true;
    baseMap()
      .then((map) => {
        if (alive) setLoaded({ state: 'ready', map });
      })
      .catch(() => {
        if (alive) setLoaded({ state: 'failed' });
      });
    return () => {
      alive = false;
    };
  }, []);
  return loaded;
}

export function MapView({
  center,
  zoom = POINT_ZOOM,
  orthophoto = false,
  height = MAP_HEIGHT,
  onPress,
  onRegionChange,
  children,
  label,
  loadingLabel,
  unavailableLabel,
  compass = false,
  scaleBar = false,
  testID = 'map',
}: {
  /** Where the camera opens. `null` draws the frame and no camera. */
  center: LngLatPoint | null;
  zoom?: number;
  /** The IGN's orthophoto, under the labels. Off by default. */
  orthophoto?: boolean;
  height?: number;
  /** A tap on the map, in the order a human reads: latitude and longitude. */
  onPress?: (point: LngLatPoint) => void;
  /** Where the map settled after a drag. Used by the picker's crosshair. */
  onRegionChange?: (point: LngLatPoint) => void;
  /** Sources and layers: `ZonesLayer`, a marker, whatever the screen draws. */
  children?: ReactNode;
  /** What the square IS, for whoever cannot see it. */
  label: string;
  loadingLabel: string;
  unavailableLabel: string;
  compass?: boolean;
  scaleBar?: boolean;
  testID?: string;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const loaded = useBaseMap();
  // The SAME source `useTheme` reads, asked directly rather than inferred back
  // out of a colour: the base map has to invert with the phone's setting like
  // everything around it, and deriving the scheme from a hexadecimal would break
  // the day a token moves.
  const dark = useColorScheme() === 'dark';

  const frame = {
    height,
    borderRadius: radius.md,
    borderWidth: border.regular,
    borderColor: colors.border,
    backgroundColor: colors.muted,
    overflow: 'hidden' as const,
  };

  // The WIDTH is the container's, always (ADR-058): a parent that lays its children
  // out with `alignItems: 'flex-start'` (fly.tsx does, for the orthophoto button
  // under the map) would otherwise shrink the frame to the width of the credit line
  // under it — measured on the iPhone 17 Pro Max capture of the 0.4.0 store set, the
  // map stopped ~36 pt short of the cards below it.
  if (loaded.state !== 'ready') {
    return (
      <View style={{ gap: space.sm, alignSelf: 'stretch' }}>
        <View
          testID={`${testID}-placeholder`}
          accessible
          accessibilityRole="image"
          accessibilityLabel={label}
          style={[frame, { alignItems: 'center', justifyContent: 'center' }]}
        >
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {loaded.state === 'loading' ? loadingLabel : unavailableLabel}
          </Text>
        </View>
      </View>
    );
  }

  const style: StyleJson = themedStyle(loaded.map.style, dark);
  const beforeId = firstLabelLayer(style);

  return (
    <View style={{ gap: space.sm, alignSelf: 'stretch' }}>
      <View
        accessible
        accessibilityRole="image"
        accessibilityLabel={label}
        style={frame}
        testID={`${testID}-frame`}
      >
        <LibreMap
          testID={testID}
          mapStyle={style}
          style={{ flex: 1 }}
          // North stays up: no rotation, no pitch. The web takes the same
          // decision on all six of its maps.
          touchRotate={false}
          touchPitch={false}
          compass={compass}
          scaleBar={scaleBar}
          // Ours is printed under the frame and is never behind a tap.
          attribution={false}
          logo={false}
          onPress={(event: NativeSyntheticEvent<{ lngLat: [number, number] }>) => {
            const lngLat = event?.nativeEvent?.lngLat;
            if (!onPress || !lngLat) return;
            onPress({ lat: lngLat[1], lon: lngLat[0] });
          }}
          onRegionDidChange={(event: NativeSyntheticEvent<{ center: [number, number] }>) => {
            const at = event?.nativeEvent?.center;
            if (!onRegionChange || !at) return;
            onRegionChange({ lat: at[1], lon: at[0] });
          }}
        >
          {center ? (
            <Camera
              testID={`${testID}-camera`}
              initialViewState={{ center: [center.lon, center.lat], zoom }}
              maxZoom={MAX_ZOOM}
            />
          ) : null}
          {orthophoto ? (
            <RasterSource testID={`${testID}-pnoa-source`} id={PNOA_ID} {...pnoaSource()}>
              {/* Under the first symbol layer: the imagery covers the vector
                  fill and the place names stay on top, which is what reproduces
                  the old `mapTypeId: 'hybrid'`. */}
              <Layer
                testID={`${testID}-pnoa-layer`}
                id={PNOA_ID}
                type="raster"
                source={PNOA_ID}
                {...(beforeId ? { beforeId } : {})}
              />
            </RasterSource>
          ) : null}
          {children}
        </LibreMap>
      </View>
      {/* A licence condition, printed under the map and never behind an «i».
          The PNOA line comes and goes with the imagery, exactly as MapLibre's
          own attribution control would have done. */}
      <View>
        <Text
          testID={`${testID}-credit-base`}
          style={[type.monoSmall, { color: colors.mutedForeground }]}
        >
          {loaded.map.credit || OPENFREEMAP_CREDIT}
        </Text>
        {orthophoto ? (
          <Text
            testID={`${testID}-credit-pnoa`}
            style={[type.monoSmall, { color: colors.mutedForeground }]}
          >
            {PNOA_CREDIT}
          </Text>
        ) : null}
      </View>
    </View>
  );
}
