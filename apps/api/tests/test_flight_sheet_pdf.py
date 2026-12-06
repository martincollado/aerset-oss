# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one-flight sheet, composed. Issue #241, phase 1.

`test_dossier_pdf.py` says what a PDF can be asserted about without opening it,
and everything written there applies here: this file replaces no review by eye.
What it pins is what fails in silence.

The FIRST of those, and the reason this file exists at all, is the one the issue
names: **a sheet with our logo, one flight and an implicit signature is
impersonation by carelessness**. It is the same problem `dossier.py` solved when
it became the «manual de vuelo» — the cover says on its first line which
document this is NOT, so whoever receives it can discard it at a glance. The
sheet inherits that discipline and the assertions below are what keep it from
being quietly dropped by a later layout change.

The rest is the ordinary shape of the trap in this module: a flight typed by
hand carries no track and no maxima, and «no data» has to come out as a visible
gap rather than as a number somebody made up or as a section that disappears.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime

from pypdf import PdfReader

from aerset_api.flight_sheet import (
    NAME,
    NOT_AN_OFFICIAL_RECORD,
    FlightSheet,
    SheetContext,
    SheetEvent,
    SheetPaperLine,
    SheetPapers,
    SheetProfile,
    compose_flight_sheet,
)

FLOWN = date(2026, 9, 15)
GENERATED = datetime(2026, 9, 16, 8, 42)

#: Four vertices out of La Magdalena. Enough to have a shape, few enough to be
#: read in an assertion.
TRACK = (
    (43.46960, -3.76570),
    (43.47010, -3.76480),
    (43.47120, -3.76210),
    (43.47005, -3.76003),
)


def sheet(**kw) -> FlightSheet:
    base = {
        "generated_at": GENERATED,
        "flown_on": FLOWN,
        "duration_min": 27,
    }
    return FlightSheet(**{**base, **kw})


def flat(pdf: bytes) -> str:
    """The whole document as one line of text.

    Extracted page by page and then joined: reportlab writes each line as its own
    text object, so a sentence that wraps arrives with newlines in the middle and
    a naive `in` would miss it.
    """
    reader = PdfReader(io.BytesIO(pdf))
    return re.sub(r"\s+", " ", "".join(page.extract_text() for page in reader.pages))


def test_the_first_thing_the_sheet_says_is_which_document_it_is_NOT() -> None:
    """The trap of #241, and the same one #235 already paid for.

    A PDF that carries the brand, one flight and a date reads as a certificate
    unless it says otherwise, and it has to say so where a person looks first —
    not in the small print of a second page.
    """
    pdf = compose_flight_sheet(sheet())
    front = flat(pdf)
    assert NOT_AN_OFFICIAL_RECORD.split(".")[0] in front, "the line is not on the sheet"
    # And it is ABOVE the flight's own data: whoever is handed this has to be
    # able to discard it before reading a single figure of the operation.
    assert front.index(NOT_AN_OFFICIAL_RECORD.split(".")[0]) < front.index("27 min"), (
        "the disclaimer comes after the flight data"
    )


def test_the_properties_of_the_file_say_it_too() -> None:
    """Where a mail client and a file manager read, which is where somebody can
    take it for something official without having opened it. Same surface #235
    fixed for the flight manual."""
    reader = PdfReader(io.BytesIO(compose_flight_sheet(sheet())))
    assert reader.metadata.title.startswith(NAME)
    assert "no es un registro oficial" in reader.metadata.subject


def test_a_flight_typed_by_hand_composes_and_shows_its_gaps() -> None:
    """No aircraft, no pilot, no track and no times: the ordinary state of a row
    somebody typed in a hurry. It has to produce the sheet, and the missing data
    has to be visible as missing."""
    pdf = compose_flight_sheet(sheet())
    body = flat(pdf)
    assert "2026-09-15" in body
    assert "27 min" in body
    # The empty gap is printed, exactly as `Sheet.table` does in the manual: the
    # row does not disappear, it shows a dash.
    assert "—" in body


