# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Mapbox Vector Tile reader of #292, against the specification and a real tile.

Two halves. A tiny ENCODER written here from the specification (2.1) builds tiles
whose content is known byte by byte, so the decoder is checked against what the
format says and not against what it happens to return; and one real OpenFreeMap
tile (`fixtures/openfreemap/`, recorded 2026-09-23) pins that the decoder reads
what the product actually downloads.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from aerset_domain import vector_tile as vt

FIXTURE = Path(__file__).parent / "fixtures" / "openfreemap" / "14_7968_6160.pbf"


# --- A minimal encoder, from the specification ------------------------------


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        if n:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _ld(field: int, payload: bytes) -> bytes:
    return _key(field, 2) + _varint(len(payload)) + payload


def _zz(n: int) -> int:
    return (n << 1) ^ (n >> 63)


def _packed(field: int, values: list[int]) -> bytes:
    return _ld(field, b"".join(_varint(v) for v in values))


def _polygon_commands(rings: list[list[tuple[int, int]]]) -> list[int]:
    """MoveTo, LineTo…, ClosePath per ring; the closing point is NOT written."""
    cmds: list[int] = []
    x = y = 0
    for ring in rings:
        points = ring[:-1] if ring[0] == ring[-1] else ring
        first, rest = points[0], points[1:]
        cmds.append((1 & 0x7) | (1 << 3))
        cmds += [_zz(first[0] - x), _zz(first[1] - y)]
        x, y = first
        cmds.append((2 & 0x7) | (len(rest) << 3))
        for px, py in rest:
            cmds += [_zz(px - x), _zz(py - y)]
            x, y = px, py
        cmds.append(7 | (1 << 3))
    return cmds


def _value(v: object) -> bytes:
    if isinstance(v, bool):
        return _key(7, 0) + _varint(int(v))
    if isinstance(v, str):
        return _ld(1, v.encode())
    if isinstance(v, float):
        return _key(3, 1) + struct.pack("<d", v)
    if isinstance(v, int) and v < 0:
        return _key(6, 0) + _varint(_zz(v))
    assert isinstance(v, int)
    return _key(5, 0) + _varint(v)


def _layer(name: str, features: list[tuple[int | None, dict, list]], extent=4096) -> bytes:
    keys: list[str] = []
    values: list[object] = []
    body = _ld(1, name.encode())
    for fid, props, rings in features:
        tags: list[int] = []
        for k, v in props.items():
            if k not in keys:
                keys.append(k)
            # One value per tag, duplicates and all: the specification allows it,
            # and it keeps `True` and `1` (equal in Python) from sharing a slot.
            values.append(v)
            tags += [keys.index(k), len(values) - 1]
        feature = b""
        if fid is not None:
            feature += _key(1, 0) + _varint(fid)
        feature += _packed(2, tags) + _key(3, 0) + _varint(3)
        feature += _packed(4, _polygon_commands(rings))
        body += _ld(2, feature)
    for k in keys:
        body += _ld(3, k.encode())
    for v in values:
        body += _ld(4, _value(v))
    body += _key(5, 0) + _varint(extent) + _key(15, 0) + _varint(2)
    return _ld(3, body)


SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]


# --- The format ----------------------------------------------------------------


def test_the_layer_asked_for_is_read_and_the_others_are_skipped() -> None:
    tile = _layer("water", [(1, {"class": "sea"}, [SQUARE])]) + _layer(
        "building", [(42, {"render_height": 30, "render_min_height": 0}, [SQUARE])]
    )
    layer = vt.decode_layer(tile, "building")
    assert layer is not None
    assert layer.extent == 4096
    [feature] = layer.features
    assert feature.id == 42
    assert feature.geom_type == vt.POLYGON
    assert feature.properties == {"render_height": 30, "render_min_height": 0}
    assert feature.parts == [SQUARE]


def test_a_tile_without_the_layer_answers_none_not_an_empty_layer() -> None:
    """«The sea has no buildings» is a decoded empty tuple one level up; a missing
    LAYER here is a different fact and must not be confused with it."""
    assert vt.decode_layer(_layer("water", [(1, {}, [SQUARE])]), "building") is None


def test_every_value_type_of_the_specification_is_read() -> None:
    props = {"s": "texto", "d": 2.5, "u": 7, "neg": -3, "flag": True}
    layer = vt.decode_layer(_layer("building", [(None, props, [SQUARE])]), "building")
    assert layer is not None
    assert layer.features[0].properties == props
    assert layer.features[0].id is None


def test_the_cursor_deltas_accumulate_across_rings_and_can_go_negative() -> None:
    """A building in the tile's BUFFER has negative coordinates: zigzag, not unsigned."""
    rings = [SQUARE, [(-20, -20), (-5, -20), (-5, -5), (-20, -5), (-20, -20)]]
    layer = vt.decode_layer(_layer("building", [(1, {}, rings)]), "building")
    assert layer is not None
    assert layer.features[0].parts == rings


def test_a_truncated_tile_is_an_error_never_a_shorter_list() -> None:
    tile = _layer("building", [(1, {"render_height": 9}, [SQUARE])])
    with pytest.raises(ValueError):
        vt.decode_layer(tile[:-5], "building")


def test_an_unknown_geometry_command_is_an_error() -> None:
    with pytest.raises(ValueError):
        vt._geometry([5 | (1 << 3), 0, 0], vt.POLYGON)


# --- Coordinates ---------------------------------------------------------------


def test_tile_of_and_back_land_inside_the_same_tile() -> None:
    lat, lon = 40.4168, -3.7038
    x, y = vt.tile_of(lat, lon, 14)
    assert (x, y) == (8023, 6177)  # the tile measured over Puerta del Sol
    west, north = vt.to_lon_lat((0, 0), x=x, y=y, zoom=14, extent=4096)
    east, south = vt.to_lon_lat((4096, 4096), x=x, y=y, zoom=14, extent=4096)
    assert west <= lon <= east
    assert south <= lat <= north


def test_tiles_covering_a_box_that_straddles_an_edge_are_all_listed() -> None:
    x, y = vt.tile_of(40.4168, -3.7038, 14)
    west, north = vt.to_lon_lat((0, 0), x=x, y=y, zoom=14, extent=4096)
    tiles = vt.tiles_covering(west - 0.001, north - 0.001, west + 0.001, north + 0.001, 14)
    assert set(tiles) == {(x - 1, y - 1), (x, y - 1), (x - 1, y), (x, y)}


# --- The real tile -------------------------------------------------------------


def test_the_recorded_openfreemap_tile_decodes() -> None:
    layer = vt.decode_layer(FIXTURE.read_bytes(), "building")
    assert layer is not None
    assert layer.extent == 4096
    [feature] = layer.features
    assert feature.id == 4016100780
    assert feature.properties == {"render_height": 5, "render_min_height": 0}
    # Three sheds merged in one feature, two of them in the buffer (x < 0).
    assert len(feature.parts) == 3
    assert min(p[0] for p in feature.parts[0]) < 0
    assert all(part[0] == part[-1] for part in feature.parts)
