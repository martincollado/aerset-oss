// SPDX-License-Identifier: AGPL-3.0-or-later
import { Image, Text, useWindowDimensions, View } from 'react-native';
import Svg, { Circle, Path } from 'react-native-svg';
import { toneInk } from '@/map/style';
import { useTheme } from '@/theme/useTheme';
import type { ChipTone } from '@/ui';
import {
  type Bounds,
  boundsOfRings,
  PNOA_CREDIT,
  POINT_ZOOM,
  project,
  ringPath,
  tileGrid,
} from './tiles';

/**
 * THE ZONE, AS A PICTURE — nine JPEGs and a few paths, no map engine.
 *
 * The measurement that chose a composed raster grid over a `WebView` and over a
 * native MapLibre is in `tiles.ts`'s header, with the numbers — read its
 * amendment too: since wave 70 there IS a native map (`src/map/*`) and this file
 * keeps its own job, which is the PICTURE of a place. This file is the
 * frame: the orthophoto underneath, the stored rings over it, the location's own
 * point, and the IGN's credit — which is a **licence condition**, so it is not a
 * prop and cannot be switched off.
 *
 * ## It is not interactive, and that is the web's own decision
 *
 * `DESIGN.md`: a spot's sheet stopped being a paid PNG and became MapLibre with
 * `interactive: false`, so «no hay trampa de scroll en una ficha larga». Here
 * there is no engine to disable — nine `<Image>` and an `<Svg>` do not pan — which
 * gets that property for free and means a thumb dragging down the screen never
 * fights the map for the gesture.
 *
 * ## The colours are the web's, at its own values
 *
 * `components/locations/AreaEditor.tsx` paints each ring `fill-opacity: 0.18` and
 * `line-width: 2` in the tone the ASSESSMENT gave it, and `[id].astro` decides
 * that tone. Both are mirrored (`model.ts::areaTone`), and the one thing added is
 * a **casing** under the stroke, in the paper colour: it is `DESIGN.md`'s decision
 * for the approach route — «TINTA con casing de PAPEL … dos capas, la de abajo del
 * color del fondo, para que se lea igual cuando cruza algo oscuro» — and over an
 * aerial photograph a two-point line of `--ok` across a field of green grass is
 * otherwise simply not there.
 *
 * ## The point is TINTA over PAPEL, and it may not be a colour
 *
 * `--foreground` with a `--background` ring, measured by `DESIGN.md` at 18,15:1
 * and 14,48:1 in the two themes. Not a coloured marker: on this square the red,
 * the amber and the green already say «what applies to this area», so a fourth
 * colour would invent a fourth meaning.
 */
export type MapRing = {
  id: string;
  /** `[[lon, lat], …]`, exactly as `AreaOut.ring` stores it. */
  ring: number[][];
  tone: ChipTone;
};

export function StaticMap({
  rings,
  point,
  emptyLabel,
  label,
}: {
  rings: readonly MapRing[];
  /** The location's own coordinate, when it has one. */
  point: { lat: number; lon: number } | null;
  /** What is said instead of a map when there is nothing to centre it on. */
  emptyLabel: string;
  /** What the square is, for whoever cannot see it. */
  label: string;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const { width } = useWindowDimensions();

  /**
   * The square's side: the device's width less the two paddings between it and
   * the edge — `Screen`'s and `Card`'s, both `space.lg`.
   *
   * Read from the DEVICE and not from a layout callback, which is `DESIGN.md`'s
   * rule for the phone («el tope de ancho lo pone el APARATO») and also what makes
   * this component paint its tiles on the FIRST pass instead of the second: a map
   * that needs a layout round trip is a map that is not in the screenshot, and
   * would not be in a test either.
   */
  const size = Math.max(120, width - space.lg * 4);

  const fromRings = boundsOfRings(rings.map((item) => item.ring));
  const bounds: Bounds | null =
    fromRings ??
    (point ? { west: point.lon, east: point.lon, south: point.lat, north: point.lat } : null);

  if (!bounds) {
    return <Text style={[type.caption, { color: colors.mutedForeground }]}>{emptyLabel}</Text>;
  }

  // A single point has no extent, so a zoom cannot be derived from it: it is asked
  // for explicitly, which is the difference between «a field» and «a square
  // metre». `zoomFor` answers the same value for a degenerate box; passing it here
  // is what makes that decision visible at the call site.
  const degenerate = bounds.east === bounds.west && bounds.north === bounds.south;
  const grid = tileGrid(bounds, { size, ...(degenerate ? { zoom: POINT_ZOOM } : {}) });
  const marker = point ? project(point.lon, point.lat, grid) : null;
  const paths = rings
    .map((item) => ({ id: item.id, d: ringPath(item.ring, grid), ink: toneInk(item.tone, colors) }))
    .filter((item): item is { id: string; d: string; ink: string } => item.d !== null);

  return (
    <View style={{ gap: space.sm }}>
      <View
        accessible
        accessibilityRole="image"
        accessibilityLabel={label}
        style={{
          width: grid.size,
          height: grid.size,
          borderRadius: radius.md,
          borderWidth: border.regular,
          borderColor: colors.border,
          // What a hole in the grid paints: the tiles are dropped rather than
          // asked for outside the world, and outside Spain the layer answers
          // Sentinel rather than a blank (measured, see `tiles.ts`).
          backgroundColor: colors.muted,
          overflow: 'hidden',
        }}
      >
        {grid.tiles.map((tile) => (
          <Image
            key={tile.key}
            source={{ uri: tile.url }}
            // The platform caches by URL, which is why the service's
            // `cache-control: max-age=31536000` was worth measuring: reopening
            // this sheet does not go back to the IGN.
            style={{
              position: 'absolute',
              left: tile.left,
              top: tile.top,
              width: grid.tilePx,
              height: grid.tilePx,
            }}
          />
        ))}
        <Svg width={grid.size} height={grid.size} style={{ position: 'absolute', left: 0, top: 0 }}>
          {/* The casing FIRST, all of it, and then the ink: painted per ring the
              wider paper stroke of the next area would rub out the ink of the
              previous one where two areas touch. */}
          {paths.map((item) => (
            <Path
              key={`casing-${item.id}`}
              d={item.d}
              fill="none"
              stroke={colors.background}
              strokeWidth={4}
            />
          ))}
          {paths.map((item) => (
            <Path
              key={item.id}
              d={item.d}
              fill={item.ink}
              fillOpacity={0.18}
              stroke={item.ink}
              strokeWidth={2}
            />
          ))}
          {marker ? (
            <Circle
              cx={marker.x}
              cy={marker.y}
              r={5}
              fill={colors.foreground}
              stroke={colors.background}
              strokeWidth={2}
            />
          ) : null}
        </Svg>
      </View>
      {/* A licence condition, printed under the image and never behind an «i»:
          `DESIGN.md` — «una atribución detrás de un clic no es una atribución
          visible». */}
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{PNOA_CREDIT}</Text>
    </View>
  );
}
