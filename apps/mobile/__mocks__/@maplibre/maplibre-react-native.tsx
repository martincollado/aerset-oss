// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from 'react';
import { View, type ViewProps } from 'react-native';

/**
 * THE NATIVE MAP, AS A VIEW.
 *
 * `@maplibre/maplibre-react-native` is a NATIVE module: its components resolve
 * to views that only exist inside a dev client built after the package was
 * added, so under jest they resolve to nothing and any screen that mounts a map
 * dies at import time. This is a MANUAL MOCK of a node module, so jest picks it
 * up on its own for every suite — including `src/fly/screen.test.tsx`, which
 * knows nothing about maps and now renders one.
 *
 * **It renders props onto a `View` on purpose.** A double that swallowed them
 * would let a test pass while the component handed MapLibre a layer with no
 * paint or a source with no data, which is exactly the half these tests exist to
 * pin: the tests read `id`, `paint` and `data` back out of the tree, and fire
 * `press` through the `onPress` this passes down.
 *
 * What it deliberately does NOT do is behave like a map — no camera, no
 * projection, no style loading. Anything that needs the real engine is checked in
 * the simulator against a rebuilt client, and this file's header is where that
 * limitation is written down rather than assumed.
 */
type AnyProps = ViewProps & { children?: ReactNode } & Record<string, unknown>;

function passthrough(fallbackTestID: string) {
  return function Mocked({ children, ...props }: AnyProps) {
    return (
      <View testID={fallbackTestID} {...props}>
        {children}
      </View>
    );
  };
}

export const Map = passthrough('maplibre-map');
export const Camera = passthrough('maplibre-camera');
export const Marker = passthrough('maplibre-marker');
export const RasterSource = passthrough('maplibre-raster-source');
export const GeoJSONSource = passthrough('maplibre-geojson-source');
export const VectorSource = passthrough('maplibre-vector-source');
export const ImageSource = passthrough('maplibre-image-source');
export const Layer = passthrough('maplibre-layer');
export const UserLocation = passthrough('maplibre-user-location');
export const Images = passthrough('maplibre-images');
export const ViewAnnotation = passthrough('maplibre-view-annotation');
export const Callout = passthrough('maplibre-callout');

export const LogManager = { setLogLevel: () => {} };
export const OfflineManager = {};
export const LocationManager = {};
