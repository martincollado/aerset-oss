# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the portfolio accepts is decided by the SERVER, and the caps are the column's.

The portfolio is the only screen a tenant shows to a third party, and until
2026-08-11 it had not a single test. What is pinned here came out of using it
with real material (issue #73):

- A 300-character title and a whole pasted YouTube URL travelled all the way to
  PostgreSQL and came back as `StringDataRightTruncationError`, that is, a
  **500**. A limit the database knows and the API does not is a limit that reads
  as «el servidor está roto».
- `slugify` leaves nothing at all of a title that is only emoji. The piece was
  created with an empty slug: invisible, impossible to open, and occupying the
  single empty slug each tenant gets.
- The thumbnail is somebody else's URL that ends up in a public `<img src>`.
  `http://` over HTTPS is blocked by the browser and leaves a hole with no error
  at all.

The caps are read off the table, not written here: the point is that widening a
column without touching the Pydantic model leaves this red instead of returning
another 500 six months later. No database needed: this is the frontier, not the
store.
"""

import ast
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from slugify import slugify

from aerset_api.community.media import _ID_SHAPES
from aerset_api.routes.portfolio import (
    TITLE_MAX,
    VIDEO_ID_MAX,
    PieceBase,
    PieceIn,
    PieceOut,
    piece_in,
)
from aerset_domain.errors import ValidationFailed
from aerset_domain.messages import field_label, refusal
from aerset_domain.persistence.models import PortfolioPiece

BIEN = {"title": "Acantilados al amanecer", "video_id": "dQw4w9WgXcQ"}
#: The same body with a video id that is not one, used by the reader tests.
MAL = {**BIEN, "video_id": "no-soy-un-id"}


class _Reader:
    """One of the sixty-odd hand-made principals, carrying the one field the
    dependency reads. See `language.resolve`'s default and issue #226."""

    def __init__(self, locale: str) -> None:
        self.locale = locale


#: A row exactly as it is written in the database from before the input was
#: tightened.
OLD_ROW = {
    **BIEN,
    "id": uuid.UUID("019f8ec6-5398-7000-8000-000000000001"),
    "slug": "acantilados-al-amanecer",
    "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    "updated_at": datetime(2026, 1, 1, tzinfo=UTC),
}


def _width(column: str) -> int:
    return PortfolioPiece.__table__.columns[column].type.length


class TestTheCapsAreTheColumnsCaps:
    def test_the_title_cannot_exceed_the_width_of_its_column(self):
        assert _width("title") == TITLE_MAX

    def test_the_video_id_cannot_either(self):
        assert _width("video_id") == VIDEO_ID_MAX

    def test_one_title_too_many_is_refused_here_and_not_in_postgres(self):
        PieceIn(**{**BIEN, "title": "a" * TITLE_MAX})
        with pytest.raises(ValidationError):
            PieceIn(**{**BIEN, "title": "a" * (TITLE_MAX + 1)})

    def test_the_video_ids_cap_is_measured_on_what_gets_STORED(self):
        """The id's cap is checked over the id, not over what gets typed.

        It used to be the field's `max_length`, that is, over the input, and that
        is the opposite of what is needed in both directions: a YouTube URL with
        its playlist behind it goes past 50 characters while being perfectly
        valid, and a Vimeo id is digits with nothing bounding how many.
        """
        too_long = "9" * (VIDEO_ID_MAX + 1)
        with pytest.raises(ValidationFailed):
            PieceIn(**{**BIEN, "video_provider": "VIMEO", "video_id": too_long})
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL" + "x" * 40
        assert len(url) > VIDEO_ID_MAX
        assert PieceIn(**{**BIEN, "video_id": url}).video_id == "dQw4w9WgXcQ"

    def test_an_empty_title_is_not_a_piece(self):
        with pytest.raises(ValidationError):
            PieceIn(**{**BIEN, "title": ""})

    def test_a_sort_outside_the_columns_integer_never_reaches_the_database(self):
        with pytest.raises(ValidationError):
            PieceIn(**BIEN, sort=99_999_999_999)


class TestTheVideoIdIsAnIdAndNotWhateverWasPasted:
    """Issue #165, finding 2: the route accepted the whole URL with a clean 201.

    The trimming (`parseVideo`) lived ONLY in the Astro page, so
    `POST /v1/studio/pieces` stored
    `https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=30s` as the identifier and the
    public page built
    `https://www.youtube-nocookie.com/embed/https://www.youtube.com/watch?…`,
    that is, an empty frame for ever on the page a tenant shows their client —
    and with not a single signal in the studio, because the listing prints
    whatever is where the id should be.

    A parse that lives in a screen does not protect the route: the frontier is
    the server, and what is not understood comes out as a 422 naming the field.
    """

    @pytest.mark.parametrize(
        ("provider", "pasted", "stored_id"),
        [
            ("YOUTUBE", "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=30s", "dQw4w9WgXcQ"),
            ("YOUTUBE", "https://youtu.be/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("YOUTUBE", "https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("YOUTUBE", "dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("VIMEO", "https://vimeo.com/76979871", "76979871"),
            ("VIMEO", "76979871", "76979871"),
        ],
    )
    def test_what_is_stored_is_the_id_whatever_was_pasted(self, provider, pasted, stored_id):
        piece = PieceIn(**{**BIEN, "video_provider": provider, "video_id": pasted})
        assert piece.video_id == stored_id

    @pytest.mark.parametrize(
        "value",
        [
            "https://www.youtube.com/watch?v=",  # the link with no video inside
            "no-soy-un-id",
            "dQw4w9WgXc",  # ten: one character short and it plays nothing
            "https://ejemplo.com/mi-video.mp4",  # neither YouTube nor Vimeo
            "'><iframe src=x",
        ],
    )
    def test_a_shape_that_is_not_an_id_is_refused_OUT_LOUD(self, value):
        with pytest.raises((ValidationFailed, ValidationError)):
            PieceIn(**{**BIEN, "video_id": value})

    def test_the_422_names_the_field(self):
        """House shape: the message says which field it is about and what was read."""
        with pytest.raises(ValidationFailed) as e:
            PieceIn(**{**BIEN, "video_id": "no-soy-un-id"})
        assert "«Vídeo»" in str(e.value)
        assert "no-soy-un-id" in str(e.value)

    def test_the_id_is_checked_against_the_DECLARED_provider(self):
        """`parse_video` deduces the provider from the shape; here it comes declared.

        A YouTube id stored as Vimeo composes a `player.vimeo.com` that does not
        exist: the same empty frame through the other door.
        """
        with pytest.raises(ValidationFailed):
            PieceIn(**{**BIEN, "video_provider": "VIMEO", "video_id": "dQw4w9WgXcQ"})
        with pytest.raises(ValidationFailed):
            PieceIn(
                **{**BIEN, "video_provider": "VIMEO", "video_id": "https://youtu.be/dQw4w9WgXcQ"}
            )

    def test_a_row_ALREADY_stored_with_a_whole_URL_still_comes_out(self):
        """The new rule applies to what comes in, never to what is already written.

        It is the lesson this very file paid for with the `http://` thumbnail:
        `PieceOut` does not inherit from `PieceIn`, so pieces stored before this
        frontier go on being served — badly, but visible and fixable.
        """
        row = {**OLD_ROW, "video_id": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
        assert PieceOut(**row).video_id.startswith("https://")


class TestTheThumbnailIsASafeAddress:
    @pytest.mark.parametrize(
        "url",
        ["javascript:alert(1)", "http://ejemplo.com/a.jpg", "no-es-una-url", "//ejemplo/a.jpg"],
    )
    def test_anything_that_is_not_https_is_not_stored(self, url):
        with pytest.raises((ValidationFailed, ValidationError)):
            PieceIn(**BIEN, thumbnail_url=url)

    def test_https_yes(self):
        assert PieceIn(**BIEN, thumbnail_url="https://ejemplo.com/a.jpg").thumbnail_url

    def test_empty_means_having_no_thumbnail_and_not_a_blank_string(self):
        assert PieceIn(**BIEN, thumbnail_url="   ").thumbnail_url is None


class TestWhatIsAlreadyStoredIsSHOWN:
    """The constraint belongs to the INPUT. The output does not apply it again.

    `PieceOut` used to inherit from `PieceIn`, so the moment the input was
    tightened a single old row with `http://` made `/v1/public/portfolio` answer
    422 — the tenant's WHOLE portfolio, not that piece. A new rule cannot switch
    off what was already published.
    """

    def test_an_older_http_thumbnail_still_comes_out(self):
        assert PieceOut(**OLD_ROW, thumbnail_url="http://viejo.example/a.jpg")

    def test_a_title_longer_than_todays_cap_still_comes_out(self):
        assert PieceOut(**{**OLD_ROW, "title": "a" * (TITLE_MAX + 50)})

    def test_but_it_cannot_be_saved_that_way_again(self):
        with pytest.raises((ValidationFailed, ValidationError)):
            PieceIn(**BIEN, thumbnail_url="http://viejo.example/a.jpg")


class TestWeAreTheOnesWhoSayWhatTheThumbnailWEIGHS:
    """`thumbnail_bytes` goes out, it does not come in (issue #140).

    It is an assertion about what WE measure, just like
    `equipment.specs_source`: were it to travel in the request body, whoever has
    to respect the cap would be the one declaring how much it weighs. That it
    sits in `PieceOut` and not in `PieceBase` is the only thing preventing that,
    and it is one line that moves with nothing more than wanting it to.
    """

    @pytest.mark.parametrize("field", ["thumbnail_bytes", "thumbnail_checked_at"])
    def test_it_is_not_an_input_field(self, field):
        assert field not in PieceIn.model_fields
        assert field in PieceOut.model_fields

    def test_an_unmeasured_row_comes_out_all_the_same(self):
        """`None` = not measured. It is the state of EVERY row older than
        migration 0058, and it cannot stop the portfolio being served."""
        assert PieceOut(**OLD_ROW).thumbnail_bytes is None

    def test_a_row_above_todays_cap_ALSO_comes_out(self):
        """Same rule as the `http://` above: what is published goes on being
        shown. The cap stops what comes in; the older stuff is flagged in the
        studio, which is where whoever can change it is."""
        assert PieceOut(**OLD_ROW, thumbnail_bytes=5_920_153).thumbnail_bytes == 5_920_153


class TestThereAreTitlesThatGiveNoAddress:
    """The premise of `create_piece`'s guard.

    If `slugify` changed and started transcribing these titles, the guard would
    be left with no case and would have to go; that this comes out red here is
    what forces somebody to look at it instead of leaving dead code watching
    nothing.
    """

    @pytest.mark.parametrize("title", ["🎬🚁", "···", "!!!", "—"])
    def test_a_title_with_neither_letters_nor_digits_produces_no_slug(self, title):
        assert slugify(title) == ""

    @pytest.mark.parametrize("title", ["Ría", "Reel 2026 🚁", "«Todo lo que sube»"])
    def test_real_titles_do(self, title):
        assert slugify(title) != ""


class TestTheREADERReachesThePydanticValidator:
    """The seam issue **#226** built here, and the only thing that proves it works.

    Two of `PieceIn`'s frontiers refuse with a SENTENCE, and a sentence has a
    reader. A Pydantic validator is handed a value and nothing else, which is why
    `video_id_for` was written down for weeks as the one caller in the tree that
    could not name a language (`test_refusal_catalogue.py::TAKE_A_LOCALE`). The
    way in is Pydantic's validation CONTEXT, and `routes/portfolio.py::piece_in`
    is what fills it from the principal.

    What is asserted is the CABLE and not the sentence: that the same body
    refused in two languages comes out in two languages, and that a model built
    with no context —a double, a script, `PieceOut` on the way out— behaves
    exactly as it did before any of this existed.
    """

    def test_with_no_context_it_is_still_Spanish(self):
        with pytest.raises(ValidationFailed) as e:
            PieceIn(**MAL)
        assert str(e.value) == refusal(
            "image.not_an_id",
            "es",
            field=field_label("video", "es"),
            provider="YOUTUBE",
            shape=_ID_SHAPES["youtube"][0]["es"],
            text="no-soy-un-id",
        )

    def test_the_context_is_what_decides_the_language(self):
        with pytest.raises(ValidationFailed) as spanish:
            PieceIn.model_validate(MAL, context={"locale": "es"})
        with pytest.raises(ValidationFailed) as english:
            PieceIn.model_validate(MAL, context={"locale": "en"})
        assert str(spanish.value) != str(english.value), (
            "the same body refused in two languages came out with one sentence: "
            "the context is not reaching the validator"
        )
        assert "«Vídeo»" in str(spanish.value)
        assert "«Video»" in str(english.value)

    def test_the_OTHER_frontier_of_this_model_reads_it_too(self):
        """The thumbnail's scheme, which is a `field_validator` and not a model one."""
        body = {**BIEN, "thumbnail_url": "http://ejemplo.com/a.jpg"}
        with pytest.raises(ValidationFailed) as spanish:
            PieceIn.model_validate(body, context={"locale": "es"})
        with pytest.raises(ValidationFailed) as english:
            PieceIn.model_validate(body, context={"locale": "en"})
        assert str(spanish.value) == refusal("portfolio.thumbnail_not_https", "es")
        assert str(english.value) == refusal("portfolio.thumbnail_not_https", "en")

    def test_a_context_with_nonsense_in_it_falls_back_and_does_not_raise(self):
        """`_locale_of` never raises: the worst it can do is answer as before.

        A `KeyError` or a `TypeError` in here would be a 500 in front of somebody
        who pasted the wrong link, which is the failure `refusal()` itself is
        written to avoid three floors down.
        """
        for context in ({}, {"locale": None}, {"locale": 7}, {"otra": "cosa"}):
            with pytest.raises(ValidationFailed) as e:
                PieceIn.model_validate(MAL, context=context)
            assert "«Vídeo»" in str(e.value)

    @pytest.mark.asyncio
    async def test_the_dependency_is_what_fills_it_from_the_principal(self):
        """The route's half. Without this the context would be machinery nobody uses."""

        with pytest.raises(ValidationFailed) as english:
            await piece_in(PieceBase(**MAL), _Reader("en"))
        assert "«Video»" in str(english.value)

        good = await piece_in(PieceBase(**BIEN), _Reader("en"))
        assert good.video_id == "dQw4w9WgXcQ"

    @pytest.mark.asyncio
    async def test_a_shape_error_still_answers_FastAPIs_own_422(self):
        """The Pydantic error is re-raised as FastAPI's, so no client sees a
        different body just because the validation moved into a dependency."""
        with pytest.raises(RequestValidationError) as e:
            await piece_in(PieceBase(**{**BIEN, "title": ""}), _Reader("es"))
        # `("body", "title")` and not `("title",)`: FastAPI adds that prefix when
        # IT validates the body, so a validation moved into a dependency would
        # quietly answer a different path. Measured against the running API.
        assert [err["loc"] for err in e.value.errors()] == [("body", "title")]


def test_no_route_takes_a_piece_without_going_through_the_dependency():
    """The other half of the seam, and the one a third route could forget.

    `piece_in` is what fills the validation context; a handler annotated
    `body: PieceIn` gets FastAPI's own validation instead, with no context and
    therefore no reader — the refusal comes out in Spanish for somebody the API
    already knows reads English, and nothing goes red. So the annotation is not
    available to a handler: what a route takes is `CurrentPiece`.
    """
    source = ast.parse(
        (Path(__file__).resolve().parents[1] / "src/aerset_api/routes/portfolio.py").read_text(
            encoding="utf-8"
        )
    )
    naked = [
        f"{node.name}({argument.arg})"
        for node in ast.walk(source)
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
        and any(
            isinstance(d, ast.Call) and getattr(d.func, "attr", "") in {"post", "patch", "put"}
            for d in node.decorator_list
        )
        for argument in node.args.args
        if getattr(argument.annotation, "id", "") == "PieceIn"
    ]
    assert not naked, (
        f"these handlers take a `PieceIn` straight from FastAPI: {naked}. Take "
        "`CurrentPiece` instead, or the reader never reaches the validator"
    )
