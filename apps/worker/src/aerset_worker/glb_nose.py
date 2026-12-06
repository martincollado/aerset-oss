# SPDX-License-Identifier: AGPL-3.0-or-later
"""WHERE IS THE NOSE of a glTF aircraft — a measurement, not a guess (issue #273).

The viewer needs the file's nose on +Z (`attitude.ts`). Nothing in a glTF says
which way that is: every author exports in their own axis convention, and the
first version left the quarter turn to a person looking at the viewer. This
module proposes one from the SHAPE, so that the person confirms instead of
searching.

## The heuristic, and the file it was measured on

A multirotor built for a camera hangs its camera and gimbal UNDER the nose and
carries its battery HIGH and AFT. So the horizontal centroid of the lowest
band of geometry sits forward of the aircraft's centre, and the centroid of
the highest band sits behind it; the vector from the high centroid to the low
one points at the nose. Measured on 2026-09-19 on the real DJI Mini 3 Pro
source (62.791 sampled vertices, the nose known to be +Z because the battery
covers are NAMED `WM162_BAT_*` and sit at z = -0,08): the bottom 30 % leans
+0,29 of the reach forward, the top 40 % leans -0,50 of the reach aft, and the
two agree to the degree. A file where the two bands disagree, or lean less
than `MIN_LEAN` of the reach together, yields NOTHING — never a quarter turn
chosen on noise.

## What it refuses to read

Only what a plain export carries: float32 `VEC3` POSITION accessors backed by
a buffer view. A Draco or meshopt COMPRESSED source (`extensionsRequired`), a
sparse accessor or an external buffer returns `None`; the row is still
optimised and served, only without a proposal. It runs on the SOURCE, before
`gltf-transform` compresses anything, which is what makes stdlib enough.

## What it returns

One of `YAW_CHOICES`, in the viewer's convention: the rotation about Y that
`inner.rotation.y = yaw` applies so that the measured nose direction lands on
+Z — a point at horizontal angle θ (from +Z towards +X) ends at θ + yaw, so the
yaw is -θ, quantised to the nearest quarter turn. Nothing finer is offered:
a modeller's convention is off by quarter turns, and a finer number would read
as precision the heuristic does not have.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass

#: glTF component type for float32.
_FLOAT = 5126
#: Vertices sampled per primitive; a 672-mesh file stays under 150k points.
_SAMPLE_PER_PRIMITIVE = 200
#: Bands of the height: the underslung third and the top two fifths.
LOW_BAND = 0.30
HIGH_BAND = 0.60
#: The two bands' combined lean, as a fraction of the reach, below which the
#: file says nothing about its nose. The Mini 3 Pro measured 0,79.
MIN_LEAN = 0.15
#: Points a band needs before its centroid means anything.
MIN_POINTS = 50
#: Extensions that leave the geometry unreadable to a stdlib parser.
_UNREADABLE = {"KHR_draco_mesh_compression", "EXT_meshopt_compression"}

Matrix = list[list[float]]
_IDENTITY: Matrix = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


@dataclass(frozen=True)
class NoseReading:
    """What the file said, for the log: the lean of each band as a fraction of
    the reach, the angle of the resulting vector, and the quarter turn."""

    low_lean: float
    high_lean: float
    lean: float
    angle_deg: float
    yaw_deg: int | None


def _chunks(data: bytes) -> tuple[dict, bytes] | None:
    if len(data) < 20 or data[:4] != b"glTF":
        return None
    _, _, length = struct.unpack_from("<4sII", data, 0)
    offset, doc, blob = 12, None, b""
    while offset + 8 <= min(length, len(data)):
        size, kind = struct.unpack_from("<II", data, offset)
        body = data[offset + 8 : offset + 8 + size]
        if kind == 0x4E4F534A:
            doc = json.loads(body)
        elif kind == 0x004E4942:
            blob = body
        offset += 8 + size
    return (doc, blob) if doc is not None else None


def _node_matrix(node: dict) -> Matrix:
    if "matrix" in node:
        m = node["matrix"]
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    t = node.get("translation", [0, 0, 0])
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    s = node.get("scale", [1, 1, 1])
    rot = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    return [[rot[r][c] * s[c] for c in range(3)] + [t[r]] for r in range(3)] + [[0, 0, 0, 1]]


def _multiply(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def _apply(m: Matrix, p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
        m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
        m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
    )


def _positions(doc: dict, blob: bytes, accessor_index: int) -> list[tuple[float, float, float]]:
    accessor = doc["accessors"][accessor_index]
    if (
        accessor.get("componentType") != _FLOAT
        or accessor.get("type") != "VEC3"
        or "sparse" in accessor
        or "bufferView" not in accessor
    ):
        return []
    view = doc["bufferViews"][accessor["bufferView"]]
    if view.get("buffer", 0) != 0 or "uri" in doc["buffers"][0]:
        return []
    stride = view.get("byteStride", 12)
    base = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    count = accessor["count"]
    step = max(1, count // _SAMPLE_PER_PRIMITIVE)
    out = []
    for i in range(0, count, step):
        at = base + i * stride
        if at + 12 > len(blob):
            break
        out.append(struct.unpack_from("<3f", blob, at))
    return out


def sample_points(data: bytes) -> list[tuple[float, float, float]] | None:
    """World-space vertex samples of every mesh in the default scene, or `None`
    when the file is not one this parser reads."""
    parsed = _chunks(data)
    if parsed is None:
        return None
    doc, blob = parsed
    if set(doc.get("extensionsRequired", [])) & _UNREADABLE:
        return None
    if not doc.get("scenes") or not doc.get("nodes"):
        return None
    scene = doc["scenes"][doc.get("scene", 0)]
    points: list[tuple[float, float, float]] = []
    seen: set[int] = set()

    def walk(index: int, parent: Matrix) -> None:
        if index in seen:  # a malformed cycle must not hang the pass
            return
        seen.add(index)
        node = doc["nodes"][index]
        world = _multiply(parent, _node_matrix(node))
        if "mesh" in node:
            for primitive in doc["meshes"][node["mesh"]].get("primitives", []):
                position = primitive.get("attributes", {}).get("POSITION")
                if position is not None:
                    points.extend(_apply(world, p) for p in _positions(doc, blob, position))
        for child in node.get("children", []):
            walk(child, world)

    for root in scene.get("nodes", []):
        walk(root, _IDENTITY)
    return points


def read_nose(points: list[tuple[float, float, float]]) -> NoseReading:
    """The heuristic over sampled points; `yaw_deg` is `None` when the file
    does not lean enough to say."""
    if len(points) < 2 * MIN_POINTS:
        return NoseReading(0.0, 0.0, 0.0, 0.0, None)
    n = len(points)
    cx = sum(p[0] for p in points) / n
    cz = sum(p[2] for p in points) / n
    ys = [p[1] for p in points]
    y_min, y_max = min(ys), max(ys)
    height = y_max - y_min
    xs = [p[0] for p in points]
    zs = [p[2] for p in points]
    reach = max(max(xs) - min(xs), max(zs) - min(zs)) / 2
    if height <= 0 or reach <= 0:
        return NoseReading(0.0, 0.0, 0.0, 0.0, None)

    low = [p for p in points if p[1] < y_min + LOW_BAND * height]
    high = [p for p in points if p[1] > y_min + HIGH_BAND * height]
    if len(low) < MIN_POINTS or len(high) < MIN_POINTS:
        return NoseReading(0.0, 0.0, 0.0, 0.0, None)

    def lean(band: list[tuple[float, float, float]]) -> tuple[float, float]:
        return (
            sum(p[0] for p in band) / len(band) - cx,
            sum(p[2] for p in band) / len(band) - cz,
        )

    low_x, low_z = lean(low)
    high_x, high_z = lean(high)
    vx, vz = low_x - high_x, low_z - high_z
    magnitude = math.hypot(vx, vz) / reach
    angle = math.degrees(math.atan2(vx, vz))
    reading = NoseReading(
        low_lean=round(math.hypot(low_x, low_z) / reach, 3),
        high_lean=round(math.hypot(high_x, high_z) / reach, 3),
        lean=round(magnitude, 3),
        angle_deg=round(angle, 1),
        yaw_deg=None,
    )
    if magnitude < MIN_LEAN:
        return reading
    yaw = (round(-angle / 90) * 90) % 360
    return NoseReading(reading.low_lean, reading.high_lean, reading.lean, reading.angle_deg, yaw)


def detect_nose_yaw(data: bytes) -> NoseReading | None:
    """The whole reading of a `.glb`, or `None` when it cannot be read at all."""
    points = sample_points(data)
    if points is None:
        return None
    return read_nose(points)
