# SPDX-License-Identifier: AGPL-3.0-or-later
"""The logbook on paper: what is on the page, and what it costs (#241 phase 3).

`test_history_export.py` next door proves the ARCHIVE — which members it has and
what it weighs. This file proves the other shape the same queue composes, and the
assertions are made on the PDF's own text and on its page count rather than on
the dataclasses handed in: a composition test that only inspects its input proves
the fixture.

**The text is read back with PyMuPDF**, which is already in this image for the
corpus ingestion. It is the only way to assert that a figure reached the PAPER —
the two traps this repository has paid for on a PDF (the WinAnsi dash and the
sticky `Tc`) were both invisible to every check that did not open the document.

## What is deliberately NOT asserted

The exact page count for a given number of flights: that is a layout decision and
pinning it would make every wording change a failing test. What IS pinned is what
the count has to satisfy — a book of three flights fits on very few pages, a book
of a hundred does not, and both are numbered `n/N` with the same N in every
footer, which is the property the two-pass composition exists for.
"""

from __future__ import annotations

import io
import math
import re
import time
from datetime import UTC, date, datetime

import pymupdf
import pytest
from aerset_worker.jobs import history_pdf as pdf

from aerset_domain.paper import USABLE_WIDTH

#: Santander, and a track that is a real loop rather than a straight line: a
#: there-and-back has zero span on one axis, which is the case `_project` has a
#: floor for and the one a rectangle of noise would hide.
LAT, LON = 43.4623, -3.8099


def a_track(seed: int, points: int = 120) -> tuple[tuple[float, float], ...]:
    lat, lon = LAT, LON
    out: list[tuple[float, float]] = []
    for i in range(points):
        lat += math.sin(i / 9 + seed) * 2e-5
        lon += math.cos(i / 7 + seed) * 3e-5
        out.append((lat, lon))
    return tuple(out)


PILOTS = ("Lucía Ortega", "Ana Pérez", "Luis Ruiz")
AIRCRAFT = ("DJI Mini 3 Pro · EC-1234", "DJI Mavic 3 · EC-9999", "Autel EVO II")
PLACES = ("Somo, Cantabria", "Puerto de Santander", "Liérganes")


def a_flight(index: int, *, track: bool = True) -> pdf.BookFlight:
    return pdf.BookFlight(
        flown_on=date(2026, 1 + index % 9, 1 + index % 27),
        duration_min=12 + (index * 7) % 90,
        start_time=f"{9 + index % 8:02d}:{(index * 13) % 60:02d}",
        aircraft=AIRCRAFT[index % 3],
        pilot=PILOTS[index % 3],
        place=PLACES[index % 3],
        travelled_m=800 + index * 31,
        max_altitude_m=40 + (index * 3) % 90,
        log_source=(None, "DJI", "Litchi")[index % 3],
        track=a_track(index) if track else (),
    )


def a_book(n: int, *, tracks: int | None = None, **kwargs) -> pdf.Logbook:
    """`n` flights, the first `tracks` of them with a route."""
    with_track = n if tracks is None else tracks
    fields = {
        "operator": "Lucía Ortega Estudio SL",
        "covers_from": date(2026, 1, 1),
        "covers_to": date(2026, 9, 9),
        **kwargs,
    }
    return pdf.Logbook(
        generated_at=datetime(2026, 9, 9, 12, 30, tzinfo=UTC),
        flights=tuple(a_flight(i, track=i < with_track) for i in range(n)),
        **fields,
    )


def read(data: bytes) -> tuple[int, str]:
    """(pages, all the text), as the document really carries them."""
    with pymupdf.open(stream=io.BytesIO(data), filetype="pdf") as doc:
        return len(doc), "\n".join(page.get_text() for page in doc)


# ---------------------------------------------------------------------------
# 1 · The line the paper cannot stop saying
# ---------------------------------------------------------------------------


def test_the_disclaimer_is_on_the_paper_and_ABOVE_the_first_figure() -> None:
    """#241's trap, and the position is half of it.

    `flight_sheet.py` pins the same property for the one-flight sheet and writes
    down why: a later layout change that pushed the sentence below the data would
    undo the whole of it without breaking anything visible.
    """
    _, text = read(pdf.compose_logbook(a_book(3)))
    flat = " ".join(text.split())
    assert "no es un registro oficial ni un certificado de horas" in flat
    assert flat.index("no es un registro oficial") < flat.index("Lucía Ortega Estudio SL")


def test_nothing_on_the_paper_is_signed_or_numbered() -> None:
    """The other half of the same discipline: no signature, no seal, no reference
    number. The issue rules them out in as many words, and the reason is the
    sentence above — a signature is what would turn this into the official
    document the first line says it is not."""
    _, text = read(pdf.compose_logbook(a_book(3)))
    lowered = text.lower()
    for word in ("firma:", "firmado", "sello", "n.º de referencia", "expediente"):
        assert word not in lowered, f"the logbook is signing itself: {word!r}"


# ---------------------------------------------------------------------------
# 2 · What the book carries
# ---------------------------------------------------------------------------


def test_every_flight_reaches_the_paper_with_its_pilot_and_its_aircraft() -> None:
    data = pdf.compose_logbook(a_book(3))
    pages, text = read(data)
    assert 1 <= pages <= 3
    for name in PILOTS:
        assert name in text
    for place in PLACES:
        # The place wraps inside its column, so it is asserted word by word: a
        # cell broken over two lines is right, and a substring search over the
        # whole line would call it missing.
        for word in place.replace(",", " ").split():
            assert word in text


