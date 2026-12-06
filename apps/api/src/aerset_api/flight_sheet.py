# SPDX-License-Identifier: AGPL-3.0-or-later
"""The HOJA DE VUELO: one sheet with a single flight, as it was flown.

Issue #241, phase 1. It is what gets shown when somebody asks about a concrete
operation — a client, an insurer, a workshop — and until now the only thing this
product could hand over for one flight was a row on a screen.

## The line the sheet CANNOT stop saying

**This is the trap of the issue, and it is the same one `dossier.py` already
paid for.** A PDF carrying our brand, one flight, a date and a pilot's name reads
as a certificate unless it says otherwise: the reader assumes somebody verified
it, because that is what a document that looks like this normally means. Nobody
verified anything. What is printed is what the operator typed into their own
logbook plus what a file they uploaded measured, and neither of those two things
is a record kept under anybody's oversight.

So the sheet opens the way the flight manual opens: with `NOT_AN_OFFICIAL_RECORD`,
above the first figure of the operation, saying which document this is NOT before
saying anything else. `test_flight_sheet_pdf.py` pins the sentence AND its
position, because a later layout change that pushed it below the data would undo
the whole of it without breaking anything visible.

The second half of that discipline is what is NOT here: **no signature, no seal,
no stamp, no reference number**. The issue rules it out in as many words and the
reason is the same sentence — a signature is what would turn this into the
official document the first paragraph says it is not.

## What it reuses, and the one thing it had to open

Everything visual comes from `dossier.py`: `Sheet` with its letterhead, its
footer, its page break, its tables, its notices and —above all— its `_draw`,
which is the only place in this codebase that writes text into a PDF and the
reason the sticky `Tc` bug cannot come back. Colour comes from
`aerset_domain.brand`, so it is the `global.css` tokens and not a hexadecimal
copied by hand.

The one thing that had to change over there is that `Sheet` used to hardcode the
flight manual's NAME and its footnote, which talks about annexed originals this
document does not have. Both are constructor arguments now, defaulted to what
they were, so every manual comes out byte-identical.

## The track

It is drawn from `Flight.track_polyline`, decoded with
`aerset_domain.geotrack.decode_polyline`. **Nothing is recomputed**: the
polyline was simplified and encoded once, when the CSV was read, and the CSV
itself is stored nowhere (migration 0062) — so the encoded string is not a cache
of the geometry, it is the geometry.

The projection is equirectangular with the longitude scaled by `cos(lat)`, which
at the size of a flight —hundreds of metres, kilometres at most— is exact to
well under the width of the line that draws it. The box keeps the real aspect
ratio, so a there-and-back leg does not come out looking like a survey grid, and
the caption prints the box's real span in metres: a drawing with no scale invites
being read as a distance.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from datetime import date, datetime

from aerset_api.dossier import (
    A4_HEIGHT,
    A4_WIDTH,
    GREY,
    INK,
    MARGIN,
    MONO,
    MONO_BOLD,
    PANEL,
    RULE,
    TEXT,
    USABLE_WIDTH,
    Sheet,
)
from aerset_domain.geotrack import haversine_m
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import sheet_sentence

#: What this document is called in front of a person, in ONE single place. The
#: header, the footer, the PDF title and the downloaded file's name all derive
#: from it — four literals with the same name part company the day one changes.
NAME = "Hoja de vuelo"

#: THE LINE THAT MAKES THE DOCUMENT HABITABLE (issue #241).
#:
#: Written in the same voice as `dossier.NOT_THE_OPERATIONS_MANUAL`: it says
#: what this is NOT and what it is, apologises for nothing and promises nothing.
#: It names no article of any regulation, deliberately — the product ADVISES and
#: never rules, and the whole point of this sentence is to stop a reader
#: attributing authority to the paper, not to claim some of its own.
NOT_AN_OFFICIAL_RECORD = (
    "Este documento no es un registro oficial ni un certificado de vuelo. Es un extracto de UN "
    "vuelo tal y como lo anotó en Aerset quien lo voló, con lo que midió el fichero de registro "
    "si lo hubo. Nadie lo ha verificado, no lleva firma y no acredita que el vuelo ocurriera así."
)

#: The footer's footnote. `dossier.DOSSIER_FOOTNOTE` talks about annexed
#: originals; this document annexes nothing, so it says its own thing.
FOOTNOTE = "Extracto del libro de vuelo del propio operador. Aerset no verifica su contenido."

#: Width of the frame the track is drawn inside, in points — narrower than the
#: text column on purpose, so a drawing does not read as wide as a paragraph.
#: The HEIGHT is not fixed: `_project` gives the frame the flight's own
#: proportions, because a square around a track four times wider than it is tall
#: is mostly empty paper.
TRACK_BOX = 300.0


@dataclass
class FlightSheet:
    """Everything the sheet prints, already resolved from the database.

    Almost all of it is optional, and that is the same decision `dossier.Context`
    wrote down: a flight with gaps is still a flight, and refusing to print one
    because nobody typed the pilot's name would be exactly the document nobody
    uses.
    """

    generated_at: datetime
    flown_on: date
    #: Airborne minutes. Not optional: the column has a `0` default in the
    #: database, so there is always a number, and printing a gap where the schema
    #: guarantees a value would be inventing one in the other direction.
    duration_min: int
    #: `HH:MM`, already formatted. The route decides how to render a `time`; the
    #: composition does not do arithmetic on the clock.
    start_time: str | None = None
    end_time: str | None = None
    aircraft: str | None = None
    aircraft_serial: str | None = None
    aircraft_registration: str | None = None
    #: The pilot as the row names them. It is free text in `flights`, not a crew
    #: ficha: a flight is signed by whoever typed it, and that is what is printed.
    pilot: str | None = None
    #: WHOSE logbook this is: the account holder's legal name.
    operator: str | None = None
    place: str | None = None
    activity: str | None = None
    notes: str | None = None
    #: The shoot this flight belongs to, when it belongs to one. Most do not:
    #: test flights and practice are real flights (see `routes/logbook.py`).
    project: str | None = None
    shoot_date: date | None = None
    #: What the imported file measured. `None` across the block means the row was
    #: typed, which is a normal state and not a half-finished import.
    max_altitude_m: int | None = None
    max_distance_m: int | None = None
    track_points: int | None = None
    #: «Litchi» / «Airdata», already translated by `flightlog.SOURCE_NAME`.
    log_source: str | None = None
    log_filename: str | None = None
    #: The route, already decoded to `(lat, lon)`. Empty when there is none.
    track: tuple[tuple[float, float], ...] = field(default=())

    # --- What phase 3 of #244 added. Every one of them optional, and `None`
    # --- means «this block is not on this sheet» rather than «it is empty»: the
    # --- sheet of a hand-typed flight is still ONE sheet, which
    # --- `test_flight_sheet_pdf.py` pins, and it gets there by having nothing to
    # --- print rather than by printing four «no consta».
    #: The height against time, out of the record's telemetry. `None` for every
    #: flight that has no black box, which is most of them.
    profile: SheetProfile | None = None
    #: The events of the record. `None` = no black box; an EMPTY tuple = there is
    #: one and it left no events, which is a different fact and gets its own
    #: sentence.
    events: tuple[SheetEvent, ...] | None = None
    #: How many of them fit before the sheet says how many are left. It is a
    #: field and not a constant read from the route so that a test can drive the
    #: overflow without composing a flight with twenty-two events.
    events_shown: int = 21
    #: What was on record the day of the flight. Its presence is also what marks
    #: this as a v2 sheet — see `_the_context`.
    papers: SheetPapers | None = None
    #: The airspace context, computed elsewhere. `None` prints «no calculado».
    context: SheetContext | None = None


def _thousands(n: int) -> str:
    """`1843` → `1.843`.

    The thousands dot, by hand and in Spanish in every language, exactly as
    `studio/vuelos/index.astro` does and for the reason written there:
    `packages/numbers` does not group thousands at all, so reaching for it would
    change the number this product has always printed. A PDF has no `Intl`
    either, and one grouping rule written twice is better than a figure that
    changes shape between the screen and the paper.
    """
    return f"{n:,}".replace(",", ".")


def _metres(m: int | None) -> str | None:
    return None if m is None else f"{_thousands(m)} m"


def _airborne(minutes: int) -> str:
    """`27` → `27 min`; `94` → `1 h 34 min`.

    Under the hour it stays in minutes: a flight is measured in minutes by
    whoever flies it, and «0 h 27 min» reads like a form rather than a logbook.
    """
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _schedule(data: FlightSheet) -> str | None:
    if data.start_time and data.end_time:
        return f"{data.start_time} a {data.end_time}"
    return data.start_time or data.end_time


def _shoot(data: FlightSheet) -> str | None:
    if data.project is None and data.shoot_date is None:
        return None
    parts = [
        p for p in (data.project, data.shoot_date.isoformat() if data.shoot_date else None) if p
    ]
    return " · ".join(parts)


def _origin(data: FlightSheet) -> str:
    """Where the row came from, said out loud.

    «Tecleado a mano» is not a defect and it is not hidden: it is the honest
    provenance of most rows in most logbooks, and the sheet that hides it is the
    one that lets a reader assume a file backs every figure on it. Same rule as
    the aircraft's `specs_source` on the flight manual.
    """
    if data.log_source is None:
        return "Anotado a mano"
    if data.log_filename:
        return f"Importado de {data.log_source} · {data.log_filename}"
    return f"Importado de {data.log_source}"


def _header(sheet: Sheet, data: FlightSheet) -> None:
    """Brand, what the document is, which flight — and then the line.

    The disclaimer goes HERE, above the first figure, and not at the foot of the
    sheet. `test_flight_sheet_pdf.py` asserts the ORDER and not only the
    presence: a sentence a reader reaches after the data has already done its
    work is a sentence that was not said.
    """
    c = sheet.c

    sheet.meta(MARGIN, sheet.y - 15, "Aerset", size=15, color=INK, font=MONO_BOLD)
    sheet.meta(A4_WIDTH - MARGIN, sheet.y - 13, NAME.upper(), size=7.0, color=GREY, derecha=True)
    sheet.y -= 26
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(1.2)
    c.line(MARGIN, sheet.y, A4_WIDTH - MARGIN, sheet.y)
    sheet.y -= 8

    sheet.meta(MARGIN, sheet.y, "// VUELO", size=7.0, color=GREY)
    sheet.y -= 18
    sheet.display(data.flown_on.isoformat(), 24)
    sheet.gap(6)
    subtitle = " · ".join(p for p in (data.aircraft, data.place, data.pilot) if p)
    if subtitle:
        sheet.rule(subtitle, size=11.5, color=GREY)
    sheet.gap(12)

    # The line. On a grey panel so it is not read as one more paragraph, and
    # without the red bar of `notice`: this is not a warning about the flight,
    # it is what the paper in the reader's hand is.
    height = sheet._height_of(NOT_AN_OFFICIAL_RECORD, TEXT, 7.8, USABLE_WIDTH - 24) + 26
    sheet._room_for(height)
    c.setFillColorRGB(*PANEL)
    c.rect(MARGIN, sheet.y - height, USABLE_WIDTH, height, stroke=0, fill=1)
    sheet.y -= 14
    sheet.meta(MARGIN + 12, sheet.y, "QUÉ DOCUMENTO ES ESTE, Y CUÁL NO", size=6.6, color=INK)
    sheet.y -= 12
    sheet.rule(NOT_AN_OFFICIAL_RECORD, size=7.8, color=INK, indent=12, interlineado=1.5)
    sheet.gap(8)


def _the_flight(sheet: Sheet, data: FlightSheet) -> None:
    sheet.new_section("El vuelo")
    sheet.table(
        [
            ("Fecha", data.flown_on.isoformat()),
            ("Horario", _schedule(data)),
            ("Tiempo de vuelo", _airborne(data.duration_min)),
            ("Lugar", data.place),
            ("Actividad", data.activity),
            ("Rodaje", _shoot(data)),
        ]
    )
    sheet.gap(8)

    sheet.new_section("Aeronave y piloto")
    sheet.table(
        [
            ("Aeronave", data.aircraft),
            ("Nº de serie", data.aircraft_serial),
            ("Nº de registro", data.aircraft_registration),
            ("Piloto", data.pilot),
            ("Operador", data.operator),
        ],
        # Serial numbers and registrations get transcribed off this paper, and in
        # monospace a zero is not confused with an O. Same reason as the manual.
        mono=True,
    )


def _what_the_log_brought(sheet: Sheet, data: FlightSheet) -> None:
    """The maxima, the provenance and the drawing, in ONE section.

    They were two —«lo que midió el registro» and «recorrido»— and joining them
    is not tidying up: the four figures and the line on the page come out of the
    SAME file, and a hand-typed flight has neither. Split in two, a sheet with
    nothing imported opened two headings to say «no consta» twice and spilled a
    one-flight document onto a second page. Each `new_section` costs 54 points
    before its first row, which is most of what a sheet like that has to spend.
    """
    # The whole box plus its two captions, so the heading is never left alone at
    # the foot of a page with the drawing on the next one. It is the widow
    # `new_section` documents, at the size a drawing needs — and it is only
    # demanded when there IS a drawing.
    sheet.new_section("Lo que trajo el registro", reserve=TRACK_BOX + 160 if data.track else 76.0)
    sheet.table(
        [
            ("Altura máxima", _metres(data.max_altitude_m)),
            ("Distancia máxima", _metres(data.max_distance_m)),
            ("Muestras del fichero", _thousands(data.track_points) if data.track_points else None),
            ("Procedencia", _origin(data)),
        ]
    )
    # The height is above the TAKE-OFF point, not above sea level. The screen
    # already says it (`studio/vuelos/index.astro`) and the paper is the copy
    # that leaves the building: a figure that looks like an aeronautical
    # altitude without being one is worse than not having it.
    #
    # **Only when there IS a figure to qualify.** A note explaining a height
    # under a row that says «—» explains nothing and costs a hand-typed flight
    # the bottom of its page.
    if data.max_altitude_m is not None or data.max_distance_m is not None:
        sheet.gap(8)
        sheet.rule(
            "La altura es sobre el punto de despegue, no sobre el nivel del mar. La distancia se "
            "mide desde el primer enganche de GPS.",
            size=7.8,
            color=GREY,
            interlineado=1.5,
        )
    _the_track(sheet, data)


@dataclass(frozen=True)
class _Drawing:
    """A track already turned into points on the page, with its own box."""

    points: list[tuple[float, float]]
    #: The frame the points live in. The width is always `TRACK_BOX` so the
    #: drawing is framed the same on every sheet; the height follows the flight's
    #: real proportions, because a square frame around a track that is four times
    #: wider than it is tall is mostly empty paper.
    box_h: float
    #: The frame's real span on the ground. A drawing with no scale invites being
    #: read as a distance.
    width_m: float
    height_m: float


#: Air between the track and its frame, in points.
TRACK_PAD = 16.0
#: Shortest frame drawn. Below this a there-and-back leg gets a box so flat that
#: the line and the two markers overlap.
TRACK_MIN_H = 90.0


def _project(track: tuple[tuple[float, float], ...]) -> _Drawing:
    """Coordinates → points on the page, keeping the flight's real proportions.

    Equirectangular with the longitude scaled by `cos(lat)`. At the size of a
    flight the error against a proper projection is far below the width of the
    line that draws it, and anything heavier would mean a dependency for a
    drawing.
    """
    lats = [p[0] for p in track]
    lons = [p[1] for p in track]
    mid_lat = (min(lats) + max(lats)) / 2
    scale_lon = math.cos(math.radians(mid_lat))

    xs = [lon * scale_lon for lon in lons]
    ys = list(lats)
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    inner = TRACK_BOX - 2 * TRACK_PAD
    # A there-and-back has zero span on one axis; without the floor this divides
    # by zero instead of drawing a straight line.
    scale = inner / max(span_x, span_y, 1e-9)
    # And it never blows a hundred-metre hop up to fill the frame: past a point
    # the drawing stops being the shape of a flight and becomes noise magnified.
    scale = min(scale, inner / 1e-4)

    drawn_w = span_x * scale
    drawn_h = span_y * scale
    box_h = max(drawn_h + 2 * TRACK_PAD, TRACK_MIN_H)
    left_pad = (TRACK_BOX - drawn_w) / 2
    bottom_pad = (box_h - drawn_h) / 2

    return _Drawing(
        points=[
            ((x - min(xs)) * scale + left_pad, (y - min(ys)) * scale + bottom_pad)
            for x, y in zip(xs, ys, strict=True)
        ],
        box_h=box_h,
        width_m=haversine_m(mid_lat, min(lons), mid_lat, max(lons)),
        height_m=haversine_m(min(lats), lons[0], max(lats), lons[0]),
    )


def _the_track(sheet: Sheet, data: FlightSheet) -> None:
    """The drawing, inside the section `_what_the_log_brought` opened."""
    # Air above the label, and it is not the same air in the two cases: a
    # drawing needs to be told apart from the table above it, one sentence does
    # not — and those ten points are what keep a hand-typed flight on one sheet.
    sheet.gap(14 if data.track else 4)
    sheet.meta(MARGIN, sheet.y, "RECORRIDO", size=6.6, color=INK)
    sheet.y -= 14

    if not data.track:
        sheet.rule(
            "Este vuelo no trae traza: se anotó a mano, sin fichero de registro detrás.",
            size=9.4,
            color=GREY,
            interlineado=1.5,
        )
        return

    drawing = _project(data.track)
    placed = drawing.points
    sheet._room_for(drawing.box_h + 34)
    left = MARGIN + (USABLE_WIDTH - TRACK_BOX) / 2
    bottom = sheet.y - drawing.box_h

    c = sheet.c
    c.setStrokeColorRGB(*RULE)
    c.setLineWidth(0.5)
    c.rect(left, bottom, TRACK_BOX, drawing.box_h, stroke=1, fill=0)

    path = c.beginPath()
    path.moveTo(left + placed[0][0], bottom + placed[0][1])
    for x, y in placed[1:]:
        path.lineTo(left + x, bottom + y)
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(1.1)
    c.drawPath(path, stroke=1, fill=0)

    # Where it started and where it ended. Filled for the take-off, hollow for
    # the landing: told apart photocopied in black and white, which is how half
    # of these papers end up.
    #
    # **Labelled with WORDS on the drawing and not with a legend of symbols.**
    # A legend saying «despegue ●» goes through `_winansi`, and ● is not in
    # cp1252 — it came out as «DESPEGUE ?» in the first version, with no error
    # anywhere. It is the same failure the module header of `dossier.py` records
    # for the em dash: the measurement is right and the paper says something else.
    c.setFillColorRGB(*INK)
    c.circle(left + placed[0][0], bottom + placed[0][1], 3.0, stroke=0, fill=1)
    c.circle(left + placed[-1][0], bottom + placed[-1][1], 3.0, stroke=1, fill=0)
    for label, (x, y) in (("DESPEGUE", placed[0]), ("ATERRIZAJE", placed[-1])):
        # To the right of the marker, and to its LEFT when that would run out of
        # frame. Clamping it instead —which is what the first version did— slides
        # the word back on top of its own marker, so the label ends up over the
        # circle it is supposed to name.
        width = sheet._width_of(label, MONO, 6.0, 0.6)
        fits_right = x + 6 + width <= TRACK_BOX - 2
        sheet.meta(
            left + (x + 6 if fits_right else x - 6 - width),
            bottom + y - 2,
            label,
            size=6.0,
            color=GREY,
            tracking=0.6,
        )

    sheet.y = bottom - 14
    sheet.meta(
        MARGIN,
        sheet.y,
        f"RECUADRO DE {_thousands(round(drawing.width_m))} M POR "
        f"{_thousands(round(drawing.height_m))} M",
        size=6.4,
        color=GREY,
    )
    sheet.y -= 14
    sheet.rule(
        "La traza es la que traía el fichero, simplificada para poder dibujarla. No es un registro "
        "de posición: no dice a qué hora se estuvo en cada punto y no se ha contrastado con nada.",
        size=7.8,
        color=GREY,
        interlineado=1.5,
    )


# ---------------------------------------------------------------------------
# The v2 blocks (issue #244, phase 3): the profile, the events, the papers and
# the context
# ---------------------------------------------------------------------------

#: The language this DOCUMENT is written in, in one place.
#:
#: It is not the reader's locale and that is a decision about the document rather
#: than about the reader: the sheet's name, its disclaimer, its section labels and
#: its footnotes are Spanish, so wording the four new blocks in English for an
#: English account would produce half a document in each language — which
#: `messages/__init__.py` says out loud is the one failure a fallback cannot
#: repair. The sentences of those blocks live in the catalogue all the same
#: (`FlightPapersMessages`), shared with `GET /v1/flights/{id}/papers`, which DOES
#: answer in the reader's language: one wording, two readers, and no paraphrase to
#: drift. The day #226 reaches the PDFs, this constant becomes a parameter and
#: every sentence on the sheet follows at once.
SHEET_LOCALE: Locale = DEFAULT_LOCALE

#: Height of the frame the height profile is drawn inside, in points. Wider than
#: the track's box and much flatter, because it is a graph and not a map: the
#: horizontal axis is time and the vertical one is metres, so keeping a real
#: aspect ratio —which is what `_project` does for the track— would be meaningless
#: here and would waste half a page.
PROFILE_H = 104.0


@dataclass(frozen=True)
class SheetProfile:
    """The height profile, already decimated by whoever read the blob.

    `points` are `(minute, metres)` pairs, height ABOVE THE TAKE-OFF POINT
    (ADR-026, and the same label the maxima carry two sections above). The sheet
    neither decimates nor converts: what arrives is what is drawn, exactly as the
    track arrives already simplified.
    """

    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class SheetEvent:
    """One row of `flight_events`, as the record left it.

    `message` is the row's OWN sentence and is printed verbatim: it was written
    when the record was read and it already carries the DJI code inside it («Modo
    de vuelo: GPSAtti»). `kind` travels for the ordering and the future, and the
    sheet prints `severity` through the catalogue because three words is a
    vocabulary and eighty-three codes are a table — the measurement is at
    `routes/flight_papers.EVENTS_ON_THE_SHEET`.
    """

    t_ms: int
    kind: str
    severity: str
    message: str


@dataclass(frozen=True)
class SheetPaperLine:
    """One block of the papers, already worded, with its own papers under it."""

    label: str
    text: str
    #: `(title, note, valid_on_flight_date)`. The third is `True` / `False` /
    #: `None`, and `None` is «no consta la fecha» — never «no valía».
    papers: tuple[tuple[str, str, bool | None], ...]


@dataclass(frozen=True)
class SheetPapers:
    """What `GET /v1/flights/{id}/papers` answers, flattened for the page."""

    as_of: str
    lines: tuple[SheetPaperLine, ...]


@dataclass(frozen=True)
class SheetContext:
    """The airspace context of the flight, as the row that holds it left it.

    **This sheet does not compute it and does not interpret it.** What arrives is
    a list of `(label, sentence, severity)` composed by the module that owns the
    zones, the NOTAM, the protected areas, the height limit, the weather and the
    Kp — because that module is the only one that may say what any of them means,
    in the adviser's voice (#223). The sheet lays them out.

    An empty list is a legitimate state and prints «contexto no calculado»: the
    row is written by another process, so a sheet asked for two seconds after the
    flight was imported has nothing to print and must still come out.
    """

    lines: tuple[tuple[str, str], ...] = ()
    #: When that context was computed, `dd/mm/aaaa HH:MM` and already formatted.
    #: It is printed because a context is a snapshot of somebody else's data: a
    #: zone read yesterday and a zone read today are two different readings, and a
    #: reading with no date invites being taken for the flight's own.
    computed_at: str | None = None


def _severity_word(severity: str) -> str:
    """«warning» → «Aviso». An unknown level prints as it came.

    It falls back to the raw value rather than to «Dato», and that is the same
    call `dji.ts::label` makes for a mode nobody transcribed: a severity this
    catalogue has never heard of is still what the record said, and quietly
    printing the mildest of the three would be inventing a judgement about
    somebody's flight.
    """
    key = f"flight_sheet.severity.{severity}"
    said = sheet_sentence(key, SHEET_LOCALE)
    return severity if said == key else said


def _clock(t_ms: int) -> str:
    """`92400` → `1:32`. Minutes and seconds from take-off, never a wall clock.

    The record counts from its own first sample, and the sheet has already printed
    the flight's start time in its own row: pretending these were clock times
    would put a second, differently-anchored time on the same piece of paper.
    """
    total = max(0, t_ms) // 1000
    return f"{total // 60}:{total % 60:02d}"


def _the_profile(sheet: Sheet, data: FlightSheet) -> None:
    """The height against time, drawn from the record's own samples.

    Only when there IS telemetry. A hand-typed flight and a CSV import have none
    — the normal state of most of this table — and an axis with nothing on it is
    worse than a section that is not there: it reads as a flight that never left
    the ground.
    """
    profile = data.profile
    if profile is None or len(profile.points) < 2:
        return

    sheet.new_section("Perfil de altura", reserve=PROFILE_H + 96)
    minutes = [p[0] for p in profile.points]
    heights = [p[1] for p in profile.points]
    top = max(heights)
    floor = min(0.0, min(heights))
    span_x = max(minutes) - min(minutes)
    # A hover in one place has no span on the time axis either; same floor as the
    # track's, and for the same reason — without it this divides by zero.
    scale_x = (USABLE_WIDTH - 2 * TRACK_PAD) / max(span_x, 1e-9)
    scale_y = (PROFILE_H - 2 * TRACK_PAD) / max(top - floor, 1e-9)

    c = sheet.c
    sheet._room_for(PROFILE_H + 40)
    bottom = sheet.y - PROFILE_H
    c.setStrokeColorRGB(*RULE)
    c.setLineWidth(0.5)
    c.rect(MARGIN, bottom, USABLE_WIDTH, PROFILE_H, stroke=1, fill=0)
    # The take-off line: zero metres, which is what every figure on this page is
    # measured from. Drawn as a hairline inside the frame rather than as the
    # frame's own base, because a flight that dips below its take-off point —
    # off a bridge, down a cliff — really does go under it.
    zero = bottom + TRACK_PAD + (0.0 - floor) * scale_y
    c.line(MARGIN, zero, A4_WIDTH - MARGIN, zero)

    path = c.beginPath()
    first = True
    for minute, height in profile.points:
        x = MARGIN + TRACK_PAD + (minute - min(minutes)) * scale_x
        y = bottom + TRACK_PAD + (height - floor) * scale_y
        if first:
            path.moveTo(x, y)
            first = False
        else:
            path.lineTo(x, y)
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(1.1)
    c.drawPath(path, stroke=1, fill=0)

    sheet.y = bottom - 14
    sheet.meta(
        MARGIN,
        sheet.y,
        sheet_sentence(
            "flight_sheet.profile.caption",
            SHEET_LOCALE,
            top=_thousands(round(top)),
            minutes=round(max(minutes)) or 1,
        ).upper(),
        size=6.4,
        color=GREY,
    )
    sheet.y -= 14
    sheet.rule(
        sheet_sentence("flight_sheet.profile.footnote", SHEET_LOCALE),
        size=7.8,
        color=GREY,
        interlineado=1.5,
    )


def _the_events(sheet: Sheet, data: FlightSheet) -> None:
    """The line of what happened, in a compact table.

    The cap is `EVENTS_ON_THE_SHEET` and what is over it is COUNTED out loud
    rather than dropped: «y 34 sucesos más» is information, and a table that stops
    without saying so is a table that lies by omission. Whoever needs all of them
    has the replay, which is where four thousand samples belong.
    """
    if data.events is None:
        return
    sheet.new_section("Línea de sucesos", reserve=92.0)
    if not data.events:
        sheet.rule(
            sheet_sentence("flight_sheet.events.none", SHEET_LOCALE),
            size=9.4,
            color=GREY,
            interlineado=1.5,
        )
        return

    shown = data.events[: data.events_shown]
    sheet.columns_table(
        ("T+", "Gravedad", "Qué pasó"),
        (52.0, 66.0, USABLE_WIDTH - 118.0),
        [
            [
                (_clock(event.t_ms), True),
                (_severity_word(event.severity), False),
                (event.message, False),
            ]
            for event in shown
        ],
    )
    left = len(data.events) - len(shown)
    if left > 0:
        sheet.gap(8)
        sheet.rule(
            sheet_sentence("flight_sheet.events.more", SHEET_LOCALE, count=_thousands(left)),
            size=7.8,
            color=GREY,
            interlineado=1.5,
        )


def _the_papers(sheet: Sheet, data: FlightSheet) -> None:
    """What was on record THE DAY OF THE FLIGHT, block by block.

    The sentences come already worded from `routes/flight_papers.py` and this
    function does not compose one: a second wording of «no consta documento a
    nombre de X» on paper would be the copy nobody reviews. What is decided here
    is only the ORDER — the summary first, then paper by paper, then the footnote
    that says what none of it certifies.
    """
    papers = data.papers
    if papers is None:
        return
    sheet.new_section("Papeles que constaban ese día", reserve=140.0)
    sheet.rule(papers.as_of, size=8.4, color=GREY, interlineado=1.5)
    sheet.gap(10)
    sheet.table([(line.label, line.text) for line in papers.lines])

    detail = [(line.label, title, note) for line in papers.lines for title, note, _ in line.papers]
    if detail:
        sheet.gap(12)
        sheet.meta(MARGIN, sheet.y, "PAPEL A PAPEL", size=6.6, color=INK)
        sheet.y -= 14
        for label, title, note in detail:
            # The title is optional: a paper has one, and a MISSING requirement
            # does not — its sentence already names the proof it is about, and a
            # title in front of it printed the same words twice.
            said = f"{label} · {title} — {note}" if title else f"{label} · {note}"
            sheet.rule(said, size=8.4, color=INK, interlineado=1.45)
    sheet.gap(8)
    sheet.rule(
        sheet_sentence("flight_sheet.papers.footnote", SHEET_LOCALE),
        size=7.8,
        color=GREY,
        interlineado=1.5,
    )


def _the_context(sheet: Sheet, data: FlightSheet) -> None:
    """Zone, NOTAM, protected areas, limits and weather — as another module left them.

    **The section exists whenever the sheet was composed with papers**, which is
    what tells a v2 sheet from the one-flight extract of #241, and it says
    «contexto no calculado» when there is nothing in the row. That is deliberate:
    an absent section reads as «this flight had no context», and what is true is
    «nobody has computed it yet».
    """
    if data.papers is None:
        return
    sheet.new_section("Contexto del vuelo", reserve=96.0)
    context = data.context
    if context is None or not context.lines:
        sheet.rule(
            sheet_sentence("flight_sheet.context.missing", SHEET_LOCALE),
            size=9.4,
            color=GREY,
            interlineado=1.5,
        )
        return
    if context.computed_at:
        sheet.meta(MARGIN, sheet.y, f"CALCULADO EL {context.computed_at}", size=6.4, color=GREY)
        sheet.y -= 16
    sheet.table(list(context.lines))


def _notes(sheet: Sheet, data: FlightSheet) -> None:
    if not data.notes:
        return
    sheet.new_section("Observaciones")
    sheet.rule(data.notes, size=9.4, color=INK)


def _one_pass(data: FlightSheet, total: int) -> bytes:
    from reportlab.pdfgen import canvas as rl_canvas

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(A4_WIDTH, A4_HEIGHT))
    title = f"{NAME} {data.flown_on.isoformat()}"
    c.setTitle(title)
    c.setAuthor("Aerset")
    # The subject says what it is NOT where a file manager and a mail client
    # read, which is where somebody can take it for something official without
    # having opened it. Same surface #235 fixed for the flight manual.
    c.setSubject(f"{NAME} · {data.flown_on.isoformat()} · no es un registro oficial de vuelo")

    sheet = Sheet(
        c,
        # What identifies a loose sheet on a table: the date, and whatever else
        # this flight has to be told apart by. With neither aircraft nor place it
        # is the date alone — a trailing «· vuelo» would be a word pretending to
        # be a datum.
        brandmark=" · ".join(
            p for p in (data.flown_on.isoformat(), data.aircraft or data.place) if p
        ),
        stamp=data.generated_at.strftime("%d/%m/%Y %H:%M"),
        total=total,
        document=NAME,
        footnote=FOOTNOTE,
    )
    _header(sheet, data)
    _the_flight(sheet, data)
    _what_the_log_brought(sheet, data)
    # The v2 blocks, in the order somebody reads them: what the aircraft did
    # (profile, events), then what was on record about the operation (papers),
    # then where it was (context). The observations stay LAST, because they are
    # the operator's own words and a document does not end on a machine's data.
    _the_profile(sheet, data)
    _the_events(sheet, data)
    _the_papers(sheet, data)
    _the_context(sheet, data)
    _notes(sheet, data)
    c.save()
    return buffer.getvalue()


def compose_flight_sheet(data: FlightSheet) -> bytes:
    """The sheet, with its footer's page count right.

    Two passes for the same reason `dossier.compose` takes them: the footer of
    page one prints «1/N» and N is not known until the document has been written
    once. It is milliseconds, and a footer that counts wrong is a footer nobody
    trusts on the second sheet.
    """
    from pypdf import PdfReader

    total = 1
    out = b""
    for _ in range(3):
        out = _one_pass(data, total)
        measured = len(PdfReader(io.BytesIO(out)).pages)
        if measured == total:
            break
        total = measured
    return out
