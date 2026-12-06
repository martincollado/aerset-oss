// SPDX-License-Identifier: AGPL-3.0-or-later
import { Image, Text, useWindowDimensions, View } from 'react-native';
import Svg, { Circle, Path } from 'react-native-svg';
import { PNOA_CREDIT, POINT_ZOOM, project, tileGrid } from '@/locations/tiles';
import { useTheme } from '@/theme/useTheme';
import type { TrackPoint } from './telemetry';
import { boundsOfTrack, downsample, trackPath } from './track';

/**
 * THE FLIGHT'S TRACK, AS A PICTURE — nine JPEGs, one line and a dot.
 *
 * It is `src/locations/StaticMap.tsx` with a different geometry, and the reason
 * it is a second component rather than a prop on that one is that the two draw
 * different KINDS of thing: an area is a closed surface with a tone that comes
 * from an assessment, and a flight is an open line that carries no verdict at
 * all. Folding them together would put a `tone` on a track, and the first person
 * to reach for it would be inventing a judgement about a flight (#223).
 *
 * What IS shared is everything that was hard: `tiles.ts` answers which tiles, at
 * what zoom and where a coordinate lands, and its header carries the measurement
 * that chose a composed raster grid over a `WebView` and over a native MapLibre.
 *
 * ## Not interactive, and on this screen that is the whole point
 *
 * The owner's verdict on the replay was that a scrubbing 3D map is worthless on a
 * phone. Nine `<Image>` and an `<Svg>` cannot pan, so a thumb dragging down the
 * summary never fights the map for the gesture — the property `StaticMap` gets
 * for free and the reason it is the right shape here too.
 *
 * ## The ink, and why the line has a casing
 *
 * `--foreground` over `--background`, the same pair `StaticMap` uses for a
 * location's point and for the same measured reason: over an orthophoto a
 * two-point line in a colour is simply not there where it crosses a dark field.
 * `DESIGN.md` decided this for the approach route — «TINTA con casing de PAPEL …
 * dos capas, la de abajo del color del fondo» — and the take-off point is a dot
 * of ink with a paper ring, not a coloured marker: a colour here would be a
 * fourth meaning on a square that carries no meanings.
 */
export function TrackMap({
  points,
  home,
  emptyLabel,
  label,
  shots = [],
  clips = [],
}: {
  points: readonly TrackPoint[];
  /**
   * The photos the record marked, where it placed them (2026-10-01): a DOT in
   * `--info` with a paper ring — the web ruler's own shape.
   */
  shots?: readonly TrackPoint[];
  /** The stretches it was recording: a DASHED line in `--info` over the track. */
  clips?: readonly (readonly TrackPoint[])[];
  /** Where it took off: the FIRST located sample, which is what the map marks. */
  home: TrackPoint | null;
  /** What is said instead of a map when there is nothing to centre it on. */
  emptyLabel: string;
  /** What the square is, for whoever cannot see it. */
  label: string;
}) {
  const { colors, radius, space, type, border } = useTheme();
  const { width } = useWindowDimensions();

  /**
   * The square's side, read from the DEVICE and not from a layout callback —
   * `DESIGN.md`'s rule for the phone and also what puts this square in the FIRST
   * pass: a map that needs a layout round trip is a map that is not in the
   * screenshot, and would not be in a test either.
   *
   * TWO `space.lg` and not the four `StaticMap` subtracts: that one is drawn
   * inside a `Card`, which has its own gutters, and this one sits straight on
   * `Screen`'s column. Measured on the simulator on 2026-09-10 — with four the
   * square came out 32 pt short of the text beside it, which reads as a ragged
   * right edge rather than as a margin.
   */
  const size = Math.max(120, width - space.lg * 2);

  const thinned = downsample(points);
  const bounds = boundsOfTrack(thinned);

  if (!bounds) {
    return <Text style={[type.caption, { color: colors.mutedForeground }]}>{emptyLabel}</Text>;
  }

  // A flight that never moved — one fix, or every sample at the same place — has
  // no extent, so no zoom can be derived from it. Asking explicitly is the
  // difference between «a field» and «a square metre»; `StaticMap` takes the same
  // decision at the same call.
  const degenerate = bounds.east === bounds.west && bounds.north === bounds.south;
  const grid = tileGrid(bounds, { size, ...(degenerate ? { zoom: POINT_ZOOM } : {}) });
  const path = trackPath(thinned, grid);
  const start = home ? project(home.lon, home.lat, grid) : null;
  const clipPaths = clips
    .map((clip) => trackPath(clip, grid))
    .filter((d): d is string => d !== null);
  const dots = shots
    .map((shot) => project(shot.lon, shot.lat, grid))
    .filter((dot) => Number.isFinite(dot.x) && Number.isFinite(dot.y));

  return (
    <View style={{ gap: space.sm }}>
      <View
        accessible
        accessibilityRole="image"
        accessibilityLabel={label}
        testID="replay-track-map"
        style={{
          width: grid.size,
          height: grid.size,
          borderRadius: radius.md,
          borderWidth: border.regular,
          borderColor: colors.border,
          backgroundColor: colors.muted,
          overflow: 'hidden',
        }}
      >
        {grid.tiles.map((tile) => (
          <Image
            key={tile.key}
            source={{ uri: tile.url }}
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
          {path ? (
            <>
              <Path
                d={path}
                fill="none"
                stroke={colors.background}
                strokeWidth={4}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              <Path
                d={path}
                fill="none"
                stroke={colors.foreground}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            </>
          ) : null}
          {clipPaths.map((d, k) => (
            <Path
              // biome-ignore lint/suspicious/noArrayIndexKey: the clips' order is the record's and never changes under this picture.
              key={`clip-${k}`}
              d={d}
              fill="none"
              stroke={colors.info}
              strokeWidth={4}
              strokeDasharray="6 3"
              strokeLinecap="butt"
              testID="replay-track-clip"
            />
          ))}
          {dots.map((dot, k) => (
            <Circle
              // biome-ignore lint/suspicious/noArrayIndexKey: one dot per photo, in the record's order.
              key={`shot-${k}`}
              cx={dot.x}
              cy={dot.y}
              r={4}
              fill={colors.info}
              stroke={colors.background}
              strokeWidth={1.5}
              testID="replay-track-shot"
            />
          ))}
          {start ? (
            <Circle
              cx={start.x}
              cy={start.y}
              r={5}
              fill={colors.foreground}
              stroke={colors.background}
              strokeWidth={2}
            />
          ) : null}
        </Svg>
      </View>
      {/* A LICENCE CONDITION and never behind an «i»: `DESIGN.md` — «una
          atribución detrás de un clic no es una atribución visible». */}
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{PNOA_CREDIT}</Text>
    </View>
  );
}
