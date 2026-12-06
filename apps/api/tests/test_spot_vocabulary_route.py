# SPDX-License-Identifier: AGPL-3.0-or-later
"""`/v1/public/spots/vocabulary` answers in the language it is asked for.

Issue **#226**, phase 3. `packages/shared-domain/tests/test_spot_vocabulary.py`
pins the TABLES — complete, keyed by the stored slug, Spanish unmoved, English
not a copy. What only this file can show is the ROUTE: that the query parameter
reaches them, that the answer says which language it is written in, and that the
things which must not move with the language did not.

## Why it is called directly and not through the ASGI stack

This endpoint takes no session and touches no database — it is `VOCABULARIES`
and `AWARDS` rendered into a response model — so driving FastAPI would add
fixtures and a Postgres dependency to a function that has neither, and the test
would skip on a laptop with the compose down. Everything this route can get
wrong is in the four lines it has: which table it reads, what it echoes, how it
sorts and what it leaves alone.

The half that IS about the stack — that a query parameter binds by NAME — is the
trap `test_panel_screens_answer.py` was written for after `{cupon_id}` against
`coupon_id`, and it does not arise here: the parameter is named `locale` on both
sides and there is no path template to disagree with.
"""

from __future__ import annotations

import pytest

from aerset_api.routes.spots import vocabulary
from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.spots import AWARDS, VOCABULARIES

FIELDS = tuple(VOCABULARIES)


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", LOCALES)
async def test_the_answer_says_which_language_it_is_in(locale: str) -> None:
    out = await vocabulary(locale=locale)
    assert out.locale == locale


@pytest.mark.asyncio
async def test_a_language_we_do_not_serve_folds_and_says_so() -> None:
    """`route_locale` folds in SILENCE — what arrives here is a query string on a
    public address, so a line at ERROR per request would be a switch for filling
    the error log. The echo is what makes that silence visible to the page
    instead of to nobody."""
    out = await vocabulary(locale="de")
    assert out.locale == DEFAULT_LOCALE
    assert out.best_time == VOCABULARIES["best_time"]

    # Not a 422 and not a raise: an unknown value may not cost anybody their
    # form. Same reading as the two public forms.
    assert (await vocabulary(locale="../../etc/passwd")).locale == DEFAULT_LOCALE


@pytest.mark.asyncio
async def test_no_default_is_omitted_by_the_route() -> None:
    """Called with nothing, it is the source language — which is what every
    screen got before the parameter existed."""
    assert (await vocabulary()).locale == DEFAULT_LOCALE


@pytest.mark.asyncio
@pytest.mark.parametrize("field", FIELDS)
async def test_the_slugs_never_move(field: str) -> None:
    """The keys are STORED values, so an English form has to post exactly what a
    Spanish one posts. This is the property that lets the row be byte for byte
    the same whoever filled the form in."""
    served = getattr(await vocabulary(locale="en"), field)
    assert list(served) == list(VOCABULARIES[field])


@pytest.mark.asyncio
@pytest.mark.parametrize("field", FIELDS)
async def test_the_words_do_move(field: str) -> None:
    """The probe of the file: a route that ignored its parameter would pass every
    assertion above."""
    spanish = getattr(await vocabulary(locale="es"), field)
    english = getattr(await vocabulary(locale="en"), field)
    assert spanish == VOCABULARIES[field]
    assert any(english[value] != spanish[value] for value in spanish), (
        f"{field} reads the same in both languages: the route is not passing the locale"
    )


@pytest.mark.asyncio
async def test_the_awards_keep_their_points_and_their_order() -> None:
    """Most to least, and the ORDER is the POINTS and never the label — somebody
    comparing the two versions is comparing rows, so a sort by translated text
    would shuffle the table under them. The figures are the same number in every
    language, which is why they are not in the copy table at all."""
    rows = {locale: (await vocabulary(locale=locale)).awards for locale in LOCALES}
    for locale, awards in rows.items():
        assert [a.kind for a in awards] == [a.kind for a in rows[DEFAULT_LOCALE]], locale
        assert [a.points for a in awards] == [AWARDS[a.kind].points for a in awards], locale
        assert [a.points for a in awards] == sorted((a.points for a in awards), reverse=True), (
            locale
        )


@pytest.mark.asyncio
async def test_every_award_is_worded_and_the_english_is_not_the_spanish() -> None:
    spanish = {a.kind: a for a in (await vocabulary(locale="es")).awards}
    english = {a.kind: a for a in (await vocabulary(locale="en")).awards}
    assert set(spanish) == set(AWARDS)
    for kind, award in spanish.items():
        assert award.label.strip() and english[kind].label.strip()
        assert english[kind].label != award.label, kind
        # A note that exists in one language and not in the other is the half
        # that says a review needs a photo AND a comment.
        assert (award.note is None) == (english[kind].note is None), kind
