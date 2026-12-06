# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much somebody else's thumbnail weighs, measured BEFORE letting it in (issue #140).

## The problem, with the number in front

A 20-piece portfolio measured **7,62 MB of thumbnails in 21 requests**, and
5,92 MB of those were a single 6000x4000 JPEG inside a 333 px card. The thumbnail
is a third party's URL, so it never passes through us: on saving it, the scheme
was validated and nothing else. And where it hurts is where it is used — a
portfolio is shown on a client's phone, often on mobile data.

## Why it is weighed ON SAVING and not on serving

The other two exits were discarded on purpose:

- **Serving it ourselves resized** fixes the weight and the format, but it puts a
  hop into every load of the public page —exactly what cannot get worse, since
  YouTube's thumbnail weighs little and works—, turns Aerset into the one
  serving a third party's image (with its rights question) and puts the traffic
  on our bill. It is the same store of somebody else's images that was set aside
  on purpose in #136 for the catalogue.
- **Asking for it as an uploaded file**, like the catalogue, gives the best result
  and changes the product: today the point is that you paste a YouTube URL and
  that is that, and of the bench's 20 pieces 12 need no thumbnail at all. It also
  drags in a bucket, an orphan sweep and the ghost problem (#129, #131) in order
  to fix one row.

Measuring on saving does not touch the public page **at all**: it costs one
request every time somebody writes a URL in the form, and zero per visit. What is
paid in exchange is written below, in «What this does NOT know».

## What this does NOT know, and it has to be said

1. **The image can change afterwards.** What was there the day it was saved is
   what gets measured; `POST /v1/studio/thumbnails/weigh` measures again when
   somebody asks for it, and that is why the measurement is stored WITH ITS DATE.
2. **There may be no way of knowing.** With no `Content-Length` and no `Range`,
   the honest answer is «no medida», which is not the same as «it is fine». A
   zero is never stored.
3. **None of this reaches what was already written.** A new rule applies to what
   comes in, never to what is already published (see `PieceOut`). For those rows
   there is the on-demand weighing and the warning in the studio.
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass

import httpx2
import structlog

log = structlog.get_logger(__name__)

#: The cap, and where the number comes from. The portfolio card is ~333 px wide,
#: so on the densest phone screen (DPR 3) the largest useful image is ~1000 px:
#: exactly YouTube's `maxresdefault`, which is what the provider itself gives
#: away. Measured over 12 real videos, that `maxresdefault` weighs between 31 KB
#: and 184 KB (mean 82 KB).
#:
#: 500 KB leaves 2,7x of margin over the provider's real worst case —room to
#: spare for a 1920x1080 JPEG exported without thinking— and still leaves the
#: case that opened the issue out by 12x. It is not a sacred number; it is a
#: judgement with the measurements beside it, and if it moves it moves with new
#: measurements.
MINIATURA_MAX_BYTES = 500 * 1024

#: It is measured inside a POST somebody is waiting on in front of a form. Four
#: seconds is what we are willing to make them wait for this; past that the
#: answer is «no medida» and the piece is saved anyway.
MAX_TIME_S = 4.0

#: How many at a time when a whole portfolio is re-weighed. They are requests to
#: third parties, not to us, and an EXPERT plan has no cap on pieces.
CONCURRENCIA = 6


@dataclass(frozen=True)
class Measurement:
    """The result of weighing a URL.

    `n_bytes is None` means **it could not be known**, which is not zero and is
    not «it is fine»: it is the third state, and it is stored as such. Same
    discipline as `image_missing: null` on the catalogue's ficha.
    """

    n_bytes: int | None
    #: `False` when all we know is that it is over the cap (the read stopped there).
    exacta: bool
    #: For the log. It is never shown to the user: it would say what a request of
    #: ours towards a third party died of.
    reason: str

    @property
    def excede(self) -> bool:
        return self.n_bytes is not None and self.n_bytes > MINIATURA_MAX_BYTES


NOT_MEASURED = Measurement(None, False, "inalcanzable")


def human_bytes(n: int) -> str:
    """The weight as it is written in Spanish, with a decimal comma.

    It is used in the error message, so it lives here and not in the template:
    the number that rejects and the number that is shown have to be the same one.
    """
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f}".replace(".", ",") + " MB"
    if n == 0:
        return "0 KB"
    # `max(1, ...)`: half a kilobyte rounds down to zero, and «0 KB» next to an
    # image that can be seen on screen reads as the datum being broken.
    return f"{max(1, round(n / 1024))} KB"