def test_a_flight_with_no_file_behind_it_fits_on_ONE_sheet() -> None:
    """The commonest row in the commonest logbook: typed by hand, no track.

    It is called «hoja de vuelo» and for that case it has to be one. The first
    version was two, by a line and a half, and the fix was not a smaller font —
    it was joining the two sections that both said «no consta» about the same
    absent file. A ceiling, so the next thing added to the sheet has to notice
    what it costs instead of quietly spilling onto a second page.
    """
    assert len(PdfReader(io.BytesIO(compose_flight_sheet(sheet()))).pages) == 1


def test_it_prints_what_the_flight_carries_and_nothing_it_does_not() -> None:
    pdf = compose_flight_sheet(
        sheet(
            aircraft="DJI Mini 4 Pro",
            aircraft_serial="SN-0099887766",
            aircraft_registration="ESP.OP.12345678",
            pilot="Lucía Ortega",
            operator="LOWLEVEL STUDIO SL",
            place="La Magdalena",
            activity="Plano de apertura",
            start_time="18:05",
            end_time="18:32",
            max_altitude_m=118,
            max_distance_m=940,
            track_points=1843,
            log_source="Litchi",
            track=TRACK,
        )
    )
    body = flat(pdf)
    for expected in (
        "DJI Mini 4 Pro",
        "SN-0099887766",
        "ESP.OP.12345678",
        "Lucía Ortega",
        "LOWLEVEL STUDIO SL",
        "La Magdalena",
        "Plano de apertura",
        "18:05",
        "18:32",
        "118 m",
        "940 m",
        "1.843",
        # Already translated by `flightlog.SOURCE_NAME` before it gets here: the
        # PDF does not translate enums, same rule the flight manual writes down
        # for the crew's roles.
        "Litchi",
    ):
        assert expected in body, f"«{expected}» is not on the sheet"


def test_the_height_says_what_it_is_measured_from() -> None:
    """`max_altitude_m` is above the TAKE-OFF point, not above sea level. A
    figure that looks like an aeronautical altitude without being one is worse
    than not having it — the screen already says so, and the paper is the copy
    that leaves the building."""
    body = flat(compose_flight_sheet(sheet(max_altitude_m=118, track=TRACK)))
    assert "despegue" in body


def test_with_no_track_it_says_so_instead_of_leaving_a_blank_box() -> None:
    body = flat(compose_flight_sheet(sheet()))
    assert "no trae traza" in body


def test_with_a_track_it_draws_it_and_does_not_claim_it_is_a_position_record() -> None:
    """The line on the page, asserted as a PATH and not as text.

    A drawing extracts as nothing, so the temptation is to check the file got
    bigger — which passes for the wrong reason the day a caption grows. What is
    read here is the page's own content stream: a `moveTo` followed by one
    `lineTo` per remaining vertex is the track, and nothing else on this sheet
    draws one.
    """
    drawn = compose_flight_sheet(sheet(track=TRACK, max_distance_m=940))
    body = flat(drawn)
    assert "RECORRIDO" in body.upper()
    assert "no trae traza" not in body
    # And it says what the line is: the file's own samples, simplified to be
    # drawn, with the box's real span so nobody reads a distance off the paper.
    assert "RECUADRO" in body.upper()
    assert "no es un registro de posición" in body.lower()

    reader = PdfReader(io.BytesIO(drawn))
    stream = b"".join(page.get_contents().get_data() for page in reader.pages).decode("latin-1")
    paths = [line for line in stream.splitlines() if " m " in line and line.endswith(" l")]
    assert paths, "no path was drawn on the page"
    assert paths[0].count(" l") == len(TRACK) - 1, (
        f"the track was drawn with {paths[0].count(' l')} segments for {len(TRACK)} vertices"
    )


def test_no_text_block_inherits_the_tracking_of_the_previous_one() -> None:
    """The sticky `Tc`, which `dossier.py::_draw` documents at length: character
    spacing is PDF text state and survives the `ET`, so one meta label spaced out
    every paragraph after it by 20% with no error at all. Every text object this
    sheet writes must set its own."""
    pdf = compose_flight_sheet(sheet(aircraft="DJI Mini 4 Pro", track=TRACK, notes="Sin novedad"))
    raw = pdf.decode("latin-1", "ignore")
    for block in re.findall(r"BT(.*?)ET", raw, re.S):
        assert re.search(r"[-\d.]+ Tc", block), f"a text object with no Tc of its own: {block[:80]}"


