// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The cluster rules, exercised without a browser.
 *
 * Runs with `node --test` from `apps/web` (`pnpm test`) and from the panel, for
 * the same reason as `packages/numbers/numbers.test.ts`: `clusters.ts` imports
 * nothing, so no bundler is needed. What MapLibre does with these layers is
 * looked at in a browser, and that is written in the file's header.
 */

import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  CLUSTER_MAX_ZOOM,
  CLUSTER_RADIUS_PX,
  clusteredSource,
  clusterLayerIds,
  clusterLayers,
  clusterMaxZoomFor,
  hitOf,
  IS_CLUSTER,
  IS_POINT,
  keepPinImages,
  labelFont,
  PIN_HEIGHT,
  PIN_TIP,
  pinImageId,
  pinLayer,
  pointCollection,
  readMapAnswer,
  snapBounds,
  zoomIntoCluster,
} from './clusters.ts';

test('the source clusters with the shared radius and ceiling', () => {
  const data = pointCollection([], () => [0, 0], () => ({}));
  const source = clusteredSource(data);
  assert.equal(source.type, 'geojson');
  assert.equal(source.cluster, true);
  assert.equal(source.clusterRadius, CLUSTER_RADIUS_PX);
  assert.equal(source.clusterMaxZoom, CLUSTER_MAX_ZOOM);
  assert.equal(clusteredSource(data, 9).clusterMaxZoom, 9);
});

test('a map that stops early separates its spots BEFORE its ceiling', () => {
  // The home showcase stops at 10: a cluster that only splits at 13 there is a
  // «2» that can never be opened.
  assert.equal(clusterMaxZoomFor(10), 9);
  assert.equal(clusterMaxZoomFor(22), CLUSTER_MAX_ZOOM);
  assert.equal(clusterMaxZoomFor(undefined), CLUSTER_MAX_ZOOM);
  assert.equal(clusterMaxZoomFor(Number.NaN), CLUSTER_MAX_ZOOM);
  assert.equal(clusterMaxZoomFor(0.5), 0);
});

test('the cluster layers are ink on paper, with a raw count and no hiding', () => {
  const [circles, counts] = clusterLayers('spots', { ink: '#111111', paper: '#fefefe' }, ['F B']);
  const ids = clusterLayerIds('spots');
  assert.equal(circles.id, ids.circles);
  assert.equal(counts.id, ids.counts);
  assert.deepEqual(circles.filter, IS_CLUSTER);
  assert.deepEqual(counts.filter, IS_CLUSTER);
  assert.equal(circles.paint['circle-color'], '#fefefe');
  assert.equal(circles.paint['circle-stroke-color'], '#111111');
  assert.equal(counts.paint['text-color'], '#111111');
  // Not the abbreviated count: supercluster writes «1.2k», English decimals.
  assert.deepEqual(counts.layout['text-field'], ['to-string', ['get', 'point_count']]);
  assert.deepEqual(counts.layout['text-font'], ['F B']);
  assert.equal(counts.layout['text-allow-overlap'], true);
  assert.equal(counts.layout['text-ignore-placement'], true);
});

test('the pin layer anchors the TIP and never hides a spot', () => {
  const layer = pinLayer('spots', 34);
  assert.equal(layer.id, clusterLayerIds('spots').points);
  assert.deepEqual(layer.filter, IS_POINT);
  assert.deepEqual(layer.layout['icon-image'], ['get', 'icon']);
  assert.equal(layer.layout['icon-size'], 34 / PIN_HEIGHT);
  assert.equal(layer.layout['icon-anchor'], 'bottom');
  assert.deepEqual(layer.layout['icon-offset'], [0, PIN_TIP]);
  // Offset × size is the same 9/54 of the height the DOM marker used.
  assert.ok(Math.abs(layer.layout['icon-offset'][1] * layer.layout['icon-size'] - 34 * (9 / 54)) < 1e-9);
  assert.equal(layer.layout['icon-allow-overlap'], true);
  assert.equal(layer.layout['icon-ignore-placement'], true);
});

test('the count font is read from the style, bold when there is one', () => {
  const layers = [
    { type: 'background' },
    { type: 'symbol', layout: { 'text-font': ['Noto Sans Regular'] } },
    { type: 'line', layout: { 'text-font': ['Not A Label Bold'] } },
    { type: 'symbol', layout: { 'text-font': ['Noto Sans Bold'] } },
  ];
  assert.deepEqual(labelFont(layers), ['Noto Sans Bold']);
  assert.deepEqual(labelFont(layers.slice(0, 2)), ['Noto Sans Regular']);
  assert.deepEqual(labelFont([]), ['Noto Sans Regular']);
  assert.deepEqual(labelFont(null), ['Noto Sans Regular']);
});

test('a coordinate that is not a number is left out, never planted at 0,0', () => {
  const rows = [
    { id: 'a', lat: 43.46, lon: -3.8 },
    { id: 'b', lat: Number.NaN, lon: -3.8 },
    { id: 'c', lat: 40.4, lon: Number.POSITIVE_INFINITY },
  ];
  const fc = pointCollection(
    rows,
    (r) => [r.lon, r.lat],
    (r) => ({ id: r.id }),
  );
  assert.equal(fc.type, 'FeatureCollection');
  assert.equal(fc.features.length, 1);
  assert.deepEqual(fc.features[0].geometry.coordinates, [-3.8, 43.46]);
  assert.deepEqual(fc.features[0].properties, { id: 'a' });
});

