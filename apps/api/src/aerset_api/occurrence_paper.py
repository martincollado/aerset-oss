# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE OCCURRENCE REPORT ON PAPER, and the two sentences it may never say.

Issue **#239**, phase F3. `routes/occurrences.py` reads the row and projects it;
this composes the sheet. The writer — the letterhead, the footer, the page break,
the tables, the citation block — is `aerset_domain.paper.Sheet`, the same one
the flight manual, the dossier and the logbook use.

## THE PAPER IS THE PROJECTION, AND IT IS NOT A COPY OF THE ROW

`OccurrencePaper` is built from an `OccurrenceOut` and never from a database row,
which is the whole design: `_project` is the only exit of `occurrences`, so a
document composed from its output cannot print a column that `_project` withheld.
The private half is optional here for exactly one reason — a colleague may ask
for this PDF of a report that is not theirs, and what they get is the sheet
without those fields and WITH the line saying so. A document that silently
dropped them would look like a report nobody finished writing.

`identified` is therefore printed, in words, on the cover. A de-identified paper
that does not say it is de-identified is the one way this document could mislead
somebody, and it is the same reason `AnnexOut` carries its provenance.

## WHAT THIS SHEET DOES NOT SAY

1. **It is not a notification to any authority**, and it does not become one by
   being printed. Notifying is the operator's own errand (#157: nothing is
   announced that cannot be delivered), and this product has no integration with
   AESA's system and is not getting one in this phase. `NOT_A_NOTIFICATION` is
   above the first datum, not in the small print: a reader who has already read a
   table of facts has decided what the document is before reaching a footnote.
2. **It does not rule on whether the occurrence was reportable.** The duty is
   switched on by the RESULT — article 3(2) of Regulation (EU) 376/2014, and the
   dossier's §1.2 — so a verdict of ours would be a reading of somebody else's
   facts. `injuries_*` and `other_aircraft_involved` are PRINTED and nothing is
   concluded from them, which is `test_no_promises.py`'s subject.

There is no signature, no seal and no reference number, for the reason the
logbook's header gives: those three are what turn a paper into a certificate, and
nobody certified anything here.

## The Annex VI heading travels WITH ITS PROVENANCE

`Sheet.citation` prints the official sentence between guillemets with the act it
comes from, its OJ reference and the day somebody read it. Printing the sentence
without them would be this product publishing a normative text as its own —
the rule migration 0064 and `volmet.py` already carry, applied to the one
document that leaves the building.

## The map is DRAWN and no tile is fetched

`history_pdf.py`'s decision, and it is a licence one rather than an aesthetic
one: the tiles the screens paint with are licensed for a screen, and baking a
third party's raster into a document a studio hands to a lawyer is
redistribution. The polyline is drawn on a neutral ground and the document costs
no request to anybody.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from datetime import datetime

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
    Sheet,
)

#: What the document is CALLED, in its footer and in its PDF metadata. Spanish in
#: every language, like the logbook's: this is a paper an operator files, and the
#: name it is filed under does not change with the reader's interface language.
NAME = "Parte de suceso"

#: The sentence above the first datum. It says the two things the document is not
#: — a notification, and a ruling — and it is deliberately not softened: «puede
#: servirte para» would be this product promising a use it cannot deliver.
NOT_A_NOTIFICATION = (
    "Este documento es el parte que ha escrito el estudio. No es una notificación a "
    "ninguna autoridad y no dice si el suceso tenía que notificarse: eso depende de lo "
    "que ocurrió y lo decide el operador. Aerset no envía nada a AESA ni a la CIAIAC."
)

#: The footer's hairline sentence. Same shape the logbook's carries and the same
#: job: a sheet that gets separated from the rest still says what it is.
FOOTNOTE = "Documento generado por Aerset a partir de lo que escribió el estudio."

#: What is printed where a value is missing. The row does NOT disappear — a gap
#: is information on this document, and hiding it would make the paper prettier
#: and less useful.
GAP = "—"

#: The sentence under the de-identified sheet's cover.
DE_IDENTIFIED = (
    "Esta copia va sin identificar: quien la ha pedido no es ni quien escribió el parte "
    "ni quien gestiona los partes del estudio, así que el relato reservado, el nombre de "
    "quien lo escribió y el piloto del vuelo no salen aquí."
)

