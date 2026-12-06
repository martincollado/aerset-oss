# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE LOGBOOK ON PAPER: the whole book, filtered, as one PDF. Issue #241, phase 3.

Phase 1 put ONE flight on a sheet (`aerset_api.flight_sheet`) and phase 2 took
the book out as a CSV. This is the third door and the one the issue puts in the
worker in as many words: **a studio with ten years of flights does not fit in a
request**, so the composition is claimed off `history_export_jobs` and the reader
is told on the bell when it is there. `jobs/history_export.py` is the queue and
the I/O; this file is only the paper.

## Why the composition is HERE and the writer is in `shared-domain`

`Sheet` — the letterhead, the footer, the page break, the tables and the one
`_draw` that keeps the sticky `Tc` bug from coming back — was written in
`aerset_api/dossier.py` and moved to `aerset_domain.paper` for this phase.
Not a tidy-up: this process does not install `aerset-api` (see
`apps/worker/Dockerfile`, `uv sync --package aerset-worker`), so the choice was
that move or a second `Sheet` beside this file — and a paper written twice is two
papers, which is the same argument `flight_export.py` makes for the formats.

`reportlab` is this image's only new dependency and it is the same version the
API pins: a `py3-none-any` wheel, BSD, no system library. WeasyPrint would have
brought Cairo, Pango and GObject into a `python:3.15-slim`, which is the decision
`dossier.py`'s header took for the same reason and which is not re-taken here.

## The line the book CANNOT stop saying

A PDF with our brand, a studio's name, a hundred flights and a table of hours
reads as a certified record unless it says otherwise. Nobody certified anything:
what is printed is what the operator typed plus what a file they uploaded
measured. So it opens with `NOT_AN_OFFICIAL_LOGBOOK`, above the first figure,
exactly as the one-flight sheet and the flight manual open — and, for the same
reason those two do, there is **no signature, no seal and no reference number**.

## The maps are DRAWN and no tile is fetched

The thumbnails are the polyline on a neutral ground, and that is a licence
decision rather than an aesthetic one: the tiles this product paints its screens
with (OpenFreeMap, PNOA) are licensed for a screen, and baking a third party's
raster into a document a studio then hands to a client is redistribution.
`geotrack.decode_polyline` gives the geometry, `Sheet.c` draws the line, and the
document costs no request to anybody.

## Nothing here pronounces on anything