# ---------------------------------------------------------------------------
# The v2 blocks (issue #244, phase 3)
#
# Each of them is OPTIONAL and its absence is what keeps the sheet of #241 the
# one sheet it promises to be — `test_a_flight_with_no_file_behind_it_fits_on_ONE_sheet`
# above is that promise and it is not touched. What is pinned here is the other
# half: when the data IS there, the block says what it knows and admits what it
# does not, and it never turns an absence into a verdict.
# ---------------------------------------------------------------------------

#: A climb, a cruise and a descent, in `(minute, metres above the take-off point)`.
PROFILE = tuple((i / 10, float(min(i, 60 - i) * 4)) for i in range(0, 60))

#: Sentences shaped like the ones `routes/flight_papers.py` composes, with the
#: three states of a paper: valid that day, lapsed before it, and no date on
#: record. The third is the one the wire calls `null` and the sheet must not turn
#: into «caducado».
PAPERS = SheetPapers(
    as_of="Todo lo de abajo se valora a la fecha del vuelo, 2026-09-15, y no a la de hoy.",
    lines=(
        SheetPaperLine(
            label="Piloto",
            text="Documentos que constan a nombre de Lucía Ortega.",
            papers=(
                ("Competencia A2", "consta vigente hasta el 2028-03-01", True),
                ("Seguro de RC", "según lo que consta, caducó el 2026-01-31", False),
                (
                    "Registro de operador",
                    "no consta su fecha de caducidad: no podemos decir qué vigencia tenía ese día",
                    None,
                ),
            ),
        ),
    ),
)


def test_a_flight_with_a_black_box_draws_its_height_profile() -> None:
    """The line on the page, read as a PATH like the track's is.

    A drawing extracts as no text at all, so the temptation is to assert the file
    got bigger — which passes for the wrong reason the day a caption grows. The
    profile is the SECOND path this document can carry, so what is counted is
    that a path with one `lineTo` per remaining sample appears.
    """
    drawn = compose_flight_sheet(sheet(profile=SheetProfile(points=PROFILE)))
    body = flat(drawn)
    assert "PERFIL DE ALTURA" in body.upper()
    # And it says what the height is measured from, which is ADR-026's rule and
    # the reason this figure is not called an altitude.
    assert "punto de despegue" in body

    reader = PdfReader(io.BytesIO(drawn))
    stream = b"".join(page.get_contents().get_data() for page in reader.pages).decode("latin-1")
    paths = [line for line in stream.splitlines() if " m " in line and line.endswith(" l")]
    assert paths, "no path was drawn on the page"
    assert max(p.count(" l") for p in paths) == len(PROFILE) - 1


def test_without_telemetry_there_is_no_profile_and_no_events_section() -> None:
    """The commonest row in the commonest logbook does not grow two empty
    headings: a section that says «no consta» twice is what cost #241's first
    version its second page."""
    body = flat(compose_flight_sheet(sheet(papers=PAPERS)))
    assert "PERFIL DE ALTURA" not in body.upper()
    assert "LÍNEA DE SUCESOS" not in body.upper()


def test_a_record_that_left_no_events_says_so_instead_of_hiding_the_section() -> None:
    """An empty tuple and `None` are different facts: one is «no black box» and
    the other «a black box that logged nothing», and only the second has a
    sentence to say."""
    body = flat(compose_flight_sheet(sheet(events=())))
    assert "LÍNEA DE SUCESOS" in body.upper()
    assert "no dejó sucesos" in body


def test_the_events_table_counts_out_loud_what_does_not_fit() -> None:
    """A table that stops without saying so lies by omission.

    The cap is a field so the overflow can be driven with four events instead of
    twenty-two — the arithmetic behind the real number is at
    `routes/flight_papers.EVENTS_ON_THE_SHEET`.
    """
    events = tuple(
        SheetEvent(t_ms=i * 61000, kind="flight_mode", severity="info", message=f"Modo: M{i}")
        for i in range(6)
    )
    body = flat(compose_flight_sheet(sheet(events=events, events_shown=2)))
    assert "Modo: M0" in body and "Modo: M1" in body
    assert "Modo: M5" not in body
    assert "4 sucesos más" in body
    # The clock is minutes and seconds FROM TAKE-OFF and never a wall clock: the
    # sheet already prints the flight's start time in its own row.
    assert "1:01" in body