#: The line under the linked flight, printed on every copy. It says what the rest
#: of the studio sees of a flight (decision 2 of #239, option (ii)), so a reader
#: holding a sheet with no pilot on it knows why.
FLIGHT_NOTE = (
    "Del vuelo vinculado se imprimen la fecha y el lugar. El piloto y la aeronave se "
    "quedan con quien escribió el parte y con quien gestiona los partes."
)

#: The line under the drawing. Heights and distances are what the record measured
#: above the take-off point, which is the only thing a barometric log knows.
TRACK_NOTE = (
    "El recorrido está dibujado a partir de la traza del vuelo. No lleva mapa: las "
    "teselas que pintan las pantallas están licenciadas para pantalla."
)

#: The drawing's box, in points. One flight on one sheet, so it is bigger than
#: the logbook's grid of three across — there is nothing to line it up with.
TRACK_W = 240.0
TRACK_H = 150.0
TRACK_PAD = 8.0


@dataclass(frozen=True)
class PaperAttachment:
    """One file listed on the sheet. **The name and the size, never the bytes.**

    A photograph is not embedded and that is measured rather than lazy: the file
    lives in the bucket behind the session, and a PDF that carried it would be a
    copy of a protected image travelling as an e-mail attachment. The sheet says
    what exists and where it is; the reader opens it behind the session that
    identifies them.
    """

    filename: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class OccurrencePaper:
    """The whole document, already resolved and already worded.

    Every field is a string the route composed, and that is the same discipline
    `history_pdf.BookFlight` follows: **the paper does no arithmetic and no
    lookups**. A composition that formatted a date would be a second answer to
    how this product writes a date, and the first one is on the screen.
    """

    generated_at: datetime
    #: Whether the sheet carries the identifying half. It is PRINTED — see the
    #: module header.
    identified: bool
    occurred_at: str
    place: str
    section: str
    status: str
    occurrence_class: str
    #: The Annex VI heading and its official sentence, when the report names one.
    occurrence_code: str | None = None
    occurrence_code_text: str | None = None
    #: The provenance of that sentence, which travels with it or not at all.
    annex_source: str | None = None
    annex_url: str | None = None
    annex_reviewed_at: str | None = None
    flight_phase: str | None = None
    flight_area: str | None = None
    probable_cause: str | None = None
    aircraft_damage: str | None = None
    vlos: str | None = None
    operation_category: str | None = None
    weather: str | None = None
    narrative_public: str | None = None
    #: WHOSE report this is: the account holder's legal name, or `None`. The gap
    #: stays visible — inventing a name on a paper shown to a third party is the
    #: worst thing this document could do.
    operator: str | None = None
    #: The linked flight, as this copy may show it.
    flight_date: str | None = None
    flight_place: str | None = None
    track: tuple[tuple[float, float], ...] = field(default=())
    attachments: tuple[PaperAttachment, ...] = field(default=())

    # --- the identifying half: all `None` on a de-identified copy -------------
    title: str | None = None
    narrative_private: str | None = None
    follow_up: str | None = None
    pilot_name: str | None = None
    position: str | None = None
    injuries: str | None = None
    other_aircraft: str | None = None
    reported_to_authority: str | None = None
    reported_at: str | None = None
    airspace: str | None = None


# ---------------------------------------------------------------------------
# The drawing
# ---------------------------------------------------------------------------


def _placed(
    track: tuple[tuple[float, float], ...], width: float, height: float
) -> tuple[list[tuple[float, float]], float, float]:
    """Coordinates → points inside the box, keeping the real proportions.

    `history_pdf._project`'s projection and its argument: equirectangular with the
    longitude scaled by `cos(lat)`, because at the size of one flight the error
    against a proper projection is far below the width of the line that draws it.
    """
    lats = [p[0] for p in track]
    lons = [p[1] for p in track]
    mid_lat = (min(lats) + max(lats)) / 2
    scale_lon = math.cos(math.radians(mid_lat))
    xs = [lon * scale_lon for lon in lons]
    ys = list(lats)
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    inner_w = width - 2 * TRACK_PAD
    inner_h = height - 2 * TRACK_PAD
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
    points = [
        ((x - min(xs)) * scale + left_pad, (y - min(ys)) * scale + bottom_pad)
        for x, y in zip(xs, ys, strict=True)
    ]
    return (
        points,
        haversine_m(mid_lat, min(lons), mid_lat, max(lons)),
        haversine_m(min(lats), lons[0], max(lats), lons[0]),
    )


