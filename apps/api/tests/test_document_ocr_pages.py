# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OCR only sends the first pages, and the original stays whole.

The problem this pins down: Gemini bills OCR PER PAGE and the plan's cap counts
DOCUMENTS. While the whole file travelled, the cost of «un OCR» was not a number
but a range of two orders of magnitude decided by whatever the user uploaded, and
a plan sized with one-sheet certificates lost money with two-hundred-page manuals.

Every test in here pins one way of breaking it silently again: sending too much,
storing the trim, rewriting a PDF that already fitted, or bringing down an upload
because of a corrupt PDF.
"""

import io

import pytest
from pypdf import PdfReader, PdfWriter

from aerset_api.documents.extract import OCR_MAX_PAGES, _first_pages, extract_document
from aerset_domain.costs import (
    OCR_FIXED_INPUT_TOKENS,
    OCR_TOKENS_PER_PDF_PAGE,
    ocr_cost_nanoeuros,
)

RESPONSE = (
    '{"doc_type": "Registro de operador", "holder": "X", "number": "1", '
    '"issued_on": null, "expires_on": "2029-07-08"}'
)


def pdf_de(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)  # A4 in points
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def pages_of(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


class _Models:
    """Captures what is sent to the provider instead of spending a cent."""

    def __init__(self, seen: list):
        self.seen = seen

    async def generate_content(self, *, model, contents):
        self.seen.append(contents)

        class _Resp:
            text = RESPONSE
            usage_metadata = None

        return _Resp()


class _FakeClient:
    def __init__(self, seen: list):
        self.aio = type("aio", (), {"models": _Models(seen)})()


@pytest.fixture
def sent_message(monkeypatch):
    """The bytes that really travelled to the model."""
    from google import genai

    seen: list = []
    monkeypatch.setattr(genai, "Client", lambda api_key=None, **kw: _FakeClient(seen))

    def bytes_enviados() -> bytes:
        assert seen, "the model was never called"
        return seen[-1][0].inline_data.data

    return bytes_enviados


class TestOnlyTheFirstPagesTravel:
    def test_a_long_document_is_trimmed(self):
        trim, total, sent_ones = _first_pages(pdf_de(200))
        assert total == 200
        assert sent_ones == OCR_MAX_PAGES
        assert pages_of(trim) == OCR_MAX_PAGES

    def test_the_trim_weighs_less_than_the_original(self):
        original = pdf_de(200)
        trim, _, _ = _first_pages(original)
        assert len(trim) < len(original)

    async def test_two_pages_reach_the_model_not_two_hundred(self, sent_message):
        result = await extract_document(
            pdf_de(200), "application/pdf", api_key="k", model="gemini-3.6-flash"
        )
        assert result.status == "DONE"
        assert result.pages_total == 200
        assert result.pages_sent == OCR_MAX_PAGES
        assert pages_of(sent_message()) == OCR_MAX_PAGES

    async def test_an_image_is_not_touched(self, sent_message):
        # A photo is one page by definition: there is nothing to trim and it must
        # not be attempted to open it as a PDF.
        photo = b"\xff\xd8\xff\xe0 no soy un pdf"
        result = await extract_document(photo, "image/jpeg", api_key="k", model="gemini-3.6-flash")
        assert result.status == "DONE"
        assert result.pages_total is None
        assert sent_message() == photo


class TestTheTrimLeavesAMarkOnTheRow:
    """Review #167, B1: the crop was measured, logged — and never written down.

    A 40-page manual with «Válido hasta: 31/12/2028» on page 30 was filed as
    `expires_on = NULL`, `ocr_status = DONE` and the sheet said **«sin
    caducidad»**, with no mark at all. So it would never fire the expiry warning,
    which is the product's central promise, and the failure is on the side nobody
    sees: nobody misses a warning that never arrives.

    The crop itself is a good, measured decision. What was missing was saying it.
    """

    async def test_the_row_says_how_many_pages_were_read(self, sent_message):
        result = await extract_document(
            pdf_de(40), "application/pdf", api_key="k", model="gemini-3.6-flash"
        )
        assert result.data["pages_total"] == 40
        assert result.data["pages_read"] == OCR_MAX_PAGES

    async def test_a_document_that_fitted_says_so_too(self, sent_message):
        """One page of one: the caveat is not shown, but the fact is not a hole.

        The screen decides whether to warn (`total > read`); this only states
        what happened, and a missing key here would be indistinguishable from a
        file nobody could count.
        """
        result = await extract_document(
            pdf_de(1), "application/pdf", api_key="k", model="gemini-3.6-flash"
        )
        assert result.data["pages_total"] == result.data["pages_read"] == 1

    async def test_what_cannot_be_counted_leaves_no_key(self, sent_message):
        """A photo has no pages, and a zero there would read as «none was read».

        Same rule as `usage` on a FAILED call: an absent key is «I do not know»,
        which is not the same statement as a number.
        """
        result = await extract_document(
            b"\xff\xd8\xff\xe0 no soy un pdf", "image/jpeg", api_key="k", model="m"
        )
        assert "pages_total" not in result.data
        assert "pages_read" not in result.data

    async def test_it_travels_where_the_row_stores_it(self, sent_message):
        """In `data`, which is what `routes/documents.py` writes to `ocr_extracted`.

        **And that is why there is no migration.** These two numbers are
        properties of the READING, like `kind_confidence` — the day `OCR_MAX_PAGES`
        changes, the same PDF is read differently — so a column on the document
        would be stating something about the document that stopped being true. A
        migration would have cost two nullable columns, an impossible backfill
        (those readings already happened) and a `NOT NULL` question with no good
        answer, for nothing the `jsonb` does not already give.
        """
        result = await extract_document(pdf_de(40), "application/pdf", api_key="k", model="m")
        assert {"pages_total", "pages_read"} <= set(result.data)
        # And it does not disturb what the row already reads out of that dict.
        assert "kind" in result.data and "expires_on" in result.data


class TestTheOriginalStaysWhole:
    """Storing the chunk would turn a dossier (#107) into a mutilated paper."""

    def test_trimming_does_not_touch_the_input_bytes(self):
        original = pdf_de(40)
        copy_of = bytes(original)
        _first_pages(original)
        assert original == copy_of

    async def test_extracting_does_not_touch_the_input_bytes(self, sent_message):
        original = pdf_de(40)
        copy_of = bytes(original)
        await extract_document(original, "application/pdf", api_key="k", model="m")
        assert original == copy_of
        assert pages_of(copy_of) == 40

    def test_the_trim_is_not_returned_to_the_caller(self):
        """`Extraction` carries HOW MANY pages travelled, never the bytes.

        If it ever returned the trim, somebody would store it.
        """
        from aerset_api.documents.extract import Extraction

        fields = Extraction("DONE").__dataclass_fields__
        assert "pages_sent" in fields
        assert not any(f for f in fields if "pdf" in f or "trim" in f or "recorte" in f)


class TestADocumentThatAlreadyFitsIsNotRewritten:
    def test_one_page_is_returned_as_is(self):
        original = pdf_de(1)
        trim, total, sent_ones = _first_pages(original)
        # `is`, not `==`: the proof is that it has not been opened and rewritten.
        assert trim is original
        assert (total, sent_ones) == (1, 1)

    def test_exactly_at_the_limit_it_is_not_rewritten_either(self):
        original = pdf_de(OCR_MAX_PAGES)
        trim, _, sent_ones = _first_pages(original)
        assert trim is original
        assert sent_ones == OCR_MAX_PAGES


class TestNoneOfThisBringsDownAnUpload:
    def test_a_corrupt_pdf_returns_the_original(self):
        junk = b"%PDF-1.7 y aqui se acaba todo"
        trim, total, sent_ones = _first_pages(junk)
        assert trim == junk
        # None, not zero: we do not know how many pages it had, and zero would be
        # a lie.
        assert (total, sent_ones) == (None, None)

    async def test_extract_document_does_not_raise_with_a_corrupt_pdf(self, sent_message):
        result = await extract_document(b"%PDF-1.7 roto", "application/pdf", api_key="k", model="m")
        assert result.status == "DONE"
        assert sent_message() == b"%PDF-1.7 roto"

    async def test_no_expiry_is_DONE_not_FAILED(self, monkeypatch):
        """A trimmed manual that gives no date is NOT a failure.

        The screen has told SKIPPED from FAILED since 8c954d9: marking this as an
        error would teach people to ignore errors.
        """
        from google import genai

        class _NoDate(_Models):
            async def generate_content(self, *, model, contents):
                class _Resp:
                    text = '{"doc_type": "Manual de operaciones", "expires_on": null}'
                    usage_metadata = None

                return _Resp()

        monkeypatch.setattr(
            genai,
            "Client",
            lambda api_key=None, **kw: type(
                "C", (), {"aio": type("aio", (), {"models": _NoDate([])})()}
            )(),
        )
        result = await extract_document(pdf_de(200), "application/pdf", api_key="k", model="m")
        assert result.status == "DONE"
        assert result.data["expires_on"] is None


class TestTheCostStopsDependingOnTheSize:
    """What was measured on 2026-08-11 against the local environment, with
    `gemini-3.6-flash`, uploading through the API the SAME two real documents
    before and after:

    | document                | before   | after   | input   |
    |---|---|---|---|
    | Registro AESA, 1 pág.   |    729   |    729  |   =     |
    | Seguro de dron, 24 pág. | 12.965   |  1.261  | -90,3%  |

    1.261 - 729 = 532, which is exactly one page: the proof that two travelled
    and not twenty-four. The cost of that reading went from 0,0247 € to 0,0071 €.
    """

    def test_before_the_cost_grew_with_the_pages(self):
        assert ocr_cost_nanoeuros(200) > 10 * ocr_cost_nanoeuros(1)

    def test_after_it_is_the_same_for_a_certificate_and_for_a_manual(self):
        certificado = ocr_cost_nanoeuros(min(1, OCR_MAX_PAGES))
        manual = ocr_cost_nanoeuros(min(200, OCR_MAX_PAGES))
        assert manual == ocr_cost_nanoeuros(OCR_MAX_PAGES)
        assert manual <= 2 * certificado

    def test_the_cap_bounds_the_plans_spend(self):
        """The case that left PRO 1,60 € away from losing money: 500 documents.

        With 200-page manuals it was ~36 €; trimmed, **3,9 €**. This ceiling was
        3 € until 2026-08-11: the billed output of one reading was set at 611
        tokens and the three real production calls average 875 (see
        `costs.OCR_MEDIDO_SALIDA`), i.e. 22% more cost. The conclusion does not
        change —the trim turns 36 € into small change— but the number does, and
        that is why it is here and not in a comment.
        """
        without_trim = 500 * ocr_cost_nanoeuros(200)
        with_trim = 500 * ocr_cost_nanoeuros(OCR_MAX_PAGES)
        assert without_trim / 1e9 > 30
        assert with_trim / 1e9 < 5
        # And it is still a tenth of what it cost without trimming.
        assert with_trim * 8 < without_trim

    def test_the_page_is_the_billable_unit(self):
        """If anybody treats OCR as a price per document again, this falls."""
        one = OCR_FIXED_INPUT_TOKENS + OCR_TOKENS_PER_PDF_PAGE
        two = OCR_FIXED_INPUT_TOKENS + 2 * OCR_TOKENS_PER_PDF_PAGE
        assert two > one
        assert ocr_cost_nanoeuros(2) > ocr_cost_nanoeuros(1)
