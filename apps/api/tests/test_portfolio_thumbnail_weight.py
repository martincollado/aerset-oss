# SPDX-License-Identifier: AGPL-3.0-or-later
"""A thumbnail's weight is measured ON SAVING, and what could not be measured is not zero.

It comes out of issue #140: a 20-piece portfolio measured **7,62 MB of
thumbnails over 21 requests**, and 5,92 MB of those were a single 6000x4000 JPEG
inside a 333 px card. The thumbnail is somebody else's URL, so on saving there
was nothing to weigh.

What is pinned here is the behaviour of `pesar`, which is the only piece of the
product that makes a request to an address written by the user. It is exercised
against a fake httpx2 transport —not against the network— because what has to be
asserted is how each response is INTERPRETED, and that cannot depend on a third
party being up:

- the cheap path (`HEAD` + `Content-Length`), which is zero bytes of image;
- the server that gives no length, where the fallback to `Range` is needed;
- the one that does not even accept `Range`, where it is read by counting and
  **stops one byte past the cap** instead of downloading the whole photo to
  measure it;
- and the three endings that come out «no medida», which is NOT zero and is NOT
  «está bien»: no length, a network error, and an address that does not reach
  the internet.
"""

import asyncio

import httpx2
import pytest

from aerset_api.thumbnails import MINIATURA_MAX_BYTES, human_bytes, pesar

URL = "https://cdn.ejemplo.test/miniatura.jpg"


def _monta(reply_with):
    """Replaces httpx2's transport without touching `pesar`.

    `httpx2.AsyncClient` is built inside the function on purpose (one lone
    request every so often, not a pool to maintain), so the way in to exercise it
    is the default transport.
    """
    original = httpx2.AsyncClient.__init__

    def _init(self, *args, **kwargs):
        kwargs["transport"] = httpx2.MockTransport(reply_with)
        original(self, *args, **kwargs)

    return _init


@pytest.fixture
def transport(monkeypatch):
    def _instalar(reply_with):
        monkeypatch.setattr(httpx2.AsyncClient, "__init__", _monta(reply_with))

    return _instalar


def _pesar(url: str = URL) -> object:
    # `local` in the ones that go through the fake transport: the private-address
    # filter would resolve `cdn.ejemplo.test` over real DNS and it does not
    # exist. The filter has its own test, and that one does run in `pro`.
    return asyncio.run(pesar(url, environment="local"))


class TestTheCheapPathIsAHEAD:
    def test_a_content_length_is_enough_and_downloads_not_a_single_byte(self, transport):
        requests = []

        def reply_with(request):
            requests.append(request.method)
            return httpx2.Response(200, headers={"content-length": "123456"})

        transport(reply_with)
        m = _pesar()
        assert m.n_bytes == 123456
        assert m.exacta
        assert requests == ["HEAD"]

    def test_above_the_cap_it_is_marked_as_exceeding(self, transport):
        transport(
            lambda r: httpx2.Response(200, headers={"content-length": str(MINIATURA_MAX_BYTES + 1)})
        )
        assert _pesar().excede

    def test_exactly_at_the_cap_it_passes(self, transport):
        transport(
            lambda r: httpx2.Response(200, headers={"content-length": str(MINIATURA_MAX_BYTES)})
        )
        assert not _pesar().excede


class TestWhenTheServerGivesNoLength:
    def test_it_falls_back_to_the_range_and_the_total_comes_from_the_content_range(self, transport):
        def reply_with(request):
            if request.method == "HEAD":
                return httpx2.Response(200)  # no content-length
            assert request.headers["range"] == f"bytes=0-{MINIATURA_MAX_BYTES}"
            return httpx2.Response(
                206,
                headers={"content-range": f"bytes 0-99/{6_000_000}"},
                content=b"x" * 100,
            )

        transport(reply_with)
        m = _pesar()
        assert m.n_bytes == 6_000_000
        assert m.exacta
        assert m.excede

    def test_a_forbidden_head_does_not_stop_it_either(self, transport):
        def reply_with(request):
            if request.method == "HEAD":
                return httpx2.Response(405)
            return httpx2.Response(200, content=b"x" * 4096)

        transport(reply_with)
        m = _pesar()
        assert m.n_bytes == 4096
        assert not m.excede


