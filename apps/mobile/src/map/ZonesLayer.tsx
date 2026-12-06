// SPDX-License-Identifier: AGPL-3.0-or-later
import { GeoJSONSource, Layer } from '@maplibre/maplibre-react-native';
import type { components } from '@/api/schema';
import { zoneClassTone } from '@/fly/point';
import type { Palette } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';
import { toneInk } from './style';

/**
 * ENAIRE'S UAS ZONES, WITH THE WEB'S OWN COLOURS.
 *
 * ## Where the classification comes from, and why it is not a second opinion
 *
 * `apps/web/src/components/spots/VolarMap.tsx` colours a zone by its servAIS
 * CLASS — `PROHIBITED`/`REQ_AUTHORIZATION` in `--destructive`,
 * `RESTRICTED`/`REQ_NOTIFICATION`/`CONDITIONAL` in `--warn`, `INFORMATION` in
 * `--info`, and anything else grey «porque tintarlo de rojo o de ámbar afirmaría
 * algo que no sabemos». That table already lives on this phone, copied by name in
 * `src/fly/point.ts` (`ZONE_CLASS_TONE`) with its own header explaining the copy,
 * and this component asks it through `zoneClassTone` rather than reading it
 * again: two readings of one table are two opinions about the same polygon.
 *
 * The colour itself is `toneInk`, which is the table `StaticMap` already used —
 * so the raster card of a location and the vector map of «Volar aquí» cannot
 * paint the same severity in two colours.
 *
 * ## Which payload, and why not the other one
 *
 * `ZonePolygon` — the shape of `GET /v1/geo/public/zones` — and NOT
 * `AirspaceZone`. Measured in `src/fly/point.ts`: the class does not travel on
 * `/v1/geo/airspace` (its `kind` is ENAIRE's airspace TYPE, «CTR», «TMA»…), and
 * its `rings` are optional. The box route carries `rings` as required and `kind`
 * as the permission class, which is exactly the pair this layer needs.
 *
 * ## One source and two layers, never an object per zone
 *
 * The web's own reasoning, kept: with a source per zone they have to be created
 * and destroyed on every repaint, which is where the accumulated translucent
 * layers darkening the map came from. The colour rides INSIDE each feature
 * (`['get', 'color']`), so a repaint is one `data` prop.
 *
 * The values are the web's to the number: `fill-opacity: 0.12`, `line-opacity:
 * 0.7`, `line-width: 1.2`. `StaticMap`'s ring is 0.18/2 and that is not a drift —
 * that one draws a stored area over an orthophoto with a paper casing under it;
 * this one draws live airspace over a vector base map.
 */
export type ZonePolygon = components['schemas']['ZonePolygon'];

/** The id the source and its two layers are registered under. */
export const ZONES_SOURCE = 'uas-zones';

/** `[[[lon, lat], …]]` — servAIS already gives GeoJSON's order, unlike Google's. */
type ZoneFeature = {
  type: 'Feature';
  properties: { color: string; name: string };
  geometry: { type: 'Polygon'; coordinates: number[][][] };
};

/**
 * The zones as one collection, each feature carrying its own colour.
 *
 * A zone with no ring is DROPPED rather than drawn at (0, 0): the record has no
 * shape for it, and a polygon invented on the null island is the one answer this
 * layer must never produce.
 */
export function zonesCollection(
  zones: readonly ZonePolygon[],
  colors: Palette,
): { type: 'FeatureCollection'; features: ZoneFeature[] } {
  const features: ZoneFeature[] = [];
  for (const zone of zones) {
    const rings = zone.rings ?? [];
    if (rings.length === 0) continue;
    features.push({
      type: 'Feature',
      properties: { color: toneInk(zoneClassTone(zone.kind), colors), name: zone.name },
      geometry: { type: 'Polygon', coordinates: rings },
    });
  }
  return { type: 'FeatureCollection', features };
}

export function ZonesLayer({
  zones,
  id = ZONES_SOURCE,
  testID = 'zones',
}: {
  zones: readonly ZonePolygon[];
  id?: string;
  testID?: string;
}) {
  const { colors } = useTheme();
  return (
    <GeoJSONSource testID={`${testID}-source`} id={id} data={zonesCollection(zones, colors)}>
      <Layer
        testID={`${testID}-fill`}
        id={`${id}-fill`}
        type="fill"
        source={id}
        paint={{ 'fill-color': ['get', 'color'], 'fill-opacity': 0.12 }}
      />
      <Layer
        testID={`${testID}-line`}
        id={`${id}-line`}
        type="line"
        source={id}
        paint={{ 'line-color': ['get', 'color'], 'line-opacity': 0.7, 'line-width': 1.2 }}
      />
    </GeoJSONSource>
  );
}
