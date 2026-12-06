# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each kind of device secret is SPELLED, minted and accepted. No database.

The prefixes were renamed on 2026-10-02 with the internal name (`llx_`/`lla_`/
`llr_`/`llc_` → `aex_`/`aea_`/`aer_`/`aec_`; runbook §1.4). The compatibility
window closed on 2026-11-02 (owner's decision): the API mints ONLY the new
spelling, the App Review demo link and the link code included, and the old one is
not a device secret any more — it is an unknown string that the bearer door treats
as a browser session token, which resolves to nothing.
"""

from __future__ import annotations

import pytest

from aerset_api import auth
from aerset_domain import tokens
from aerset_domain.enums import MemberRole

OLD_SPELLINGS = ["llx_", "lla_", "llr_", "llc_"]


def test_what_is_minted_in_the_new_spelling():
    assert auth.new_extension_token().startswith("aex_")
    assert auth.new_access_token().startswith("aea_")
    assert auth.new_refresh_token().startswith("aer_")
    assert auth.new_attest_challenge().startswith("aeq_")


def test_the_link_code_is_minted_in_the_new_spelling():
    assert auth.new_link_code().startswith("aec_")
    assert tokens.LINK_CODE_PREFIX == "aec_"


def test_the_review_link_is_minted_in_the_new_spelling():
    assert tokens.new_review_link_token().startswith("aex_")
    # A bearer: the door has to route it to the device credentials.
    assert tokens.new_review_link_token().startswith(tokens.DEVICE_BEARER_PREFIXES)


def test_the_tuples_hold_the_four_current_prefixes_and_nothing_else():
    assert tokens.DEVICE_BEARER_PREFIXES == ("aex_", "aea_")
    assert set(tokens.ALL_DEVICE_PREFIXES) == {"aex_", "aea_", "aer_", "aec_"}


@pytest.mark.parametrize("prefix", ["aex_", "aea_"])
def test_a_bearer_reaches_the_device_door(prefix):
    assert f"{prefix}x".startswith(tokens.DEVICE_BEARER_PREFIXES)


@pytest.mark.parametrize("prefix", ["aer_", "aec_"])
def test_a_refresh_or_a_code_is_not_a_bearer(prefix):
    assert not f"{prefix}x".startswith(tokens.DEVICE_BEARER_PREFIXES)


@pytest.mark.parametrize("prefix", OLD_SPELLINGS)
def test_an_old_spelling_is_not_routed_to_the_device_door(prefix):
    assert not f"{prefix}x".startswith(tokens.DEVICE_BEARER_PREFIXES)
    assert not f"{prefix}x".startswith(tokens.ALL_DEVICE_PREFIXES)


@pytest.mark.parametrize("prefix", ["aex_", "aea_", "aer_", "aec_"])
def test_the_session_cache_holds_no_device_secret(prefix):
    token = f"{prefix}cache-probe"
    principal = auth.Principal(user_id="u", email="u@x.test", tenant_id="t", role=MemberRole.OWNER)
    auth._cache_put(token, principal, 300)
    try:
        assert token not in auth._cache
        auth._cache[token] = (principal, float("inf"))
        assert auth._cache_get(token) is None
    finally:
        auth._cache.pop(token, None)