class TestWithNoRangeItIsReadCountingAndItSTOPS:
    """What matters is not the number, it is that the whole photo is not downloaded.

    Measuring a 6 MB JPEG by downloading it would be exactly the spend this issue
    exists to remove, only on our side.
    """

    def test_reading_stops_one_byte_past_the_cap(self, transport):
        SLICE = 64 * 1024
        servidos = 0

        class Flujo(httpx2.AsyncByteStream):
            """With no `content-length` and not honouring the `Range`: a server
            of images generated on the fly, in `chunked`. It counts what actually
            goes out, which is what is being asserted."""

            async def __aiter__(self):
                nonlocal servidos
                for _ in range(40):
                    servidos += SLICE
                    yield b"x" * SLICE

        def reply_with(request):
            if request.method == "HEAD":
                return httpx2.Response(200)
            return httpx2.Response(200, stream=Flujo())

        transport(reply_with)
        m = _pesar()
        assert m.excede
        assert not m.exacta, "the real size is not known: only that it is over the cap"
        assert servidos <= MINIATURA_MAX_BYTES + SLICE, (
            "more than needed was downloaded to measure it"
        )

    def test_a_small_file_with_no_length_is_measured_whole_and_is_exact(self, transport):
        def reply_with(request):
            if request.method == "HEAD":
                return httpx2.Response(200)
            return httpx2.Response(206, content=b"x" * 9000)

        transport(reply_with)
        m = _pesar()
        assert (m.n_bytes, m.exacta, m.excede) == (9000, True, False)


class TestNotMeasuredIsNotZeroAndIsNotThatItIsFine:
    """The third state. It is stored as `NULL`, never as 0.

    A zero would turn «no lo sé» into «no pesa nada», which is exactly the
    reading that lets the next 6 MB JPEG through. Same discipline as
    `image_missing: null` on the catalog record and as `available: false` on the
    zones.
    """

    def test_a_third_party_that_does_not_answer(self, transport):
        def reply_with(request):
            raise httpx2.ConnectError("sin ruta", request=request)

        transport(reply_with)
        m = _pesar()
        assert m.n_bytes is None
        assert not m.excede

    def test_a_url_that_no_longer_exists(self, transport):
        def reply_with(request):
            return httpx2.Response(404)

        transport(reply_with)
        assert _pesar().n_bytes is None

    def test_an_address_that_is_not_https_is_not_even_requested(self, transport):
        transport(lambda r: pytest.fail("no debería salir ninguna petición"))
        # Rows predating the `https://` rule are still stored, and this function
        # is also called when they are re-weighed.
        assert asyncio.run(pesar("http://viejo.example/a.jpg", environment="local")).n_bytes is None

    def test_outside_local_a_private_address_is_not_requested(self, transport):
        """The portfolio form cannot be a scanner of the internal network.

        It is the only part of the product that makes a request to an address the
        user writes. In `local` nothing is filtered —the issue's test bench serves
        the images from the machine itself— and `local` does not exist outside a
        laptop.
        """
        transport(lambda r: pytest.fail("no debería salir ninguna petición"))
        m = asyncio.run(pesar("https://127.0.0.1/interno.jpg", environment="pro"))
        assert m.n_bytes is None
        assert m.reason == "no_publica"


class TestTheWeightIsWrittenAsItIsRead:
    """The number in the error message and the one on screen are the same, and in
    Spanish: decimal comma, not point."""

    @pytest.mark.parametrize(
        ("n", "text"),
        [(0, "0 KB"), (512, "1 KB"), (129_026, "126 KB"), (5_920_153, "5,6 MB")],
    )
    def test_human_bytes(self, n, text):
        assert human_bytes(n) == text

    def test_the_cap_reads_round(self):
        assert human_bytes(MINIATURA_MAX_BYTES) == "500 KB"
