// SPDX-License-Identifier: AGPL-3.0-or-later
import { Marker } from '@maplibre/maplibre-react-native';
import * as Location from 'expo-location';
import { useCallback, useState } from 'react';
import { Text, View } from 'react-native';
import { formatPoint } from '@/fly/point';
import type { MapMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { StudioButton } from '@/ui';
import { type LngLatPoint, MAP_HEIGHT, MapView, POINT_ZOOM } from './MapView';

/**
 * THE PIN PICKER — tap to place, drag to adjust.
 *
 * Mirrors `apps/web/src/components/spots/SpotPicker.tsx`: the same job, the same
 * orthophoto on by default —«quien marca un spot quiere ver el SUELO … no los
 * nombres de las calles»— and the same second point for the take-off spot. What
 * changes is the gesture, and it changes because the library changed under it.
 *
 * ## «Drag to adjust» is a CROSSHAIR and not a draggable pin, and that is measured
 *
 * `@maplibre/maplibre-react-native` **11 has no draggable marker**: `Marker`
 * (which is what v10 called `MarkerView`) takes `lngLat`, `anchor`, `offset`,
 * `selected` and `onPress`, and nothing else — the `draggable` + `dragend` pair
 * the web's `createMarker` uses does not exist on this side. So the second
 * gesture is the one every mapping app on a phone uses anyway and that this one
 * can honour exactly: the map moves under a fixed crosshair and the point follows
 * the CENTRE. It is also the better gesture on a phone for a reason that has
 * nothing to do with the library — a thumb dragging a pin covers the pin.
 *
 * The two gestures are a mode and not a guess: tapping always places, and the
 * crosshair only writes while it is switched on. A map that rewrote the point on
 * every pan would make it impossible to look around before deciding.
 *
 * ## The second point has its own colour, and here that costs nothing
 *
 * `StaticMap` draws a location's point as INK over PAPER and refuses to give it a
 * colour, because on that square red, amber and green already say «what applies
 * to this area» and a fourth colour would invent a fourth meaning. On this screen
 * there are no zones — the web's picker does not draw them either; it answers
 * with a verdict CARD — so `--info` for the take-off point invents nothing. **A
 * screen that ever mounts this picker together with `ZonesLayer` gets that
 * meaning back and has to re-decide**, which is why the two are separate pieces
 * of this kit and not one component.
 *
 * ## The coordinates are a CODE and not a quantity
 *
 * `formatPoint` — five decimals, about a metre, with a POINT in both languages.
 * `src/fly/point.ts` already wrote why: a coordinate is not read, it is
 * transcribed into ENAIRE's viewer and into the Ministry's form.
 */
export function MapPicker({
  value,
  onChange,
  takeoff = null,
  copy,
  orthophoto = true,
  height = MAP_HEIGHT,
  testID = 'picker',
}: {
  value: LngLatPoint | null;
  onChange: (point: LngLatPoint) => void;
  /** The take-off point, when the form carries one. Drawn, never edited here. */
  takeoff?: LngLatPoint | null;
  copy: MapMessages;
  /** The IGN's orthophoto. ON here, unlike the rest of the kit: see the header. */
  orthophoto?: boolean;
  height?: number;
  testID?: string;
}) {
  const { colors, space, type, radius, border } = useTheme();
  const [adjusting, setAdjusting] = useState(false);
  const [locating, setLocating] = useState(false);
  const [failed, setFailed] = useState<'none' | 'denied' | 'failed'>('none');

  const locate = useCallback(async () => {
    setLocating(true);
    setFailed('none');
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (!permission.granted) {
        setFailed('denied');
        return;
      }
      const fix = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      onChange({ lat: fix.coords.latitude, lon: fix.coords.longitude });
    } catch {
      // A phone can hold the permission and still fail to fix a position under a
      // cliff, which is exactly where somebody marks a spot.
      setFailed('failed');
    } finally {
      setLocating(false);
    }
  }, [onChange]);

  const centre = value ?? takeoff;

  return (
    <View style={{ gap: space.md }} testID={testID}>
      <View>
        <MapView
          testID={`${testID}-map`}
          center={centre}
          zoom={POINT_ZOOM}
          orthophoto={orthophoto}
          height={height}
          label={copy.pickerLabel}
          loadingLabel={copy.loading}
          unavailableLabel={copy.unavailable}
          onPress={(point) => onChange(point)}
          onRegionChange={(point) => {
            // Only while the crosshair is on: a map that rewrote the point on
            // every pan could not be looked around before deciding.
            if (adjusting) onChange(point);
          }}
        >
          {value ? (
            <Marker testID={`${testID}-pin`} lngLat={[value.lon, value.lat]}>
              <View
                style={{
                  width: 18,
                  height: 18,
                  borderRadius: radius.full,
                  backgroundColor: colors.foreground,
                  borderWidth: 2,
                  borderColor: colors.background,
                }}
              />
            </Marker>
          ) : null}
          {takeoff ? (
            <Marker testID={`${testID}-takeoff`} lngLat={[takeoff.lon, takeoff.lat]}>
              <View
                style={{
                  width: 14,
                  height: 14,
                  borderRadius: radius.full,
                  backgroundColor: colors.info,
                  borderWidth: 2,
                  borderColor: colors.background,
                }}
              />
            </Marker>
          ) : null}
        </MapView>
        {/* The crosshair sits OVER the frame and never inside the map's tree:
            it is chrome of this component, not a layer of the style. */}
        {adjusting ? (
          <View
            testID={`${testID}-crosshair`}
            pointerEvents="none"
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              top: 0,
              height,
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <View
              style={{
                width: 26,
                height: 26,
                borderRadius: radius.full,
                borderWidth: border.regular,
                borderColor: colors.foreground,
                backgroundColor: 'transparent',
              }}
            />
          </View>
        ) : null}
      </View>

      <Text testID={`${testID}-readout`} style={[type.mono, { color: colors.foreground }]}>
        {value ? formatPoint(value.lat, value.lon) : copy.noPoint}
      </Text>
      {takeoff ? (
        <Text style={[type.monoSmall, { color: colors.info }]}>
          {copy.takeoffLabel}
          {'  ·  '}
          {formatPoint(takeoff.lat, takeoff.lon)}
        </Text>
      ) : null}

      <Text style={[type.caption, { color: colors.mutedForeground }]}>{copy.pickerHint}</Text>

      <View style={{ flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' }}>
        <StudioButton
          label={copy.useMyPosition}
          variant="outline"
          glyph="go"
          busy={locating}
          onPress={() => void locate()}
        />
        <StudioButton
          label={adjusting ? copy.adjustStop : copy.adjustStart}
          variant="outline"
          onPress={() => setAdjusting((on) => !on)}
        />
      </View>

      {failed === 'denied' ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.permissionDenied}
        </Text>
      ) : null}
      {failed === 'failed' ? (
        <Text style={[type.caption, { color: colors.destructive }]}>{copy.locationFailed}</Text>
      ) : null}
    </View>
  );
}
