# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waiting list's switch. No database: a closed list must not need one."""

from typing import Any, cast

import pytest

from aerset_api.config import get_settings
from aerset_api.routes.waitlist import SignupIn, WaitlistClosed, policy, sign_up

pytestmark = pytest.mark.asyncio


class _NoSession:
    """Any use of the session fails the test: closed means nothing is written."""

    def __getattr__(self, name):
        raise AssertionError(f"a closed list touched the session: {name}")


async def test_it_is_closed_unless_somebody_opens_it(monkeypatch):
    monkeypatch.delenv("WAITLIST_OPEN", raising=False)
    field = type(get_settings()).model_fields["waitlist_open"]
    assert field.default is False


@pytest.mark.parametrize(
    ("locale", "words"), [("es", "no podemos apuntar"), ("en", "cannot take addresses")]
)
async def test_a_closed_list_refuses_before_writing_anything(monkeypatch, locale, words):
    monkeypatch.setattr(get_settings(), "waitlist_open", False)
    body = SignupIn(email="a@example.com", consent=True, locale=locale)
    with pytest.raises(WaitlistClosed) as caught:
        await sign_up(body, cast(Any, _NoSession()))
    assert caught.value.status_code == 503
    assert words in str(caught.value)


@pytest.mark.parametrize("is_open", [True, False])
async def test_the_policy_tells_the_web_whether_to_paint_the_form(monkeypatch, is_open):
    monkeypatch.setattr(get_settings(), "waitlist_open", is_open)
    assert (await policy()).open is is_open
