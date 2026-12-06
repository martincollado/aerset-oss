// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  Camera,
  type CameraRef,
  GeoJSONSource,
  Layer,
  Map as LibreMap,
  Marker,
} from '@maplibre/maplibre-react-native';
import { Crosshair } from 'lucide-react-native';
import { useRef, useState } from 'react';
import { Pressable, Text, useColorScheme, View } from 'react-native';
import { firstLabelLayer, OPENFREEMAP_CREDIT, themedStyle, useBaseMap, ZonesLayer } from '@/map';
import { useTheme } from '@/theme/useTheme';
import { Icon } from '@/ui';
import type { PackedZone } from './core';
import { ringAround, type TrafficAircraft } from './model';

/**
 * The command post's 2D map (#341): the point, the 1/3/5 km reading rings, the UAS
 * zones over the point and the visible traffic — and nothing 3D, on any phone or
 * tablet (the owner's rule: 3D is the desktop web's).
 *
 * It is the kit's MapLibre (`src/map`) with what the kit's `MapView` cannot do:
 * FILL its container (the tablet's map is the left half of the screen, not a
 * 280 pt card) and re-centre on demand. North stays up and nothing rotates, the
 * same decision as every other map of the app.
 *
 * Traffic is drawn the way the web draws it, by SHAPE and never by a second colour:
 * filled for ADS-B, outlined for OGN, in `--info` because it is information and not
 * a condition; the aircraft the traffic alert is about carries a `--warn` ring.
 * With no line the screen passes no aircraft at all — an old position of an
 * aircraft is a lie about where it is.
 *
 * The OUTER ring is the traffic's (`scopeKm`, the API's `radius_km`, 15 km today),
 * dashed in `--info` and labelled «15 KM · TRÁFICO VISIBLE», and the frame fits it:
 * the owner could not tell why no aircraft showed, because nothing said the traffic
 * is the SHOOT's only. The number is the API's, never written here.
 */

export const RING_KM = [1, 3, 5] as const;
/** What the frame has to hold: the outer reading ring, plus a margin. */
const FRAME_KM = 5.3;

/**
 * The zoom at which `FRAME_KM` fits HALF the shorter side of the map. A fixed zoom
 * fitted the tablet and cut the phone's 210 pt map at about 2 km, so the aircraft
 * of a traffic alert at 3 km was off the map. MapLibre's tiles are 512 px, so a
 * metre per point at zoom 0 on the equator is 78 271,52.
 */
export function zoomToFit(lat: number, shorterSide: number, frameKm: number = FRAME_KM): number {
  if (shorterSide <= 0) return 11;
  const perPoint = (frameKm * 1000) / (shorterSide / 2);
  const z = Math.log2((78271.52 * Math.cos((lat * Math.PI) / 180)) / perPoint);
  return Math.max(7, Math.min(15, z));
}

