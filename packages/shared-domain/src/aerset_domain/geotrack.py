# SPDX-License-Identifier: AGPL-3.0-or-later
"""What you do with a list of coordinates: measure it, simplify it, draw it.

Pure arithmetic and no dependencies. It lives here because **there are two
different things that upload a path** and both need exactly the same thing:

- the approach GPX of a spot (`aerset_api.community.tracks`), and
- the CSV of a flight log (`aerset_domain.flightlog`).

The alternative was copying the polyline encoder and the simplifier into the
second place. This repository has already paid twice for having one rule written
twice (the token's idle window, the thumbnail cap), so the encoder moves once
and `community/tracks.py` re-exports it — its imports and its test are still
written the same way.
"""

import math

EARTH_RADIUS_M = 6_371_000.0

#: How many vertices survive the simplification. The destination is a static
#: map's `path=`, and there what rules is not fidelity but that the URL fits
#: —Google cuts off around 8.192 characters—. With ~120 points the encoded
#: polyline comes to about a thousand characters and the shape of the path is
#: still the same at the scale it is going to be looked at.
MAX_RENDER_POINTS = 120


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def decimate[T](points: list[T], keep: int) -> list[T]:
    """Thin a list down to `keep` items, evenly, keeping the first and the last.

    It is NOT `simplify`, and the difference is the whole reason both exist.
    `simplify` asks *which vertices give this path its shape* and answers with
    geometry; this one asks nothing at all — it is a hard CAP, applied when the
    list is longer than the ceiling this product accepts, and it is deliberately
    blind so it cannot be slow or recursive on a list of any size.

    Two callers, and each wants it for its own reason:

    - **before RDP**, because `simplify` is recursive and its depth follows the
      SHAPE of the path rather than its length (see that function). A stroke
      whose deviation grows point by point always splits at the second-to-last
      vertex and goes as deep as there are points, which past about a thousand
      is a `RecursionError` — i.e. a 500 — and not an ugly drawing.
    - **before composing a recorded track's GPX**
      (`aerset_api.community.recorded`), where the cap is the one an uploaded
      GPX has already had for a year (`community/tracks.MAX_POINTS`). Nothing
      is raised for a recording: what does not fit is thinned, and the answer
      says so.

    **The first and the last item always survive.** A stride (`points[::step]`)
    eats the last one depending on the remainder, and the last item of a track
    is where the walk ENDED — the point somebody recorded the whole thing to
    find. `flightlog._for_drawing` patches that by appending it back; here the
    indices are computed so it cannot be lost in the first place, and the count
    that comes out is exactly `keep` rather than «about `keep`».
    """
    if keep < 2 or len(points) <= keep:
        return list(points)
    last = len(points) - 1
    return [points[round(i * last / (keep - 1))] for i in range(keep)]


def simplify(points: list[tuple[float, float]], keep: int) -> list[tuple[float, float]]:
    """Keep the vertices that give the path its shape.

    Ramer-Douglas-Peucker with the tolerance found by bisection instead of set
    by eye: a tolerance in degrees that works for a 300 m route flattens a 20 km
    one, and the other way round leaves thousands of points. What is wanted is a
    CAP on vertices, so the tolerance that meets it is what gets searched for.

    **It is recursive, so whoever hands it a long list decimates it first.** The
    depth of RDP depends on the SHAPE of the path, not only on its size: a
    stroke whose deviation grows point by point always splits at the
    second-to-last one and goes as deep as there are points. With Python's
    default limit that is a `RecursionError` past about a thousand vertices, and
    a flight log brings tens of thousands. See `flightlog._for_drawing`.
    """
    if len(points) <= keep:
        return points

    def rdp(pts: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
        if len(pts) < 3:
            return pts
        (x1, y1), (x2, y2) = pts[0], pts[-1]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy)
        worst, index = -1.0, 0
        for i in range(1, len(pts) - 1):
            x0, y0 = pts[i]
            # Distance from the point to the line; if the ends coincide, to the point.
            d = (
                abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm
                if norm > 0
                else math.hypot(x0 - x1, y0 - y1)
            )
            if d > worst:
                worst, index = d, i
        if worst <= eps:
            return [pts[0], pts[-1]]
        return rdp(pts[: index + 1], eps)[:-1] + rdp(pts[index:], eps)

    low, high = 0.0, 1.0
    result = points
    for _ in range(24):
        mid = (low + high) / 2
        candidate = rdp(points, mid)
        if len(candidate) > keep:
            low = mid
        else:
            result, high = candidate, mid
    return result


def encode_polyline(points: list[tuple[float, float]]) -> str:
    """Google's encoded polyline format.

    Differences between consecutive points at 1e5, zigzagged and in five-bit
    chunks. It is what `path=enc:` of the static maps API understands, and it
    takes on the order of a tenth of writing «lat,lon» separated by commas.
    """

    def chunk(value: int, out: list[str]) -> None:
        v = ~(value << 1) if value < 0 else value << 1
        while v >= 0x20:
            out.append(chr((0x20 | (v & 0x1F)) + 63))
            v >>= 5
        out.append(chr(v + 63))

    out: list[str] = []
    prev_lat = prev_lon = 0
    for lat, lon in points:
        lat_e5, lon_e5 = round(lat * 1e5), round(lon * 1e5)
        chunk(lat_e5 - prev_lat, out)
        chunk(lon_e5 - prev_lon, out)
        prev_lat, prev_lon = lat_e5, lon_e5
    return "".join(out)


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """The pair of `encode_polyline`: back to `(lat, lon)`, in that order.

    It arrived with issue #241, because the flight sheet DRAWS the track and the
    encoded string is the only copy of it that exists — the source CSV is stored
    nowhere (migration 0062), so there is nothing else to read the geometry from.

    Two things that are decisions and not details:

    - **It returns `(lat, lon)`, not `(lon, lat)`.** The web's decoder
      (`apps/web/src/lib/polilinea.ts`) returns the other order because MapLibre
      and GeoJSON read them that way, and its header records that the swap is
      done once, inside it, rather than by every caller. Here the caller is the
      encoder's own round trip, so the order that makes this the identity is the
      one this function speaks. Two functions named the same thing with two
      orders would be how Santander ends up off Somalia.
    - **A string it cannot read returns what it managed to read; it never
      raises.** Same rule the web decoder writes down: a malformed value costs
      the drawing, not the page. Here the page is a PDF somebody asked for about
      their own flight, and a 500 in its place is the worse answer.
    """
    points: list[tuple[float, float]] = []
    i = 0
    lat = lon = 0
    length = len(encoded)

    def value(i: int) -> tuple[int, int] | None:
        """One zigzagged number: groups of five bits, the sixth meaning «more»."""
        result = 0
        shift = 0
        byte = 0x20
        while byte >= 0x20:
            if i >= length:
                return None
            byte = ord(encoded[i]) - 63
            i += 1
            if byte < 0:
                return None
            result |= (byte & 0x1F) << shift
            shift += 5
        return (~(result >> 1) if result & 1 else result >> 1), i

    while i < length:
        read_lat = value(i)
        if read_lat is None:
            return points
        delta_lat, i = read_lat
        read_lon = value(i)
        if read_lon is None:
            return points
        delta_lon, i = read_lon
        lat += delta_lat
        lon += delta_lon
        points.append((lat / 1e5, lon / 1e5))
    return points