def test_a_paper_with_no_date_on_record_is_not_printed_as_expired() -> None:
    """The tri-state, on paper. It is the same sentence the route serves —
    `routes/flight_papers.py` words it and this document prints it — so a
    rewording of one is a rewording of both, which is why there is only one."""
    body = flat(compose_flight_sheet(sheet(papers=PAPERS)))
    assert "PAPELES QUE CONSTABAN ESE DÍA" in body.upper()
    assert "no consta su fecha de caducidad" in body
    assert "consta vigente hasta el 2028-03-01" in body
    assert "caducó el 2026-01-31" in body
    # And the block says what none of it certifies.
    assert "Nadie lo ha verificado" in body


def test_a_context_nobody_computed_is_SAID_and_not_left_out() -> None:
    """An absent section reads as «this flight had no context»; what is true is
    «nobody has computed it yet». The sheet has to come out either way — the row
    is written by another module, on its own schedule."""
    body = flat(compose_flight_sheet(sheet(papers=PAPERS)))
    assert "CONTEXTO DEL VUELO" in body.upper()
    assert "no está calculado" in body


def test_the_context_prints_the_sentences_it_is_handed_and_writes_none() -> None:
    """The division of labour: what a zone or a NOTAM MEANS is said by whoever
    queried it, with its source and its date. This document lays them out."""
    context = SheetContext(
        lines=(
            ("Zona ENAIRE", "Según la consulta del 2026-09-15, el recorrido atravesaba ES-CTR."),
        ),
        computed_at="09/09/2026 08:12",
    )
    body = flat(compose_flight_sheet(sheet(papers=PAPERS, context=context)))
    assert "Según la consulta del 2026-09-15" in body
    assert "CALCULADO EL 09/09/2026 08:12" in body.upper()
    assert "no está calculado" not in body


def test_nothing_the_new_blocks_print_falls_outside_the_PDF_FONTS() -> None:
    """The «DESPEGUE ?» of #241, one wave later and on four new blocks.

    The base fonts write WinAnsi, and what falls outside comes out as a question
    mark **with no error anywhere**: the measurement is right and the paper says
    something else. Every one of these blocks prints text that arrives from
    outside this module — a DJI message, a document's title, another module's
    sentence — so the reduction has to be exercised on all four.
    """
    events = (
        SheetEvent(
            t_ms=1000,
            kind="app_warn",
            severity="serious",
            message="Aviso: «batería» al 20 % — señal débil, ángulo del gimbal 45°",
        ),
    )
    context = SheetContext(
        lines=(("Espacio protegido", "LIC «Dunas de Liencres» · gestor: Cantabria"),)
    )
    body = flat(
        compose_flight_sheet(
            sheet(
                profile=SheetProfile(points=PROFILE),
                events=events,
                papers=PAPERS,
                context=context,
                notes="Sin novedad.",
            )
        )
    )
    assert "?" not in body, "something was reduced to a question mark by the WinAnsi fallback"
    for expected in ("batería", "señal débil", "gimbal 45°", "«Dunas de Liencres»", "Lucía"):
        assert expected in body, f"«{expected}» did not survive the reduction"


def test_no_text_block_of_the_v2_sheet_inherits_the_tracking_either() -> None:
    """The sticky `Tc` again, over the four blocks phase 3 added. The invariant is
    the module's and not the block's, so it is re-driven rather than assumed."""
    pdf = compose_flight_sheet(
        sheet(
            profile=SheetProfile(points=PROFILE),
            events=(SheetEvent(t_ms=0, kind="rth", severity="warning", message="Vuelta a casa"),),
            papers=PAPERS,
            context=SheetContext(lines=(("Zona", "Nada consta."),)),
        )
    )
    raw = pdf.decode("latin-1", "ignore")
    for block in re.findall(r"BT(.*?)ET", raw, re.S):
        assert re.search(r"[-\d.]+ Tc", block), f"a text object with no Tc of its own: {block[:80]}"