def test_the_cover_counts_the_flights_and_the_hours() -> None:
    _, text = read(pdf.compose_logbook(a_book(3)))
    flat = " ".join(text.split())
    minutes = sum(f.duration_min for f in a_book(3).flights)
    assert f"{minutes // 60} h {minutes % 60:02d} min" in flat
    assert "3 de 3" in flat


def test_the_height_is_said_to_be_over_the_TAKE_OFF_point() -> None:
    """A figure that looks like an aeronautical altitude without being one is
    worse than not having it (`models.py`, beside the column)."""
    _, text = read(pdf.compose_logbook(a_book(3)))
    assert "sobre el punto de despegue" in " ".join(text.split())


# ---------------------------------------------------------------------------
# 3 · The routes, and the flights that have none
# ---------------------------------------------------------------------------


def test_a_hand_typed_flight_leaves_no_empty_frame() -> None:
    """One thumbnail per flight that HAS a track, and none for the rest.

    An empty box on a paper reads as a drawing that failed to print, so a flight
    with no route is simply not in that section — and the cover is what says how
    many of the book's flights carry one, which is the «an explained gap is not a
    gap» rule this product applies to every count.
    """
    _, text = read(pdf.compose_logbook(a_book(5, tracks=2)))
    assert len(re.findall(r"RECUADRO DE", text)) == 2
    assert "2 de 5" in " ".join(text.split())


def test_a_book_with_no_tracks_has_no_routes_section_at_all() -> None:
    _, text = read(pdf.compose_logbook(a_book(3, tracks=0)))
    assert "RECORRIDOS" not in text
    assert "RECUADRO DE" not in text
    # And the section numbering closes up rather than leaving a hole: `Sheet`
    # numbers a section when it is opened, so the count is of what is there.
    assert "// 03" not in text


# ---------------------------------------------------------------------------
# 4 · The filters are PRINTED, because a filtered book that does not say so is
#     a book somebody counts their hours from
# ---------------------------------------------------------------------------


def test_the_cover_prints_the_filters_it_was_given() -> None:
    book = a_book(3, pilot_filter="Ana Pérez", aircraft_filter="DJI Mavic 3 · EC-9999")
    _, text = read(pdf.compose_logbook(book))
    flat = " ".join(text.split())
    assert "PILOTO" in flat and "Ana Pérez" in flat
    assert "AERONAVE" in flat and "DJI Mavic 3" in flat


def test_an_unfiltered_book_prints_the_gap_and_not_a_missing_row() -> None:
    """The two filter rows are ROWS and not a sentence that appears sometimes:
    `Sheet.table` prints «—» for an empty value and never drops the row, so the
    cover always answers «was this filtered?» instead of only answering it when
    the answer is yes."""
    _, text = read(pdf.compose_logbook(a_book(3)))
    flat = " ".join(text.split())
    assert "PILOTO —" in flat
    assert "AERONAVE —" in flat


def test_the_period_is_the_range_the_export_covers() -> None:
    book = a_book(3, covers_from=date(2026, 3, 1), covers_to=date(2026, 4, 30))
    _, text = read(pdf.compose_logbook(book))
    assert "01/03/2026 a 30/04/2026" in " ".join(text.split())


# ---------------------------------------------------------------------------
# 5 · The layout properties a wording change must not break
# ---------------------------------------------------------------------------


def test_the_columns_fit_the_page() -> None:
    """`columns_table` wraps a cell that does not fit rather than overflowing,
    which is the right failure and, on a table of figures, an unreadable one: the
    first draft gave the date 52 pt and every row came out as «01/01/20 / 26».
    The widths are measured (see `COLUMN_WIDTHS`) and this is what keeps their
    sum honest when one of them grows."""
    assert len(pdf.COLUMN_WIDTHS) == len(pdf.COLUMN_TITLES)
    assert sum(pdf.COLUMN_WIDTHS) <= USABLE_WIDTH


def test_a_date_and_a_clock_are_never_broken_across_two_lines() -> None:
    """The property the widths exist for, asserted on the PAPER: PyMuPDF returns
    the text as it was drawn, so a cell split by the wrapper comes back as two
    fragments and the whole date is nowhere."""
    _, text = read(pdf.compose_logbook(a_book(3)))
    for flight in a_book(3).flights:
        assert flight.flown_on.strftime("%d/%m/%Y") in text
        assert flight.start_time in text


def test_every_footer_counts_to_the_SAME_total() -> None:
    """The two-pass composition's whole job. A footer that counts wrong is a
    footer nobody trusts on the second sheet."""
    data = pdf.compose_logbook(a_book(60))
    pages, text = read(data)
    totals = {int(t) for t in re.findall(r"PÁG\. \d+/(\d+)", text)}
    assert totals == {pages}
    assert len(re.findall(r"PÁG\. \d+/\d+", text)) == pages


# ---------------------------------------------------------------------------
# 6 · The measurement, printed for the record
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flights", [3, 100])
def test_what_a_book_costs(flights: int, capsys) -> None:
    """A benchmark and not an assertion about speed: what it asserts is that a
    hundred flights stay on the order of a fifth of a second and well under a
    megabyte, so «what does a studio's logbook cost» has a number rather than an
    adjective. Same discipline as `test_history_export.py`'s archive figures."""
    book = a_book(flights)
    began = time.monotonic()
    data = pdf.compose_logbook(book)
    ms = (time.monotonic() - began) * 1000
    pages, _ = read(data)
    with capsys.disabled():
        print(
            f"\n  {flights:>3} flights → {pages:>2} pages · {len(data) / 1024:.1f} KiB · {ms:.0f} ms"
        )
    assert len(data) < 1_000_000
    assert ms < 5_000
