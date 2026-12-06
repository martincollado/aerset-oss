# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is accepted and what is not from a GPX uploaded by a stranger."""

import pytest

from aerset_api.community.tracks import (
    MAX_BYTES,
    MAX_RENDER_POINTS,
    InvalidGpx,
    encode_polyline,
    parse_gpx,
)

GPX_11 = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Subida al mirador</name><trkseg>
    <trkpt lat="43.4623" lon="-3.8099"/>
    <trkpt lat="43.4633" lon="-3.8099"/>
  </trkseg></trk>
</gpx>"""


def test_it_reads_name_points_and_distance() -> None:
    t = parse_gpx(GPX_11.encode())
    assert t.name == "Subida al mirador"
    assert t.point_count == 2
    # A tenth of a degree of latitude is ~111 m. Checking the order of magnitude
    # is what catches the real bug: confusing lat with lon, or the radians.
    assert 100 <= t.distance_m <= 120


def test_without_a_namespace_it_also_works() -> None:
    """There are exporters that write the tags bare."""
    raw = '<gpx><trk><trkseg><trkpt lat="40.0" lon="-3.0"/>'
    raw += '<trkpt lat="40.001" lon="-3.0"/></trkseg></trk></gpx>'
    assert parse_gpx(raw.encode()).point_count == 2


def test_it_accepts_planned_routes() -> None:
    """`rtept` answers «por dónde se entra» just as `trkpt` does."""
    rte = '<gpx><rte><rtept lat="40.0" lon="-3.0"/><rtept lat="40.01" lon="-3.0"/></rte></gpx>'
    assert parse_gpx(rte.encode()).point_count == 2


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b"", "vac"),
        (b"no soy xml en absoluto", "no se puede leer"),
        (b"<kml><Placemark/></kml>", "no es <gpx>"),
        (b"<gpx></gpx>", "puntos suficientes"),
        # A single point is a coordinate, not an approach.
        (
            b'<gpx><trk><trkseg><trkpt lat="40" lon="-3"/></trkseg></trk></gpx>',
            "puntos suficientes",
        ),
        # Loose waypoints are not a path.
        (b'<gpx><wpt lat="40" lon="-3"/><wpt lat="41" lon="-3"/></gpx>', "puntos suficientes"),
    ],
)
def test_it_rejects_what_is_not_a_route(payload: bytes, expected: str) -> None:
    with pytest.raises(InvalidGpx, match=expected):
        parse_gpx(payload)


def test_a_point_with_no_coordinates() -> None:
    broken = (
        '<gpx><trk><trkseg><trkpt lat="40.0" lon="-3.0"/><trkpt lat="ahi"/></trkseg></trk></gpx>'
    )
    with pytest.raises(InvalidGpx, match="coordenadas"):
        parse_gpx(broken.encode())


def test_the_size_cap_is_checked_before_parsing() -> None:
    """The cap acts on the BYTES, before parsing.

    What this cap is NOT —and here it used to say it was— is the defence against
    the entity bomb: against that there is `test_the_entity_bomb_does_not_get_through`,
    and the measured reason is in `tracks.py`'s header. This cap defends against a
    large file, which is something else.
    """
    with pytest.raises(InvalidGpx, match="supera"):
        parse_gpx(b"<" * (MAX_BYTES + 1))


def _bomba_de_entidades(objetivo_bytes: int, encoding: str = "utf-8") -> bytes:
    """A tiny GPX that expands up to `objetivo_bytes` when parsed."""
    entidades = (
        '<!ENTITY e0 "'
        + "A" * 100
        + '">'
        + "".join(f'<!ENTITY e{i} "{f"&e{i - 1};" * 10}">' for i in (1, 2))
    )
    text = (
        f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE gpx [{entidades}]>'
        f"<gpx><trk><name>{'&e2;' * (objetivo_bytes // 10_000)}</name></trk></gpx>"
    )
    return text.encode(encoding)


def test_the_entity_bomb_does_not_get_through() -> None:
    """The measured case: 3 KB that turned into 7 MB of memory when parsed.

    It passed the 5 MB cap easily —the whole point of the attack is precisely
    that the file is tiny—, so the cap was never going to stop it. What stops it
    is not accepting a DTD, which is where the entities come from.
    """
    payload = _bomba_de_entidades(7_000_000)
    assert len(payload) < MAX_BYTES, "the bomb has to go over the cap, otherwise it proves nothing"
    with pytest.raises(InvalidGpx, match="DTD"):
        parse_gpx(payload)


def test_the_bomb_does_not_get_through_disguised_as_utf_16_either() -> None:
    """Why the check is done by the parser and not by an `in` over the bytes.

    In UTF-16 the string `<!DOCTYPE` does not appear in the file: looking for it
    by hand would let exactly the same attack through with a different
    `encoding=`.
    """
    payload = _bomba_de_entidades(7_000_000, "utf-16")
    assert b"<!DOCTYPE" not in payload
    with pytest.raises(InvalidGpx, match="DTD"):
        parse_gpx(payload)


def test_a_harmless_dtd_is_rejected_too() -> None:
    """What is forbidden is the DECLARATION, not a list of suspect entities.

    No GPX exporter writes a `<!DOCTYPE>` —Topografix's specification is an
    XSD—, so there is no legitimate file to lose, and a list of bad names is a
    list that is always one step behind.
    """
    with pytest.raises(InvalidGpx, match="DTD"):
        parse_gpx(
            b'<?xml version="1.0"?><!DOCTYPE gpx SYSTEM "gpx.dtd">'
            b'<gpx><trk><trkseg><trkpt lat="40" lon="-3"/>'
            b'<trkpt lat="41" lon="-3"/></trkseg></trk></gpx>'
        )


def test_polyline_identical_to_googles_reference() -> None:
    """The EXACT example from Google's documentation, with its expected output.

    Encoding polylines is done once and forgotten, and an almost-correct
    implementation —a sign, a shift— produces a route drawn in the middle of the
    sea without anything failing. Against that only a known vector is any good.
    """
    assert (
        encode_polyline([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])
        == r"_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    )


def test_the_route_is_simplified_until_it_fits_in_a_url() -> None:
    """A real GPX brings thousands of points and the destination is a query string."""
    import math

    points = "".join(
        f'<trkpt lat="{43.0 + i * 0.0002}" lon="{-3.8 + math.sin(i / 9) * 0.0009}"/>'
        for i in range(3000)
    )
    t = parse_gpx(f"<gpx><trk><trkseg>{points}</trkseg></trk></gpx>".encode())
    # The real points are declared, the ones that fit are drawn.
    assert t.point_count == 3000
    assert 0 < len(t.polyline) < 2000
    # And the distance comes from the ORIGINAL points: simplifying shortens the
    # path, and a track that lies about what it costs to get there is worthless.
    assert t.distance_m > 600


def test_a_short_route_is_not_touched() -> None:
    """Below the cap there is nothing to simplify, and losing vertices there
    would be throwing away precision in exchange for nothing."""
    points = "".join(f'<trkpt lat="{43.0 + i * 0.001}" lon="-3.8"/>' for i in range(10))
    assert parse_gpx(f"<gpx><trk><trkseg>{points}</trkseg></trk></gpx>".encode()).polyline == (
        encode_polyline([(43.0 + i * 0.001, -3.8) for i in range(10)])
    )
    assert MAX_RENDER_POINTS > 10