def _draw_track(sheet: Sheet, report: OccurrencePaper) -> None:
    """The flight's route in its frame, with the box's real span underneath."""
    if len(report.track) < 2:
        return
    if sheet.y - TRACK_H - 30 < FOOTER_H:
        sheet.page_break()
    bottom = sheet.y - TRACK_H
    c = sheet.c
    c.setStrokeColorRGB(*RULE)
    c.setLineWidth(0.5)
    c.rect(MARGIN, bottom, TRACK_W, TRACK_H, stroke=1, fill=0)

    points, width_m, height_m = _placed(report.track, TRACK_W, TRACK_H)
    path = c.beginPath()
    path.moveTo(MARGIN + points[0][0], bottom + points[0][1])
    for x, y in points[1:]:
        path.lineTo(MARGIN + x, bottom + y)
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(0.9)
    c.drawPath(path, stroke=1, fill=0)

    # Filled for the take-off, hollow for the landing, so the two are told apart
    # photocopied in black and white. **No legend of symbols**: `●` is not in
    # cp1252 and the WinAnsi fold would print «DESPEGUE ?» with no error
    # anywhere — the failure `flight_sheet.py` records having shipped once.
    c.setFillColorRGB(*INK)
    c.circle(MARGIN + points[0][0], bottom + points[0][1], 2.4, stroke=0, fill=1)
    c.circle(MARGIN + points[-1][0], bottom + points[-1][1], 2.4, stroke=1, fill=0)

    sheet.meta(
        MARGIN,
        bottom - 12,
        f"RECUADRO DE {round(width_m):,} M POR {round(height_m):,} M".replace(",", "."),
        size=6.0,
        color=GREY,
        font=MONO,
        tracking=0.6,
    )
    sheet.y = bottom - 24


# ---------------------------------------------------------------------------
# The sections
# ---------------------------------------------------------------------------


def _cover(sheet: Sheet, report: OccurrencePaper) -> None:
    """What the document is, whose it is, and what it is NOT. **In that order.**"""
    sheet.meta(MARGIN, sheet.y - 8, "Aerset", size=7.4, color=INK)
    sheet.y -= 26
    sheet.display(NAME)
    sheet.gap(6)
    sheet.rule(NOT_A_NOTIFICATION, size=9.0, color=GREY, interlineado=1.5)
    sheet.gap(14)
    if not report.identified:
        sheet.notice(critical=False, title="Copia sin identificar", text=DE_IDENTIFIED)
    sheet.table(
        [
            ("Operador", report.operator),
            # The title is the author's own words about their report and it is in
            # `PRIVATE_COLUMNS`, so a de-identified copy prints the gap. It is a
            # row and not a heading for that reason: a heading that vanished
            # would leave a document that looks like it lost its first line.
            ("Asunto", report.title),
            ("Cuándo", report.occurred_at),
            ("Dónde", report.place),
            ("Estado", report.status),
            ("Generado el", report.generated_at.strftime("%d/%m/%Y %H:%M")),
        ]
    )


def _the_occurrence(sheet: Sheet, report: OccurrencePaper) -> None:
    sheet.new_section("El suceso")
    sheet.table(
        [
            ("Sección", report.section),
            ("Clase", report.occurrence_class),
            ("Fase del vuelo", report.flight_phase),
            ("Tipo de área", report.flight_area),
            ("Causa probable", report.probable_cause),
            ("Daños en la aeronave", report.aircraft_damage),
            ("Alcance visual", report.vlos),
            ("Categoría de la operación", report.operation_category),
            ("Meteorología", report.weather),
        ]
    )
    if report.identified:
        sheet.gap(10)
        sheet.table(
            [
                ("Posición", report.position),
                ("Espacio aéreo", report.airspace),
                ("Heridos", report.injuries),
                ("Otras aeronaves implicadas", report.other_aircraft),
                ("Notificado", report.reported_to_authority),
                ("Fecha de notificación", report.reported_at),
            ],
            mono=False,
        )


def _the_heading(sheet: Sheet, report: OccurrencePaper) -> None:
    """The Annex VI entry, quoted, with where it came from and when it was read.

    Nothing is printed at all when the report names no heading, and that is the
    honest shape: the section is what the form demands and the exact heading is
    optional, so a report without one is complete and an empty citation block
    would read as a sentence that failed to print.
    """
    if not (report.occurrence_code and report.occurrence_code_text):
        return
    sheet.new_section("El epígrafe de la lista oficial")
    sheet.citation(
        reference=f"Anexo VI · {report.occurrence_code}",
        text=report.occurrence_code_text,
        provenance=" · ".join(
            part for part in (report.annex_source, f"leído el {report.annex_reviewed_at}") if part
        ),
        url=report.annex_url,
    )


