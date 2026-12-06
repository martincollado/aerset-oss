// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE MAP KIT. One import for every screen that draws a map somebody touches.
 *
 * `src/locations/StaticMap.tsx` is NOT here and does not move: that is the
 * picture of a place — nine raster tiles and an `<Svg>`, no engine, no gesture to
 * lose — and it keeps every card that shows one. What lives here is the other
 * half, the map with a pin you move and layers you turn on, which needs the
 * native module the dev client carries and Expo Go could not.
 */

export { MapPicker } from './MapPicker';
export { type LngLatPoint, MAP_HEIGHT, MAX_ZOOM, MapView, POINT_ZOOM, useBaseMap } from './MapView';
export {
  type BaseMap,
  baseMap,
  firstLabelLayer,
  forgetBaseMap,
  OPENFREEMAP_CREDIT,
  OPENFREEMAP_STYLE,
  PNOA_ATTRIBUTION,
  PNOA_CREDIT,
  PNOA_ID,
  PNOA_MAX_ZOOM,
  PNOA_TILE_SIZE,
  PNOA_TILE_TEMPLATE,
  pnoaSource,
  type StyleJson,
  themedStyle,
  toneInk,
} from './style';
export { ZONES_SOURCE, type ZonePolygon, ZonesLayer, zonesCollection } from './ZonesLayer';
