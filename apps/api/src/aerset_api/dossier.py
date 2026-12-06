# SPDX-License-Identifier: AGPL-3.0-or-later
"""The FLIGHT MANUAL: a PDF with what has to be shown if the authority turns up.

This is the composition and the I/O. WHAT goes in is decided by
`aerset_domain.dossier` from the requirements the permit engine computes for
that flight; this module does not weigh in on that again.

## The name, and the line the cover CANNOT stop saying

Until issue #235 this was called «dossier de campo». It is called **manual de
vuelo** because that is what it is: the briefing a pilot takes along before
taking off. The name coexists with an OFFICIAL operator document, the **Manual
de Operaciones**, which AESA requires and which this is not — so the cover says
so in as many words (`NOT_THE_OPERATIONS_MANUAL`). An agent who asks for «the
operations manual» and receives this PDF has to be able to discard it on the
first line; without that sentence, the new name would be an impersonation by
carelessness.

The IDENTIFIERS have not moved: this module is still called `dossier.py`, the
route is still `/v1/shoots/{id}/dossier` and the domain still has
`DOCUMENTS_BY_RULE`. They are internal, renaming them is another phase of #222,
and a URL somebody has saved does not break over a change of label.

## Two classes of content, and they do not mix

1. **What we generate ourselves**: the cover and the body — operator, aircraft
   with their serial numbers, date and schedule, location with its zone verdict,
   the regime the rules give this aircraft CITED article by article, what is on
   record as filed, the index of what comes behind and, the important part, what
   is MISSING and what is EXPIRED.
2. **The originals as they are, annexed behind.** An agent wants to see the real
   certificate, not our transcription of it. The pages of a PDF are copied
   untouched: no stamps, no numbering on top, no re-rendering. An original with
   a mark of ours on it is no longer the original. Hence the letterhead and the
   pagination go **only on our sheets**, even though the number they print
   counts the whole document: the index says «pág. 7» and the footer says
   «pág. 3/12» of the same document, and the paper being shown stays intact.

## Why these two libraries

The container is `python:3.15-slim` and installs not one system library. That
rules out the «obvious» option from the start: WeasyPrint drags in Cairo, Pango
and GObject, which are ~120 MB of image and a source of failures that does not
reproduce on a laptop. PyMuPDF, which is already in the worker, does not serve
here either: it is AGPL and its use is deliberately confined to that process
(see `apps/worker/pyproject.toml`).

The two chosen are `py3-none-any` wheels — pure Python, zero compilation, zero
`.so` — and BSD:

- **pypdf** to MERGE. It copies the original's pages without reinterpreting
  them, which is exactly the requirement. No dependencies.
- **reportlab** to COMPOSE and to wrap an image in a page. Since 5.0 the C
  accelerators are an optional extra, so the default wheel is pure Python; its
  only new dependency is `charset-normalizer`, because `pillow` was already in
  the API.

## The brand, and which part of it fits inside a PDF

**The colour does, and it is not written by hand.** It comes from
`aerset_domain.brand`, which computes the sRGB from the oklch tokens of
`apps/web/src/styles/global.css` and has a test comparing them against the real
CSS. The opposite route — copying the hexadecimal — already left the mail
dressed in the dead identity for months while its header swore it came from
`global.css`.

**The brand typography does NOT, and it is worth knowing why before «fixing
it».** Space Grotesk, DM Sans and JetBrains Mono are not in the repository as a
file: Astro's Font API downloads them at build time and leaves them in
`apps/web/.astro/`, which is in `.gitignore`, and on top of that in **woff2**,
which reportlab cannot read without `fontTools` + `brotli`. Embedding them would
cost putting binaries in the repository, touching the `Dockerfile` and adding a
few hundred KB **to every dossier** — in a document that is mailed from the
field, on field coverage. With the PDF base fonts the typography weighs ZERO
bytes.

So the brand here is carried by the composition and the register, which is what
`DESIGN.md` describes as the system's most recognisable habit: meta labels in
monospaced caps with wide tracking and their numeral (`// 01 · Sección`),
hairlines instead of grids, plenty of air, grey as the workhorse and red as the
only warm colour. The monospace also has a field reason it does not have on
screen: a serial number or a set of coordinates get transcribed, and in
monospace a zero is not confused with an O.

## It does not look like an official document, and that is on purpose

No crests, no seals, no security frames. The cover and the footer of ALL our
pages say the same thing: it is a compilation of the documents the operator
supplied themselves and Aerset certifies none of them. The date and time of
generation go in the footer of every sheet because paper ages on its own — the
zone, a NOTAM or an expiry may have changed since it was printed, and a sheet
left on a table has to say when it is from.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

import structlog

from aerset_domain.dossier import (
    AssessedDocument,
    DocumentState,
    DossierPlan,
)
from aerset_domain.messages import preflight_video_messages
from aerset_domain.mobile_coverage import MINISTRY_MAP, ConnectivityNeed, map_links
from aerset_domain.on_record import CAVEAT, RecordedFact

# The geometry, the ink and the writer. They were WRITTEN here and they moved to
# `shared-domain` in issue #241 phase 3, because the logbook's PDF is composed in
# the worker and the worker does not install this package. They are re-exported
# rather than re-imported by every caller so that `aerset_api.dossier` keeps
# being the address `flight_sheet.py` and `test_dossier_pdf.py` already know —
# and so a reader of this file still finds `Sheet` where the header says it is.
from aerset_domain.paper import (  # noqa: F401  (re-exported on purpose)
    A4_HEIGHT,
    A4_WIDTH,
    DISPLAY,
    FOOTER_H,
    GREEN,
    GREY,
    HEADER_H,
    INK,
    INK_INVERSE,
    MARGIN,
    MONO,
    MONO_BOLD,
    PANEL,
    RADIUS,
    RED,
    RULE,
    TEXT,
    TEXT_BOLD,
    TRACKING_META,
    USABLE_WIDTH,
    Sheet,
    _plural,
    _winansi,
)
from aerset_domain.regime import CitedRegime

log = structlog.get_logger()


#: What this document is called in front of a person, in ONE single place.
#: The cover, the footer, the PDF title and the file name derive from it; four
#: literals with the same name part company the day somebody changes one.
NAME = "Manual de vuelo"

#: THE LINE THAT MAKES THE NAME HABITABLE (issue #235).
#:
#: «Manual de vuelo» coexists with the **Manual de Operaciones**, which is an
#: official operator document and which AESA requires. An agent who asks for
#: that one and receives this PDF has to be able to discard it before turning
#: the page, so the distinction goes on the cover and not in the small print at
#: the end.
#:
#: It is written in the house voice: it says what it is NOT and what it is,
#: without apologising and without promising anything. And it does not replace
#: the #223 disclaimer — which follows right below — because they answer two
#: different questions: that one says we certify nothing, this one says which
#: document this is not.
NOT_THE_OPERATIONS_MANUAL = (
    "Este documento no es el Manual de Operaciones del operador. Aquel lo redacta y lo firma el "
    "operador, es parte de su expediente ante AESA y se le exige aparte. Este es el manual de "
    "vuelo de ESTE rodaje: lo que dice la norma sobre esta aeronave, lo que consta presentado y "
    "los documentos que lo respaldan, reunidos para llevarlos al campo."
)

#: The footnote every one of OUR sheets carries, under the hairline of the
#: footer. It says the same thing the cover says at length: this is a
#: compilation of what the operator supplied and we certify none of it.
#:
#: It is a constant since issue #241, and the reason is that `Sheet` stopped
#: being the flight manual's alone: the one-flight sheet composes with the same
#: class and must NOT inherit this sentence, which talks about annexed
#: documents it does not have. A default argument keeps every manual byte-identical
#: and makes the other document say its own thing instead of borrowing this one.
DOSSIER_FOOTNOTE = (
    "Recopilación de documentos aportados por el propio operador. Aerset no certifica, "
    "valida ni emite ninguno de ellos."
)

#: Image formats we know how to turn into a page. An iPhone HEIC is NOT here:
#: Pillow does not open it without `pillow-heif`, and promising it and failing in
#: the field is worse than saying here that that file has to be viewed apart.
IMAGE_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp", "image/tiff")


@dataclass
class Annex:
    """A document already resolved to PDF pages, or the reason it could not be."""

    assessed: AssessedDocument
    pdf: bytes | None
    pages: int
    problem: str | None = None


@dataclass(frozen=True)
class CrewOnShoot:
    """A person on the shoot, already worded for printing (issue #114).

    The dossier said «el piloto» in the singular because the product only knew
    about one. With three people the sheet has to say **who does what**: an agent
    asking about the observer of an EVLOS is not satisfied with a head count.
    """

    #: «Piloto» / «Observador», already translated. The PDF does not translate enums.
    role_label: str
    name: str
    #: The role as DATA, for counting. Counting by reading the translated label is
    #: how a count breaks the day a word of the copy is changed.
    is_pilot: bool
    document: str | None = None
    #: Whoever signs the filing. Only a pilot can be it.
    signs: bool = False
    #: Certificate of competence, which is what the procedure asks for per pilot
    #: and what somebody is going to transcribe from this sheet.
    competence: str | None = None


@dataclass(frozen=True)
class ZoneOnPaper:
    """One published zone the shoot's AREAS cross, as the sheet prints it.

    Wave 65c: the shoot inherits the areas of its location, so what used to be
    three yes/no boxes about a POINT can now name what is actually crossed and
    how much of the operating area each one covers.

    `coverage` is 0…1 **of the area's surface and never of the zone's** — the
    same number `LocationAssessmentOut` publishes, taken from there rather than
    recomputed, because two crossings of the same polygons are two answers.
    `band` is its word (`edge` · `partial` · `whole`): a zone touched at the edge
    and one that swallows the area are different operations, and a rounded 0 %
    reads as «nothing».
    """

    name: str
    coverage: float
    band: str
    #: The floor and ceiling as the source publishes them, already joined. `None`
    #: when it publishes neither — which is a fact about the source.
    limits: str | None = None


@dataclass(frozen=True)
class PreflightOnPaper:
    """One pre-flight video of the shoot as the manual prints it (#370).

    Already WORDED by the caller (`routes/preflight_video.py::preflight_on_paper`)
    from the reading the worker wrote: the model's sentences — withheld where they
    stated a verdict — beside our labels. The manual adds the disclaimer and lays
    it out; it decides nothing about the place.
    """

    #: «Grabado a las 10:42 · 28 s».
    recorded: str
    #: (category label, what is seen, where or None, «segundo 7» or None).
    observations: tuple[tuple[str, str, str | None, str | None], ...] = ()
    #: The withheld/nothing-flagged/failure sentence, when there is one.
    note: str | None = None
    #: Keyframes: (JPEG/WebP bytes, caption).
    frames: tuple[tuple[bytes, str], ...] = ()


@dataclass
class Context:
    """The header data the cover prints. All optional: a dossier with gaps is
    still useful, and refusing to generate it because the operator's telephone is
    missing would be exactly the product nobody uses in the field."""

    generated_at: datetime
    shoot_date: date
    project: str
    location: str
    environment: str
    lat: float | None = None
    lon: float | None = None
    start_time: str | None = None
    end_time: str | None = None
    max_height_m: int | None = None
    is_night: bool = False
    in_ctr: bool = False
    near_aerodrome: bool = False
    in_protected_area: bool = False
    ctr_floor_m: int | None = None
    aerodrome_floor_m: int | None = None
    #: WHO the flight is under. Normally the account holder; since issue #114,
    #: sometimes another operator.
    operator: str | None = None
    operator_document: str | None = None
    operator_registration: str | None = None
    #: `True` when the operator above is NOT this account's holder. It is not a
    #: presentation detail: it changes who answers to the authority, and it
    #: changes whose papers back the registration.
    foreign_operator: bool = False
    #: The account holder, so both things can be said on the same sheet when the
    #: operator is somebody else.
    account_holder: str | None = None
    #: The pilot who signs the filing, or the tenant's default pilot when there
    #: is no crew assigned. It is what goes on the cover.
    pilot: str | None = None
    #: Who does what. Empty = no assignment and the default pilot stands, which
    #: is the solo operator and is still almost everybody.
    crew: tuple[CrewOnShoot, ...] = ()
    # (model, serial no., registration, weight, EASA class, provenance of those
    # last two). The provenance goes on the paper because the paper is what gets
    # shown and there is nobody to ask there: a weight checked against the
    # manufacturer's sheet and one its owner typed do not hold up the same.
    aircraft: tuple[
        tuple[str, str | None, str | None, int | None, str | None, str | None], ...
    ] = ()
    #: The zones the shoot's AREAS cross, with their coverage (wave 65c). Empty
    #: means one of two things and the sheet says which: the location has no
    #: areas drawn —the ordinary state of every location older than #260, which
    #: goes on being assessed by its point— or the crossing could not be made.
    #: Neither is «nothing is published over this place», and the sheet must
    #: never print that.
    crossed_zones: tuple[ZoneOnPaper, ...] = ()
    #: `False` when the crossing could not be performed at all. It travels apart
    #: from an empty tuple because «we could not ask» and «there is nothing to
    #: show» are different sentences on paper.
    zones_available: bool = True
    #: The unverified data holding up this flight's verdict, already worded
    #: (`permits.engine.describe_facts`). Empty is the normal case.
    unverified_specs: str | None = None
    #: The open-category regime of the heaviest aircraft on the shoot, with its
    #: articles (issue #235). `None` = no weight recorded, and then the manual
    #: prints the gap instead of naming an invented subcategory.
    regime: CitedRegime | None = None
    #: What is on record as filed, already decided by `aerset_domain.on_record`.
    #: Empty only in the previews that do not exercise it.
    on_record: tuple[RecordedFact, ...] = ()
    #: What the crew said it needs a mobile network for (issue #305). Empty — the
    #: ordinary state — prints nothing: the manual only reminds what was asked.
    connectivity_needs: tuple[ConnectivityNeed, ...] = ()
    #: The pre-flight videos recorded in this shoot's sessions (#370), worded.
    #: Empty — the ordinary state — prints nothing.
    preflight_videos: tuple[PreflightOnPaper, ...] = ()


def _schedule(ctx: Context) -> str | None:
    if ctx.start_time and ctx.end_time:
        return f"{ctx.start_time} a {ctx.end_time}"
    return ctx.start_time or ctx.end_time


def _crew_summary(ctx: Context) -> str | None:
    """The cover's «Tripulación» row.

    With an assignment, whoever SIGNS is named and the rest are counted: the
    cover answers in two seconds, and the detail of who does what is in its own
    section. With no assignment the default pilot is returned as-is, which is
    what this row said before issue #114.
    """
    if not ctx.crew:
        return ctx.pilot
    pilot_count = sum(1 for t in ctx.crew if t.is_pilot)
    n_obs = len(ctx.crew) - pilot_count
    parts = [_plural(pilot_count, "piloto", "pilotos")]
    if n_obs:
        parts.append(_plural(n_obs, "observador", "observadores"))
    signs = next((t.name for t in ctx.crew if t.signs), None)
    count = " · ".join(parts)
    return f"{signs} (firma) · {count}" if signs else count


def _zone_rows(ctx: Context) -> list[tuple[str, str | None]]:
    """The zone verdict in rows, including the floor of each volume.

    An aeronautical zone is a VOLUME, not a blob: the engine already resolves
    whether the flight enters it at the planned height. Saying the floor and the
    maximum height here is what lets whoever reads it check the reasoning instead
    of believing it.

    «No consta» and not «no», on purpose: what we know is that it is not on
    record, which is not the same as knowing there is none.
    """
    ctr = f"SÍ — suelo {ctx.ctr_floor_m} m AGL" if ctx.ctr_floor_m is not None else "SÍ"
    aero = (
        f"SÍ — suelo {ctx.aerodrome_floor_m} m AGL" if ctx.aerodrome_floor_m is not None else "SÍ"
    )
    return [
        ("Entorno declarado", ctx.environment),
        ("Espacio aéreo controlado (CTR)", ctr if ctx.in_ctr else "No consta"),
        ("Proximidad de aeródromo", aero if ctx.near_aerodrome else "No consta"),
        ("Espacio natural protegido", "SÍ" if ctx.in_protected_area else "No consta"),
        (
            "Altura máxima prevista",
            f"{ctx.max_height_m} m AGL" if ctx.max_height_m is not None else None,
        ),
    ]


#: How much of the OPERATING AREA each band means, in words. The number is
#: printed beside it, so this is not a substitute for it: it is what stops a
#: zone the area only grazes from reading the same as one that swallows it.
_BAND_ON_PAPER = {
    "edge": "toca el borde",
    "partial": "cubre parte",
    "whole": "cubre el área",
}


def _crossed_zones_block(sheet: Sheet, ctx: Context) -> None:
    """The zones the shoot's areas cross, under the location block (wave 65c).

    Three states and three sentences, because a blank means different things:
    the crossing could not be made, there is nothing to cross with (no areas
    drawn — the ordinary state of a location older than #260), or these are the
    zones. **None of the three says «se puede volar» and none says «no hay
    zonas»**: the third prints what is published and whose it is, and the first
    two say what could not be answered — the rule of #223, and the same reason
    `_zone_rows` writes «No consta» and not «No».
    """
    if not ctx.zones_available:
        sheet.gap(6)
        sheet.rule(
            "No se pudo cruzar el área de operación con lo publicado. "
            "Lo de arriba es lo registrado en la localización; consulta el mapa de ENAIRE.",
            size=7.8,
            color=GREY,
        )
        return
    if not ctx.crossed_zones:
        sheet.gap(6)
        sheet.rule(
            "Esta localización no tiene áreas dibujadas, así que se valora por su punto. "
            "Dibujarlas es lo que permite decir qué se atraviesa y cuánto.",
            size=7.8,
            color=GREY,
        )
        return

    sheet.gap(14)
    # Room for the label AND for the first row under it. Without this the heading
    # is left alone at the foot of a page and the zones start on the next one —
    # the same widow `new_section(reserve=…)` exists for, at another size, and it
    # was caught the way this file's traps always are: by opening the PDF.
    sheet._room_for(48)
    sheet.meta(MARGIN, sheet.y, "// ZONAS QUE ATRAVIESA EL ÁREA", size=7.0, color=GREY)
    sheet.y -= 16
    sheet.table(
        [
            (
                zone.name,
                " · ".join(
                    part
                    for part in (
                        f"{round(zone.coverage * 100)} % del área",
                        _BAND_ON_PAPER.get(zone.band, zone.band),
                        zone.limits,
                    )
                    if part
                ),
            )
            for zone in ctx.crossed_zones
        ],
        mono=True,
    )
    sheet.gap(9)
    sheet.rule(
        "El porcentaje es del ÁREA de operación y nunca de la zona. "
        "Sale de lo que publica cada fuente el día de generar este manual.",
        size=7.8,
        color=GREY,
    )


#: The needs as the paper names them. The manual is a Spanish document shown to
#: a Spanish authority, like every other label in this file.
_NEEDS_ON_PAPER = {
    ConnectivityNeed.NETWORK_RTK: "RTK en red",
    ConnectivityNeed.LIVE_STREAM: "directo o streaming",
    ConnectivityNeed.TELEMETRY: "telemetría",
    ConnectivityNeed.FIELD_DOWNLOADS: "descargas en campo",
}


def _connectivity_block(sheet: Sheet, ctx: Context) -> None:
    """The reminder to check the mobile network ON SITE (issue #305).

    Only when the crew said it needs one: a manual that printed it on every
    shoot would be wallpaper. It is a REMINDER and never a verdict — the map it
    names is the operators' declared coverage at ground level, and a lack of
    signal decides nothing about the flight (dossier #291, §7.4). The ink bar
    of `notice(critical=False)`, never the red one: nothing here stops anybody
    flying.
    """
    if not ctx.connectivity_needs:
        return
    needs = ", ".join(_NEEDS_ON_PAPER[need] for need in ctx.connectivity_needs)
    sheet.notice(
        critical=False,
        title="Conectividad móvil: compruébala en el sitio",
        text=(
            f"Este rodaje necesita red en el punto del piloto para: {needs}. "
            "Compruébala al llegar, antes de despegar. El mapa oficial muestra la "
            "cobertura que declaran los operadores, en el suelo y en exterior: no es "
            "una medida ni una garantía, y no dice nada de la señal en altura."
        ),
    )
    link = map_links(ctx.lat, ctx.lon)[0]
    sheet.provenance(
        f"{MINISTRY_MAP.name} · {MINISTRY_MAP.publisher} · "
        f"cobertura declarada a {MINISTRY_MAP.data_as_of.strftime('%d/%m/%Y')}",
        link.url,
        indent=0.0,
    )


_FRAME_GAP = 8.0


def _frames_row(sheet: Sheet, frames: tuple[tuple[bytes, str], ...]) -> None:
    """Up to four keyframes side by side with their caption, never split."""
    from reportlab.lib.utils import ImageReader

    readable = []
    for data, caption in frames[:4]:
        try:
            reader = ImageReader(io.BytesIO(data))
            w, h = reader.getSize()
        except Exception:
            continue
        if w and h:
            readable.append((reader, w, h, caption))
    if not readable:
        return
    width = (USABLE_WIDTH - _FRAME_GAP * 3) / 4
    tallest = max(width * h / w for _, w, h, _ in readable)
    sheet._room_for(tallest + 18)
    x = MARGIN
    for reader, w, h, caption in readable:
        height = width * h / w
        sheet.c.drawImage(reader, x, sheet.y - height, width=width, height=height)
        sheet.meta(x, sheet.y - height - 9, caption.upper(), size=6.2, color=GREY)
        x += width + _FRAME_GAP
    sheet.y -= tallest + 18


def _preflight_video_section(sheet: Sheet, ctx: Context) -> None:
    """The pre-flight videos and their reading (#370). A record, never a verdict."""
    if not ctx.preflight_videos:
        return
    words = preflight_video_messages("es")
    sheet.new_section(words.manual_section, reserve=180)
    sheet.rule(words.manual_intro, size=7.8, color=GREY)
    for video in ctx.preflight_videos:
        sheet.gap(8)
        sheet.entry(video.recorded, bold=True, indent=0.0, size=9.2)
        sheet.gap(4)
        _frames_row(sheet, video.frames)
        for label, seen, where, at in video.observations:
            text = f"{label} · {seen}"
            if where:
                text += f" ({where})"
            sheet.entry(text, at, indent=0.0)
        if video.note:
            sheet.gap(4)
            sheet.rule(video.note, size=7.8, color=GREY)
    sheet.gap(6)
    sheet.rule(words.disclaimer, size=7.8, color=GREY)


def _verdict(
    plan: DossierPlan, fallidos: Sequence[Annex]
) -> tuple[str, str, tuple[float, float, float]]:
    """The cover's verdict: label, detail and colour.

    Everything comes out of `plan`; nothing new is decided here and nothing is
    counted that is not counted already. The order is by severity: a blocker
    hides a gap because none of the papers behind it resolves the blocker.

    ## The verdict does NOT say «no es legal», and that is not a stylistic nuance.

    The same sheet carries in writing that Aerset «no certifica, valida ni
    emite ninguno de ellos, y no presta asesoramiento legal». A dossier leaves
    the building: it is handed to a client and shown to an inspector. Putting a
    ruling of legality four centimetres from the disclaimer saying we do not give
    one is contradicting ourselves in writing, and in front of the worst possible
    reader.

    What the engine really knows is that there are REQUIREMENTS this operation
    does not meet: it checks rules against this date, this location, this height
    and this aircraft. That can be asserted whole and it changes nothing of what
    the pilot has to do — they still cannot fly like this. What changes is who
    signs the conclusion.

    ## And the asymmetry that was left: the GOOD case did sign (issue #223)

    The reasoning above was applied to both bad branches and to neither good
    one: the cover said «Todo en regla» and «Documentación completa para este
    vuelo». Both are the same signature, on the side where it costs most — a
    ruling of conformity on the front page of a paper that gets shown to an
    inspector — and the second also claims a COMPLETENESS this PDF cannot have:
    what is compared is the list the engine computes against the archive the
    operator uploaded to Aerset, never the flight's paperwork against the
    world. Both labels now say what was compared and against what, which is what
    is actually known; the line underneath already said it, and it was the label
    that got read on its own.
    """
    if plan.blockers:
        return (
            "Hay requisitos que esta operación no cumple",
            f"{_plural(len(plan.blockers), 'impedimento', 'impedimentos')} · ninguno de los "
            "documentos que van detrás lo resuelve",
            RED,
        )
    if plan.gaps or plan.expired:
        parts = []
        if plan.gaps:
            parts.append(
                _plural(len(plan.gaps), "requisito sin documento", "requisitos sin documento")
            )
        if plan.expired:
            parts.append(_plural(len(plan.expired), "documento caducado", "documentos caducados"))
        return ("Documentación incompleta para este vuelo", " · ".join(parts), RED)
    if fallidos:
        return (
            "Cada requisito calculado tiene documento, y alguno no va detrás",
            f"{_plural(len(fallidos), 'documento no se ha podido', 'documentos no se han podido')}"
            " incorporar; se descargan uno a uno desde Documentos",
            INK,
        )
    return (
        "Cada requisito calculado tiene su documento detrás",
        # It has to FIT: `_draw` writes one line and never wraps, so a longer
        # sentence runs off the right edge of the coloured box with no error
        # anywhere. Seen by opening the PDF, and pinned by
        # `test_dossier_pdf.py::test_the_cover_verdict_fits_its_box`.
        "Cada uno consta con un documento en vigor a la fecha del rodaje, según lo registrado "
        "en Aerset",
        GREEN,
    )


def _marking_on_paper(regime: CitedRegime) -> str:
    """How the unit's class marking is said, with its confirmation.

    It is the vocabulary of the aircraft's own screen (#232) and NOT a new one:
    the four sentences are the same ones read on screen, because whoever has both
    things in front of them has to be able to cross-check without translating.
    """
    if regime.class_marking in (None, "", "LEGACY"):
        return "Sin marcado de clase · régimen transitorio"
    if regime.marking_confirmed:
        return f"Marcado {regime.class_marking} · etiqueta física confirmada"
    return f"Marcado {regime.class_marking} · etiqueta sin confirmar"


def _regime_section(sheet: Sheet, ctx: Context) -> None:
    """Which regime the rules give this aircraft, and what the rules say (#235).

    The flight manual's part with the value in it, and the one that demands the
    most strictness: nothing is worded here. The subcategory the open-category
    engine computes is named, which marking that answer depends on is said, and
    the articles are TRANSCRIBED with their source and their verification date.

    With no weight recorded there is no subcategory to name and that is said,
    instead of printing a regime that has been computed from nothing.
    """
    sheet.new_section("Régimen de la categoría abierta, citado")
    regime = ctx.regime
    if regime is None:
        sheet.notice(
            critical=False,
            title="Sin peso registrado",
            text="Ninguna aeronave de este rodaje tiene el peso anotado en Aerset, y el peso "
            "es lo que decide la subcategoría. Anótalo en el inventario y vuelve a generar el "
            "manual.",
        )
        return

    sheet.table(
        [
            (
                "Subcategoría",
                " o ".join(regime.subcategories)
                if regime.subcategories
                else "Fuera de la categoría abierta",
            ),
            ("Marcado de clase", _marking_on_paper(regime)),
            ("Régimen aplicable", regime.summary),
        ]
    )
    sheet.gap(9)
    # In grey and before the citations: it is the scope of what follows, and
    # reading it after the articles would be reading it late.
    sheet.rule(regime.note, size=7.8, color=GREY)
    sheet.gap(6)
    sheet.rule("Lo que dice la norma:", size=9.4, bold=True)
    for citation in regime.citations:
        sheet.citation(
            reference=citation.reference,
            text=citation.text,
            provenance=citation.provenance,
            url=citation.source_url,
        )


def _on_record_section(sheet: Sheet, ctx: Context) -> None:
    """What is on record as filed, with its date and its reference (issue #235).

    The other half of the sentence: the rules say what they demand, this says
    what is recorded. The warning goes ON TOP and in a notice, not at the end in
    small print, because it is what stops a line of this section reading like a
    receipt from the administration.
    """
    if not ctx.on_record:
        return
    # A big reserve on purpose: this section OPENS with a notice, and the room
    # `new_section` asks for by default only covers a label with normal text
    # below it. Without this the heading was left alone at the foot of a page
    # with the notice at the top of the next one — seen by opening the PDF, and
    # it is the same widow that `_room_for` exists against.
    sheet.new_section("Lo que consta presentado", reserve=180)
    sheet.notice(critical=False, title="Anotado por el operador", text=CAVEAT)
    group = ""
    for fact in ctx.on_record:
        detail = fact.on_record
        if fact.reference:
            detail = f"{detail} · referencia: {fact.reference}"
        # Subject and fact, together or on the next page. With «Piloto» at the
        # foot of one sheet and its line at the top of the other, what is read at
        # the very top is a sentence with no subject — seen in the case-09 preview.
        height = 9.4 * 1.35 + sheet._height_of(detail, TEXT, 8.2, USABLE_WIDTH - 12)
        if fact.group != group:
            group = fact.group
            sheet.gap(12)
            # The group's label travels with its FIRST fact, for the same reason:
            # a «QUIÉN VUELA» at the foot of a page heads a list that starts on
            # the next one, i.e. it heads nothing.
            sheet._room_for(34 + height)
            sheet.meta(MARGIN, sheet.y - 7, group.upper(), size=6.6, color=GREY, tracking=0.9)
            sheet.y -= 12
            sheet.c.setStrokeColorRGB(*RULE)
            sheet.c.setLineWidth(0.5)
            sheet.c.line(MARGIN, sheet.y, A4_WIDTH - MARGIN, sheet.y)
            sheet.y -= 4
        sheet.gap(7)
        sheet._room_for(height)
        sheet.entry(fact.subject, bold=True, indent=0.0, size=9.4)
        # Grey when nothing is on record: it is a gap, and painting it red would
        # count it twice — the gaps section already says which requirement has no
        # document, which is another question.
        sheet.rule(detail, size=8.2, color=INK if fact.present else GREY, indent=12)


def _absences_section(sheet: Sheet, plan: DossierPlan) -> None:
    """What the rules do NOT demand, said by the rules (issue #235).

    It comes WHOLE from the catalogue — `permit_rules.lead_time_note` and its
    `lead_time_verified`, migration 0064 — and from no constant of this
    repository: the datum already exists, whoever did the check wrote it, and a
    second copy would part company with the first with no error at all.

    Only the rules where the ABSENCE is verified go in. A rule with no lead time
    and unverified does not say the rules do not demand one: it says nobody has
    looked, which is exactly the opposite of what this section asserts.
    """
    absences = plan.verified_absences
    if not absences:
        return
    # A big reserve for the same reason as the section above: the label, its
    # standfirst and the FIRST check are a single piece. With the default, the
    # heading was left at the foot of a page and the whole check started on the
    # next one — seen in the case-11 preview.
    sheet.new_section("Lo que la norma no exige", reserve=190)
    sheet.rule(
        "Esto es lo que se BUSCÓ y no está en la norma, con la comprobación escrita y su fecha. "
        "Una regla que no aparezca aquí no significa que no lleve trámite: significa que su plazo "
        "no se ha contrastado todavía.",
        size=7.8,
        color=GREY,
    )
    for req in absences:
        sheet.gap(9)
        note = req.lead_time_note or ""
        # The whole block at once, for the same reason as the citations: the
        # title, the check and its source are a single claim, and splitting it
        # across two sheets leaves half a verification on each.
        url_height = (
            len(sheet._wrap(req.source_url, MONO, 6.2, USABLE_WIDTH - 12)) * 10
            if req.source_url
            else 0
        )
        sheet._room_for(
            10.2 * 1.35 + sheet._height_of(note, TEXT, 8.2, USABLE_WIDTH - 12) + url_height + 10
        )
        sheet.entry(req.title, bold=True, indent=0.0, size=10.2)
        sheet.rule(note, size=8.2, indent=12)
        source = []
        if req.authority.strip(" —-"):
            source.append(req.authority)
        if req.reviewed_at:
            source.append(f"revisado el {req.reviewed_at.strftime('%d/%m/%Y')}")
        # For the same atomic block as the citations, and with `_break_word`
        # chopping up a URL that does not fit: a tenant's own rule can bring one
        # of any length, and it used to run off the margin with no error at all.
        sheet.provenance(" · ".join(source), req.source_url, indent=12)


def _cover(sheet: Sheet, ctx: Context, plan: DossierPlan, fallidos: list[Annex]) -> None:
    """The cover: brand, project, date, who issues it and the verdict.

    It takes up its whole sheet on purpose. A dossier is handed to a client or
    shown to an agent, and the first thing seen has to answer in two seconds what
    this is, of which flight and of which day — not open with a list of fields.
    """
    c = sheet.c

    # Letterhead: the brand on one side, which document this is on the other.
    sheet.meta(MARGIN, sheet.y - 15, "Aerset", size=15, color=INK, font=MONO_BOLD)
    sheet.meta(
        A4_WIDTH - MARGIN,
        sheet.y - 13,
        NAME.upper(),
        size=7.0,
        color=GREY,
        derecha=True,
    )
    sheet.y -= 26
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(1.2)
    c.line(MARGIN, sheet.y, A4_WIDTH - MARGIN, sheet.y)
    sheet.y -= 150

    sheet.meta(MARGIN, sheet.y, "// PROYECTO", size=7.0, color=GREY)
    sheet.y -= 22
    sheet.display(ctx.project, 30)
    sheet.gap(4)
    sheet.rule(f"{ctx.location} · {ctx.shoot_date.isoformat()}", size=11.5, color=GREY)
    sheet.gap(30)

    sheet.table(
        [
            ("Fecha del rodaje", ctx.shoot_date.isoformat()),
            ("Horario previsto", _schedule(ctx)),
            ("Localización", ctx.location),
            # Who issues it. If the operator has not filled in their details, the
            # gap stays visible: inventing a name here would be the worst thing a
            # paper shown to the authority can do.
            ("Emitido por", ctx.operator),
            ("Tripulación", _crew_summary(ctx)),
            ("Generado el", f"{ctx.generated_at.strftime('%d/%m/%Y %H:%M')} (hora peninsular)"),
        ]
    )

    sheet.gap(26)
    rotulo, detail, color = _verdict(plan, fallidos)
    height = 48.0
    c.setFillColorRGB(*color)
    c.roundRect(MARGIN, sheet.y - height, USABLE_WIDTH, height, RADIUS, stroke=0, fill=1)
    sheet._draw(
        MARGIN + 16,
        sheet.y - 21,
        rotulo,
        font=TEXT_BOLD,
        size=11.5,
        color=INK_INVERSE,
        tracking=-0.2,
    )
    sheet._draw(MARGIN + 16, sheet.y - 35, detail, font=TEXT, size=8.6, color=INK_INVERSE)
    sheet.y -= height

    # The disclaimer, at the bottom and small: it matters, but it is not the
    # first thing read. `min` and not an assignment: if the project's title has
    # taken three lines and the block has already gone lower, we do not climb
    # back up and overwrite what is written. And 132 rather than 78 because since
    # #235 TWO blocks go here: which document this is not, and what we do not do
    # with it. The second was there from the start and the first is what makes
    # the new name habitable.
    sheet.y = min(sheet.y, FOOTER_H + 132)
    c.setStrokeColorRGB(*RULE)
    c.setLineWidth(0.5)
    c.line(MARGIN, sheet.y, A4_WIDTH - MARGIN, sheet.y)
    sheet.y -= 14
    sheet.meta(MARGIN, sheet.y, "QUÉ DOCUMENTO ES ESTE, Y CUÁL NO", size=6.6, color=INK)
    sheet.y -= 13
    sheet.rule(NOT_THE_OPERATIONS_MANUAL, size=7.8, color=INK, interlineado=1.5)
    sheet.gap(6)
    sheet.rule(
        "Este PDF NO es un documento oficial ni una acreditación. Es una recopilación de los "
        "documentos que el propio operador ha subido a Aerset, reunidos para tenerlos a mano. "
        "Aerset no certifica, valida ni emite ninguno de ellos, y no presta asesoramiento "
        "legal. La vigencia que aquí se indica sale de la fecha registrada en cada documento: "
        "compruébala contra el original.",
        size=7.8,
        color=GREY,
        interlineado=1.5,
    )


def _body(
    sheet: Sheet,
    ctx: Context,
    plan: DossierPlan,
    anexos: list[Annex],
    pages: dict[str, int],
) -> None:
    """The sections. Each opens with its numbered label and closes itself.

    `pages` travels as an argument and not as module state: the API is async and
    two dossiers at once would cross their page numbers with no error at all.
    """
    fallidos = [a for a in anexos if a.pdf is None]

    # The blockers go FIRST: it is not missing paperwork, it is that the
    # operation cannot be done this way, and no annex fixes that.
    #
    # The label says «requisitos que no cumple» and not «no es legal» on purpose;
    # the why is set out in full in `_verdict`, which is where the verdict is
    # decided.
    if plan.blockers:
        sheet.new_section("Requisitos que esta operación no cumple")
        sheet.notice(
            critical=True,
            title="Hay que replantear la operación",
            text="Ninguno de los documentos que van detrás resuelve lo siguiente. El motor de "
            "permisos lo calcula para esta fecha, esta localización, esta altura y este aparato.",
        )
        for req in plan.blockers:
            sheet.entry(req.title, color=RED, bold=True, indent=0.0, size=10.2)
            if req.authority.strip(" —-"):
                sheet.meta(MARGIN, sheet.y - 7, req.authority.upper(), size=6.4, color=GREY)
                sheet.y -= 15

    sheet.new_section("Operador")
    sheet.table(
        [
            ("Operador de la operación", ctx.operator),
            ("Documento de identidad", ctx.operator_document),
            ("Nº de registro de operador UAS", ctx.operator_registration),
            # Only when they differ: repeating the same name twice under two
            # labels makes you doubt whether they are the same thing.
            *(
                [("Titular de la cuenta Aerset", ctx.account_holder)]
                if ctx.foreign_operator
                else []
            ),
        ]
    )
    if ctx.foreign_operator:
        # It is not an administrative nuance: the registration covering this
        # flight is the one above, and its papers are theirs. Saying this is what
        # stops the sheet reading as if the account holder answered for the flight.
        sheet.notice(
            critical=False,
            title="Se vuela bajo el registro de otro operador",
            text="La responsabilidad frente a la autoridad es de ese operador, no del titular "
            "de esta cuenta. Aerset no tiene su documentación, así que el registro de "
            "operador que respalda este vuelo no va detrás de esta hoja.",
        )

    sheet.new_section("Tripulación")
    if not ctx.crew:
        # With no assignment the product knows about a single pilot — the one in
        # settings — and says so, without pretending a crew nobody has declared.
        sheet.table([("Piloto", ctx.pilot)])
        sheet.gap(9)
        sheet.rule(
            "Este rodaje no tiene reparto asignado, así que consta el piloto por defecto del "
            "operador. Con varios pilotos u observadores, asígnalos al rodaje y aparecerán aquí "
            "uno a uno.",
            size=7.8,
            color=GREY,
        )
    else:
        sheet.columns_table(
            ["Rol", "Nombre", "Documento", "Cert. competencia"],
            [96.0, 172.0, 106.0, 129.0],
            [
                [
                    (f"{t.role_label} · firma" if t.signs else t.role_label, False),
                    (t.name or "—", False),
                    (t.document or "—", True),
                    (t.competence or "—", True),
                ]
                for t in ctx.crew
            ],
        )
        if not any(t.signs for t in ctx.crew):
            sheet.notice(
                critical=False,
                title="Nadie firma la comunicación",
                text="Ningún piloto está marcado como el que presenta la comunicación previa. "
                "El trámite la pide a nombre de una persona concreta.",
            )

    sheet.new_section("Aeronaves asignadas al vuelo")
    if not ctx.aircraft:
        sheet.notice(
            critical=False,
            title="Sin aeronave asignada",
            text="Este rodaje no tiene ninguna aeronave asignada en Aerset, así que el manual "
            "no puede decir con qué aparato se vuela ni anexar los papeles atados a él.",
        )
    else:
        # The «Datos» column is not ornament: the weight and the class in this
        # table are the two numbers the paperwork above was decided with, and
        # whoever reads the sheet has a right to know which ones we stand behind.
        sheet.columns_table(
            ["Modelo", "Nº de serie", "Matrícula", "Peso", "Clase", "Datos"],
            [136.0, 106.0, 89.0, 46.0, 44.0, 82.0],
            [
                [
                    (model or "—", False),
                    (serie or "—", True),
                    (matricula or "—", True),
                    (f"{weight} g" if weight is not None else "—", True),
                    (eas_class or "—", True),
                    (procedencia or "—", False),
                ]
                for model, serie, matricula, weight, eas_class, procedencia in ctx.aircraft
            ],
            derecha=frozenset({3}),
        )
        if ctx.unverified_specs:
            sheet.notice(
                critical=False,
                title="Datos aportados por el operador",
                text=f"Los trámites de este manual se han calculado con "
                f"{ctx.unverified_specs} según consta en el inventario de Aerset. "
                "Esos datos los aportó el propio operador y no los hemos verificado "
                "contra el catálogo del fabricante.",
            )

    # The regime goes RIGHT NEXT to the aircraft table and not at the end: it is
    # computed from the weight and the marking that are just above, and this way
    # it reads as what it is — the consequence of that row — instead of as a
    # loose legal annex.
    _regime_section(sheet, ctx)

    sheet.new_section("Operación")
    sheet.table(
        [
            ("Fecha", ctx.shoot_date.isoformat()),
            ("Horario previsto", _schedule(ctx)),
            ("Vuelo nocturno", "Sí" if ctx.is_night else "No"),
            ("Proyecto", ctx.project),
        ]
    )

    sheet.new_section("Localización y zona")
    sheet.table(
        [
            ("Localización", ctx.location),
            (
                "Coordenadas",
                f"{ctx.lat:.5f}, {ctx.lon:.5f}"
                if ctx.lat is not None and ctx.lon is not None
                else None,
            ),
            *_zone_rows(ctx),
        ],
        mono=True,
    )
    sheet.gap(9)
    sheet.rule(
        "El veredicto de zona sale de lo registrado en la localización y de la altura prevista. "
        "No sustituye a la consulta del mapa de ENAIRE Drones el día del vuelo.",
        size=7.8,
        color=GREY,
    )
    _crossed_zones_block(sheet, ctx)
    _connectivity_block(sheet, ctx)
    _preflight_video_section(sheet, ctx)

    sheet.new_section("Qué requiere este vuelo, y qué va detrás")
    sheet.rule(
        "La lista la calcula el motor de permisos para ESTA fecha, esta localización, esta altura "
        "y este aparato. No es el archivo completo del operador.",
        size=7.8,
        color=GREY,
    )

    for req in plan.requirements:
        if req.blocking:
            continue  # already above, and it is not paperwork that gets annexed
        sheet.gap(11)
        sheet.entry(req.title, bold=True, indent=0.0, size=10.2)
        # The catalogue uses «—» as the authority when there is none (no body
        # issues third-party liability insurance). Printing «(—)» only confuses.
        meta = [req.authority] if req.authority.strip(" —-") else []
        if req.deadline:
            meta.append(f"plazo: antes del {req.deadline.isoformat()}")
        if meta:
            sheet.meta(MARGIN, sheet.y - 7, " · ".join(meta).upper(), size=6.4, color=GREY)
            sheet.y -= 15

        if not req.conocido:
            sheet.rule(
                "Requisito propio o nuevo en el catálogo: no sabemos qué documento lo acredita, "
                "así que no se ha anexado nada por él.",
                size=8.0,
                color=GREY,
                indent=12,
            )
        elif not req.proofs:
            sheet.rule(
                "No se acredita con un documento: es una condición de la operación.",
                size=8.0,
                color=GREY,
                indent=12,
            )
        for assessed in req.attached:
            doc = assessed.document
            pag = pages.get(doc.id)
            brandmark = "" if assessed.state is DocumentState.VALID else "  [SIN VERIFICAR]"
            # Red also when the paper did not make it in: it makes no difference
            # that it is in force if whoever reads this does not have it in front
            # of them.
            en_negro = assessed.state is DocumentState.VALID and pag is not None
            sheet.entry(
                f"{doc.title} — {assessed.note}{brandmark}",
                f"PÁG. {pag}" if pag else "NO ADJUNTO",
                color=INK if en_negro else RED,
            )
        # In GREY and behind the attachments, never in red: nothing is missing,
        # what is being said is how far what there is goes. Painting it as a gap
        # would turn a known limit into an unmet requirement.
        for caveat in req.caveats:
            sheet.rule(caveat, size=8.0, color=GREY, indent=12)
        for carencia in req.gaps:
            # `carencia.text` is worded by the domain, not by this template: the
            # sentence changes depending on whether it belongs to the operation,
            # to a specific person or to the foreign operator, and that decision
            # belongs to the module that computes it.
            sheet.entry(
                f"FALTA: {carencia.text}",
                "FALTA",
                color=RED,
                bold=True,
            )

    # And behind that, the two halves of the #235 sentence: the rules say what
    # they demand, the record says what is on file. In this order because whoever
    # has just read the list of requirements is the one asking «¿y qué he
    # presentado ya?».
    _on_record_section(sheet, ctx)
    _absences_section(sheet, plan)

    # The three sections below OPEN with a notice, so they reserve the room
    # «Lo que consta presentado» does (`reserve=180`): with the default the
    # heading was left alone at the foot of a page — seen by opening the #302
    # preview, and the two older ones had the same widow waiting for a long
    # enough cover.
    if plan.expired:
        sheet.new_section("Documentos excluidos por caducados", reserve=180)
        sheet.notice(
            critical=True,
            title="No van detrás a propósito",
            text="Enseñar un documento caducado es peor que no llevarlo: lo presentas tú mismo "
            "dándolo por bueno.",
        )
        for assessed in plan.expired:
            sheet.entry(
                f"{assessed.document.title} — {assessed.note}",
                "CADUCADO",
                color=RED,
                bold=True,
            )

    if plan.personal_unassigned:
        sheet.new_section("Titulaciones sin persona asignada", reserve=180)
        sheet.notice(
            critical=False,
            title="No acreditan a nadie de este rodaje",
            text="Una titulación dice qué puede hacer QUIEN la tiene. Estas están en vigor y no "
            "constan a nombre de ninguno de los pilotos asignados, así que no se han anexado. "
            "Asígnalas a su persona en Documentos y vuelve a generar el dossier.",
        )
        for assessed in plan.personal_unassigned:
            sheet.entry(
                f"{assessed.document.title} — {assessed.note}",
                "SIN ASIGNAR",
                color=GREY,
            )

    if plan.other_aircraft:
        # Issue #302. Grey and not red, like the unassigned qualifications: what
        # is said is why a paper the operator has is not behind this cover, not
        # that something is missing — the gap, if there is one, is already in the
        # requirement above. And the sentence says what the POLICY NAMES, which
        # is what the owner recorded; it never says the aircraft is or is not
        # insured (#223).
        sheet.new_section("Pólizas a nombre de otras aeronaves", reserve=180)
        sheet.notice(
            critical=False,
            title="No se han anexado a este manual",
            text="Constan en Aerset como pólizas que nombran aeronaves que no están asignadas "
            "a este rodaje. Si alguna también ampara la aeronave que vuela, añádela a la póliza "
            "en Documentos y vuelve a generar el manual.",
        )
        for assessed in plan.other_aircraft:
            sheet.entry(
                f"{assessed.document.title} — {assessed.note}",
                "OTRA AERONAVE",
                color=GREY,
            )

    if fallidos:
        sheet.new_section("Documentos que no se han podido incorporar")
        for anexo in fallidos:
            sheet.entry(
                f"{anexo.assessed.document.title} ({anexo.assessed.document.filename}) — "
                f"{anexo.problem}",
                color=RED,
            )
        sheet.gap(8)
        sheet.rule(
            "Están en Aerset y se pueden descargar uno a uno desde Documentos; lo que no ha "
            "sido posible es meterlos en este PDF.",
            size=7.8,
            color=GREY,
        )


def _our_pages(
    ctx: Context, plan: DossierPlan, anexos: list[Annex], first: int, total: int
) -> bytes:
    """Composes the cover and the body.

    `first` is the page the first annex starts on, and that is why this is called
    twice: until it is written we do not know how much it takes up, and without
    that the index cannot carry page numbers. Drawing it again costs
    milliseconds; an index that points wrong is an index nobody looks at twice.
    """
    from reportlab.pdfgen import canvas as rl_canvas

    pages: dict[str, int] = {}
    cursor = first
    for anexo in anexos:
        if anexo.pdf is not None:
            pages[anexo.assessed.document.id] = cursor
            cursor += anexo.pages

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(A4_WIDTH, A4_HEIGHT))
    c.setTitle(f"{NAME} {ctx.shoot_date.isoformat()} — {ctx.project}")
    c.setAuthor("Aerset")
    # The subject says what it is NOT in the place a file manager and a mail
    # client read when showing the PDF's properties, which is where somebody can
    # confuse it with the Manual de Operaciones without having opened it.
    c.setSubject(
        f"{NAME} · {ctx.location} · {ctx.shoot_date.isoformat()} · "
        "no es el Manual de Operaciones del operador"
    )

    sheet = Sheet(
        c,
        brandmark=f"{ctx.project} · {ctx.shoot_date.isoformat()}",
        stamp=ctx.generated_at.strftime("%d/%m/%Y %H:%M"),
        total=total,
        # Written out since the writer moved to `shared-domain`: these two used
        # to be this document's defaults, and a default is how a second document
        # ends up signed with the first one's name.
        document=NAME,
        footnote=DOSSIER_FOOTNOTE,
    )
    _cover(sheet, ctx, plan, [a for a in anexos if a.pdf is None])
    sheet.page_break()
    _body(sheet, ctx, plan, anexos, pages)

    c.save()
    return buffer.getvalue()


def _image_to_pdf(data: bytes) -> bytes:
    """An image on an A4 page, centred and scaled, without cropping.

    It is the only conversion we do, and it does not contradict the «no
    re-rendering» rule: the original's pixels are embedded as they are, they are
    only placed on a page so they can go inside a PDF.
    """
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    lector = ImageReader(io.BytesIO(data))
    image_width, image_height = lector.getSize()
    usable_width = A4_WIDTH - 2 * MARGIN
    usable_height = A4_HEIGHT - 2 * MARGIN
    scale = min(usable_width / image_width, usable_height / image_height, 1.0)
    width = image_width * scale
    height = image_height * scale

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(A4_WIDTH, A4_HEIGHT))
    c.drawImage(
        lector,
        (A4_WIDTH - width) / 2,
        (A4_HEIGHT - height) / 2,
        width=width,
        height=height,
        preserveAspectRatio=True,
        anchor="c",
    )
    c.save()
    return buffer.getvalue()


def _count_pages(pdf: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(pdf)).pages)


async def prepare_annexes(storage, plan: DossierPlan) -> list[Annex]:
    """Downloads each original from the store and leaves it ready to annex.

    No failure here brings the dossier down: a blob that is not there, an
    encrypted PDF or a format we cannot convert all turn into a line on the
    cover. A dossier with nine papers and a note saying which one is missing is
    useful; a 500 in the car park is not.
    """
    anexos: list[Annex] = []
    for assessed in plan.attached:
        doc = assessed.document
        try:
            data = await storage.get(doc.storage_key)
        except Exception:
            log.exception("dossier_blob_ilegible", key=doc.storage_key)
            anexos.append(Annex(assessed, None, 0, "el fichero no se ha podido leer del almacén"))
            continue

        kind = (doc.content_type or "").lower()
        name = doc.filename.lower()
        try:
            if kind.startswith("application/pdf") or name.endswith(".pdf"):
                # As it is. Only the pages are counted, for the index.
                anexos.append(Annex(assessed, data, _count_pages(data)))
            elif kind in IMAGE_TYPES or name.endswith(
                (".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff")
            ):
                anexos.append(Annex(assessed, _image_to_pdf(data), 1))
            else:
                anexos.append(
                    Annex(assessed, None, 0, f"formato no incorporable ({doc.content_type or '?'})")
                )
        except Exception:
            log.exception("dossier_anexo_ilegible", key=doc.storage_key)
            anexos.append(
                Annex(
                    assessed, None, 0, "el fichero está dañado o protegido y no se ha podido abrir"
                )
            )
    return anexos


def compose(ctx: Context, plan: DossierPlan, anexos: list[Annex]) -> bytes:
    """Our pages + the originals, in a single PDF."""
    from pypdf import PdfReader, PdfWriter

    annex_pages = sum(a.pages for a in anexos if a.pdf is not None)

    # Two passes: the first to learn how much our pages measure, the second to
    # write the index with the real page numbers and the footer's total. The loop
    # caps at three in case adding the numbers pushed a line onto another page.
    # It starts at 2 because the cover already takes a whole one.
    nuestras = 2
    compuesto = b""
    for _ in range(3):
        compuesto = _our_pages(ctx, plan, anexos, nuestras + 1, nuestras + annex_pages)
        medidas = _count_pages(compuesto)
        if medidas == nuestras:
            break
        nuestras = medidas

    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(compuesto)))
    # THE METADATA IS SET AGAIN HERE, and it is not duplication: `append` does
    # not carry it over, so the document that gets handed out came out WITHOUT a
    # title — measured with `PdfReader(...).metadata` at `None`. It showed in the
    # tab of any viewer, which is where somebody can confuse it with the Manual
    # de Operaciones without getting as far as opening it, and it is exactly the
    # surface #235 renames.
    writer.add_metadata(
        {
            "/Title": f"{NAME} {ctx.shoot_date.isoformat()} — {ctx.project}",
            "/Author": "Aerset",
            "/Subject": (
                f"{NAME} · {ctx.location} · {ctx.shoot_date.isoformat()} · "
                "no es el Manual de Operaciones del operador"
            ),
        }
    )
    for anexo in anexos:
        if anexo.pdf is None:
            continue
        # `append` copies the original's pages without reinterpreting them. No
        # stamping and no numbering on top: what gets shown has to be the paper.
        writer.append(PdfReader(io.BytesIO(anexo.pdf)))

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