export function LiveMap({
  lat,
  lon,
  zones,
  aircraft,
  alerted,
  label,
  words,
  scopeKm = null,
  testID = 'live-map',
}: {
  lat: number;
  lon: number;
  zones: readonly PackedZone[];
  aircraft: readonly TrafficAircraft[];
  alerted: TrafficAircraft | null;
  label: string;
  words: {
    loading: string;
    unavailable: string;
    recenter: string;
    caveat: string;
    /** «tráfico visible», after the outer ring's «15 KM ·». */
    trafficScope: string;
  };
  /** How far the traffic reaches, as the API serves it (`radius_km`); null until known. */
  scopeKm?: number | null;
  testID?: string;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const dark = useColorScheme() === 'dark';
  const loaded = useBaseMap();
  const camera = useRef<CameraRef>(null);
  const [side, setSide] = useState<number | null>(null);
  const scope = scopeKm !== null && Number.isFinite(scopeKm) && scopeKm > 0 ? scopeKm : null;
  const zoom = zoomToFit(lat, side ?? 0, scope !== null ? scope + 0.3 : FRAME_KM);

  if (loaded.state !== 'ready') {
    return (
      <View
        testID={`${testID}-placeholder`}
        style={{
          flex: 1,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: colors.muted,
        }}
      >
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {loaded.state === 'loading' ? words.loading : words.unavailable}
        </Text>
      </View>
    );
  }

  const style = themedStyle(loaded.map.style, dark);
  const beforeId = firstLabelLayer(style);
  const rings = {
    type: 'FeatureCollection' as const,
    features: RING_KM.map((km) => ({
      type: 'Feature' as const,
      properties: { km },
      geometry: { type: 'LineString' as const, coordinates: ringAround(lat, lon, km) },
    })),
  };

  return (
    <View
      style={{ flex: 1 }}
      accessible
      accessibilityRole="image"
      accessibilityLabel={label}
      onLayout={(e) => {
        const { width, height } = e.nativeEvent.layout;
        setSide(Math.min(width, height));
      }}
    >
      {side === null ? null : (
        <LibreMap
          testID={testID}
          mapStyle={style}
          style={{ flex: 1 }}
          touchRotate={false}
          touchPitch={false}
          compass={false}
          scaleBar={false}
          attribution={false}
          logo={false}
        >
          <Camera
            ref={camera}
            initialViewState={{ center: [lon, lat], zoom }}
            maxZoom={17}
            minZoom={7}
          />
          <ZonesLayer zones={zones as never} id="live-zones" testID={`${testID}-zones`} />
          <GeoJSONSource id="live-rings" data={rings}>
            <Layer
              id="live-rings-line"
              type="line"
              source="live-rings"
              {...(beforeId ? { beforeId } : {})}
              paint={{
                'line-color': colors.mutedForeground,
                'line-opacity': 0.55,
                'line-width': 1,
                'line-dasharray': [2, 2],
              }}
            />
          </GeoJSONSource>
          {scope !== null ? (
            <GeoJSONSource
              id="live-scope"
              data={{
                type: 'FeatureCollection' as const,
                features: [
                  {
                    type: 'Feature' as const,
                    properties: { km: scope },
                    geometry: {
                      type: 'LineString' as const,
                      coordinates: ringAround(lat, lon, scope),
                    },
                  },
                ],
              }}
            >
              <Layer
                id="live-scope-line"
                type="line"
                source="live-scope"
                {...(beforeId ? { beforeId } : {})}
                paint={{ 'line-color': colors.info, 'line-width': 1.5, 'line-dasharray': [4, 3] }}
              />
            </GeoJSONSource>
          ) : null}
          {scope !== null ? (
            // Due NORTH, inside the ring: the bottom edge carries the caveat and the
            // credit, which would hide it.
            <Marker
              lngLat={ringAround(lat, lon, scope, 4)[0] as [number, number]}
              anchor="top"
              testID={`${testID}-scope`}
            >
              <Text
                style={[
                  type.metaXs,
                  {
                    color: colors.info,
                    backgroundColor: colors.background,
                    paddingHorizontal: space.xs,
                    paddingVertical: 2,
                    borderRadius: radius.sm,
                  },
                ]}
              >
                {`${scope} KM · ${words.trafficScope}`}
              </Text>
            </Marker>
          ) : null}
          <Marker lngLat={[lon, lat]} anchor="center" testID={`${testID}-point`}>
            <View
              style={{
                width: 22,
                height: 22,
                borderRadius: 11,
                borderWidth: 2,
                borderColor: colors.foreground,
                backgroundColor: colors.background,
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <View
                style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.foreground }}
              />
            </View>
          </Marker>
          {aircraft.map((a) => {
            const hot = alerted !== null && a === alerted;
            const ogn = a.source === 'ogn';
            return (
              <Marker
                key={`${a.source}-${a.lat}-${a.lon}-${a.altitude_ft ?? 'x'}`}
                lngLat={[a.lon, a.lat]}
                anchor="center"
                testID={`${testID}-aircraft`}
              >
                <View
                  style={{
                    width: hot ? 26 : 16,
                    height: hot ? 26 : 16,
                    borderRadius: 13,
                    borderWidth: hot ? 2 : 0,
                    borderColor: colors.warn,
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  <View
                    style={{
                      width: 12,
                      height: 12,
                      borderRadius: 6,
                      borderWidth: 2,
                      borderColor: colors.info,
                      backgroundColor: ogn ? colors.background : colors.info,
                    }}
                  />
                </View>
              </Marker>
            );
          })}
        </LibreMap>
      )}

      <Pressable
        accessibilityRole="button"
        accessibilityLabel={words.recenter}
        onPress={() => camera.current?.easeTo({ center: [lon, lat], zoom, duration: 400 })}
        hitSlop={8}
        style={({ pressed }) => ({
          position: 'absolute',
          top: space.md,
          right: space.md,
          width: 44,
          height: 44,
          borderRadius: radius.md,
          borderWidth: border.regular,
          borderColor: colors.controlBorder,
          backgroundColor: pressed ? colors.accent : colors.background,
          alignItems: 'center',
          justifyContent: 'center',
        })}
      >
        <Icon icon={Crosshair} size={18} />
      </Pressable>

      <View
        pointerEvents="none"
        style={{
          position: 'absolute',
          left: space.sm,
          right: space.sm,
          bottom: space.sm,
          // Stacked, never side by side: on a phone the credit takes the whole width
          // and squeezed the caveat into a column one syllable wide.
          alignItems: 'flex-start',
          gap: space.xs,
        }}
      >
        <Text
          style={[
            type.metaXs,
            {
              color: colors.foreground,
              backgroundColor: colors.background,
              paddingHorizontal: space.xs,
              paddingVertical: 2,
              borderRadius: radius.sm,
            },
          ]}
        >
          {words.caveat}
        </Text>
        <Text
          style={[
            type.metaXs,
            {
              color: colors.mutedForeground,
              backgroundColor: colors.background,
              paddingHorizontal: space.xs,
              paddingVertical: 2,
              borderRadius: radius.sm,
              textTransform: 'none',
            },
          ]}
        >
          {loaded.map.credit || OPENFREEMAP_CREDIT}
        </Text>
      </View>
    </View>
  );
}