async def _resolves_publicly(host: str, port: int, *, environment: str) -> bool:
    """Does that name point at something on the outside?

    This is the only part of the product that makes a request to an address the
    user typed, so without this filter the portfolio's form would be a scanner of
    the cluster's internal network. Neither the body nor the headers of the
    response are returned to anybody, but the very fact that a URL answers is
    already information.

    **A known gap is left open**: between this resolution and the one httpx2 makes
    there are two different DNS lookups, so a name that changes address between
    the two slips through (DNS rebinding). Closing it entirely means pinning the
    IP and speaking TLS against it with the name set by hand; it has not been
    done, and the reach of the gap is a HEAD whose body nobody reads.

    In `local` nothing is filtered: this issue's test bench serves the images
    from the machine itself, and `local` does not exist outside a laptop.
    """
    if environment == "local":
        return True
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return True


async def pesar(url: str, *, environment: str = "local") -> Measurement:
    """Weighs `url` without downloading it whole. It never raises.

    Three attempts in order of cost:

    1. `HEAD` and `Content-Length`. The normal case, and zero bytes of image.
    2. If the server gives no length (or does not support `HEAD`), a `GET` with
       `Range`, which usually answers `Content-Range` with the total.
    3. If that fails too, the stream is read while counting and **it is cut one
       byte past the cap**: at that point we already know the only thing that
       needs knowing.
    """
    try:
        parts = httpx2.URL(url)
    except Exception:
        return Measurement(None, False, "url_ilegible")
    if parts.scheme != "https" or not parts.host:
        # `PieceIn` already demands it; here it is the belt, because this function
        # is also called when re-weighing old rows, written without that rule.
        return Measurement(None, False, "no_https")
    if not await _resolves_publicly(parts.host, parts.port or 443, environment=environment):
        return Measurement(None, False, "no_publica")

    try:
        async with httpx2.AsyncClient(
            timeout=MAX_TIME_S, follow_redirects=True, max_redirects=3
        ) as client:
            r = await client.head(url)
            if r.status_code < 400 and (length := r.headers.get("content-length")):
                return Measurement(int(length), True, "content-length")

            cap = MINIATURA_MAX_BYTES
            async with client.stream("GET", url, headers={"Range": f"bytes=0-{cap}"}) as response:
                if response.status_code >= 400:
                    return Measurement(None, False, f"http_{response.status_code}")
                content_range = response.headers.get("content-range", "")
                if "/" in content_range:
                    total = content_range.rsplit("/", 1)[1].strip()
                    if total.isdigit():
                        return Measurement(int(total), True, "content-range")
                length = response.headers.get("content-length", "")
                if response.status_code == 200 and length.isdigit():
                    # 200 = it ignored the `Range`, so that length is the whole
                    # one. On a 206 it would be the chunk's, which says nothing.
                    return Measurement(int(length), True, "content-length-get")
                leidos = 0
                async for chunk in response.aiter_bytes():
                    leidos += len(chunk)
                    if leidos > cap:
                        # The exact number is not needed to decide, and pulling
                        # down a 6 MB photo to count it would be the very mistake
                        # being corrected.
                        return Measurement(leidos, False, "excede")
                # `bytes=0-cap` was asked for and less came back: the file ran
                # out, so this is the whole file and not a chunk.
                return Measurement(leidos, True, "leido")
    except (ValueError, OSError, httpx2.HTTPError) as e:
        log.info("miniatura_no_medible", reason=type(e).__name__)
        return NOT_MEASURED
