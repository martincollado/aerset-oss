# SPDX-License-Identifier: AGPL-3.0-or-later
"""Just enough of the Mapbox Vector Tile format to read ONE layer out of a tile.

Issue #292. The shoot's 3D view extrudes OpenFreeMap's `building` layer in the
browser, where MapLibre reads the tile; but the owner's rule for phones (2026-09-23:
«en móvil nada de 3D», a text summary of the SAME information instead) means the
server has to be able to say «the tallest buildings within 300 m and how far they
are» too, and the only nationwide source with heights is that same tile. So this
module decodes it, with no dependency: the format is a protocol buffer of four
messages (specification 2.1, github.com/mapbox/vector-tile-spec), and reading one
layer of it is a varint reader and a geometry command interpreter.

## What it reads and what it skips

- **Only the layer that is asked for.** A layer is a length-delimited field of the
  tile, so every other layer is skipped by its length without decoding a byte of
  it — measured on the z14 tile over central Madrid (1.013.198 bytes raw), which is
  why decoding it is fast enough to sit in a request path.
- **Feature ids** (the tile's `id` field, which OpenMapTiles fills with the OSM id),
  so a building that two neighbouring tiles both carry — the tile buffer — is
  counted once.
- **Every value type** of the specification's `Value` message. An unknown field is
  skipped by its wire type, never guessed.

## What it does NOT do

It does not check winding order nor classify rings into polygons: the rings come
out in tile order, exterior first as the specification writes them, and the caller
decides what a ring means. And it raises `ValueError` on a truncated or malformed
buffer instead of returning what it had read so far — a half-decoded tile would be
a summary that silently leaves out the tallest building.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

#: The geometry types of the specification (§4.3.4). Only POLYGON is used today.
POINT = 1
LINESTRING = 2
POLYGON = 3

_MOVE_TO = 1
_LINE_TO = 2
_CLOSE_PATH = 7


@dataclass(frozen=True)
class TileFeature:
    """One feature of the layer, in TILE coordinates (0..extent, y down)."""

    id: int | None
    geom_type: int
    properties: dict[str, object]
    #: Rings (polygon) or lines, each a list of `(x, y)` in tile units. A polygon
    #: ring comes CLOSED here (its first point repeated at the end), which is the
    #: GeoJSON convention the rest of the product uses.
    parts: list[list[tuple[int, int]]]


@dataclass(frozen=True)
class TileLayer:
    name: str
    extent: int
    features: list[TileFeature]


class _Reader:
    """A cursor over a protocol-buffer byte string."""

    __slots__ = ("data", "end", "pos")

    def __init__(self, data: bytes | memoryview, start: int = 0, end: int | None = None) -> None:
        self.data = data
        self.pos = start
        self.end = len(data) if end is None else end

    def done(self) -> bool:
        return self.pos >= self.end

    def varint(self) -> int:
        result = 0
        shift = 0
        data = self.data
        while True:
            if self.pos >= self.end:
                raise ValueError("truncated varint")
            byte = data[self.pos]
            self.pos += 1
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
            if shift > 63:
                raise ValueError("varint too long")

    def key(self) -> tuple[int, int]:
        k = self.varint()
        return k >> 3, k & 0x7

    def length_delimited(self) -> tuple[int, int]:
        """`(start, end)` of the next length-delimited field, and moves past it."""
        length = self.varint()
        start = self.pos
        end = start + length
        if end > self.end:
            raise ValueError("truncated field")
        self.pos = end
        return start, end

    def skip(self, wire_type: int) -> None:
        if wire_type == 0:
            self.varint()
        elif wire_type == 1:
            self._advance(8)
        elif wire_type == 2:
            self.length_delimited()
        elif wire_type == 5:
            self._advance(4)
        else:
            raise ValueError(f"unsupported wire type {wire_type}")

    def _advance(self, n: int) -> None:
        if self.pos + n > self.end:
            raise ValueError("truncated fixed field")
        self.pos += n

    def packed_varints(self) -> list[int]:
        start, end = self.length_delimited()
        inner = _Reader(self.data, start, end)
        out = []
        while not inner.done():
            out.append(inner.varint())
        return out


def _zigzag(n: int) -> int:
    return (n >> 1) ^ -(n & 1)


def _value(data: bytes | memoryview, start: int, end: int) -> object:
    """One `Value` message (§4.1): exactly one of seven fields is present."""
    r = _Reader(data, start, end)
    value: object = None
    while not r.done():
        field, wire = r.key()
        if field == 1 and wire == 2:
            s, e = r.length_delimited()
            value = bytes(data[s:e]).decode("utf-8")
        elif field == 2 and wire == 5:
            value = struct.unpack_from("<f", data, r.pos)[0]
            r.pos += 4
        elif field == 3 and wire == 1:
            value = struct.unpack_from("<d", data, r.pos)[0]
            r.pos += 8
        elif field == 4 and wire == 0:
            raw = r.varint()
            value = raw - (1 << 64) if raw >= 1 << 63 else raw
        elif field == 5 and wire == 0:
            value = r.varint()
        elif field == 6 and wire == 0:
            value = _zigzag(r.varint())
        elif field == 7 and wire == 0:
            value = bool(r.varint())
        else:
            r.skip(wire)
    return value


def _geometry(commands: list[int], geom_type: int) -> list[list[tuple[int, int]]]:
    """The command stream of §4.3 turned into parts, cursor deltas applied."""
    parts: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    x = y = 0
    i = 0
    n = len(commands)
    while i < n:
        command = commands[i] & 0x7
        count = commands[i] >> 3
        i += 1
        if command in (_MOVE_TO, _LINE_TO):
            if i + 2 * count > n:
                raise ValueError("truncated geometry")
            for _ in range(count):
                x += _zigzag(commands[i])
                y += _zigzag(commands[i + 1])
                i += 2
                if command == _MOVE_TO:
                    if current:
                        parts.append(current)
                    current = [(x, y)]
                else:
                    current.append((x, y))
        elif command == _CLOSE_PATH:
            if current and geom_type == POLYGON:
                current.append(current[0])
        else:
            raise ValueError(f"unknown geometry command {command}")
    if current:
        parts.append(current)
    return parts


def _feature(
    data: bytes | memoryview, start: int, end: int, keys: list[str], values: list[object]
) -> TileFeature:
    r = _Reader(data, start, end)
    feature_id: int | None = None
    tags: list[int] = []
    geom_type = 0
    commands: list[int] = []
    while not r.done():
        field, wire = r.key()
        if field == 1 and wire == 0:
            feature_id = r.varint()
        elif field == 2 and wire == 2:
            tags = r.packed_varints()
        elif field == 3 and wire == 0:
            geom_type = r.varint()
        elif field == 4 and wire == 2:
            commands = r.packed_varints()
        else:
            r.skip(wire)
    properties: dict[str, object] = {}
    for k, v in zip(tags[0::2], tags[1::2], strict=False):
        if k < len(keys) and v < len(values):
            properties[keys[k]] = values[v]
    return TileFeature(
        id=feature_id,
        geom_type=geom_type,
        properties=properties,
        parts=_geometry(commands, geom_type),
    )


def decode_layer(data: bytes, name: str) -> TileLayer | None:
    """The layer called `name`, or None when the tile does not carry it.

    Keys and values are declared AFTER the features in the byte stream (the
    specification does not fix the order), so the features' byte ranges are
    remembered first and decoded once the dictionaries are known.
    """
    view = memoryview(data)
    tile = _Reader(view)
    while not tile.done():
        field, wire = tile.key()
        if field != 3 or wire != 2:
            tile.skip(wire)
            continue
        start, end = tile.length_delimited()
        layer = _Reader(view, start, end)
        layer_name: str | None = None
        extent = 4096
        keys: list[str] = []
        values: list[object] = []
        feature_ranges: list[tuple[int, int]] = []
        while not layer.done():
            f, w = layer.key()
            if f == 1 and w == 2:
                s, e = layer.length_delimited()
                layer_name = bytes(view[s:e]).decode("utf-8")
                if layer_name != name:
                    break
            elif f == 2 and w == 2:
                feature_ranges.append(layer.length_delimited())
            elif f == 3 and w == 2:
                s, e = layer.length_delimited()
                keys.append(bytes(view[s:e]).decode("utf-8"))
            elif f == 4 and w == 2:
                s, e = layer.length_delimited()
                values.append(_value(view, s, e))
            elif f == 5 and w == 0:
                extent = layer.varint()
            else:
                layer.skip(w)
        if layer_name != name:
            continue
        features = [_feature(view, s, e, keys, values) for s, e in feature_ranges]
        return TileLayer(name=name, extent=extent, features=features)
    return None


# --- Tile coordinates ---------------------------------------------------------


def tile_of(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    """The XYZ tile (Web Mercator, y down) that contains a point."""
    n = 1 << zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(max(-85.05112878, min(85.05112878, lat)))
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tiles_covering(
    west: float, south: float, east: float, north: float, zoom: int
) -> list[tuple[int, int]]:
    """Every tile a lon/lat box touches, north-west first."""
    x0, y0 = tile_of(north, west, zoom)
    x1, y1 = tile_of(south, east, zoom)
    return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]


def to_lon_lat(
    point: tuple[int, int], *, x: int, y: int, zoom: int, extent: int
) -> tuple[float, float]:
    """A point in tile units → `(lon, lat)`. LON FIRST, like every ring here."""
    n = 1 << zoom
    fx = (x + point[0] / extent) / n
    fy = (y + point[1] / extent) / n
    lon = fx * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * fy))))
    return lon, lat
