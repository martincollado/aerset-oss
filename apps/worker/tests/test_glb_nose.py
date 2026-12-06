# SPDX-License-Identifier: AGPL-3.0-or-later
"""The nose heuristic over glTF binaries built here, byte by byte (issue #273).

No real airframe is in the tree — the Mini 3 Pro source is a third party's
work and lives in the bucket — so the files are built from boxes: a low box
where a camera would hang and a high box where a battery would sit. What is
pinned is the CONVENTION (the yaw is the quarter turn that brings the measured
nose onto +Z, in three.js's sense of rotation about Y), the REFUSALS (a file
with no lean, a compressed file, an external buffer) and that a node's
transform is honoured — the same box under a rotated node reads the other way.
"""

from __future__ import annotations

import json
import struct

from aerset_worker.glb_nose import (
    MIN_LEAN,
    NoseReading,
    detect_nose_yaw,
    read_nose,
    sample_points,
)

Box = tuple[tuple[float, float, float], tuple[float, float, float]]


def _box_vertices(box: Box, per_edge: int = 6) -> list[tuple[float, float, float]]:
    (x0, y0, z0), (x1, y1, z1) = box
    xs = [x0 + (x1 - x0) * i / (per_edge - 1) for i in range(per_edge)]
    ys = [y0 + (y1 - y0) * i / (per_edge - 1) for i in range(per_edge)]
    zs = [z0 + (z1 - z0) * i / (per_edge - 1) for i in range(per_edge)]
    return [(x, y, z) for x in xs for y in ys for z in zs]


def build_glb(
    boxes: list[Box],
    *,
    node_rotation: list[float] | None = None,
    required: list[str] | None = None,
    external_buffer: bool = False,
) -> bytes:
    """A minimal `.glb`: one mesh per box, each on its own node, all under one
    root node that may carry a rotation."""
    blob = b""
    accessors, views, meshes, nodes = [], [], [], []
    for index, box in enumerate(boxes):
        vertices = _box_vertices(box)
        data = b"".join(struct.pack("<3f", *v) for v in vertices)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob += data
        accessors.append(
            {"bufferView": index, "componentType": 5126, "count": len(vertices), "type": "VEC3"}
        )
        meshes.append({"primitives": [{"attributes": {"POSITION": index}}]})
        nodes.append({"mesh": index})
    root = {"children": list(range(len(boxes)))}
    if node_rotation:
        root["rotation"] = node_rotation
    nodes.append(root)
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [len(boxes)]}],
        "nodes": nodes,
        "meshes": meshes,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)} | ({"uri": "out.bin"} if external_buffer else {})],
    }
    if required:
        doc["extensionsRequired"] = required
    doc_bytes = json.dumps(doc).encode()
    doc_bytes += b" " * (-len(doc_bytes) % 4)
    blob += b"\0" * (-len(blob) % 4)
    body = struct.pack("<II", len(doc_bytes), 0x4E4F534A) + doc_bytes
    body += struct.pack("<II", len(blob), 0x004E4942) + blob
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


#: A body across the middle, a camera box hanging low and forward, a battery
#: box high and aft. «Forward» is the axis the box is placed on.
def airframe(nose_axis: str) -> list[Box]:
    body: Box = ((-1, 0.4, -1), (1, 0.6, 1))
    if nose_axis == "+z":
        camera: Box = ((-0.2, 0.0, 0.6), (0.2, 0.3, 1.0))
        battery: Box = ((-0.3, 0.7, -1.0), (0.3, 1.0, -0.4))
    elif nose_axis == "-z":
        camera = ((-0.2, 0.0, -1.0), (0.2, 0.3, -0.6))
        battery = ((-0.3, 0.7, 0.4), (0.3, 1.0, 1.0))
    elif nose_axis == "+x":
        camera = ((0.6, 0.0, -0.2), (1.0, 0.3, 0.2))
        battery = ((-1.0, 0.7, -0.3), (-0.4, 1.0, 0.3))
    else:  # -x
        camera = ((-1.0, 0.0, -0.2), (-0.6, 0.3, 0.2))
        battery = ((0.4, 0.7, -0.3), (1.0, 1.0, 0.3))
    return [body, camera, battery]


class TestTheConvention:
    def test_a_nose_on_plus_z_needs_no_turn(self):
        reading = detect_nose_yaw(build_glb(airframe("+z")))
        assert reading is not None and reading.yaw_deg == 0
        assert reading.lean >= MIN_LEAN

    def test_a_nose_on_minus_z_needs_a_half_turn(self):
        assert detect_nose_yaw(build_glb(airframe("-z"))).yaw_deg == 180

    def test_a_nose_on_plus_x_turns_minus_a_quarter(self):
        # A point at +X sits at θ = 90° from +Z; rotating the frame by -90°
        # (270° in the panel's vocabulary) brings it onto +Z.
        assert detect_nose_yaw(build_glb(airframe("+x"))).yaw_deg == 270

    def test_a_nose_on_minus_x_turns_a_quarter(self):
        assert detect_nose_yaw(build_glb(airframe("-x"))).yaw_deg == 90

    def test_a_node_rotation_is_honoured(self):
        # The same +Z airframe under a root rotated a quarter turn about Y
        # (quaternion for +90° about Y) reads as a +X nose.
        half = 0.7071067811865476
        turned = build_glb(airframe("+z"), node_rotation=[0, half, 0, half])
        assert detect_nose_yaw(turned).yaw_deg == 270


class TestTheRefusals:
    def test_a_symmetric_file_says_nothing(self):
        symmetric: list[Box] = [
            ((-1, 0.4, -1), (1, 0.6, 1)),
            ((-0.2, 0.0, -0.2), (0.2, 0.3, 0.2)),
            ((-0.3, 0.7, -0.3), (0.3, 1.0, 0.3)),
        ]
        reading = detect_nose_yaw(build_glb(symmetric))
        assert reading is not None and reading.yaw_deg is None
        assert reading.lean < MIN_LEAN

    def test_a_compressed_source_is_not_read(self):
        assert (
            detect_nose_yaw(build_glb(airframe("+z"), required=["KHR_draco_mesh_compression"]))
            is None
        )
        assert (
            detect_nose_yaw(build_glb(airframe("+z"), required=["EXT_meshopt_compression"])) is None
        )

    def test_an_external_buffer_is_not_read(self):
        assert sample_points(build_glb(airframe("+z"), external_buffer=True)) == []
        assert detect_nose_yaw(build_glb(airframe("+z"), external_buffer=True)).yaw_deg is None

    def test_bytes_that_are_not_a_glb_are_none(self):
        assert detect_nose_yaw(b"not a model at all") is None
        assert detect_nose_yaw(b"glTF" + bytes(8)) is None

    def test_too_few_points_say_nothing(self):
        assert read_nose([(0.0, 0.0, 1.0)] * 10) == NoseReading(0.0, 0.0, 0.0, 0.0, None)