def _the_account(sheet: Sheet, report: OccurrencePaper) -> None:
    sheet.new_section("El relato")
    sheet.meta(MARGIN, sheet.y, "LO QUE VE EL EQUIPO", size=6.6, color=INK)
    sheet.y -= 14
    sheet.rule(report.narrative_public or GAP, interlineado=1.5)
    if not report.identified:
        return
    sheet.gap(12)
    sheet.meta(MARGIN, sheet.y, "RESERVADO", size=6.6, color=INK)
    sheet.y -= 14
    sheet.rule(report.narrative_private or GAP, interlineado=1.5)
    if report.follow_up:
        sheet.gap(12)
        sheet.meta(MARGIN, sheet.y, "SEGUIMIENTO Y CONCLUSIÓN", size=6.6, color=INK)
        sheet.y -= 14
        sheet.rule(report.follow_up, interlineado=1.5)


def _the_flight(sheet: Sheet, report: OccurrencePaper) -> None:
    """The linked flight. Nothing at all when the report hangs off none.

    A report with no flight is an ordinary report — decision (ii) of #239 — so an
    empty section would be a heading over a dash on a document that has no room
    for decoration.
    """
    if not (report.flight_date or report.flight_place or report.track):
        return
    sheet.new_section("El vuelo vinculado")
    sheet.table(
        [
            ("Fecha", report.flight_date),
            ("Lugar", report.flight_place),
            # Printed only on the identified copy, and the row is absent rather
            # than empty on the other one: a «PILOTO —» line invites the reader to
            # conclude nobody typed a pilot, which is a different fact.
            *([("Piloto", report.pilot_name)] if report.identified else []),
        ]
    )
    sheet.gap(8)
    sheet.rule(FLIGHT_NOTE, size=7.8, color=GREY, interlineado=1.5)
    if len(report.track) >= 2:
        sheet.gap(10)
        _draw_track(sheet, report)
        sheet.rule(TRACK_NOTE, size=7.8, color=GREY, interlineado=1.5)


def _the_attachments(sheet: Sheet, report: OccurrencePaper) -> None:
    """What is kept with the report, by name. **The files are not embedded.**

    See `PaperAttachment`: a photograph of somebody's bad day copied into a
    document that gets mailed is the one thing this sheet must not become.
    """
    if not report.attachments:
        return
    sheet.new_section("Adjuntos")
    for item in report.attachments:
        sheet.entry(item.filename, f"{max(1, round(item.size_bytes / 1024))} KB")


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------


def _one_pass(report: OccurrencePaper, total: int) -> tuple[bytes, int]:
    """The whole document once, with `total` printed in every footer."""
    from reportlab.pdfgen import canvas as rl_canvas

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(A4_WIDTH, A4_HEIGHT))
    c.setTitle(f"{NAME} · {report.occurred_at}")
    c.setAuthor("Aerset")
    # The subject says what it is NOT where a file manager and a mail client
    # read — which is where somebody can take a document for something official
    # without having opened it. The surface #235 fixed for the flight manual.
    c.setSubject(f"{NAME} · {report.occurred_at} · no es una notificación a ninguna autoridad")

    sheet = Sheet(
        c,
        brandmark=" · ".join(p for p in (report.operator, report.occurred_at) if p)
        or report.occurred_at,
        stamp=report.generated_at.strftime("%d/%m/%Y %H:%M"),
        total=total,
        document=NAME,
        footnote=FOOTNOTE,
    )
    _cover(sheet, report)
    _the_occurrence(sheet, report)
    _the_heading(sheet, report)
    _the_account(sheet, report)
    _the_flight(sheet, report)
    _the_attachments(sheet, report)
    c.save()
    return buffer.getvalue(), sheet.pagina


def compose_report(report: OccurrencePaper) -> bytes:
    """The report as a PDF, with its footers counting right.

    Two passes for the reason `compose_logbook` takes them: the footer of page one
    prints «1/N» and N is not known until the document has been written once.
    Three attempts and not a `while`, because the count cannot oscillate — the
    only thing the total changes is the width of a string in the footer — and a
    loop with no ceiling inside a request is a way to hold a worker.
    """
    total = 1
    out = b""
    for _ in range(3):
        out, measured = _one_pass(report, total)
        if measured == total:
            break
        total = measured
    return out


__all__ = ["NAME", "OccurrencePaper", "PaperAttachment", "compose_report"]
