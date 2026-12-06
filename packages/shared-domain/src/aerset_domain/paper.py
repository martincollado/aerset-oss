# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE PAPER: the geometry, the ink and the top-to-bottom writer every PDF uses.

It lives in `shared-domain` since issue #241 phase 3 and it used to live in
`aerset_api/dossier.py`, which is where it was written and where its every
decision is argued. **The move is not a tidy-up: it is a dependency.** The PDF of
the whole logbook is composed in the WORKER — a studio with ten years of flights
does not fit in a request — and `apps/worker` does not install `aerset-api`
(see its `Dockerfile`: `uv sync --package aerset-worker`). So the choice was
this file or a second `Sheet` written beside the job, and a composition written
in two places is two documents: the day the footer changes, one of them keeps the
old one and nothing goes red. It is the argument `flight_export.py` already makes
for the formats, applied to the paper.

Nothing here knows what document is being composed. The two sentences that used
to be baked in — the flight manual's NAME and its footnote — are constructor
arguments and have no default any more: a paper that annexes no originals must
not inherit a footnote that says it does, and a default is exactly how it would.

## What is NOT here

`reportlab` is not imported and must not be. `Sheet` is handed a canvas and
writes on it, so the library is a dependency of whoever COMPOSES —
`aerset_api.dossier`, `aerset_api.flight_sheet`, `aerset_worker.jobs.history_pdf`
— and not of the domain. It also keeps this module importable anywhere.

The originals-merging (`pypdf`), the image-to-page wrapping and every sentence in
Spanish stayed in `dossier.py`: they are the flight manual's, not the paper's.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from aerset_domain.brand import CLARO, RADIO_REM, a_rgb

A4_WIDTH = 595.27
A4_HEIGHT = 841.89
MARGIN = 46.0
#: Letterhead band of the continuation pages. The cover does not carry it: there
#: the brand already goes large and repeating it would be saying it twice.
HEADER_H = 30.0
#: Height reserved for the footer. Ours, and only on our pages.
FOOTER_H = 54.0
USABLE_WIDTH = A4_WIDTH - 2 * MARGIN

#: `--radius: 0.625rem` = 10 px CSS, and a CSS pixel is 0,75 pt. Only the two or
#: three filled rectangles use it, so the corner is the brand's.
RADIUS = RADIO_REM * 16 * 0.75

# --- Colour: the global.css tokens, computed in `aerset_domain.brand` -------
INK = a_rgb(CLARO["foreground"])
GREY = a_rgb(CLARO["muted-foreground"])
RULE = a_rgb(CLARO["border"])
PANEL = a_rgb(CLARO["muted"])
#: `--primary-foreground`: the ink that goes ON TOP of a filled block.
INK_INVERSE = a_rgb(CLARO["primary-foreground"])
#: `--destructive`. The system's only warm colour: error and danger, never
#: decoration (`DESIGN.md`).
RED = a_rgb(CLARO["destructive"])
#: `--ok`, its pair. Operational state only — here, «this is in order».
GREEN = a_rgb(CLARO["ok"])

# --- Typography: the PDF base fonts. See the module header. -------------------
DISPLAY = "Helvetica-Bold"
TEXT = "Helvetica"
TEXT_BOLD = "Helvetica-Bold"
MONO = "Courier"
MONO_BOLD = "Courier-Bold"

#: Tracking of the meta labels, in points. `DESIGN.md` asks for them in widely
#: spaced monospaced caps; without this they are just small text in capitals.
TRACKING_META = 0.85


def _winansi(text: str) -> str:
    """Reduces the text to what the PDF base fonts know how to write.

    Helvetica and company go in **WinAnsi**, i.e. cp1252: accents, ñ, typographic
    quotes, em dash and € go in as they are, so almost nothing is touched here.
    What falls out is everything beyond — an arrow, an ideogram in a file name —
    and rather than letting the whole PDF write blow up it is transliterated; and
    failing that, a question mark.

    The first version filtered against latin-1, which does NOT have the em dash,
    and turned every separator on the cover into «?». The text came out
    illegible with not one error: the bug was seen by opening the PDF, not by
    running it.
    """
    try:
        text.encode("cp1252")
        return text
    except UnicodeEncodeError:
        pass
    out = []
    for ch in text:
        try:
            ch.encode("cp1252")
        except UnicodeEncodeError:
            plano = unicodedata.normalize("NFKD", ch).encode("cp1252", "ignore").decode("cp1252")
            out.append(plano or "?")
        else:
            out.append(ch)
    return "".join(out)