Heights are «sobre el punto de despegue» because that is what the record
measures, the source of every flight is named, and there is not one adjective in
the document. The product advises and never rules (#223), and a paper is the
surface where a verdict would be read as one.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from datetime import date, datetime

from aerset_domain.geotrack import haversine_m
from aerset_domain.paper import (
    A4_HEIGHT,
    A4_WIDTH,
    FOOTER_H,
    GREY,
    INK,
    MARGIN,
    MONO,
    RULE,
    USABLE_WIDTH,
    Sheet,
)

#: What this document is called in front of a person, in ONE place: the footer,
#: the PDF title, its subject and the name of the file that lands in a downloads
#: folder all derive from it.
NAME = "Libro de vuelo"

#: THE LINE THAT MAKES THE DOCUMENT HABITABLE (#241), in the same voice as
#: `flight_sheet.NOT_AN_OFFICIAL_RECORD` and `dossier.NOT_THE_OPERATIONS_MANUAL`:
#: it says what this is NOT and what it is, promises nothing and cites nothing.
NOT_AN_OFFICIAL_LOGBOOK = (
    "Este documento no es un registro oficial ni un certificado de horas. Es el libro de vuelo "
    "que anotó en Aerset quien voló, con lo que midieron los ficheros de registro que subió. "
    "Nadie lo ha verificado, no lleva firma y no acredita que los vuelos ocurrieran así."
)

#: The footnote under every footer's hairline. The flight manual's talks about
#: annexed originals and this document annexes none.
FOOTNOTE = "Libro de vuelo del propio operador. Aerset no verifica su contenido."

#: Said once, under the table, and not in every row. `max_altitude_m` is measured
#: from the take-off point, so printing it beside a place name without this line
#: invites reading it as an aeronautical altitude.
HEIGHT_NOTE = (
    "Las alturas son sobre el punto de despegue del vuelo, no sobre el nivel del mar, y son "
    "las que midió el fichero de registro. Los vuelos anotados a mano no traen ninguna."
)

#: Said once, under the drawings, for the reason the one-flight sheet says it.
TRACK_NOTE = (
    "Las trazas son las que traían los ficheros, simplificadas para poder dibujarlas. No son "
    "un registro de posición: no dicen a qué hora se estuvo en cada punto y no se han "
    "contrastado con nada."
)

#: What is printed where a flight has no value. The row is never dropped: a gap
#: on record is information, and a book that hid its gaps would be a prettier
#: book and a less useful one.
GAP = "—"

#: The book's nine columns, in points. They add up to less than `USABLE_WIDTH`
#: (503,27) and the order is the reading order of a logbook line: when, with
#: what, who, where, how long, how far, how high, and where the row came from.
#:
#: **The widths are MEASURED and not chosen.** `columns_table` wraps a cell that
#: does not fit instead of overflowing, which is the right failure — and on a
#: table of figures it is also unreadable: the first draft gave the date 52 pt
#: and every row came out as «01/01/20 / 26» over two lines, with the clock split
#: the same way. Courier is 0,6 em, so a cell of `n` characters at 8,2 pt needs
#: `n * 4,92 + 8` points of padding: ten for a date is 57,2 and ten for «1 h 34
#: min» is the same. `test_history_pdf.py` crosses the sum against the page.
COLUMN_WIDTHS: tuple[float, ...] = (58.0, 34.0, 84.0, 68.0, 68.0, 58.0, 48.0, 44.0, 40.0)
#: The headers are drawn at a fixed x with no ellipsis, so a title wider than its
#: column runs into the next one — «ALTURA MÁX.» is 51,6 pt against a column of
#: 44. It is «altura» and the note under the table says above what.
COLUMN_TITLES: tuple[str, ...] = (
    "fecha",
    "hora",
    "aeronave",
    "piloto",
    "lugar",
    "duración",
    "recorrido",
    "altura",
    "origen",
)
#: The four numeric columns, ranged right so a column of figures can be read down
#: without the eye doing the alignment.
NUMERIC_COLUMNS = frozenset({5, 6, 7})

#: The thumbnails' grid. Three across is what fits a 503 pt column with a frame
#: big enough for a there-and-back leg to still look like one.
THUMBS_PER_ROW = 3
THUMB_GAP = 13.0
THUMB_W = (USABLE_WIDTH - (THUMBS_PER_ROW - 1) * THUMB_GAP) / THUMBS_PER_ROW
THUMB_H = 96.0
#: Air between the track and its frame.
THUMB_PAD = 9.0
#: Room under each frame for the two lines that name the flight and give its
#: figures. A drawing with no caption is a shape nobody can place.
THUMB_CAPTION_H = 26.0


@dataclass(frozen=True)
class BookFlight:
    """One line of the book, already resolved and already worded.

    Everything optional but the date and the minutes, which is the same decision
    `FlightSheet` writes down: a flight with gaps is still a flight, and refusing
    to print one because nobody typed the place would be the document nobody
    uses.
    """

    flown_on: date
    #: Airborne minutes. The column has a `0` default in the database, so there
    #: is always a number and a gap here would be an invented one.
    duration_min: int
    #: `HH:MM`, already formatted: the composition does no arithmetic on a clock.
    start_time: str | None = None
    #: Brand, model and whatever tells one unit from another, in one string. The
    #: job composes it; a paper does not decide how an aircraft is named.
    aircraft: str | None = None
    #: The pilot as the row names them: free text in `flights`, because a flight
    #: is signed by whoever typed it.
    pilot: str | None = None
    place: str | None = None
    #: The odometer, in metres — the distance flown and not the distance to the
    #: pilot, which is `max_distance_m` and is a different question.
    travelled_m: int | None = None
    #: Above the TAKE-OFF point. See `HEIGHT_NOTE`.
    max_altitude_m: int | None = None
    #: «Litchi» / «Airdata» / «DJI», already translated by `flightlog.SOURCE_NAME`,
    #: or `None` for a flight somebody typed.
    log_source: str | None = None
    #: The route, already decoded to `(lat, lon)`. Empty when there is none,
    #: which is the ordinary state of a hand-typed flight.
    track: tuple[tuple[float, float], ...] = field(default=())


@dataclass(frozen=True)
class Logbook:
    """The whole document, already resolved from the database."""

    generated_at: datetime
    flights: tuple[BookFlight, ...]
    #: WHOSE book this is: the account holder's legal name, or `None` when
    #: nothing has been filled in. The gap stays visible — inventing a name on a
    #: paper shown to a third party is the worst thing this document could do.
    operator: str | None = None
    #: The span the export covers, as the request resolved it (migration 0112).
    #: `None` only in a preview: the route always writes the real one.
    covers_from: date | None = None
    covers_to: date | None = None
    #: The two narrowings the reader asked for, already worded. `None` = «all».
    #: They are PRINTED on the cover, because a book of eleven flights with no
    #: sign that it was filtered reads as a book of eleven flights.
    pilot_filter: str | None = None
    aircraft_filter: str | None = None


# ---------------------------------------------------------------------------
# Figures, worded the way this product words them everywhere else
# ---------------------------------------------------------------------------


def _thousands(n: int) -> str:
    """`1843` → `1.843`, in Spanish in every language.

    The same hand-rolled grouping `flight_sheet.py` and `studio/vuelos` use, and
    for the reason written there: `packages/numbers` does not group thousands, a
    PDF has no `Intl`, and one rule written twice beats a figure that changes
    shape between the screen and the paper.
    """
    return f"{n:,}".replace(",", ".")


def _minutes(minutes: int) -> str:
    """`27` → `27 min`; `94` → `1 h 34 min`."""
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _metres(value: int | None) -> str:
    return GAP if value is None else f"{_thousands(value)} m"


def _spanish_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _flights(n: int) -> str:
    """«1 vuelo» and not «1 vuelos». A badly agreed figure on a paper somebody
    hands to a client takes away exactly the seriousness this document is after —
    `paper._plural`'s sentence, written here because that helper lives in the API's
    half of the world and this process does not install it."""
    return f"{_thousands(n)} {'vuelo' if n == 1 else 'vuelos'}"


def _hours(minutes: int) -> str:
    """The total, as a logbook says it: `12 h 30 min` and never `12,5 h`."""
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _joined(*parts: str | None) -> str | None:
    kept = [p for p in parts if p]
    return " · ".join(kept) or None


# ---------------------------------------------------------------------------
# The drawing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Drawing:
    """A track turned into points inside a box, with the box's real span."""

    points: list[tuple[float, float]]
    width_m: float
    height_m: float


def _project(track: tuple[tuple[float, float], ...], width: float, height: float) -> _Drawing:
    """Coordinates → points inside `width` by `height`, keeping the real proportions.

    Equirectangular with the longitude scaled by `cos(lat)`, which is
    `flight_sheet._project`'s projection and its argument: at the size of a
    flight the error against a proper projection is far below the width of the
    line that draws it, and anything heavier would be a dependency for a drawing.

    What is different from that one is the FRAME: there the box takes the
    flight's proportions, because it is the only drawing on the sheet; here the
    boxes are a grid, so the frame is fixed and the track is centred inside it.
    A grid of frames of eleven different heights is not a grid.
    """
    lats = [p[0] for p in track]
    lons = [p[1] for p in track]
    mid_lat = (min(lats) + max(lats)) / 2
    scale_lon = math.cos(math.radians(mid_lat))

    xs = [lon * scale_lon for lon in lons]
    ys = list(lats)
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    inner_w = width - 2 * THUMB_PAD
    inner_h = height - 2 * THUMB_PAD
    # A there-and-back has zero span on one axis; without the floor this divides
    # by zero instead of drawing a straight line.
    scale = min(inner_w / max(span_x, 1e-9), inner_h / max(span_y, 1e-9))
    # And a hundred-metre hop is never blown up to fill the frame: past a point
    # the drawing stops being the shape of a flight and becomes magnified noise.
    scale = min(scale, inner_w / 1e-4)

    drawn_w = span_x * scale
    drawn_h = span_y * scale
    left_pad = (width - drawn_w) / 2
    bottom_pad = (height - drawn_h) / 2
    return _Drawing(
        points=[
            ((x - min(xs)) * scale + left_pad, (y - min(ys)) * scale + bottom_pad)
            for x, y in zip(xs, ys, strict=True)
        ],
        width_m=haversine_m(mid_lat, min(lons), mid_lat, max(lons)),
        height_m=haversine_m(min(lats), lons[0], max(lats), lons[0]),
    )


def _thumbnail(sheet: Sheet, flight: BookFlight, left: float, bottom: float) -> None:
    """One flight's route inside its frame, with the two lines that name it."""
    c = sheet.c
    c.setStrokeColorRGB(*RULE)
    c.setLineWidth(0.5)
    c.rect(left, bottom, THUMB_W, THUMB_H, stroke=1, fill=0)

    drawing = _project(flight.track, THUMB_W, THUMB_H)
    placed = drawing.points
    path = c.beginPath()
    path.moveTo(left + placed[0][0], bottom + placed[0][1])
    for x, y in placed[1:]:
        path.lineTo(left + x, bottom + y)
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(0.9)
    c.drawPath(path, stroke=1, fill=0)

    # Where it started and where it ended: filled for the take-off, hollow for
    # the landing, so the two are told apart photocopied in black and white.
    # **No legend of symbols**: `●` is not in cp1252 and `_winansi` would turn a
    # legend into «DESPEGUE ?» with no error anywhere — the failure
    # `flight_sheet.py` records having shipped once.
    c.setFillColorRGB(*INK)
    c.circle(left + placed[0][0], bottom + placed[0][1], 2.0, stroke=0, fill=1)
    c.circle(left + placed[-1][0], bottom + placed[-1][1], 2.0, stroke=1, fill=0)

    sheet.meta(
        left,
        bottom - 10,
        sheet._ellipsise(
            f"{_spanish_date(flight.flown_on)} · {flight.aircraft or GAP}".upper(),
            MONO,
            6.2,
            THUMB_W,
            0.6,
        ),
        size=6.2,
        color=INK,
        tracking=0.6,
    )
    figures = " · ".join(
        (
            _minutes(flight.duration_min),
            _metres(flight.travelled_m),
            _metres(flight.max_altitude_m),
        )
    )
    sheet.meta(
        left,
        bottom - 19,
        sheet._ellipsise(figures.upper(), MONO, 6.0, THUMB_W, 0.6),
        size=6.0,
        color=GREY,
        tracking=0.6,
    )
    sheet.meta(
        left,
        bottom - 27,
        f"RECUADRO DE {_thousands(round(drawing.width_m))} M POR "
        f"{_thousands(round(drawing.height_m))} M",
        size=5.6,
        color=GREY,
        tracking=0.5,
    )


# ---------------------------------------------------------------------------
# The sections
# ---------------------------------------------------------------------------


def _period(book: Logbook) -> str:
    if book.covers_from and book.covers_to:
        if book.covers_from == book.covers_to:
            return _spanish_date(book.covers_from)
        return f"{_spanish_date(book.covers_from)} a {_spanish_date(book.covers_to)}"
    flown = [f.flown_on for f in book.flights]
    if not flown:
        return GAP
    return f"{_spanish_date(min(flown))} a {_spanish_date(max(flown))}"


def _cover(sheet: Sheet, book: Logbook) -> None:
    """What the book is, whose it is and what it covers. **In that order.**

    The disclaimer goes ABOVE the first figure and not in the small print: a
    reader who has already read a table of hours has decided what the document is
    before reaching a footnote.
    """
    sheet.meta(MARGIN, sheet.y - 8, "Aerset", size=7.4, color=INK)
    sheet.y -= 26
    sheet.display(NAME)
    sheet.gap(6)
    sheet.rule(NOT_AN_OFFICIAL_LOGBOOK, size=9.0, color=GREY, interlineado=1.5)
    sheet.gap(16)

    minutes = sum(f.duration_min for f in book.flights)
    with_track = sum(1 for f in book.flights if f.track)
    sheet.table(
        [
            ("Operador", book.operator),
            ("Periodo", _period(book)),
            ("Piloto", book.pilot_filter),
            ("Aeronave", book.aircraft_filter),
            ("Vuelos", _thousands(len(book.flights))),
            ("Horas de vuelo", _hours(minutes)),
            ("Con traza", f"{_thousands(with_track)} de {_thousands(len(book.flights))}"),
            ("Generado el", book.generated_at.strftime("%d/%m/%Y %H:%M")),
        ]
    )
    # The two filter rows print «—» when nothing was asked for, which is the
    # table's own way of saying «all» — and it is why they are rows and not a
    # sentence that only appears sometimes: a book that was filtered and does not
    # say so is a book somebody counts their hours from.


def _the_book(sheet: Sheet, book: Logbook) -> None:
    sheet.new_section("El libro")
    rows = [
        [
            (_spanish_date(f.flown_on), True),
            (f.start_time or GAP, True),
            (f.aircraft or GAP, False),
            (f.pilot or GAP, False),
            (f.place or GAP, False),
            (_minutes(f.duration_min), True),
            (_metres(f.travelled_m), True),
            (_metres(f.max_altitude_m), True),
            (f.log_source or "a mano", False),
        ]
        for f in book.flights
    ]
    sheet.columns_table(COLUMN_TITLES, COLUMN_WIDTHS, rows, derecha=NUMERIC_COLUMNS)
    sheet.gap(10)
    sheet.rule(HEIGHT_NOTE, size=7.8, color=GREY, interlineado=1.5)


def _totals(sheet: Sheet, book: Logbook) -> None:
    """How the hours split. **By aircraft and by pilot, and nothing else.**

    They are the two questions a logbook is opened to answer that a table of rows
    does not: how much this unit has flown (which is what maintenance is counted
    against) and how much this person has (which is what currency is counted
    against). Both are one pass over the rows already in memory rather than a
    second query, so the totals cannot disagree with the table above them.
    """
    sheet.new_section("Totales")

    for title, key in (("Por aeronave", "aircraft"), ("Por piloto", "pilot")):
        counted: dict[str, list[int]] = {}
        for flight in book.flights:
            name = (flight.aircraft if key == "aircraft" else flight.pilot) or "Sin anotar"
            entry = counted.setdefault(name, [0, 0])
            entry[0] += 1
            entry[1] += flight.duration_min
        sheet.gap(6)
        # Room for the subtitle AND for a first row under it: without this the
        # «POR PILOTO» of a long aircraft list is left alone at the foot of a
        # page and its table starts on the next one, which reads as an empty
        # heading. Same widow `new_section`'s `reserve` avoids one size up.
        sheet._room_for(46)
        sheet.meta(MARGIN, sheet.y, title.upper(), size=6.6, color=INK)
        sheet.y -= 14
        sheet.table(
            [
                # Ordered by hours and not alphabetically: what is being asked is
                # which unit or which person carries the book, and that reads off
                # the first row instead of off a scan.
                (name, f"{_flights(n)} · {_hours(mins)}")
                for name, (n, mins) in sorted(counted.items(), key=lambda kv: -kv[1][1])
            ]
        )


def _routes(sheet: Sheet, book: Logbook) -> None:
    """The thumbnails, three across, for the flights that HAVE a track.

    A flight typed by hand is not in this section and does not leave an empty
    frame: an empty box on a paper reads as a drawing that failed to print, and
    the cover already counts how many of the book's flights carry a track.
    """
    drawn = [f for f in book.flights if f.track]
    if not drawn:
        return
    sheet.new_section("Recorridos")
    sheet.rule(TRACK_NOTE, size=7.8, color=GREY, interlineado=1.5)
    sheet.gap(12)

    row_height = THUMB_H + THUMB_CAPTION_H + 12
    for start in range(0, len(drawn), THUMBS_PER_ROW):
        # The whole ROW is asked for at once: a frame split across a page break
        # is half a drawing, and its caption would land on the next sheet.
        if sheet.y - row_height < FOOTER_H:
            sheet.page_break()
        bottom = sheet.y - THUMB_H
        for column, flight in enumerate(drawn[start : start + THUMBS_PER_ROW]):
            _thumbnail(sheet, flight, MARGIN + column * (THUMB_W + THUMB_GAP), bottom)
        sheet.y = bottom - THUMB_CAPTION_H - 12


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------


def _one_pass(book: Logbook, total: int) -> tuple[bytes, int]:
    """The whole document once, with `total` printed in every footer.

    Answers the bytes AND the pages it really took, which is what makes the
    second pass possible without `pypdf`: `Sheet` counts its own pages, so
    `sheet.pagina` at the end IS the total. The API's two documents ask a reader
    for the number because they merge annexed originals into the file and the
    writer never sees those pages; this document annexes nothing.
    """
    from reportlab.pdfgen import canvas as rl_canvas

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(A4_WIDTH, A4_HEIGHT))
    period = _period(book)
    c.setTitle(f"{NAME} · {period}")
    c.setAuthor("Aerset")
    # The subject says what it is NOT where a file manager and a mail client
    # read, which is where somebody can take it for something official without
    # having opened it. Same surface #235 fixed for the flight manual.
    c.setSubject(f"{NAME} · {period} · no es un registro oficial")

    sheet = Sheet(
        c,
        brandmark=_joined(book.operator, period) or period,
        stamp=book.generated_at.strftime("%d/%m/%Y %H:%M"),
        total=total,
        document=NAME,
        footnote=FOOTNOTE,
    )
    _cover(sheet, book)
    _the_book(sheet, book)
    _totals(sheet, book)
    _routes(sheet, book)
    c.save()
    return buffer.getvalue(), sheet.pagina


def compose_logbook(book: Logbook) -> bytes:
    """The book as a PDF, with its footers counting right.

    Two passes for the reason `compose_flight_sheet` takes them: the footer of
    page one prints «1/N» and N is not known until the document has been written
    once. It is milliseconds against a composition that walks a studio's whole
    book, and a footer that counts wrong is a footer nobody trusts on page two.

    Three attempts and not a `while`: the page count cannot oscillate here — the
    only thing the total changes is the width of a string in the footer, which no
    other measurement depends on — and a loop with no ceiling in a worker pass is
    a way to hold the only process this product has.
    """
    total = 1
    out = b""
    for _ in range(3):
        out, measured = _one_pass(book, total)
        if measured == total:
            break
        total = measured
    return out