test('a click tells a cluster from a spot, top-most first', () => {
  const cluster = {
    properties: { cluster: true, cluster_id: 7, point_count: 12 },
    geometry: { type: 'Point', coordinates: [-3.7, 40.4] },
  };
  const spot = { properties: { id: 'spot-1', icon: pinImageId('libre') } };
  assert.deepEqual(hitOf([cluster, spot]), {
    kind: 'cluster',
    clusterId: 7,
    count: 12,
    lngLat: [-3.7, 40.4],
  });
  assert.deepEqual(hitOf([spot, cluster]), { kind: 'point', id: 'spot-1' });
  assert.equal(hitOf([]), null);
  assert.equal(hitOf(null), null);
  // A feature of the base map under the pointer is nothing of ours.
  assert.equal(hitOf([{ properties: { name: 'Santander' } }]), null);
  // A cluster with no usable geometry is skipped, not zoomed to NaN.
  assert.deepEqual(hitOf([{ properties: { cluster: true, cluster_id: 1 } }, spot]), {
    kind: 'point',
    id: 'spot-1',
  });
});

test('zooming into a cluster eases to its split zoom, capped at the ceiling', async () => {
  const eased: unknown[] = [];
  const map = {
    getSource: () => ({ getClusterExpansionZoom: async (id: number) => (id === 1 ? 9 : 25) }),
    getMaxZoom: () => 18,
    easeTo: (o: unknown) => eased.push(o),
  };
  assert.equal(await zoomIntoCluster(map, 'spots', { clusterId: 1, lngLat: [1, 2] }), 9);
  assert.equal(await zoomIntoCluster(map, 'spots', { clusterId: 2, lngLat: [1, 2] }), 18);
  assert.deepEqual(eased, [
    { center: [1, 2], zoom: 9 },
    { center: [1, 2], zoom: 18 },
  ]);
  const gone = { getSource: () => undefined, getMaxZoom: () => 18, easeTo: () => eased.push('x') };
  assert.equal(await zoomIntoCluster(gone, 'spots', { clusterId: 1, lngLat: [1, 2] }), null);
  assert.equal(eased.length, 2);
});

test('pin images are added once and re-added when the style loses them', () => {
  const have = new Set<string>();
  const added: string[] = [];
  let missing: ((e: { id: string }) => void) | null = null;
  const map = {
    hasImage: (id: string) => have.has(id),
    addImage: (id: string) => {
      have.add(id);
      added.push(id);
    },
    on: (_: 'styleimagemissing', fn: (e: { id: string }) => void) => {
      missing = fn;
    },
  };
  const image = { width: 1, height: 1, data: new Uint8ClampedArray(4) };
  keepPinImages(map, { [pinImageId('libre')]: image });
  assert.deepEqual(added, ['ll-pin-libre']);
  // A theme swap that rebuilt the style: the image is gone and is asked for.
  have.clear();
  missing?.({ id: 'll-pin-libre' });
  // An image that is not ours is left to whoever owns it.
  missing?.({ id: 'somebody-else' });
  assert.deepEqual(added, ['ll-pin-libre', 'll-pin-libre']);
});

test('the compact answer is read by column NAME, not by position', () => {
  const answer = readMapAnswer({
    columns: ['lat', 'slug', 'extra', 'name', 'lon', 'verdict'],
    rows: [
      [43.46, 'faro', 'x', 'Faro', -3.8, 'libre'],
      [Number.NaN, 'roto', 'x', 'Roto', -3.8, 'libre'],
      ['43', 'texto', 'x', 'Texto', -3.8, 'libre'],
    ],
    count: 3,
    ceiling: 20000,
    capped: true,
  });
  assert.deepEqual(answer.spots, [
    { slug: 'faro', name: 'Faro', lon: -3.8, lat: 43.46, verdict: 'libre' },
  ]);
  assert.equal(answer.count, 1);
  assert.equal(answer.ceiling, 20000);
  assert.equal(answer.capped, true);
  // `capped` is only ever true when the API said exactly that.
  assert.equal(readMapAnswer({ columns: ['slug', 'name', 'lon', 'lat', 'verdict'], rows: [], capped: 'yes' }).capped, false);
});

test('an answer missing a column the map needs is an error, not empty pins', () => {
  assert.throws(() => readMapAnswer({ columns: ['slug', 'lon', 'lat', 'verdict'], rows: [] }), /name/);
  assert.throws(() => readMapAnswer([]), /columns/);
  assert.throws(() => readMapAnswer(null), /columns/);
});

test('a viewport is snapped OUTWARD to a nice step, so a small pan repeats the URL', () => {
  const a = snapBounds({ north: 40.4712, south: 40.3703, east: -3.6391, west: -3.7604 });
  const b = snapBounds({ north: 40.4731, south: 40.3722, east: -3.6377, west: -3.7619 });
  assert.deepEqual(a, b);
  // Outward: the snapped box contains the original.
  assert.ok(a.north >= 40.4712 && a.south <= 40.3703 && a.east >= -3.6391 && a.west <= -3.7604);
  // A step from the 1-2-5 series near an eighth of the span (0.12° → 0.02).
  assert.deepEqual(a, { north: 40.48, south: 40.36, east: -3.62, west: -3.78 });
});

test('a snapped box the API would refuse is not sent: the original is', () => {
  const wide = { north: 44.2, south: 27.4, east: 4.6, west: -18.4 };
  // 23° wide; snapping to 5° steps would make it 25°, over the API's 24°.
  assert.deepEqual(snapBounds(wide), wide);
  const flat = { north: 1, south: 1, east: 2, west: 2 };
  assert.deepEqual(snapBounds(flat), flat);
});