def _plural(n: int, singular: str, plural: str) -> str:
    """«1 requisito» and not «1 requisitos». A badly agreed figure on a paper
    shown to an agent takes away exactly the seriousness this document is after."""
    return f"{n} {singular if n == 1 else plural}"


class Sheet:
    """Top-to-bottom writing with automatic page break, letterhead and footer.

    It is still deliberately poor — there is no column flow and no widow control
    — but it is no longer just loose text: it knows about section labels, about
    tables whose rows do NOT split across pages, and about notices. A real
    layout engine is what would turn this into the heavy dependency that was
    avoided.
    """

    def __init__(
        self,
        canvas,
        *,
        brandmark: str,
        stamp: str,
        total: int,
        document: str,
        footnote: str,
    ) -> None:
        self.c = canvas
        #: What identifies a loose sheet: project and shoot date.
        self.brandmark = brandmark
        self.stamp = stamp
        #: Pages of the COMPLETE PDF, annexes included.
        self.total = total
        #: What the document is CALLED, printed in the footer of every sheet.
        #: Required, with NO default: until this module moved out of `dossier.py`
        #: it defaulted to the flight manual's name, and a default is how a second
        #: document quietly signs itself with the first one's.
        self.document = document
        #: The sentence under the footer's hairline. Required for the same reason:
        #: the flight manual's footnote talks about annexed originals, and a paper
        #: that annexes none must not inherit a claim that it does.
        self.footnote = footnote
        self.y = A4_HEIGHT - MARGIN
        self.pagina = 1
        self.seccion = 0
        self._flourish()

    # --- letterhead and footer ------------------------------------------------

    def _flourish(self) -> None:
        self._footer()
        if self.pagina > 1:
            self._letterhead()

    def _letterhead(self) -> None:
        """Header of the continuation pages.

        It exists for a concrete reason: these sheets get printed, get separated
        and one is left on a table. With the letterhead above and the footer
        below, that sheet on its own still says which dossier it came from and
        what day it is from.
        """
        base = A4_HEIGHT - MARGIN + 4
        self.meta(MARGIN, base, "Aerset", size=7.4, color=INK, font=MONO_BOLD)
        self.meta(
            A4_WIDTH - MARGIN,
            base,
            self._ellipsise(self.brandmark.upper(), MONO, 6.4, USABLE_WIDTH - 90, TRACKING_META),
            size=6.4,
            color=GREY,
            derecha=True,
        )
        self.c.setStrokeColorRGB(*RULE)
        self.c.setLineWidth(0.5)
        self.c.line(MARGIN, base - 7, A4_WIDTH - MARGIN, base - 7)

    def _footer(self) -> None:
        self.c.setStrokeColorRGB(*RULE)
        self.c.setLineWidth(0.5)
        self.c.line(MARGIN, 42, A4_WIDTH - MARGIN, 42)

        # Identity on the left, pagination on the right. The total counts the
        # whole PDF, annexes included, so that the index's «pág. 7» and the
        # footer's «3/12» talk about the same document.
        self.meta(MARGIN, 30, "Aerset", size=7.0, color=INK, font=MONO_BOLD)
        gap_text = self._width_of("Aerset", MONO_BOLD, 7.0, TRACKING_META) + 7
        self.meta(
            MARGIN + gap_text,
            30,
            self._ellipsise(
                f"· {self.document.upper()} · {self.brandmark.upper()}",
                MONO,
                6.4,
                USABLE_WIDTH - gap_text - 70,
                0.6,
            ),
            size=6.4,
            color=GREY,
            tracking=0.6,
        )
        self.meta(
            A4_WIDTH - MARGIN,
            30,
            f"PÁG. {self.pagina}/{self.total}",
            size=7.0,
            color=INK,
            font=MONO_BOLD,
            derecha=True,
        )

        self._draw(
            MARGIN,
            19,
            f"{self.footnote} · Generado el {self.stamp}",
            font=TEXT,
            size=6.2,
            color=GREY,
        )

    # --- text primitives ------------------------------------------------------

    def _width_of(self, text: str, font: str, size: float, tracking: float = 0.0) -> float:
        """`stringWidth` does NOT count the tracking, so without this adjustment
        everything carrying a meta label measures short and runs off the right."""
        base = self.c.stringWidth(_winansi(text), font, size)
        return base + max(len(text) - 1, 0) * tracking

    def _ellipsise(self, text: str, font: str, size: float, width: float, tracking: float) -> str:
        """Trims with an ellipsis. A project's long name cannot push the
        pagination off the sheet."""
        if self._width_of(text, font, size, tracking) <= width:
            return text
        corto = text
        while corto and self._width_of(corto + "...", font, size, tracking) > width:
            corto = corto[:-1]
        return corto.rstrip() + "..."

    def _break_word(self, word: str, font: str, size: float, width: float) -> list[str]:
        """Splits a WORD that does not fit whole, character by character.

        It cuts off a bug that had been armed since day one and could not be
        seen: the line break is by spaces, so a token with none — a normative
        source's URL, the name of an AESA file, both forty characters long — was
        drawn in one piece and **ran off the right margin with no error at
        all**. Same family as the sticky `Tc`: the measurement is right and the
        paper shows something else.

        It splits without a hyphen on purpose: a hyphen added to a URL turns it
        into another URL, and this gets transcribed.
        """
        chunks: list[str] = []
        current = ""
        for ch in word:
            if current and self.c.stringWidth(current + ch, font, size) > width:
                chunks.append(current)
                current = ch
            else:
                current += ch
        if current:
            chunks.append(current)
        return chunks or [word]

    def _wrap(
        self, text: str, font: str, size: float, width: float, tracking: float = 0.0
    ) -> list[str]:
        """Line break by words, measuring WITH the tracking when there is any.

        `tracking` exists since issue #235: an article's reference is painted in
        monospaced caps like any meta label, and `stringWidth` does not count the
        spacing — i.e. the same short measurement `_width_of` documents, now at
        wrapping time too.
        """
        palabras = _winansi(text).split()
        if not palabras:
            return [""]
        width_of = (
            (lambda s: self._width_of(s, font, size, tracking))
            if tracking
            else (lambda s: self.c.stringWidth(s, font, size))
        )
        # A word wider than the column is chopped up BEFORE composing, so the
        # loop below only has to decide where the spaces fit.
        singles: list[str] = []
        for word in palabras:
            singles.extend(
                self._break_word(word, font, size, width) if width_of(word) > width else [word]
            )
        lines: list[str] = []
        actual = singles[0]
        for palabra in singles[1:]:
            proof = f"{actual} {palabra}"
            if width_of(proof) <= width:
                actual = proof
            else:
                lines.append(actual)
                actual = palabra
        lines.append(actual)
        return lines

    def meta(
        self,
        x: float,
        y: float,
        text: str,
        *,
        size: float = 6.8,
        color: tuple[float, float, float] = GREY,
        font: str = MONO,
        tracking: float = TRACKING_META,
        derecha: bool = False,
    ) -> None:
        """The system's meta label: monospaced, caps, wide tracking."""
        self._draw(
            x, y, text, font=font, size=size, color=color, tracking=tracking, derecha=derecha
        )

    def _draw(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font: str,
        size: float,
        color: tuple[float, float, float],
        tracking: float = 0.0,
        derecha: bool = False,
    ) -> None:
        """**All** the text in this module goes through here, and it is not a fad.

        Tracking can only be asked for from a text object — `Canvas` does not
        have `setCharSpace`, only `PDFTextObject` does — and there lies the trap
        that cost an afternoon: `Tc` is **PDF text state and it SURVIVES the
        `ET`**. A meta label with `0.85 Tc` left EVERYTHING drawn afterwards with
        `drawString` spaced out, paragraphs included, which came out 20% wider
        than measured and ate the right margin. There is no error and no warning:
        `_wrap` measures right and the PDF paints something else.

        That is why the `Tc` is ALWAYS written, including when it is zero. And
        that is why not one loose `drawString` is left in the module: one would
        be enough for the bug to come back.
        """
        if derecha:
            x -= self._width_of(text, font, size, tracking)
        t = self.c.beginText(x, y)
        t.setFont(font, size)
        t.setFillColorRGB(*color)
        t.setCharSpace(tracking)
        t.textOut(_winansi(text))
        self.c.drawText(t)

    def page_break(self) -> None:
        self.c.showPage()
        self.pagina += 1
        self.y = A4_HEIGHT - MARGIN - HEADER_H
        self._flourish()

    def gap(self, height: float = 10.0) -> None:
        self.y -= height

    def _room_for(self, height: float) -> None:
        if self.y - height < FOOTER_H:
            self.page_break()

    def _height_of(
        self, text: str, font: str, size: float, width: float, leading: float = 1.45
    ) -> float:
        """How much a paragraph will take up, BEFORE writing it.

        It is what allows asking for room for a whole block instead of line by
        line, and without that a block splits where it must not: the first
        version of the citations left a page with the source's URL alone at the
        top. It measures exactly like `rule`, so there are not two arithmetics.
        """
        return len(self._wrap(text, font, size, width)) * size * leading

    def rule(
        self,
        text: str,
        *,
        size: float = 9.4,
        bold: bool = False,
        color: tuple[float, float, float] = INK,
        indent: float = 0.0,
        interlineado: float = 1.45,
    ) -> None:
        height = size * interlineado
        font = TEXT_BOLD if bold else TEXT
        for piece in self._wrap(text, font, size, USABLE_WIDTH - indent):
            self._room_for(height)
            self._draw(MARGIN + indent, self.y - size, piece, font=font, size=size, color=color)
            self.y -= height

    def display(self, text: str, size: float = 26.0) -> None:
        """Headline. Space Grotesk goes at weight 600 and with tight tracking;
        with the base font what can be reproduced is the tightening, and it shows."""
        height = size * 1.14
        for piece in self._wrap(text, DISPLAY, size, USABLE_WIDTH):
            self._room_for(height)
            self._draw(
                MARGIN,
                self.y - size,
                piece,
                font=DISPLAY,
                size=size,
                color=INK,
                tracking=-size * 0.026,
            )
            self.y -= height

    # --- structure ------------------------------------------------------------

    def new_section(self, title: str, *, reserve: float = 76.0) -> None:
        """`// 01 · NOMBRE DE SECCIÓN`, the system's most recognisable habit.

        It numbers itself, and the number is the position in THIS manual: a
        section that does not apply — there are no expired ones — does not leave
        a hole in the count.

        `reserve` is how much room is demanded below the label, and it exists
        since issue #235 because the default is calculated for a label with TEXT
        below it: a section opening with a `notice` needs three times as much,
        and with less the heading is left alone at the foot of the page. It is
        the same widow this `_room_for` has been avoiding from the start, at
        another size.
        """
        self.seccion += 1
        self.gap(20)
        # Room for the label AND for whatever comes below it. Without this a
        # heading is left alone at the foot of a page and its content starts on
        # the next one, which is exactly how «documentos caducados» drops out of
        # sight.
        self._room_for(reserve)

        # Section mark: a short bar in ink + a hairline out to the margin. It is
        # what tells «this is a section» from «this is a datum» at a glance.
        self.c.setFillColorRGB(*INK)
        self.c.rect(MARGIN, self.y - 1.4, 24, 2.4, stroke=0, fill=1)
        self.c.setStrokeColorRGB(*RULE)
        self.c.setLineWidth(0.5)
        self.c.line(MARGIN + 32, self.y - 0.2, A4_WIDTH - MARGIN, self.y - 0.2)
        self.y -= 15

        self.meta(
            MARGIN,
            self.y - 7,
            f"// {self.seccion:02d} · {title.upper()}",
            size=7.4,
            color=INK,
            font=MONO_BOLD,
        )
        self.y -= 19

    def table(self, rows: Sequence[tuple[str, str | None]], *, mono: bool = False) -> None:
        """Label on the left, value on the right, a hairline between rows.

        Three things that are not decoration:

        - **The row does not split.** It is measured whole and room is asked for
          all of it: a label at the foot of a page and its value on the next one
          is a datum that reads badly exactly when there is a hurry.
        - **The empty gap is visible.** With no value a grey «—» is printed and
          the row does NOT disappear: the operator's registration number not
          being on record is information, and hiding it would make the paper
          prettier and less useful.
        - `mono` for what somebody is going to transcribe (coordinates,
          registrations, registration numbers): in monospace a 0 is not confused
          with an O.
        """
        col = 172.0
        pad = 6.5
        line_height = 12.2
        font = MONO if mono else TEXT
        size = 8.6 if mono else 9.4

        for key, value in rows:
            blank = value in (None, "")
            pieces = self._wrap("—" if blank else str(value), font, size, USABLE_WIDTH - col)
            height = len(pieces) * line_height + 2 * pad
            self._room_for(height)

            self.c.setStrokeColorRGB(*RULE)
            self.c.setLineWidth(0.5)
            self.c.line(MARGIN, self.y, A4_WIDTH - MARGIN, self.y)

            self.meta(MARGIN, self.y - pad - 7.6, key.upper(), size=6.4, color=GREY, tracking=0.8)
            for i, piece in enumerate(pieces):
                self._draw(
                    MARGIN + col,
                    self.y - pad - size - i * line_height + 1.4,
                    piece,
                    font=font,
                    size=size,
                    color=GREY if blank else INK,
                )
            self.y -= height

        self.c.setStrokeColorRGB(*RULE)
        self.c.setLineWidth(0.5)
        self.c.line(MARGIN, self.y, A4_WIDTH - MARGIN, self.y)

    def columns_table(
        self,
        headers: Sequence[str],
        anchos: Sequence[float],
        rows: Sequence[Sequence[tuple[str, bool]]],
        *,
        derecha: frozenset[int] = frozenset(),
    ) -> None:
        """A table with real columns, for the aircraft.

        Each cell is `(text, monospaced)`. The header **repeats** when the table
        breaks across a page: a decapitated table forces you back to find out
        which column is which. And the rows do not split either.
        """
        pad = 6.0
        line_height = 11.4
        size = 8.8

        def header() -> None:
            x = MARGIN
            for text, width in zip(headers, anchos, strict=True):
                self.meta(x, self.y - 8, text.upper(), size=6.4, color=GREY)
                x += width
            self.y -= 12
            self.c.setStrokeColorRGB(*INK)
            self.c.setLineWidth(0.7)
            self.c.line(MARGIN, self.y, A4_WIDTH - MARGIN, self.y)

        self._room_for(46)
        header()
        for row in rows:
            pieces = [
                self._wrap(text, MONO if mono else TEXT, size - 0.6 * mono, width - 8)
                for (text, mono), width in zip(row, anchos, strict=True)
            ]
            height = max(len(t) for t in pieces) * line_height + 2 * pad
            if self.y - height < FOOTER_H:
                self.page_break()
                header()

            x = MARGIN
            for i, ((text, mono), width, partido) in enumerate(
                zip(row, anchos, pieces, strict=True)
            ):
                body = size - 0.6 * mono
                for j, piece in enumerate(partido):
                    self._draw(
                        x + width - 8 if i in derecha else x,
                        self.y - pad - body - j * line_height + 1.0,
                        piece,
                        font=MONO if mono else TEXT,
                        size=body,
                        color=GREY if text == "—" else INK,
                        derecha=i in derecha,
                    )
                x += width
            self.y -= height
            self.c.setStrokeColorRGB(*RULE)
            self.c.setLineWidth(0.5)
            self.c.line(MARGIN, self.y, A4_WIDTH - MARGIN, self.y)

    def notice(self, *, critical: bool, title: str, text: str) -> None:
        """Warning block: colour bar, grey panel and label.

        The same two colours as the mail (`mail_template.callout`) and for the
        same reason: there are only two in the system, `--destructive` for what
        is serious and `--foreground` for the rest. No invented amber.

        The bar is a filled rectangle and not a border: that way the block is
        told apart from a headline and from a data row even photocopied in black
        and white, which is how half of these papers end up.
        """
        color = RED if critical else INK
        pad = 10.0
        pieces = self._wrap(text, TEXT, 8.8, USABLE_WIDTH - 28)
        height = 20 + len(pieces) * 12.4 + pad
        self.gap(6)
        self._room_for(height)

        self.c.setFillColorRGB(*PANEL)
        self.c.rect(MARGIN, self.y - height, USABLE_WIDTH, height, stroke=0, fill=1)
        self.c.setFillColorRGB(*color)
        self.c.rect(MARGIN, self.y - height, 3.5, height, stroke=0, fill=1)

        self.meta(MARGIN + 14, self.y - pad - 6, title.upper(), size=7.0, color=color)
        for i, piece in enumerate(pieces):
            self._draw(
                MARGIN + 14,
                self.y - pad - 20 - i * 12.4,
                piece,
                font=TEXT,
                size=8.8,
                color=INK,
            )
        self.y -= height + 6

    #: Indent of everything hanging off a citation. The ink bar takes up 24 pt
    #: like the section mark, so the text starts where it ends minus just the air
    #: needed for the two to read as a single piece.
    CITATION_INDENT = 16.0

    def citation(
        self, *, reference: str, text: str, provenance: str, url: str | None = None
    ) -> None:
        """A LITERAL fragment of a rule, with its reference and its provenance.

        Three composition decisions, and none of them is ornament:

        - **The guillemets are part of the citation**, not a frame: they say
          where the text that is not ours begins and ends. They fit in WinAnsi
          (`«` is 0xAB in cp1252), so there is nothing to substitute them with.
        - **The reference goes on top and in monospaced caps**, which is the
          system's meta label: somebody is going to transcribe it to look the
          article up, and in monospace a 0 is not confused with an O. It is
          SPLIT across several lines when needed — never trimmed — because a
          legal reference with an ellipsis leads nowhere.
        - **The source and the date go below and always**, even repeated
          citation after citation. It is the catalogue's rule: a normative claim
          with no vintage is a claim with no expiry date.
        """
        indent = self.CITATION_INDENT
        column = USABLE_WIDTH - indent
        head = self._wrap(reference.upper(), MONO_BOLD, 6.8, column, TRACKING_META)

        self.gap(6)
        # Room for the WHOLE BLOCK, measured before writing anything: label,
        # citation and provenance. A reference alone at the foot of a page is how
        # you lose sight of which article the next page's paragraph is about, and
        # a source on another sheet accredits nothing. When even that does not
        # fit — a very long citation — the break is resolved by the per-line
        # `_room_for` calls, which are still there.
        self._room_for(
            len(head) * 11
            + self._height_of(f"«{text}»", TEXT, 8.2, column, 1.5)
            + len(self._wrap(provenance.upper(), MONO, 6.2, column)) * 10
            + (len(self._wrap(url, MONO, 6.2, column)) * 10 if url else 0)
        )

        top = self.y
        for chunk in head:
            self._room_for(11)
            self.meta(MARGIN + indent, self.y - 7, chunk, size=6.8, color=INK, font=MONO_BOLD)
            self.y -= 11

        # The short ink bar, aligned with the label: it is the same mark that
        # opens a section, in miniature, and it is what makes a quoted block
        # distinguishable from a paragraph of ours even photocopied in black and
        # white.
        self.c.setFillColorRGB(*INK)
        self.c.rect(MARGIN, top - 8.2, 10, 2.0, stroke=0, fill=1)

        self.y -= 3
        self.rule(f"«{text}»", size=8.2, color=INK, indent=indent, interlineado=1.5)
        self.y -= 2
        self.provenance(provenance, url, indent=indent)
        self.gap(4)

    def provenance(self, source: str, url: str | None, *, indent: float) -> None:
        """The source and the URL of something quoted, as ONE block that does not
        split.

        It is measured whole before writing anything, and that detail is not
        cosmetic: the first version asked for room line by line and left **a
        whole page with a loose URL at the top** — seen in the preview, not in a
        test — which is a citation whose provenance ends up on another sheet. A
        source separated from its text accredits nothing.
        """
        lines = [
            (chunk, True)
            for chunk in self._wrap(source.upper(), MONO, 6.2, USABLE_WIDTH - indent, TRACKING_META)
        ]
        if url:
            lines += [(chunk, False) for chunk in self._wrap(url, MONO, 6.2, USABLE_WIDTH - indent)]
        self._room_for(len(lines) * 10)
        for chunk, is_meta in lines:
            self._draw(
                MARGIN + indent,
                self.y - 6,
                chunk,
                font=MONO,
                size=6.2,
                color=GREY,
                # The URL goes WITHOUT tracking: it is transcribed character by
                # character and a meta label's wide spacing makes it harder to
                # copy, which is the opposite of what it is there for.
                tracking=TRACKING_META if is_meta else 0.0,
            )
            self.y -= 10

    def entry(
        self,
        text: str,
        target: str | None = None,
        *,
        color: tuple[float, float, float] = INK,
        bold: bool = False,
        indent: float = 12.0,
        size: float = 8.9,
    ) -> None:
        """An index line: description on the left and target aligned right in
        monospace. It is what turns the list of annexes into something you follow
        with a finger, instead of into an enumeration."""
        font = TEXT_BOLD if bold else TEXT
        reserva = 66.0 if target else 0.0
        pieces = self._wrap(text, font, size, USABLE_WIDTH - indent - reserva)
        height = len(pieces) * (size * 1.35)
        self._room_for(height)

        arriba = self.y
        for i, piece in enumerate(pieces):
            self._draw(
                MARGIN + indent,
                self.y - size - i * (size * 1.35) + 1.0,
                piece,
                font=font,
                size=size,
                color=color,
            )
        self.y -= height

        if target:
            self._draw(
                A4_WIDTH - MARGIN,
                arriba - size + 1.0,
                target,
                font=MONO_BOLD,
                size=7.4,
                color=color,
                derecha=True,
            )
