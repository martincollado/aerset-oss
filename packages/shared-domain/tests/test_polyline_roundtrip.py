# SPDX-License-Identifier: AGPL-3.0-or-later
"""The encoded polyline, read back. Issue #241, phase 1.

`geotrack.encode_polyline` has been writing this format since the GPX of a spot
and the CSV of a flight log started sharing an encoder. Nothing in Python read it
back, because nothing needed to: the polyline was written once and travelled to a
map as it was. The flight sheet needs the geometry — it draws the track on paper —
and the only copy of it is the encoded string, since **the source CSV is not
stored anywhere** (migration 0062).

So the decoder is the encoder's pair and lives beside it. What this file pins is
the property that makes a pair a pair —what goes in comes out— and the failure
mode a decoder must have when it is handed rubbish, which here is «return what
you managed to read» and never «raise»: a track that cannot be drawn must leave
the sheet with a gap in it, not a 500 in front of somebody who asked for their
own flight.

The web has its own decoder (`apps/web/src/lib/polilinea.ts`) and it is NOT the
same function: that one returns `[lon, lat]` because MapLibre and GeoJSON read
them in that order. This one returns `(lat, lon)`, the order `encode_polyline`
takes, so the round trip is the identity and no caller has to remember a swap.
"""

from __future__ import annotations

from aerset_domain.geotrack import decode_polyline, encode_polyline

#: A short leg out of La Magdalena, at the precision the format keeps (1e-5).
TRACK = [
    (43.46960, -3.76570),
    (43.47010, -3.76480),
    (43.47120, -3.76210),
    (43.47005, -3.76003),
]


def test_what_is_encoded_comes_back_in_the_same_order_and_the_same_place() -> None:
    back = decode_polyline(encode_polyline(TRACK))
    assert len(back) == len(TRACK)
    for (lat, lon), (was_lat, was_lon) in zip(back, TRACK, strict=True):
        # 1e-5 degrees is the format's whole resolution: ~1,1 m of latitude.
        assert abs(lat - was_lat) < 1e-5, "the latitude moved"
        assert abs(lon - was_lon) < 1e-5, "the longitude moved"


def test_the_two_halves_are_not_swapped() -> None:
    """The bug this pair exists to make impossible.

    Latitude and longitude are two floats of the same shape, so a swap type
    checks, runs and draws a track in the middle of Somalia. The assertion is on
    the SIGN and the magnitude, which is what tells the Cantabrian coast from the
    Indian Ocean without pinning a decimal.
    """
    lat, lon = decode_polyline(encode_polyline(TRACK))[0]
    assert 43 < lat < 44, f"the first latitude came back as {lat}"
    assert -4 < lon < -3, f"the first longitude came back as {lon}"


def test_an_empty_string_is_an_empty_track_and_not_an_error() -> None:
    assert decode_polyline("") == []


def test_a_string_that_is_not_a_polyline_returns_what_it_read_instead_of_raising() -> None:
    """A truncated or corrupt value costs the drawing, never the document.

    Same rule as the zone payload of `LocationMap.astro`: what cannot be read is
    not drawn and the page stays whole. Here the page is a PDF somebody asked for
    about their own flight, and a 500 in its place would be the worse answer.
    """
    truncated = encode_polyline(TRACK)[:5]
    assert isinstance(decode_polyline(truncated), list)
    # Below the format's floor (every character is `value + 63`), so the loop
    # cannot make a number out of it.
    assert decode_polyline("\x01\x02\x03") == []
